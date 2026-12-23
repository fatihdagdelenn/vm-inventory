"""Administration -> Notifications (phase 179). Admin only."""
import json
from datetime import datetime, timedelta

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..core.audit import log_audit
from ..core.security import require_role, validate_csrf
from ..core.timezone import to_iso
from ..database import get_db
from ..models import ChangeHistory, NotifyAlert, NotifyChannel, NotifyMessage, NotifyRule, User
from ..services import notify_service as ns
from ..services.notify_events import EVENTS, RECOMMENDED, Filter, clean_params, history_items
from ..services.notify_senders import TYPES, SendError, clean_config, public_config

router = APIRouter(prefix="/api/notify", tags=["notify"])
ADMIN = require_role("admin")


def _channel(ch) -> dict:
    return {"id": ch.id, "name": ch.name, "type": ch.type, "enabled": bool(ch.enabled),
            "quiet_from": ch.quiet_from or "", "quiet_to": ch.quiet_to or "",
            "config": public_config(ch.type, ns.channel_config(ch)),
            "last_ok_at": to_iso(ch.last_ok_at), "last_error": ch.last_error,
            "last_error_at": to_iso(ch.last_error_at)}


def _rule(r, open_counts) -> dict:
    return {"id": r.id, "name": r.name, "event": r.event, "enabled": bool(r.enabled),
            "params": ns.loads(r.params_json, {}), "clusters": r.clusters or "", "exclude": r.exclude or "",
            "channels": ns.loads(r.channels_json, []), "repeat_hours": r.repeat_hours or 0,
            "send_resolved": bool(r.send_resolved), "open": open_counts.get(r.id, 0)}


@router.get("")
def overview(db: Session = Depends(get_db), user: User = Depends(ADMIN)):
    conf = ns.settings(db)
    counts = dict(db.query(NotifyAlert.rule_id, func.count(NotifyAlert.id))
                  .filter(NotifyAlert.resolved_at.is_(None)).group_by(NotifyAlert.rule_id).all())
    waiting = db.query(func.count(NotifyMessage.id)).filter_by(status="queued").scalar() or 0
    return {
        "settings": {**conf, "mute_until": to_iso(conf["mute_until"])},
        "channels": [_channel(c) for c in db.query(NotifyChannel).order_by(NotifyChannel.id)],
        "rules": [_rule(r, counts) for r in db.query(NotifyRule).order_by(NotifyRule.id)],
        "types": {t: [{"name": n, "kind": k, "required": req, "default": d} for n, k, req, d in fields]
                  for t, fields in TYPES.items()},
        "events": [{"key": e.key, "kind": e.kind, "tr": e.title[0], "en": e.title[1],
                    "params": {n: {"default": d, "min": lo, "max": hi} for n, (d, lo, hi) in e.params.items()},
                    "repeat": e.repeat, "resolves": e.resolves and e.kind == "state",
                    "clustered": e.clustered, "recommended": e.key in RECOMMENDED} for e in EVENTS.values()],
        "waiting": waiting,
    }


@router.put("/settings")
def put_settings(request: Request, payload: dict = Body(...), db: Session = Depends(get_db),
                 user: User = Depends(ADMIN)):
    validate_csrf(request, None)
    try:
        ns.save_settings(db, payload.get("enabled"), payload.get("lang"), payload.get("base_url"))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    log_audit(db, user, "notify_settings", target="bildirimler",
              detail=",".join(sorted(k for k in ("enabled", "lang", "base_url") if k in payload)), request=request)
    db.commit()
    return {"ok": True}


@router.post("/mute")
def post_mute(request: Request, payload: dict = Body(...), db: Session = Depends(get_db),
              user: User = Depends(ADMIN)):
    """Planned maintenance: nothing new is reported until then (0 = end now)."""
    validate_csrf(request, None)
    try:
        minutes = int(payload.get("minutes") or 0)
    except (TypeError, ValueError):
        raise HTTPException(400, "Geçersiz süre")
    if not 0 <= minutes <= 7 * 1440:
        raise HTTPException(400, "Süre en fazla 7 gün olabilir")
    until = ns.mute(db, minutes)
    log_audit(db, user, "notify_mute", target="bildirimler",
              detail=f"{minutes} dk" if minutes else "kaldırıldı", request=request)
    db.commit()
    return {"mute_until": to_iso(until)}


# ---------- channels ----------
def _hm(v):
    v = str(v or "").strip()
    if not v:
        return None
    try:
        return datetime.strptime(v, "%H:%M").strftime("%H:%M")
    except ValueError:
        raise HTTPException(400, "Sessiz saat SS:DD biçiminde olmalı")


def _apply_channel(ch, payload: dict) -> None:
    name = str(payload.get("name") or "").strip()
    if not name:
        raise HTTPException(400, "Kanal adı boş olamaz")
    try:
        cfg = clean_config(ch.type, payload.get("config") or {}, ns.channel_config(ch))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    ch.name = name[:80]
    ch.enabled = bool(payload.get("enabled", True))
    ch.quiet_from, ch.quiet_to = _hm(payload.get("quiet_from")), _hm(payload.get("quiet_to"))
    if bool(ch.quiet_from) != bool(ch.quiet_to):
        raise HTTPException(400, "Sessiz saatlerin başlangıcını ve bitişini birlikte girin")
    ns.store_config(ch, cfg)


@router.post("/channels")
def add_channel(request: Request, payload: dict = Body(...), db: Session = Depends(get_db),
                user: User = Depends(ADMIN)):
    validate_csrf(request, None)
    if payload.get("type") not in TYPES:
        raise HTTPException(400, "Bilinmeyen kanal tipi")
    ch = NotifyChannel(type=payload["type"])
    _apply_channel(ch, payload)
    db.add(ch)
    log_audit(db, user, "notify_channel_add", target=ch.name, detail=ch.type, request=request)
    db.commit()
    return _channel(ch)


def _get(db, model, oid):
    o = db.get(model, oid)
    if o is None:
        raise HTTPException(404, "Kayıt bulunamadı")
    return o


@router.put("/channels/{cid}")
def edit_channel(cid: int, request: Request, payload: dict = Body(...), db: Session = Depends(get_db),
                 user: User = Depends(ADMIN)):
    validate_csrf(request, None)
    ch = _get(db, NotifyChannel, cid)
    _apply_channel(ch, payload)
    log_audit(db, user, "notify_channel_edit", target=ch.name, detail=ch.type, request=request)
    db.commit()
    return _channel(ch)


@router.delete("/channels/{cid}")
def delete_channel(cid: int, request: Request, db: Session = Depends(get_db), user: User = Depends(ADMIN)):
    validate_csrf(request, None)
    ch = _get(db, NotifyChannel, cid)
    for r in db.query(NotifyRule):
        ids = ns.loads(r.channels_json, [])
        if cid in ids:
            r.channels_json = json.dumps([i for i in ids if i != cid])
    db.query(NotifyMessage).filter_by(channel_id=cid, status="queued").update(
        {"status": "failed", "error": "Kanal silindi"})
    log_audit(db, user, "notify_channel_delete", target=ch.name, detail=ch.type, request=request)
    db.delete(ch)
    db.commit()
    return {"ok": True}


@router.post("/channels/{cid}/test")
def test_channel(cid: int, request: Request, db: Session = Depends(get_db), user: User = Depends(ADMIN)):
    validate_csrf(request, None)
    ch = _get(db, NotifyChannel, cid)
    try:
        ns.send_test(db, ch)
    except SendError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True}


# ---------- rules ----------
def _rule_values(db, payload: dict) -> dict:
    event = payload.get("event")
    if event not in EVENTS:
        raise HTTPException(400, "Bilinmeyen olay")
    try:
        params = clean_params(event, payload.get("params") or {})
        repeat = int(payload.get("repeat_hours") or 0)
        wanted = {int(i) for i in payload.get("channels") or []}
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, str(exc) if "arasında" in str(exc) else "Geçersiz değer")
    if not 0 <= repeat <= 720:
        raise HTTPException(400, "Tekrar 0-720 saat arasında olmalı")
    known = {c[0] for c in db.query(NotifyChannel.id)}
    return {"event": event, "params_json": json.dumps(params),
            "clusters": str(payload.get("clusters") or "").strip()[:2000],
            "exclude": str(payload.get("exclude") or "").strip()[:2000],
            "channels_json": json.dumps(sorted(wanted & known)),
            "repeat_hours": repeat if EVENTS[event].kind == "state" else 0,
            "send_resolved": bool(payload.get("send_resolved", True)),
            "enabled": bool(payload.get("enabled", True)),
            "name": (str(payload.get("name") or "").strip() or EVENTS[event].title[0])[:120]}


def _start_now(db, r) -> None:
    """A new or re-enabled rule tells what happens from now on, not the past."""
    r.cursor = db.query(func.max(ChangeHistory.id)).scalar() or 0


@router.post("/rules")
def add_rule(request: Request, payload: dict = Body(...), db: Session = Depends(get_db),
             user: User = Depends(ADMIN)):
    validate_csrf(request, None)
    r = NotifyRule(**_rule_values(db, payload))
    _start_now(db, r)
    db.add(r)
    log_audit(db, user, "notify_rule_add", target=r.name, detail=r.event, request=request)
    db.commit()
    return _rule(r, {})


@router.post("/rules/recommended")
def add_recommended(request: Request, db: Session = Depends(get_db), user: User = Depends(ADMIN)):
    """The usual starter set on every channel; events that already have a rule are left alone."""
    validate_csrf(request, None)
    channels = [c[0] for c in db.query(NotifyChannel.id).filter_by(enabled=True)]
    if not channels:
        raise HTTPException(400, "Önce bir kanal ekleyin")
    have = {r[0] for r in db.query(NotifyRule.event)}
    lang = ns.settings(db)["lang"]
    added = 0
    for key in RECOMMENDED:
        if key in have:
            continue
        e = EVENTS[key]
        r = NotifyRule(name=e.title[1 if lang == "en" else 0], event=key, enabled=True,
                       params_json=json.dumps(clean_params(key, {})), clusters="", exclude="",
                       channels_json=json.dumps(channels), repeat_hours=e.repeat, send_resolved=True)
        _start_now(db, r)
        db.add(r)
        added += 1
    log_audit(db, user, "notify_rule_add", target="önerilen kurallar", detail=str(added), request=request)
    db.commit()
    return {"added": added}


@router.post("/rules/preview")
def preview(request: Request, payload: dict = Body(...), db: Session = Depends(get_db),
            user: User = Depends(ADMIN)):
    """What the rule would report now (history events: the last 24 hours). Sends nothing."""
    validate_csrf(request, None)
    v = _rule_values(db, payload)
    e = EVENTS[v["event"]]
    flt = Filter(db, v["clusters"], v["exclude"])
    L = ns.translator(ns.settings(db)["lang"])
    if e.kind == "history":
        items = history_items(db, e.key, flt, L, since=datetime.utcnow() - timedelta(hours=24))
    elif e.kind == "daily":
        items = e.run(db, json.loads(v["params_json"]), flt, L)
    else:
        items = [i for i in e.run(db, json.loads(v["params_json"]), flt, L).values() if not i.hold]
    return {"count": len(items), "kind": e.kind, "lines": [i.text for i in items[:8]]}


@router.put("/rules/{rid}")
def edit_rule(rid: int, request: Request, payload: dict = Body(...), db: Session = Depends(get_db),
              user: User = Depends(ADMIN)):
    validate_csrf(request, None)
    r = _get(db, NotifyRule, rid)
    v = _rule_values(db, payload)
    if v["event"] != r.event or (v["enabled"] and not r.enabled):
        _start_now(db, r)
    if v["event"] != r.event or not v["enabled"]:
        # nothing watches these any more; switching on again reports afresh
        db.query(NotifyAlert).filter_by(rule_id=rid, resolved_at=None).delete()
    for k, val in v.items():
        setattr(r, k, val)
    log_audit(db, user, "notify_rule_edit", target=r.name, detail=r.event, request=request)
    db.commit()
    n = db.query(func.count(NotifyAlert.id)).filter_by(rule_id=rid, resolved_at=None).scalar()
    return _rule(r, {rid: n})


@router.delete("/rules/{rid}")
def delete_rule(rid: int, request: Request, db: Session = Depends(get_db), user: User = Depends(ADMIN)):
    validate_csrf(request, None)
    r = _get(db, NotifyRule, rid)
    db.query(NotifyAlert).filter_by(rule_id=rid).delete()
    log_audit(db, user, "notify_rule_delete", target=r.name, detail=r.event, request=request)
    db.delete(r)
    db.commit()
    return {"ok": True}


# ---------- history ----------
@router.get("/alerts")
def alerts(db: Session = Depends(get_db), user: User = Depends(ADMIN)):
    q = db.query(NotifyAlert, NotifyRule.name).join(NotifyRule, NotifyAlert.rule_id == NotifyRule.id) \
          .filter(NotifyAlert.resolved_at.is_(None))
    rows = q.order_by(NotifyAlert.first_seen.desc()).limit(200).all()
    return {"total": q.count(), "items": [
        {"id": a.id, "rule": name, "text": a.text, "path": a.path, "severity": a.severity,
         "first_seen": to_iso(a.first_seen), "last_sent": to_iso(a.last_sent)} for a, name in rows]}


@router.get("/messages")
def messages(db: Session = Depends(get_db), user: User = Depends(ADMIN)):
    rows = db.query(NotifyMessage).order_by(NotifyMessage.id.desc()).limit(100)
    return {"items": [{"id": m.id, "channel": m.channel_name, "rule": m.rule_name, "title": m.title,
                       "severity": m.severity, "status": m.status, "attempts": m.attempts or 0,
                       "error": m.error, "created_at": to_iso(m.created_at), "sent_at": to_iso(m.sent_at),
                       "next_try": to_iso(m.next_try) if m.status == "queued" else None,
                       "lines": [ln.get("text") for ln in ns.loads(m.body_json, {}).get("lines", [])]}
                      for m in rows]}


@router.post("/messages/{mid}/retry")
def retry(mid: int, request: Request, db: Session = Depends(get_db), user: User = Depends(ADMIN)):
    validate_csrf(request, None)
    m = _get(db, NotifyMessage, mid)
    if m.status == "sent":
        raise HTTPException(400, "Bu mesaj zaten gönderildi")
    m.status, m.attempts, m.next_try, m.created_at = "queued", 0, datetime.utcnow(), datetime.utcnow()
    db.commit()
    return {"ok": True}
