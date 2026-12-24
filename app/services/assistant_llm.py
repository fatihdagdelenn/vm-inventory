"""Assistant (phase 181): connection to a language model.

Any server that speaks the OpenAI "chat completions" format works: llama.cpp,
Ollama, LM Studio, vLLM, or a hosted API. Servers differ in which optional
fields they accept, so a refused field is dropped once and the working
combination is remembered per address + model. Company gateways in front of a
model often use another path (/chat) or wrap the answer; both are found out by
trying (phase 187).
"""
import ipaddress
import json
import logging
import re
import socket
import threading
import time
from urllib.parse import urlsplit

import requests

from ..core import outbound
from ..core.app_settings import get_bool_setting, get_int_setting, set_setting
from ..core.security import decrypt_secret, encrypt_secret
from ..models import AppSetting

logger = logging.getLogger("assistant")

MAX_TOKENS, LONG_TOKENS = 500, 4000       # long: a reasoning model that cannot be told to answer directly
_paths = {}                        # url -> path that answered
_variants = {}                     # (url, model) -> set of dropped options
_lock = threading.Lock()


class LlmError(Exception):
    """Short Turkish text for the user; never holds the key."""


# ---------- settings ----------
def _get(db, key, default=""):
    r = db.query(AppSetting).filter_by(key="assistant_" + key).first()
    return r.value if r and r.value is not None else default


def config(db) -> dict:
    enc = _get(db, "key")
    try:
        key = decrypt_secret(enc) if enc else ""
    except Exception:              # ENCRYPTION_KEY changed
        key = ""
    return {"enabled": get_bool_setting(db, "assistant_enabled", False), "url": _get(db, "url"),
            "model": _get(db, "model"), "key": key, "proxy": _get(db, "proxy"),
            "timeout": get_int_setting(db, "assistant_timeout", 180),
            "verify_tls": get_bool_setting(db, "assistant_verify_tls", True)}


def public(cfg: dict) -> dict:
    return {**{k: v for k, v in cfg.items() if k != "key"}, "has_key": bool(cfg["key"])}


def inside(url: str) -> bool:
    """Does this address lead to the own network? Decided by what the name resolves to."""
    host = urlsplit(url or "").hostname or ""
    try:
        ips = {i[4][0].split("%")[0] for i in socket.getaddrinfo(host, None)} if host else set()
        return bool(ips) and all(not ipaddress.ip_address(i).is_global for i in ips)
    except (OSError, ValueError):
        return False


def merged(cfg: dict, form: dict) -> dict:
    """Stored settings + form values (an empty key keeps the stored one, but
    only for the same address - a key never travels to a new server)."""
    out = dict(cfg)
    for k in ("url", "model", "proxy"):
        if k in form:
            out[k] = str(form[k] or "").strip()
            if len(out[k]) > 400 or any(c in out[k] for c in "\r\n"):
                raise ValueError("Geçersiz değer")
    out["url"] = re.sub(r"/chat/completions/?$", "", out["url"]).rstrip("/")
    for k in ("url", "proxy"):
        if out[k] and not re.match(r"https?://[^/\s]+", out[k], re.I):
            raise ValueError("Adres http:// ya da https:// ile başlamalı")
    if out["url"] != cfg["url"]:
        out["key"] = ""
    if form.get("clear_key"):
        out["key"] = ""
    key = str(form.get("key") or "").strip()
    if key:
        if len(key) > 250 or any(c in key for c in "\r\n"):
            raise ValueError("API anahtarı geçersiz")
        out["key"] = key
    if "timeout" in form:
        try:
            out["timeout"] = int(form["timeout"])
        except (TypeError, ValueError):
            raise ValueError("Zaman aşımı sayı olmalı")
        if not 10 <= out["timeout"] <= 900:
            raise ValueError("Zaman aşımı 10-900 saniye arası olmalı")
    for k in ("enabled", "verify_tls"):
        if k in form:
            out[k] = bool(form[k])
    if out["enabled"] and not (out["url"] and out["model"]):
        raise ValueError("Adres ve model adı gerekli")
    return out


def save(db, cfg: dict) -> None:
    for k in ("url", "model", "proxy", "timeout"):
        set_setting(db, "assistant_" + k, cfg[k])
    for k in ("enabled", "verify_tls"):
        set_setting(db, "assistant_" + k, "1" if cfg[k] else "0")
    set_setting(db, "assistant_key", encrypt_secret(cfg["key"]) if cfg["key"] else "")
    with _lock:
        _variants.clear()
        _paths.clear()


# ---------- HTTP ----------
def _http(cfg: dict, method: str, path: str, timeout, **kw):
    head = {"Authorization": "Bearer " + cfg["key"]} if cfg["key"] else {}
    try:
        with requests.Session() as s:
            s.trust_env = False
            if cfg["proxy"]:
                s.proxies = {"http": cfg["proxy"], "https": cfg["proxy"]}
            return s.request(method, cfg["url"] + path, headers=head, timeout=(10, timeout), allow_redirects=False,
                             verify=outbound.verify() if cfg["verify_tls"] else False, **kw)
    except requests.exceptions.SSLError:
        raise LlmError("TLS sertifikası doğrulanamadı. Şirket kök sertifikasını Yönetim → Zafiyet Verisi → "
                       "Şirket sertifikası'ndan yükleyin.")
    except requests.exceptions.ConnectTimeout:
        raise LlmError("Model sunucusuna bağlanılamadı (zaman aşımı).")
    except requests.exceptions.Timeout:
        raise LlmError(f"Model {timeout} saniyede cevap vermedi. Daha küçük bir model seçin ya da süreyi artırın.")
    except requests.exceptions.ProxyError:
        raise LlmError("Proxy bağlantıyı reddetti.")
    except requests.exceptions.ConnectionError:
        raise LlmError("Model sunucusuna bağlanılamadı. Adres doğru mu, sunucu çalışıyor mu?")
    except requests.exceptions.RequestException as exc:
        raise LlmError(f"İstek gönderilemedi ({type(exc).__name__}).")


def _error_text(r) -> str:
    try:
        d = r.json()
        d = d[0] if isinstance(d, list) and d else d
        if isinstance(d.get("errors"), dict):           # {"errors": {"json": {"temperature": ["Unknown field."]}}}
            e = d["errors"]
            while len(e) == 1 and isinstance(next(iter(e.values())), dict):
                e = next(iter(e.values()))
            return "; ".join(f"{k}: {' '.join(map(str, v)) if isinstance(v, list) else v}" for k, v in e.items())[:300]
        e = d.get("error", d.get("detail", d.get("message", "")))
        if isinstance(e, list):                         # {"detail": [{"loc": ["body", "temperature"], "msg": "..."}]}
            return "; ".join(f"{(x.get('loc') or ['?'])[-1]}: {x.get('msg', '')}" if isinstance(x, dict) else str(x) for x in e)[:300]
        return str(e.get("message", "") if isinstance(e, dict) else e)[:300]
    except (ValueError, AttributeError):
        return ""


def _raise(r):
    text = _error_text(r)
    if r.status_code in (401, 403):
        raise LlmError("API anahtarı kabul edilmedi.")
    if r.status_code == 404:
        raise LlmError("Adres ya da model bulunamadı (404)" + (f": {text}" if text else ". Adres genelde /v1 ile biter."))
    if r.status_code == 429:
        raise LlmError("Sağlayıcının kullanım sınırına ulaşıldı (429).")
    if r.status_code == 503:
        raise LlmError("Model henüz yükleniyor ya da sunucu meşgul (503). Biraz sonra yeniden deneyin.")
    raise LlmError(f"Model sunucusu hata verdi (HTTP {r.status_code})" + (f": {text}" if text else ""))


def _bare(cfg) -> bool:
    return urlsplit(cfg["url"]).path in ("", "/")


def _chat_paths(cfg) -> list:
    if cfg["url"].endswith("/chat"):
        return [""]                                     # the full address was given
    return ["/chat/completions", "/v1/chat/completions", "/api/chat/completions", "/chat"] if _bare(cfg) else ["/chat/completions", "/chat"]


def _chat(cfg, body):
    """POST to the chat path of this server; a missing path (404, 405) means: try the next."""
    with _lock:
        found = _paths.get(cfg["url"])
    paths = [found] if found is not None else _chat_paths(cfg)
    first = None
    for p in paths:
        r = _http(cfg, "POST", p, cfg["timeout"], json=body)
        if r.status_code not in (404, 405) or re.search(r"\bmodel", _error_text(r), re.I):    # "model not found" is an answer
            with _lock:
                _paths[cfg["url"]] = p
            return r
        first = first if first is not None else r
    if len(paths) > 1:
        raise LlmError("Sunucuda sohbet adresi bulunamadı (404). Denenenler: " + ", ".join(paths) + ". Belgelerindeki tam adresi yazın.")
    return first


def list_models(cfg: dict) -> list:
    root = {**cfg, "url": re.sub(r"/chat$", "", cfg["url"])}
    for p in ("/models", "/v1/models", "/api/models") if _bare(root) else ("/models",):
        r = _http(root, "GET", p, 15)
        if r.status_code not in (404, 405):
            break
    if r.status_code in (404, 405):
        raise LlmError("Bu sunucu model listesi vermiyor. Model adını elle yazın.")
    if r.status_code != 200:
        _raise(r)
    try:
        return sorted({str(m["id"]) for m in r.json().get("data") or [] if m.get("id")})[:300]
    except (ValueError, AttributeError, TypeError, KeyError):
        raise LlmError("Bu adres OpenAI uyumlu bir model listesi vermedi. Adres genelde /v1 ile biter.")


def _payload(cfg, messages, schema, off: set) -> dict:
    p = {"model": cfg["model"], "messages": messages}
    if "stream" not in off:
        p["stream"] = False
    if "limit" not in off:
        p["max_completion_tokens" if "max_tokens" in off else "max_tokens"] = LONG_TOKENS if "short" in off else MAX_TOKENS
    if "temperature" not in off:
        p["temperature"] = 0
    if "thinking" not in off:                # local reasoning models: answer directly
        p["chat_template_kwargs"] = {"enable_thinking": False}
    if "schema" not in off:
        p["response_format"] = {"type": "json_schema",
                                "json_schema": {"name": "plan", "strict": True, "schema": schema}}
    elif "json" not in off:
        p["response_format"] = {"type": "json_object"}
    return p


def _refused(text: str, off: set):
    """Which optional field does this 400 complain about?"""
    s = text.lower()
    for word, opt in (("chat_template_kwargs", "thinking"), ("max_completion_tokens", "limit"), ("max_tokens", "max_tokens"), ("temperature", "temperature"), ("stream", "stream")):
        if word in s and opt not in off:
            return opt
    if re.search(r"response_format|schema|grammar|json", s):
        return "schema" if "schema" not in off else "json" if "json" not in off else None
    # an unspecific refusal: give up the options one by one, least useful first
    return next((o for o in ("thinking", "schema", "json", "temperature", "max_tokens", "limit", "stream") if o not in off), None)


def _read(r):
    """Body -> (text, stopped at the token limit?, whole answer). Knows the OpenAI
    and Ollama shapes, streamed answers and gateways that wrap or shorten them."""
    if "event-stream" in (r.headers.get("Content-Type") or "") or r.text.lstrip().startswith("data:"):
        text, end = "", None
        for line in r.content.decode("utf-8", "replace").splitlines():
            if line.startswith("data:") and line[5:].strip() not in ("", "[DONE]"):
                c = (json.loads(line[5:]).get("choices") or [{}])[0]
                text += (c.get("delta") or c.get("message") or {}).get("content") or ""
                end = c.get("finish_reason") or end
        return text, end == "length", {}

    def dig(d, depth=0):
        if isinstance(d, str):
            return d
        if isinstance(d, list):
            return "".join(x.get("text", "") for x in d if isinstance(x, dict)) if d and isinstance(d[0], dict) and "text" in d[0] else None
        if not isinstance(d, dict) or depth > 4:
            return None
        if d.get("choices"):
            m = d["choices"][0].get("message")
            return (dig(m.get("content"), depth + 1) or "") if isinstance(m, dict) else d["choices"][0].get("text") or ""
        if {"target", "filters"} <= set(d):             # the gateway already parsed the JSON answer
            return json.dumps(d)
        for k in ("message", "response", "content", "answer", "reply", "result", "output", "text", "data"):
            t = dig(d.get(k), depth + 1)
            if t is not None:
                return t
        return None
    d = r.json()
    text = dig(d)
    if text is None or not isinstance(d, dict):
        raise ValueError("no text")
    ch = (d.get("choices") or [{}])[0]
    return text, "length" in (ch.get("finish_reason"), d.get("done_reason")), d


def complete(cfg: dict, messages: list, schema: dict) -> dict:
    """One answer -> {"text", "seconds", "tokens_in", "tokens_out", "tps"}."""
    key = (cfg["url"], cfg["model"])
    with _lock:
        off = set(_variants.get(key, ()))
    t0 = time.monotonic()
    while True:
        r = _chat(cfg, _payload(cfg, messages, schema, off))
        if r.status_code in (400, 422):
            opt = _refused(_error_text(r), off)
            if opt:
                logger.info("Model server refused option '%s', retrying without it", opt)
                off.add(opt)
                continue
        if r.status_code != 200:
            _raise(r)
        try:
            text, cut, d = _read(r)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise LlmError("Model sunucusunun cevabı anlaşılamadı.")
        plain = re.sub(r"<think>.*?(</think>|$)", "", text, flags=re.S)
        if "{" not in plain and (cut or "<think>" in text) and not off & {"short", "limit"}:
            logger.info("The model spent its answer on reasoning, retrying with room for it")
            off.add("short")
            continue
        break
    with _lock:
        _variants[key] = frozenset(off)
    usage, tim = d.get("usage") or {}, d.get("timings") or {}
    return {"text": text, "seconds": round(time.monotonic() - t0, 1), "tokens_in": usage.get("prompt_tokens"),
            "tokens_out": usage.get("completion_tokens"), "tps": tim.get("predicted_per_second")}


def extract_json(text: str) -> dict:
    """First JSON object in the answer; reasoning and code fences are skipped."""
    text = re.sub(r"<think>.*?(</think>|$)", "", text or "", flags=re.S)
    dec, i = json.JSONDecoder(), text.find("{")
    while i != -1:
        try:
            v, _ = dec.raw_decode(text[i:])
            if isinstance(v, dict):
                return v
        except ValueError:
            pass
        i = text.find("{", i + 1)
    raise LlmError("Model beklenen biçimde cevap vermedi. Soruyu farklı yazmayı deneyin.")
