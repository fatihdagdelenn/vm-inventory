"""Authentication: login / logout (local + optional LDAP + OpenID Connect SSO)."""
import logging
from datetime import datetime

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import User, AuditLog
from ..config import get_settings
from ..core.security import (verify_password, create_session_token,
                             generate_csrf_token, hash_password,
                             set_session_cookie, session_data)
from ..services.ldap_service import ldap_authenticate
from ..services import sso_service

logger = logging.getLogger(__name__)

router = APIRouter(tags=["auth"])
settings = get_settings()


def _audit(db: Session, request: Request, username: str, action: str,
           detail: str = "", role: str = ""):
    db.add(AuditLog(username=username, role=role, action=action,
                    target=username, detail=detail,
                    ip_address=request.client.host if request.client else ""))
    db.commit()


@router.post("/login")
def login(request: Request, username: str = Form(...), password: str = Form(...),
          db: Session = Depends(get_db)):
    user = db.query(User).filter_by(username=username).first()
    authenticated = False

    # 1) Local user + bcrypt verification
    if user and not user.is_ldap and user.password_hash and \
            verify_password(password, user.password_hash):
        authenticated = True
    # 2) LDAP/AD verification (if enabled)
    elif settings.ldap_enabled and ldap_authenticate(username, password):
        authenticated = True
        if not user:  # auto-create the user on first login
            user = User(username=username, is_ldap=True,
                        role=settings.ldap_default_role)
            db.add(user)
            db.commit()

    if not authenticated or not user or not user.is_active:
        _audit(db, request, username, "login_failed")
        return RedirectResponse("/login?error=1", status_code=303)

    user.last_login = datetime.utcnow()
    db.commit()
    _audit(db, request, username, "login", role=user.role)

    return _signed_in(request, user)


def _signed_in(request: Request, user: User, sso: bool = False) -> RedirectResponse:
    response = RedirectResponse("/", status_code=303)
    # Session cookie: HttpOnly + SameSite (against XSS/CSRF); sliding timeout
    set_session_cookie(response, create_session_token(user, sso=sso))
    # CSRF cookie: read by JS and placed into the X-CSRF-Token header
    response.set_cookie("csrf_token", generate_csrf_token(), samesite="lax")
    return response


# ---------- Single sign-on (OpenID Connect, phase 176) ----------
@router.get("/auth/sso/login")
def sso_login(request: Request, db: Session = Depends(get_db)):
    """Send the browser to the identity provider."""
    try:
        url, cookie = sso_service.start(db, request)
    except Exception as exc:
        code = exc.code if isinstance(exc, sso_service.SsoError) else "provider"
        logger.warning("SSO sign-in could not start (%s): %s", code,
                       code if isinstance(exc, sso_service.SsoError) else f"{type(exc).__name__}: {exc}")
        return RedirectResponse(f"/login?sso_error={code}", status_code=303)
    response = RedirectResponse(url, status_code=303)
    # SameSite=Lax: sent on the provider's top-level redirect back to us
    response.set_cookie(sso_service.STATE_COOKIE, cookie, httponly=True, samesite="lax",
                        max_age=sso_service.STATE_MAX_AGE, path="/auth/sso")
    return response


@router.get("/auth/sso/callback")
def sso_callback(request: Request, code: str = "", state: str = "", error: str = "",
                 error_description: str = "", db: Session = Depends(get_db)):
    """The provider returns here with ?code&state (or ?error)."""
    cookie = request.cookies.get(sso_service.STATE_COOKIE, "")
    try:
        if error:
            raise sso_service.SsoError("idp", f"{error}: {error_description}"[:300])
        if not code:
            raise sso_service.SsoError("state", "code yok")
        user, info = sso_service.finish(db, request, code, state, cookie)
    except Exception as exc:
        db.rollback()
        reason = sso_service.friendly_error(exc)
        code_ = exc.code if isinstance(exc, sso_service.SsoError) else "provider"
        # Reason (Turkish, admin-facing) goes to the audit log; the log line
        # stays English: code + exception type for unexpected errors.
        logger.warning("SSO sign-in refused (%s)%s", code_,
                       "" if isinstance(exc, sso_service.SsoError) else f": {type(exc).__name__}: {exc}")
        _audit(db, request, "(sso)", "login_failed", detail=f"sso {code_}: {reason}"[:500])
        response = RedirectResponse(f"/login?sso_error={code_}", status_code=303)
        response.delete_cookie(sso_service.STATE_COOKIE, path="/auth/sso")
        return response
    user.last_login = datetime.utcnow()
    db.commit()
    detail = "sso" + (" (yeni kullanıcı)" if info["created"] else "")
    if info["old_role"] != info["role"] and not info["created"]:
        detail += f" rol {info['old_role']} -> {info['role']}"
    _audit(db, request, user.username, "login", detail=detail, role=user.role)
    response = _signed_in(request, user, sso=True)
    response.delete_cookie(sso_service.STATE_COOKIE, path="/auth/sso")
    return response


@router.get("/logout")
def logout(request: Request, db: Session = Depends(get_db)):
    target = "/login"
    if session_data(request.cookies.get("session")).get("sso"):
        target = sso_service.logout_url(db, request) or "/login"
    response = RedirectResponse(target, status_code=303)
    response.delete_cookie("session")
    response.delete_cookie("csrf_token")
    return response
