"""Administration -> Single sign-on (OpenID Connect) settings (phase 176)."""
from fastapi import APIRouter, Body, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ..core.audit import log_audit
from ..core.security import require_role, validate_csrf
from ..database import get_db
from ..models import User
from ..services import sso_service

router = APIRouter(prefix="/api/admin/sso", tags=["sso"])


@router.get("")
def get_sso(request: Request, db: Session = Depends(get_db),
            user: User = Depends(require_role("admin"))):
    cfg = sso_service.get_config(db)
    cfg["callback_default"] = sso_service.redirect_uri({}, request)
    cfg["sso_users"] = db.query(User).filter(User.auth_source == "sso").count()
    return cfg


@router.put("")
def put_sso(request: Request, payload: dict = Body(...),
            db: Session = Depends(get_db),
            user: User = Depends(require_role("admin"))):
    validate_csrf(request, payload.pop("csrf_token", None))
    before = sso_service.get_config(db)
    try:
        cfg = sso_service.save_config(db, payload)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    changed = sorted(k for k in sso_service.DEFAULTS
                     if k != "client_secret" and before.get(k) != cfg.get(k))
    if payload.get("client_secret") or payload.get("clear_secret"):
        changed.append("client_secret")
    if changed:
        log_audit(db, user, "sso_settings", target="sso",
                  new=("açık" if cfg["enabled"] else "kapalı"),
                  detail="alanlar=" + ",".join(changed), request=request)
        db.commit()
    cfg["callback_default"] = sso_service.redirect_uri({}, request)
    return cfg


@router.post("/test")
def test_sso(request: Request, payload: dict = Body(default={}),
             db: Session = Depends(get_db),
             user: User = Depends(require_role("admin"))):
    """Fetch the discovery document and JWKS of the given (or saved) issuer."""
    validate_csrf(request, payload.pop("csrf_token", None))
    issuer = (payload.get("issuer") or sso_service.get_config(db)["issuer"] or "").strip()
    if not issuer.startswith(("https://", "http://")):
        raise HTTPException(400, "Issuer adresi http(s) ile başlamalı")
    try:
        return sso_service.test(issuer.rstrip("/"))
    except Exception as exc:
        return {"ok": False, "error": sso_service.friendly_error(exc)}
