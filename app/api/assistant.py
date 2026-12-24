"""Assistant (phase 181): questions for every signed-in user, settings for admins."""
from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from ..core.audit import log_audit
from ..core.security import get_current_user, require_role, validate_csrf
from ..database import get_db
from ..models import User
from ..services import assistant_answer as answer
from ..services import assistant_llm as llm
from ..services import assistant_plan as plans
from ..services import assistant_service as svc

router = APIRouter(prefix="/api/assistant", tags=["assistant"])
ADMIN = require_role("admin")
BUSY = "Önceki soru hâlâ işleniyor ya da model meşgul. Biraz sonra yeniden deneyin."


@router.post("/ask")
def ask(request: Request, payload: dict = Body(...), db: Session = Depends(get_db),
        user: User = Depends(get_current_user)):
    validate_csrf(request, None)
    if not llm.config(db)["enabled"]:
        raise HTTPException(409, "Asistan kapalı")
    q = " ".join(str(payload.get("q") or "").split())
    if not q:
        raise HTTPException(400, "Soru boş")
    if len(q) > svc.MAX_QUESTION:
        raise HTTPException(400, f"Soru en fazla {svc.MAX_QUESTION} karakter olabilir")
    hist = payload.get("history")
    try:
        done, jid = svc.ask(user.id, q, hist if isinstance(hist, list) else [], "en" if payload.get("lang") == "en" else "tr", user.role)
        return {"id": jid, "result": done}
    except svc.Busy:
        raise HTTPException(429, BUSY)


@router.get("/jobs/{jid}")
def job(jid: str, user: User = Depends(get_current_user)):
    j = svc.job_view(jid, user.id)
    if not j:
        raise HTTPException(404, "Soru bulunamadı (uygulama yeniden başlamış olabilir)")
    return j


@router.post("/jobs/{jid}/stop")
def stop(jid: str, request: Request, user: User = Depends(get_current_user)):
    validate_csrf(request, None)
    svc.stop(jid, user.id)
    return {"ok": True}


def _plan(payload):
    plan = payload.get("plan")
    if not isinstance(plan, dict):
        raise HTTPException(400, "Plan eksik")
    return plan, "en" if payload.get("lang") == "en" else "tr"


@router.post("/run")
def run(request: Request, payload: dict = Body(...), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """An edited or saved plan, straight from the database: no model involved."""
    validate_csrf(request, None)
    if not llm.config(db)["enabled"]:
        raise HTTPException(409, "Asistan kapalı")
    plan, lang = _plan(payload)
    return answer.run(db, plan, lang, str(payload.get("q") or "")[:svc.MAX_QUESTION], user.role)


@router.post("/excel")
def excel(request: Request, payload: dict = Body(...), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    validate_csrf(request, None)
    if not llm.config(db)["enabled"]:
        raise HTTPException(409, "Asistan kapalı")
    plan, lang = _plan(payload)
    plan = answer.clean(plan)
    if plan["target"] not in answer.SOURCES and plan["target"] != "vulnerabilities" or (plan["target"] == "audit" and user.role != "admin"):
        raise HTTPException(400, "Bu cevap dışa aktarılamaz")
    body = answer.excel(db, plan, lang, user.role)
    log_audit(db, user, "export", target="assistant", detail=plan["target"], request=request)
    db.commit()
    return Response(body, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{plan["target"]}.xlsx"'})


@router.get("/names")
def names(q: str = "", db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Completion while typing: names of the inventory that contain the word."""
    q = q.strip().lower()[:60]
    if len(q) < 2:
        return {"items": []}
    known = plans.names(db)[0]
    hits = sorted((k for k in known if q in k), key=lambda k: (not k.startswith(q), len(k), k))[:7]
    return {"items": [{"name": known[k][0][1] if known[k][0][1].lower() == k else k, "kind": known[k][0][0]} for k in hits]}


@router.post("/warm")
def warm(request: Request, user: User = Depends(get_current_user)):
    validate_csrf(request, None)
    return {"started": svc.warm(user.id)}


# ---------- admin ----------
@router.get("/settings")
def get_settings(db: Session = Depends(get_db), user: User = Depends(ADMIN)):
    cfg = llm.config(db)
    return {**llm.public(cfg), "inside": llm.inside(cfg["url"])}


def _form(db, payload):
    try:
        return llm.merged(llm.config(db), payload)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.put("/settings")
def put_settings(request: Request, payload: dict = Body(...), db: Session = Depends(get_db), user: User = Depends(ADMIN)):
    validate_csrf(request, None)
    cfg = _form(db, payload)
    llm.save(db, cfg)
    log_audit(db, user, "assistant_settings", target=cfg["url"][:200],
              detail=f"model={cfg['model'][:100]}, {'açık' if cfg['enabled'] else 'kapalı'}", request=request)
    db.commit()
    return {**llm.public(cfg), "inside": llm.inside(cfg["url"])}


@router.post("/models")
def models(request: Request, payload: dict = Body(...), db: Session = Depends(get_db), user: User = Depends(ADMIN)):
    """Model names offered by the address in the form (not saved)."""
    validate_csrf(request, None)
    cfg = _form(db, {**payload, "enabled": False})
    if not cfg["url"]:
        raise HTTPException(400, "Adres gerekli")
    try:
        return {"models": llm.list_models(cfg)}
    except llm.LlmError as exc:
        raise HTTPException(502, str(exc))


@router.post("/check")
def check(request: Request, payload: dict = Body(...), db: Session = Depends(get_db), user: User = Depends(ADMIN)):
    validate_csrf(request, None)
    cfg = llm.config(db)
    if not (cfg["url"] and cfg["model"]):
        raise HTTPException(400, "Önce adres ve modeli kaydedin")
    try:
        return {"id": svc.check(user.id, 1 if payload.get("quick") else None)}
    except svc.Busy:
        raise HTTPException(429, BUSY)
