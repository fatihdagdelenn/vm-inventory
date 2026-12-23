"""Notification engine (phase 179): rules -> alerts -> outbox -> channels.

One scheduler job a minute (`tick`):
1. evaluate every enabled rule on the local database,
2. write one message per rule and channel into the outbox (objects are grouped,
   a hundred VMs make one message),
3. deliver what is due. A failed delivery stays in the outbox and is tried
   again with growing pauses, also after a restart.
"""
import json
import logging
import threading
import uuid
from datetime import datetime, timedelta

from sqlalchemy import func

from ..core.app_settings import get_bool_setting, set_setting
from ..core.security import decrypt_secret, encrypt_secret
from ..core.timezone import now_local
from ..database import SessionLocal
from ..models import (AppSetting, ChangeHistory, NotifyAlert, NotifyChannel, NotifyMessage,
                      NotifyRule, Platform)
from .notify_events import EVENTS, SEVERITIES, Filter, history_items, today
from .notify_senders import SendError, send

logger = logging.getLogger("notify")

MAX_LINES = 15
BACKOFF = (1, 5, 15, 60, 180, 360)        # minutes; then the message is given up
MAX_AGE = timedelta(hours=48)
KEEP_DAYS = 30
_lock = threading.Lock()
_last_cleanup = None


# ---------- settings ----------
def _get(db, key, default=""):
    r = db.query(AppSetting).filter_by(key=key).first()
    return r.value if r and r.value is not None else default


def settings(db) -> dict:
    mute = _get(db, "notify_mute_until")
    try:
        until = datetime.fromisoformat(mute) if mute else None
    except ValueError:
        until = None
    return {"enabled": get_bool_setting(db, "notify_enabled", True),
            "lang": "en" if _get(db, "notify_lang", "tr") == "en" else "tr",
            "base_url": _get(db, "notify_base_url").rstrip("/"),
            "mute_until": until if until and until > datetime.utcnow() else None}


def save_settings(db, enabled=None, lang=None, base_url=None):
    if enabled is not None:
        set_setting(db, "notify_enabled", "1" if enabled else "0")
    if lang is not None:
        set_setting(db, "notify_lang", "en" if lang == "en" else "tr")
    if base_url is not None:
        base_url = str(base_url).strip().rstrip("/")
        if base_url and (not base_url.lower().startswith(("http://", "https://")) or len(base_url) > 200
                         or any(c.isspace() for c in base_url)):
            raise ValueError("Uygulama adresi http(s):// ile başlamalı")
        set_setting(db, "notify_base_url", base_url)


def mute(db, minutes: int):
    until = datetime.utcnow() + timedelta(minutes=minutes) if minutes > 0 else None
    set_setting(db, "notify_mute_until", until.isoformat(timespec="seconds") if until else "")
    return until


def translator(lang: str):
    return (lambda tr, en: en) if lang == "en" else (lambda tr, en: tr)


def channel_config(ch) -> dict:
    try:
        return json.loads(decrypt_secret(ch.config_encrypted) or "{}") if ch.config_encrypted else {}
    except Exception:
        logger.warning("Channel %s: settings cannot be decrypted (ENCRYPTION_KEY changed?)", ch.id)
        return {}


def store_config(ch, cfg: dict) -> None:
    ch.config_encrypted = encrypt_secret(json.dumps(cfg, ensure_ascii=False))


def loads(text, default):
    try:
        v = json.loads(text) if text else default
        return v if isinstance(v, type(default)) else default
    except ValueError:
        return default


# ---------- messages ----------
def build(rule_name, event, items, conf, status="firing", total=None) -> dict:
    L = translator(conf["lang"])
    base = conf["base_url"]
    items = sorted(items, key=lambda i: (-SEVERITIES.index(i.severity), i.text.lower())) \
        if event.kind == "state" else list(items)
    total = total or len(items)
    shown = items[:MAX_LINES]
    title = L(*event.title)
    if event.kind != "daily" and total > 1:
        title += f" ({total})"
    if status == "resolved":
        title = L("Kapandı: ", "Closed: ") + title
    elif status == "repeat":
        title = L("Sürüyor: ", "Still open: ") + title
    severity = max((i.severity for i in items), key=SEVERITIES.index, default="info")
    more = total - len(shown)
    return {"title": title, "severity": "info" if status == "resolved" else severity,
            "status": {"repeat": "firing"}.get(status, status), "event": event.key,
            "lines": [{"text": i.text if len(i.text) <= 220 else i.text[:219] + "…",
                       "url": base + i.path if base and i.path else ""} for i in shown],
            "more": more, "more_text": L(f"… ve {more} tane daha", f"… and {more} more") if more else "",
            "url": base + event.path if base else "", "open_text": L("Uygulamada aç", "Open in the application"),
            "footer": L("Kural: ", "Rule: ") + rule_name + " · " + now_local().strftime("%d.%m.%Y %H:%M")}


def _enqueue(db, rule, channels, msg) -> bool:
    targets = [channels[c] for c in loads(rule.channels_json, []) if c in channels]
    for ch in targets:
        db.add(NotifyMessage(uid=uuid.uuid4().hex, channel_id=ch.id, channel_name=ch.name,
                             rule_name=rule.name, severity=msg["severity"], title=msg["title"][:255],
                             body_json=json.dumps(msg, ensure_ascii=False), next_try=datetime.utcnow()))
    return bool(targets)


class _Shown:
    """An alert row in the shape build() expects."""

    def __init__(self, a):
        self.text, self.path, self.severity = a.text or "", a.path or "", a.severity or "warning"


def _state_rule(db, rule, event, channels, conf):
    now = datetime.utcnow()
    params = {k: d[0] for k, d in event.params.items()} | loads(rule.params_json, {})
    found = event.run(db, params, Filter(db, rule.clusters, rule.exclude), translator(conf["lang"]))
    found = {k[:255]: v for k, v in found.items()}
    open_ = {a.key: a for a in db.query(NotifyAlert).filter_by(rule_id=rule.id, resolved_at=None)}
    fresh, again, closed = [], [], []
    for key, item in found.items():
        a = open_.get(key)
        if a is None:
            if item.hold:
                continue
            a = NotifyAlert(rule_id=rule.id, key=key, first_seen=now, severity=item.severity)
            db.add(a)
            fresh.append(a)
        elif a.last_sent is None or SEVERITIES.index(item.severity) > SEVERITIES.index(a.severity or "info"):
            fresh.append(a)                              # never told, or it got worse
        elif rule.repeat_hours and a.last_sent <= now - timedelta(hours=rule.repeat_hours):
            again.append(a)
        a.text, a.path, a.severity, a.last_seen = item.text, item.path, item.severity, now
    for key, a in open_.items():
        if key not in found:
            a.resolved_at = now
            if a.last_sent and event.resolves and rule.send_resolved:
                closed.append(a)
    for alerts, status in ((fresh, "firing"), (again, "repeat"), (closed, "resolved")):
        if alerts and _enqueue(db, rule, channels, build(rule.name, event, [_Shown(a) for a in alerts],
                                                         conf, status)) and status != "resolved":
            for a in alerts:
                a.last_sent = now


def evaluate(db, conf) -> None:
    channels = {c.id: c for c in db.query(NotifyChannel).filter_by(enabled=True)}
    # change_history ids are handed out before the sync commits: while one runs,
    # a lower id may still appear, so the cursor waits for it.
    syncing = db.query(Platform.id).filter_by(last_sync_status="running", enabled=True).first() is not None
    top = db.query(func.max(ChangeHistory.id)).scalar() or 0
    muted = conf["mute_until"] is not None
    for rid in [r[0] for r in db.query(NotifyRule.id).filter_by(enabled=True).order_by(NotifyRule.id)]:
        rule = db.get(NotifyRule, rid)
        event = EVENTS.get(rule.event)
        if event is None:
            continue
        try:
            if event.kind == "history":
                if syncing:
                    continue
                if not muted and top > (rule.cursor or 0):
                    items = history_items(db, rule.event, Filter(db, rule.clusters, rule.exclude),
                                          translator(conf["lang"]), after_id=rule.cursor or 0, upto_id=top)
                    if items:
                        _enqueue(db, rule, channels, build(rule.name, event, items, conf))
                rule.cursor = top                        # muted: what happened meanwhile is not told
            elif muted:
                continue
            elif event.kind == "daily":
                params = {k: d[0] for k, d in event.params.items()} | loads(rule.params_json, {})
                hour = now_local().hour
                # a two-hour window: a server started in the evening does not send the morning's summary
                if rule.last_day != today() and params["hour"] <= hour < params["hour"] + 2:
                    items = event.run(db, params, Filter(db, rule.clusters, rule.exclude),
                                      translator(conf["lang"]))
                    _enqueue(db, rule, channels, build(rule.name, event, items, conf, "info"))
                    rule.last_day = today()
            else:
                _state_rule(db, rule, event, channels, conf)
            db.commit()
        except Exception:
            logger.exception("Notification rule %s failed", rid)
            db.rollback()


# ---------- delivery ----------
def quiet_until(ch, now=None):
    """End of the channel's quiet hours as naive UTC, None outside of them."""
    if not ch.quiet_from or not ch.quiet_to or ch.quiet_from == ch.quiet_to:
        return None
    now = now or now_local()
    hm = now.strftime("%H:%M")
    a, b = ch.quiet_from, ch.quiet_to
    if not (a <= hm < b if a < b else (hm >= a or hm < b)):
        return None
    end = now.replace(hour=int(b[:2]), minute=int(b[3:]), second=0, microsecond=0)
    if end <= now:
        end += timedelta(days=1)
    return datetime.utcnow() + (end - now)


def deliver(db, limit: int = 60) -> dict:
    now = datetime.utcnow()
    done = {"sent": 0, "retry": 0, "failed": 0}
    due = [m[0] for m in db.query(NotifyMessage.id).filter(NotifyMessage.status == "queued",
                                                           NotifyMessage.next_try <= now)
           .order_by(NotifyMessage.id).limit(limit)]
    down = {}                                            # channel id -> pause for the rest of its messages
    for mid in due:
        m = db.get(NotifyMessage, mid)
        ch = db.get(NotifyChannel, m.channel_id)
        if ch is None or not ch.enabled or now - m.created_at > MAX_AGE:
            m.status = "failed"
            m.error = m.error or ("Kanal kapalı ya da silinmiş" if ch is None or not ch.enabled
                                  else "48 saat içinde gönderilemedi")
            done["failed"] += 1
            db.commit()
            continue
        if ch.id in down:                                # one timeout per channel and round is enough
            m.next_try = down[ch.id]
            db.commit()
            continue
        q = quiet_until(ch) if m.severity != "critical" else None
        if q:
            m.next_try = q
            db.commit()
            continue
        try:
            ctype, cfg, body, uid = ch.type, channel_config(ch), loads(m.body_json, {}), m.uid
            db.commit()                                  # no open transaction while the network is slow
            try:
                send(ctype, cfg, body, uid)
            except SendError:
                raise
            except Exception as exc:                     # a sender bug must not block the queue
                logger.exception("Sender %s crashed", ctype)
                raise SendError(f"Beklenmeyen hata: {type(exc).__name__}", permanent=True)
            m.status, m.sent_at, m.error = "sent", datetime.utcnow(), None
            m.attempts = (m.attempts or 0) + 1
            ch.last_ok_at, ch.last_error, ch.last_error_at = datetime.utcnow(), None, None
            done["sent"] += 1
        except SendError as exc:
            m.attempts = (m.attempts or 0) + 1
            m.error = str(exc)[:500]
            ch.last_error, ch.last_error_at = m.error, datetime.utcnow()
            if exc.permanent or m.attempts > len(BACKOFF):
                m.status = "failed"
                done["failed"] += 1
            else:
                wait = exc.retry_after or BACKOFF[m.attempts - 1] * 60
                m.next_try = datetime.utcnow() + timedelta(seconds=wait)
                down[ch.id] = m.next_try
                done["retry"] += 1
            logger.warning("Delivery failed (channel %s, type %s, attempt %s%s)", ch.id, ch.type,
                           m.attempts, ", giving up" if m.status == "failed" else "")
        db.commit()
    return done


def cleanup(db) -> None:
    cut = datetime.utcnow() - timedelta(days=KEEP_DAYS)
    db.query(NotifyMessage).filter(NotifyMessage.created_at < cut).delete(synchronize_session=False)
    db.query(NotifyAlert).filter(NotifyAlert.resolved_at < cut).delete(synchronize_session=False)
    db.commit()


def tick() -> None:
    """Scheduler job, once a minute."""
    global _last_cleanup
    if not _lock.acquire(blocking=False):
        return
    db = SessionLocal()
    try:
        conf = settings(db)
        if not conf["enabled"]:
            return
        evaluate(db, conf)
        deliver(db)
        if _last_cleanup is None or datetime.utcnow() - _last_cleanup > timedelta(hours=6):
            cleanup(db)
            _last_cleanup = datetime.utcnow()
    except Exception:
        logger.exception("Notification round failed")
        db.rollback()
    finally:
        db.close()
        _lock.release()


def send_test(db, ch) -> None:
    """Send now, outside of the outbox; raises SendError."""
    conf = settings(db)
    L = translator(conf["lang"])
    msg = {"title": L("Test bildirimi", "Test notification"), "severity": "info", "status": "test",
           "event": "test", "more": 0, "more_text": "",
           "lines": [{"text": L(f"{ch.name} kanalı çalışıyor.", f"Channel {ch.name} works."), "url": ""}],
           "url": conf["base_url"], "open_text": L("Uygulamada aç", "Open in the application"),
           "footer": "VM Envanter · " + now_local().strftime("%d.%m.%Y %H:%M")}
    try:
        send(ch.type, channel_config(ch), msg, uuid.uuid4().hex)
    except SendError as exc:
        ch.last_error, ch.last_error_at = str(exc)[:500], datetime.utcnow()
        db.commit()
        raise
    ch.last_ok_at, ch.last_error, ch.last_error_at = datetime.utcnow(), None, None
    db.commit()
