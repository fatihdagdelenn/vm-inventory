"""Assistant (phase 181): background jobs.

A local model on CPU can need a minute, longer than a reverse proxy keeps a
request open. A question therefore starts a job and the page polls it.
Questions are kept in memory only and are not logged.
"""
import json
import logging
import threading
import time
import uuid

from ..database import SessionLocal
from . import assistant_answer as answer
from . import assistant_plan as ap
from . import assistant_connect as connect
from . import assistant_understand as und
from .assistant_llm import LlmError, complete, config, extract_json

logger = logging.getLogger("assistant")

MAX_RUNNING, KEEP_SECONDS, MAX_QUESTION = 6, 900, 500
SHORT_WAIT = 25
_jobs, _lock = {}, threading.Lock()


class Busy(Exception):
    pass


def messages(question: str, history=None, ents=()):
    """-> (messages, hidden names). The last two exchanges go along as question +
    plan, never results. A name in an earlier plan that the user did not type
    himself (a clicked bar, a corrected typo) is replaced by a stand-in, so no
    inventory data reaches the model."""
    out, hidden = [{"role": "system", "content": ap.SYSTEM}], {}
    for h in (history or [])[-2:]:
        if not (isinstance(h, dict) and isinstance(h.get("plan"), dict) and h.get("q")):
            continue
        q, plan = str(h["q"])[:MAX_QUESTION] if h.get("typed") else "(selected on the page)", ap.clean(h["plan"])
        plan.pop("limit", None)
        for f in plan["filters"]:
            if f["field"] in ap.NUMERIC or not f["value"]:
                continue
            if f["value"].startswith("=") or f["value"].lower() not in q.lower():
                bare = f["value"].replace("=", "")
                if h.get("typed") and bare.lower() in q.lower():
                    f["value"] = bare
                elif f["field"] in SAFE_FIELDS:
                    f["value"] = bare
                else:
                    key = f"N{len(hidden) + 1}"
                    hidden[key], f["value"] = f["value"], key
        out += [{"role": "user", "content": "Q: " + q}, {"role": "assistant", "content": json.dumps(plan, ensure_ascii=False, separators=(",", ":"))}]
    return out + [{"role": "user", "content": "Q: " + question + ap.hint(ents)}], hidden


# fixed vocabulary, not names from the inventory
SAFE_FIELDS = {"status", "type", "env", "agent", "support", "vuln", "kev", "cve", "severity", "change", "shared", "protected", "n1", "os", "kind"}


def _unhide(plan, hidden):
    for f in plan["filters"]:
        f["value"] = ",".join(hidden.get(p.strip(), p) for p in f["value"].split(",")) if hidden else f["value"]
    plan["filters"] = [f for f in plan["filters"] if f["value"] or f["op"] in ("empty", "filled")]
    return plan


def plan_for(cfg: dict, question: str, history=None, ents=()):
    msgs, hidden = messages(question, history, ents)
    r = complete(cfg, msgs, ap.PLAN_SCHEMA)
    plan = _unhide(ap.clean(extract_json(r["text"])), hidden)
    return ap.apply_names(ap.repair(plan, question), list(ents), question), r


def _start(kind: str, user_id: int, work) -> str:
    now, jid = time.monotonic(), uuid.uuid4().hex
    with _lock:
        for k in [k for k, j in _jobs.items() if now - j["t"] > KEEP_SECONDS and j["state"] != "running"]:
            del _jobs[k]
        live = [j for j in _jobs.values() if j["state"] == "running"]
        if len(live) >= MAX_RUNNING or any(j["user"] == user_id and j["kind"] == kind for j in live):
            raise Busy()
        job = _jobs[jid] = {"kind": kind, "user": user_id, "t": now, "state": "running", "stop": False}

    def body():
        db = SessionLocal()
        try:
            job["result"] = work(db, job)
            job["state"] = "done"
        except LlmError as exc:
            job["error"], job["state"] = str(exc), "error"
            logger.warning("Assistant %s failed: %s", kind, type(exc).__name__)
        except Exception:
            logger.exception("Assistant %s crashed", kind)
            job["error"], job["state"] = "Beklenmeyen hata, ayrıntı uygulama loglarında.", "error"
        finally:
            job["seconds"] = round(time.monotonic() - now, 1)
            db.close()
    threading.Thread(target=body, daemon=True, name="assistant-" + kind).start()
    return jid


def _answer(db, u, question, lang, role, model=None):
    L = _lang(lang)
    plan, _left = und.finish(u, question, L, model)
    out = answer.run(db, plan, lang, question, role, u.ents)
    if u.test and out["total"] == 1:
        rec = answer.select(db, plan, L, role)[0][0]
        yes = all(answer.fits(plan["target"], rec, f) for f in u.test)
        seen = [answer.COLS[k][0 if lang != "en" else 1] + ": " + answer.fmt(rec.get(k), answer.COLS[k][2], L) for k in dict.fromkeys("platform" if f["field"] == "type" else f["field"] for f in u.test) if k in answer.COLS]
        out["text"] = L("Evet. " if yes else "Hayır. ", "Yes. " if yes else "No. ") + rec["name"] + " · " + ", ".join(seen)
    nf = plan["filters"][0] if len(plan["filters"]) == 1 else {}
    if not out["total"] and plan["target"] == "vms" and nf.get("field") == "name" and nf["op"] == "is":
        v = nf["value"].strip("=*")
        out["text"] = L(f"Adında “{v}” geçen makine yok.", f"No machine has “{v}” in its name.")
        out["next"] = [{"label": L(f"Adında “{p}” geçenler ({k})", f"Names with “{p}” ({k})"), "plan": ap.clean({"target": "vms", "filters": [{"field": "name", "op": "is", "value": p}]})} for p, k in und.close_names(u.fd, v)]
    if not out["total"] and nf.get("field") == "ip" and nf["op"] == "is" and not nf["value"].startswith("="):
        v = nf["value"].strip("*")
        out["text"], out["next"] = L(f"Envanterde “{v}” geçen bir IP adresi yok; makinelere, host'lara ve fiziksel cihazlara bakıldı.", f"No IP address contains “{v}”; looked at machines, hosts and physical devices."), []
    gone = [f for f in und._identity(plan) if f["field"] in ("ip", "mac")]
    if gone and not out["total"] and len(plan["filters"]) == 1:
        v = gone[0]["value"].lstrip("=")
        out["text"], out["next"] = L(f"Envanterde {v} adresi yok; makinelere, host'lara ve fiziksel cihazlara bakıldı.", f"No {v} in the inventory; looked at machines, hosts and physical devices."), []
    if plan["target"] == "none" and u.sure:                 # "merhaba", "yardım"
        out["text"] = L("Envanterle ilgili ne isterseniz sorabilirsiniz.", "Ask anything about the inventory.")
    if u.lost:
        words = ", ".join(f"“{w}”" for w in u.lost)
        n = out["total"]
        return {**out, "total": 0, "table": None, "facts": [], "url": "", "text": L(f"Envanterde {words} ile eşleşen bir şey bulamadım.", f"Nothing in the inventory matches {words}."),
                "next": [{"label": L(f"Adında “{p}” geçenler ({k})", f"Names with “{p}” ({k})"), "plan": ap.clean({"target": "vms", "filters": [{"field": "name", "op": "is", "value": p}]})}
                         for w in u.lost[:2] for p, k in und.close_names(u.fd, w)] + ([{"label": L(f"Hepsini göster ({n})", f"Show all ({n})"), "plan": out["plan"]}] if n else [])}
    out["notes"] = u.notes + [n for n in out["notes"] if n not in u.notes]
    if out["target"] == "vms" and out["total"]:
        out["next"] = (und.alternatives(u, out["plan"], L) + (out.get("next") or []))[:5]
    return out


def _lang(lang):
    return (lambda tr, en: en) if lang == "en" else (lambda tr, en: tr)


def ask(user_id: int, question: str, history, lang: str, role: str = "viewer"):
    """-> (answer, None) when the question is understood without the model, else (None, job id)."""
    db = SessionLocal()
    try:
        done = connect.ask(db, question, history, _lang(lang), role)
        if done:
            return done, None
        u = und.first(db, question, history, _lang(lang), role)
        if u.sure or not u.ask_model:
            return _answer(db, u, question, lang, role), None
    finally:
        db.close()

    def work(db, job):
        cfg = config(db)
        u = und.first(db, question, history, _lang(lang), role)
        db.commit()                                 # no open transaction while the model thinks
        try:
            msgs, hidden = messages(question, history, u.ents)
            if u.r.explicit or u.plan["filters"]:   # there is an answer without the model: do not wait long for it
                cfg = {**cfg, "timeout": min(cfg["timeout"], SHORT_WAIT)}
            r = complete(cfg, msgs, ap.PLAN_SCHEMA)
            plan = _unhide(ap.clean(extract_json(r["text"])), hidden)
        except LlmError as exc:
            if not (u.plan["filters"] or u.r.explicit):
                raise
            logger.warning("Assistant: model failed (%s), answered from the question alone", type(exc).__name__)
            u.notes.append(_lang(lang)("Model yanıt vermedi; cevap sorudan doğrudan okunan koşullarla hazırlandı.", "The model did not answer; this uses only what could be read from the question directly."))
            return _answer(db, u, question, lang, role)
        if job["stop"]:
            return {}
        logger.info("Assistant: target=%s, model %.1f s, %s+%s tokens", plan["target"], r["seconds"], r["tokens_in"], r["tokens_out"])
        return {**_answer(db, u, question, lang, role, ap.repair(plan, question)), "model_seconds": r["seconds"]}
    return None, _start("ask", user_id, work)


def check(user_id: int, limit: int = None) -> str:
    """Ask the fixed questions and grade the plans (one question = connection test)."""
    def work(db, job):
        cfg, rows = config(db), []
        db.commit()
        cases = ap.CASES[:limit]
        job["progress"] = {"done": 0, "total": len(cases), "rows": rows}
        for c in cases:
            if job["stop"]:
                break
            try:
                plan, r = plan_for(cfg, c[0])
                rows.append({"q": c[0], "ok": ap.grade(c, plan), "plan": plan, "seconds": r["seconds"], "tps": r["tps"]})
            except LlmError as exc:
                if not rows:
                    raise
                rows.append({"q": c[0], "ok": False, "error": str(exc), "seconds": None})
            job["progress"] = {"done": len(rows), "total": len(cases), "rows": list(rows)}
        return {"rows": rows, "ok": sum(1 for r in rows if r["ok"]), "total": len(cases)}
    return _start("check", user_id, work)


def job_view(jid: str, user_id: int):
    j = _jobs.get(jid)
    if not j or j["user"] != user_id:
        return None
    return {"state": j["state"], "seconds": j.get("seconds") or round(time.monotonic() - j["t"], 1),
            "error": j.get("error"), "result": j.get("result"), "progress": j.get("progress")}


def stop(jid: str, user_id: int) -> None:
    j = _jobs.get(jid)
    if j and j["user"] == user_id:
        j["stop"] = True
        if j["kind"] == "ask":                      # the HTTP call ends on its own; free the user's slot now
            j["kind"] = "stopped"


# ---------- warm-up ----------
_warm = {"key": None, "t": 0.0}


def warm(user_id: int) -> bool:
    """Let a LOCAL model read the instructions before the first question. Only
    for in-house addresses (an API would bill it), at most every 10 minutes."""
    import ipaddress
    from urllib.parse import urlsplit
    db = SessionLocal()
    try:
        cfg = config(db)
    finally:
        db.close()
    host = urlsplit(cfg["url"]).hostname or ""
    try:
        local = ipaddress.ip_address(host).is_private
    except ValueError:
        local = "." not in host
    key = (cfg["url"], cfg["model"])
    if not (cfg["enabled"] and local) or (_warm["key"] == key and time.monotonic() - _warm["t"] < 600):
        return False
    _warm.update(key=key, t=time.monotonic())

    def body():
        try:
            complete(cfg, messages("özet")[0], ap.PLAN_SCHEMA)
        except LlmError:
            _warm["key"] = None
    threading.Thread(target=body, daemon=True, name="assistant-warm").start()
    return True
