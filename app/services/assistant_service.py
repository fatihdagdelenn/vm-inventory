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
from . import assistant_plan as ap
from .assistant_llm import LlmError, complete, config, extract_json

logger = logging.getLogger("assistant")

MAX_RUNNING, KEEP_SECONDS, MAX_QUESTION = 6, 900, 500
_jobs, _lock = {}, threading.Lock()


class Busy(Exception):
    pass


def messages(question: str, history=None) -> list:
    """System text + the last two exchanges (question + plan, no results)."""
    out = [{"role": "system", "content": ap.SYSTEM}]
    for h in (history or [])[-2:]:
        if isinstance(h, dict) and isinstance(h.get("plan"), dict) and h.get("q"):
            out += [{"role": "user", "content": "Q: " + str(h["q"])[:MAX_QUESTION]},
                    {"role": "assistant", "content": json.dumps(ap.clean(h["plan"]), ensure_ascii=False, separators=(",", ":"))}]
    return out + [{"role": "user", "content": "Q: " + question}]


def plan_for(cfg: dict, question: str, history=None):
    r = complete(cfg, messages(question, history), ap.PLAN_SCHEMA)
    return ap.repair(ap.clean(extract_json(r["text"])), question), r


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


def ask(user_id: int, question: str, history, lang: str) -> str:
    def work(db, job):
        cfg = config(db)
        db.commit()                                 # no open transaction while the model thinks
        plan, r = plan_for(cfg, question, history)
        if job["stop"]:
            return {}
        logger.info("Assistant: target=%s, model %.1f s, %s+%s tokens", plan["target"], r["seconds"], r["tokens_in"], r["tokens_out"])
        return {**ap.run(db, plan, lang), "plan": plan, "model_seconds": r["seconds"]}
    return _start("ask", user_id, work)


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
