"""One sender per channel type (phase 179).

A message is channel-neutral:
    {"title", "severity", "status": firing|resolved|info|test,
     "lines": [{"text", "url"}], "more": N, "url", "footer"}
and every sender renders it in its own format. A sender raises SendError;
``permanent`` = trying again cannot help (wrong token, unknown room).

No new dependency: smtplib for mail, requests for the rest.
"""
import hashlib
import hmac
import json
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr
from html import escape
from urllib.parse import quote

import requests

from ..core import outbound

TIMEOUT = 15
ICON = {"critical": "🔴", "warning": "🟠", "info": "🔵"}

# field: (name, kind, required, default). kind: text | secret | int | bool | choice:a,b
TYPES = {
    "email": [("host", "text", True, ""), ("port", "int", True, 587),
              ("security", "choice:starttls,ssl,none", True, "starttls"),
              ("username", "text", False, ""), ("password", "secret", False, ""),
              ("sender", "text", True, ""), ("to", "text", True, ""),
              ("verify_tls", "bool", False, True)],
    "telegram": [("bot_token", "secret", True, ""), ("chat_id", "text", True, ""),
                 ("topic_id", "text", False, ""), ("proxy", "text", False, "")],
    "matrix": [("homeserver", "text", True, ""), ("access_token", "secret", True, ""),
               ("room_id", "text", True, ""), ("verify_tls", "bool", False, True)],
    "slack": [("url", "secret", True, ""), ("proxy", "text", False, ""),
              ("verify_tls", "bool", False, True)],
    "teams": [("url", "secret", True, ""), ("proxy", "text", False, "")],
    "webhook": [("url", "text", True, ""), ("secret", "secret", False, ""),
                ("bearer", "secret", False, ""), ("proxy", "text", False, ""),
                ("verify_tls", "bool", False, True)],
}


class SendError(Exception):
    def __init__(self, message: str, permanent: bool = False, retry_after: int = 0):
        super().__init__(message)
        self.permanent = permanent
        self.retry_after = retry_after


# ---------- settings ----------
def clean_config(ctype: str, new: dict, old: dict = None) -> dict:
    """Validate the form values. An empty secret keeps the stored one.
    Raises ValueError with a Turkish, user-facing text."""
    if ctype not in TYPES:
        raise ValueError("Bilinmeyen kanal tipi")
    old = old or {}
    out = {}
    for name, kind, required, default in TYPES[ctype]:
        v = new.get(name, old.get(name, default))
        if kind == "bool":
            v = bool(v)
        elif kind == "int":
            try:
                v = int(v)
            except (TypeError, ValueError):
                raise ValueError(f"{name}: sayı olmalı")
            if not 1 <= v <= 65535:
                raise ValueError(f"{name}: 1-65535 arası olmalı")
        else:
            v = str(v or "").strip()
            if kind == "secret" and not v:
                v = old.get(name, "")
            if any(c in v for c in "\r\n") or len(v) > 1000:
                raise ValueError(f"{name}: geçersiz değer")
            if kind.startswith("choice:") and v not in kind[7:].split(","):
                raise ValueError(f"{name}: geçersiz seçim")
        if required and v == "":
            raise ValueError(f"{name}: boş bırakılamaz")
        out[name] = v
    for name in ("url", "homeserver", "proxy"):
        if out.get(name) and not out[name].lower().startswith(("http://", "https://")):
            raise ValueError(f"{name}: http(s):// ile başlamalı")
    if ctype == "email":
        bad = [a for a in recipients(out["to"]) + [out["sender"]] if "@" not in parseaddr(a)[1]]
        if bad or not recipients(out["to"]):
            raise ValueError("Geçersiz e-posta adresi: " + ", ".join(bad or [out["to"]]))
    if out.get("topic_id") and not out["topic_id"].isdigit():
        raise ValueError("topic_id: sayı olmalı")
    if ctype == "matrix" and out["room_id"][0] not in "!#":
        raise ValueError("room_id: ! (oda kimliği) ya da # (takma ad) ile başlamalı")
    return out


def public_config(ctype: str, cfg: dict) -> dict:
    """Settings for the UI: secrets only as has_<name>."""
    out = {}
    for name, kind, _req, default in TYPES.get(ctype, []):
        if kind == "secret":
            out["has_" + name] = bool(cfg.get(name))
        else:
            out[name] = cfg.get(name, default)
    return out


def recipients(to: str) -> list:
    return [a.strip() for a in (to or "").replace(";", ",").split(",") if a.strip()]


# ---------- rendering ----------
def heading(msg: dict) -> str:
    icon = "✅" if msg.get("status") == "resolved" else ICON.get(msg.get("severity"), "🔵")
    return f"{icon} {msg['title']}"


def _more(msg) -> str:
    return msg.get("more_text") or ""


def render_text(msg: dict) -> str:
    out = [heading(msg), ""]
    out += ["• " + ln["text"] for ln in msg.get("lines", [])]
    if _more(msg):
        out.append(_more(msg))
    if msg.get("url"):
        out += ["", msg["url"]]
    if msg.get("footer"):
        out += ["", msg["footer"]]
    return "\n".join(out)


def _link(text, url):
    return f'<a href="{escape(url, quote=True)}">{escape(text)}</a>' if url else escape(text)


def render_telegram(msg: dict) -> str:
    """Telegram's HTML subset: b, i, a - no lists."""
    out = [f"<b>{escape(heading(msg))}</b>", ""]
    out += ["• " + _link(ln["text"], ln.get("url")) for ln in msg.get("lines", [])]
    if _more(msg):
        out.append(_link(_more(msg), msg.get("url")))
    if msg.get("footer"):
        out += ["", f"<i>{escape(msg['footer'])}</i>"]
    return "\n".join(out)


def render_matrix(msg: dict) -> str:
    items = "".join(f"<li>{_link(ln['text'], ln.get('url'))}</li>" for ln in msg.get("lines", []))
    return (f"<p><strong>{escape(heading(msg))}</strong></p>" + (f"<ul>{items}</ul>" if items else "")
            + (f"<p>{_link(_more(msg), msg.get('url'))}</p>" if _more(msg) else "")
            + (f"<p><em>{escape(msg['footer'])}</em></p>" if msg.get("footer") else ""))


def render_email(msg: dict) -> str:
    color = "#2ea77f" if msg.get("status") == "resolved" else \
        {"critical": "#d9463b", "warning": "#d6892e"}.get(msg.get("severity"), "#2f81f7")
    rows = "".join(f'<tr><td style="padding:7px 0;border-bottom:1px solid #edf0f5">'
                   f'{_link(ln["text"], ln.get("url"))}</td></tr>' for ln in msg.get("lines", []))
    more = f'<p style="color:#64748b">{_link(_more(msg), msg.get("url"))}</p>' if _more(msg) else ""
    return (f'<div style="font-family:Segoe UI,Arial,sans-serif;font-size:14px;color:#1e293b;max-width:640px">'
            f'<div style="border-left:4px solid {color};padding:4px 12px;font-size:16px;font-weight:600">'
            f'{escape(msg["title"])}</div>'
            f'<table style="width:100%;border-collapse:collapse;margin-top:12px">{rows}</table>{more}'
            f'<p style="color:#94a3b8;font-size:12px;margin-top:16px">{escape(msg.get("footer") or "")}</p></div>')


def _slack_esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def render_slack(msg: dict) -> str:
    """Slack mrkdwn; Mattermost and Rocket.Chat read the same syntax."""
    def link(text, url):
        text = _slack_esc(text).replace("|", "¦")
        return f"<{url}|{text}>" if url else text
    out = [f"*{_slack_esc(heading(msg))}*"]
    out += ["• " + link(ln["text"], ln.get("url")) for ln in msg.get("lines", [])]
    if _more(msg):
        out.append(link(_more(msg), msg.get("url")))
    if msg.get("footer"):
        out.append(f"_{_slack_esc(msg['footer'])}_")
    return "\n".join(out)


def _md_esc(s: str) -> str:
    for c in "\\[]*_`":
        s = s.replace(c, "\\" + c)
    return s


def teams_card(msg: dict) -> dict:
    """Adaptive Card for the Teams Workflows webhook (the classic Office 365
    connectors are retired)."""
    style = "good" if msg.get("status") == "resolved" else \
        {"critical": "attention", "warning": "warning"}.get(msg.get("severity"), "accent")
    body = [{"type": "TextBlock", "text": _md_esc(msg["title"]), "weight": "Bolder", "size": "Medium",
             "wrap": True, "color": style}]
    for ln in msg.get("lines", []):
        text = _md_esc(ln["text"])
        body.append({"type": "TextBlock", "wrap": True, "spacing": "Small",
                     "text": "- " + (f"[{text}]({ln['url']})" if ln.get("url") else text)})
    if _more(msg):
        body.append({"type": "TextBlock", "text": _md_esc(_more(msg)), "isSubtle": True, "wrap": True})
    if msg.get("footer"):
        body.append({"type": "TextBlock", "text": _md_esc(msg["footer"]), "isSubtle": True,
                     "size": "Small", "wrap": True})
    card = {"$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "type": "AdaptiveCard",
            "version": "1.4", "msteams": {"width": "Full"}, "body": body}
    if msg.get("url"):
        card["actions"] = [{"type": "Action.OpenUrl", "title": msg.get("open_text") or "Open",
                            "url": msg["url"]}]
    return {"type": "message", "attachments": [
        {"contentType": "application/vnd.microsoft.card.adaptive", "contentUrl": None, "content": card}]}


# ---------- transport ----------
def _http(method: str, url: str, cfg: dict, **kw):
    """One request with readable errors. The secret-bearing URL (Telegram
    token, webhook key) never appears in an error text."""
    proxy = (cfg.get("proxy") or "").strip()
    try:
        with requests.Session() as s:
            # Environment proxies are for downloads; a channel names its own.
            s.trust_env = False
            if proxy:
                s.proxies = {"http": proxy, "https": proxy}
            r = s.request(method, url, timeout=TIMEOUT, allow_redirects=False,
                          verify=outbound.verify() if cfg.get("verify_tls", True) else False, **kw)
    except requests.exceptions.SSLError:
        raise SendError("TLS sertifikası doğrulanamadı - şirket kök sertifikasını Yönetim → "
                        "Zafiyet Verisi → Şirket sertifikası'ndan yükleyin")
    except requests.exceptions.ProxyError:
        raise SendError("Proxy bağlantıyı reddetti")
    except requests.exceptions.Timeout:
        raise SendError("Zaman aşımı")
    except requests.exceptions.ConnectionError:
        raise SendError("Bağlanılamadı (DNS / ağ / güvenlik duvarı)")
    except requests.exceptions.RequestException as exc:
        raise SendError(f"İstek gönderilemedi ({type(exc).__name__})", permanent=True)
    return r


def _check(r, detail: str = ""):
    if 200 <= r.status_code < 300:
        return
    wait = 0
    try:
        wait = int(float(r.headers.get("Retry-After") or 0))
    except ValueError:
        pass
    text = f"HTTP {r.status_code}" + (f": {detail[:200]}" if detail else "")
    # 408 / 429 / 5xx pass by themselves, the other answers do not
    permanent = r.status_code not in (408, 429) and r.status_code < 500
    raise SendError(text, permanent=permanent, retry_after=min(max(wait, 0), 3600))


def _json(r) -> dict:
    try:
        d = r.json()
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


def send_email(cfg: dict, msg: dict, uid: str) -> None:
    m = EmailMessage()
    m["Subject"] = " ".join(f"[VM Envanter] {msg['title']}".split())[:200]
    m["From"] = cfg["sender"]
    to = recipients(cfg["to"])
    m["To"] = ", ".join(to)
    m["Date"] = formatdate(localtime=True)
    m["Message-ID"] = make_msgid(idstring=uid, domain=parseaddr(cfg["sender"])[1].split("@")[-1])
    m["Auto-Submitted"] = "auto-generated"          # no out-of-office replies
    m.set_content(render_text(msg))
    m.add_alternative(render_email(msg), subtype="html")

    ca = outbound.verify()
    ctx = ssl.create_default_context(cafile=ca if isinstance(ca, str) else None)
    if not cfg.get("verify_tls", True):
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    try:
        if cfg["security"] == "ssl":
            srv = smtplib.SMTP_SSL(cfg["host"], int(cfg["port"]), timeout=TIMEOUT, context=ctx)
        else:
            srv = smtplib.SMTP(cfg["host"], int(cfg["port"]), timeout=TIMEOUT)
        with srv:
            if cfg["security"] == "starttls":
                srv.starttls(context=ctx)
            if cfg.get("username"):
                srv.login(cfg["username"], cfg.get("password") or "")
            refused = srv.send_message(m, to_addrs=[parseaddr(a)[1] for a in to])
        if refused:
            # The others got it: retrying would send them a second copy.
            raise SendError("Bazı alıcılar reddedildi: " + ", ".join(refused), permanent=True)
    except ssl.SSLCertVerificationError:
        raise SendError("SMTP sunucusunun TLS sertifikası doğrulanamadı")
    except ssl.SSLError:
        raise SendError("TLS kurulamadı - güvenlik seçimi (STARTTLS / SSL) portla uyuşmuyor olabilir",
                        permanent=True)
    except smtplib.SMTPAuthenticationError:
        raise SendError("SMTP kullanıcı adı ya da parolası reddedildi", permanent=True)
    except smtplib.SMTPNotSupportedError:
        raise SendError("Sunucu bu güvenlik / oturum yöntemini desteklemiyor", permanent=True)
    except smtplib.SMTPRecipientsRefused as exc:
        codes = [c for c, _t in exc.recipients.values()]
        raise SendError("Alıcı reddedildi: " + ", ".join(exc.recipients),
                        permanent=all(c >= 500 for c in codes))
    except smtplib.SMTPResponseException as exc:
        text = exc.smtp_error.decode("utf-8", "replace") if isinstance(exc.smtp_error, bytes) else str(exc.smtp_error)
        raise SendError(f"SMTP {exc.smtp_code}: {text[:200]}", permanent=exc.smtp_code >= 500)
    except (smtplib.SMTPException, OSError) as exc:
        raise SendError(f"SMTP sunucusuna bağlanılamadı ({type(exc).__name__})")


def send_telegram(cfg: dict, msg: dict, uid: str) -> None:
    body = {"chat_id": cfg["chat_id"], "text": render_telegram(msg), "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "disable_notification": msg.get("severity") == "info"}
    if cfg.get("topic_id"):
        body["message_thread_id"] = int(cfg["topic_id"])
    r = _http("POST", f"https://api.telegram.org/bot{quote(cfg['bot_token'], safe=':')}/sendMessage",
              cfg, json=body)
    d = _json(r)
    wait = (d.get("parameters") or {}).get("retry_after")
    if wait and r.status_code == 429:
        raise SendError("Telegram hız sınırı", retry_after=min(int(wait), 3600))
    detail = d.get("description") or ""
    if r.status_code in (401, 404):
        detail = "bot token geçersiz"
    _check(r, detail)


def send_matrix(cfg: dict, msg: dict, uid: str) -> None:
    base = cfg["homeserver"].rstrip("/") + "/_matrix/client/v3"
    head = {"Authorization": "Bearer " + cfg["access_token"]}
    room = cfg["room_id"]
    if room.startswith("#"):
        r = _http("GET", f"{base}/directory/room/{quote(room, safe='')}", cfg, headers=head)
        _check(r, _json(r).get("error") or "oda takma adı bulunamadı")
        room = _json(r).get("room_id") or ""
    body = {"msgtype": "m.text", "body": render_text(msg),
            "format": "org.matrix.custom.html", "formatted_body": render_matrix(msg)}
    # The transaction id is the message's own id: a retry after a lost answer
    # does not post twice.
    url = f"{base}/rooms/{quote(room, safe='')}/send/m.room.message/{quote(uid, safe='')}"
    r = _http("PUT", url, cfg, headers=head, json=body)
    if r.status_code == 403:                         # invited but not joined yet
        j = _http("POST", f"{base}/join/{quote(room, safe='')}", cfg, headers=head, json={})
        if j.status_code == 200:
            r = _http("PUT", url, cfg, headers=head, json=body)
    d = _json(r)
    detail = d.get("error") or ""
    if r.status_code == 401:
        detail = "access token geçersiz"
    elif r.status_code == 403:
        detail = "hesap odada değil ya da yazma yetkisi yok"
    if r.status_code == 429 and d.get("retry_after_ms") and not r.headers.get("Retry-After"):
        raise SendError("Matrix hız sınırı", retry_after=min(int(d["retry_after_ms"]) // 1000 + 1, 3600))
    _check(r, detail)


def send_slack(cfg: dict, msg: dict, uid: str) -> None:
    r = _http("POST", cfg["url"], cfg, json={"text": render_slack(msg)})
    _check(r, r.text)


def send_teams(cfg: dict, msg: dict, uid: str) -> None:
    r = _http("POST", cfg["url"], cfg, json=teams_card(msg))
    _check(r, r.text)


def send_webhook(cfg: dict, msg: dict, uid: str) -> None:
    """Generic JSON for ticket systems, n8n, ntfy bridges..."""
    raw = json.dumps({"id": uid, "source": "vm-inventory", **msg, "text": render_text(msg)},
                     ensure_ascii=False).encode()
    head = {"Content-Type": "application/json", "X-VMI-Id": uid}
    if cfg.get("secret"):
        head["X-VMI-Signature"] = "sha256=" + hmac.new(cfg["secret"].encode(), raw, hashlib.sha256).hexdigest()
    if cfg.get("bearer"):
        head["Authorization"] = "Bearer " + cfg["bearer"]
    r = _http("POST", cfg["url"], cfg, data=raw, headers=head)
    _check(r, r.text)


SENDERS = {"email": send_email, "telegram": send_telegram, "matrix": send_matrix,
           "slack": send_slack, "teams": send_teams, "webhook": send_webhook}


def send(ctype: str, cfg: dict, msg: dict, uid: str) -> None:
    SENDERS[ctype](cfg, msg, uid)
