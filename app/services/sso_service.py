"""Single sign-on with OpenID Connect (phase 176).

Works with any OpenID Connect provider that publishes a discovery document:
Keycloak, Microsoft Entra ID, ADFS, Authentik, Okta, Google Workspace...

Flow: authorization code + PKCE (S256), ``state`` and ``nonce`` kept in a
short-lived signed cookie. The code is exchanged at the token endpoint over
TLS; the ID token signature is verified against the provider's JWKS
(python-jose, already a dependency), together with issuer, audience, expiry
and nonce. Group / role claims missing from the ID token are read from the
userinfo endpoint.

Configuration lives in AppSetting (``sso_*`` keys, Administration -> Single
sign-on); the client secret is Fernet-encrypted like platform credentials.
Local accounts keep working, so a broken SSO setup never locks the admin out.
"""
import base64
import hashlib
import logging
import secrets
import threading
import time
from urllib.parse import urlencode

import requests
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from ..config import get_settings
from ..core import outbound
from ..core.security import decrypt_secret, encrypt_secret
from ..models import AppSetting, User

logger = logging.getLogger(__name__)

CALLBACK_PATH = "/auth/sso/callback"
STATE_COOKIE = "sso_state"
STATE_MAX_AGE = 600                 # seconds the user may spend at the provider
ROLES = ("viewer", "operator", "admin")
# Signature algorithms accepted for ID tokens (never "none" / HMAC with a public key)
ALGORITHMS = ["RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512"]

# AppSetting key -> default. Every value fits AppSetting.value (String(512)).
DEFAULTS = {
    "enabled": "0",
    "issuer": "",                    # https://kc.example.lan/realms/infra
    "client_id": "",
    "client_secret": "",             # encrypted
    "scopes": "openid profile email",
    "username_claim": "preferred_username",
    "groups_claim": "groups",        # dotted path: realm_access.roles, resource_access.<client>.roles
    "admin_groups": "",
    "operator_groups": "",
    "viewer_groups": "",
    "default_role": "viewer",        # "" = refuse users matching no group
    "button_label": "",
    "redirect_uri": "",              # empty = derived from the request
    "link_local": "0",               # allow SSO sign-in to an existing local account of the same name
    "local_collapsed": "0",          # login page: local form folded under the SSO button
    "logout_idp": "0",               # also end the provider session on logout
}
TEXT_LIMIT = 500
BOOL_KEYS = ("enabled", "link_local", "local_collapsed", "logout_idp")


class SsoError(Exception):
    """Sign-in refused. `code` goes to the login page (?sso_error=code)."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code
        self.detail = detail or code


# ---------- configuration ----------
def _key(k: str) -> str:
    return "sso_" + k


def get_config(db, with_secret: bool = False) -> dict:
    rows = {r.key: r.value for r in
            db.query(AppSetting).filter(AppSetting.key.like("sso_%")).all()}
    cfg = {k: (rows.get(_key(k)) if rows.get(_key(k)) is not None else v)
           for k, v in DEFAULTS.items()}
    for b in BOOL_KEYS:
        cfg[b] = str(cfg[b]).strip().lower() in ("1", "true", "yes", "on")
    enc = cfg.pop("client_secret") or ""
    cfg["has_secret"] = bool(enc)
    if with_secret:
        try:
            cfg["client_secret"] = decrypt_secret(enc) if enc else ""
        except Exception:
            logger.warning("SSO client secret cannot be decrypted (ENCRYPTION_KEY changed?)")
            cfg["client_secret"] = ""
    return cfg


def _set(db, key: str, value) -> None:
    row = db.query(AppSetting).filter_by(key=_key(key)).first()
    if row:
        row.value = value
    else:
        db.add(AppSetting(key=_key(key), value=value))


def _clean_url(v: str, field: str) -> str:
    v = (v or "").strip()
    if v and not (v.startswith("https://") or v.startswith("http://")):
        raise ValueError(f"{field}: http(s) adresi olmalı")
    if len(v) > TEXT_LIMIT:
        raise ValueError(f"{field}: çok uzun")
    return v.rstrip("/") if field == "issuer" else v


def save_config(db, payload: dict) -> dict:
    """Validate and store; returns the new config (no secret). Raises
    ValueError with a user-facing (Turkish) message."""
    cur = get_config(db)
    new = dict(cur)
    for k in DEFAULTS:
        if k in ("client_secret",) or k not in payload:
            continue
        v = payload[k]
        if k in BOOL_KEYS:
            new[k] = bool(v)
            continue
        v = str(v or "").strip()
        if len(v) > TEXT_LIMIT:
            raise ValueError(f"{k}: en fazla {TEXT_LIMIT} karakter")
        new[k] = v
    new["issuer"] = _clean_url(new["issuer"], "issuer")
    new["redirect_uri"] = _clean_url(new["redirect_uri"], "redirect_uri")
    if new["default_role"] not in ("",) + ROLES:
        raise ValueError("Varsayılan rol viewer, operator, admin ya da boş olmalı")
    if "openid" not in new["scopes"].split():
        new["scopes"] = ("openid " + new["scopes"]).strip()
    has_secret = cur["has_secret"]
    if payload.get("clear_secret"):
        has_secret = False
    if payload.get("client_secret"):
        has_secret = True
    if new["enabled"] and not (new["issuer"] and new["client_id"]):
        raise ValueError("SSO'yu açmak için Issuer ve Client ID gerekli")
    for k, v in new.items():
        if k in DEFAULTS and k != "client_secret":
            _set(db, k, ("1" if v else "0") if isinstance(v, bool) else v)
    if payload.get("clear_secret"):
        _set(db, "client_secret", "")
    if payload.get("client_secret"):
        _set(db, "client_secret", encrypt_secret(str(payload["client_secret"]).strip()))
    db.commit()
    out = get_config(db)
    out["has_secret"] = has_secret
    return out


def public_info(db) -> dict:
    """What the login page needs (nothing secret)."""
    try:
        cfg = get_config(db)
    except Exception:
        return {"enabled": False}
    on = bool(cfg["enabled"] and cfg["issuer"] and cfg["client_id"])
    return {"enabled": on, "label": cfg["button_label"] or "",
            "local_collapsed": bool(on and cfg["local_collapsed"])}


# ---------- provider metadata ----------
_cache = {}
_lock = threading.Lock()
CACHE_SECONDS = 600


def _http_get(url: str):
    r = requests.get(url, timeout=10, verify=outbound.verify(),
                     headers={"Accept": "application/json"})
    r.raise_for_status()
    return r.json()


def discovery(issuer: str, force: bool = False) -> dict:
    """The provider's /.well-known/openid-configuration (cached 10 min)."""
    url = issuer.rstrip("/") + "/.well-known/openid-configuration"
    with _lock:
        hit = _cache.get(url)
        if hit and not force and time.time() - hit[0] < CACHE_SECONDS:
            return hit[1]
    doc = _http_get(url)
    for k in ("issuer", "authorization_endpoint", "token_endpoint", "jwks_uri"):
        if not doc.get(k):
            raise SsoError("discovery", f"discovery belgesinde {k} yok")
    with _lock:
        _cache[url] = (time.time(), doc)
    return doc


def jwks(doc: dict, force: bool = False) -> dict:
    url = doc["jwks_uri"]
    with _lock:
        hit = _cache.get(url)
        if hit and not force and time.time() - hit[0] < CACHE_SECONDS:
            return hit[1]
    keys = _http_get(url)
    with _lock:
        _cache[url] = (time.time(), keys)
    return keys


def friendly_error(exc: Exception) -> str:
    """Short Turkish reason for the admin test / logs."""
    if isinstance(exc, SsoError):
        return exc.detail
    if isinstance(exc, requests.exceptions.SSLError):
        return ("TLS sertifikası doğrulanamadı - sağlayıcının sertifikasını veren kök "
                "sertifikayı Yönetim → Zafiyet Verisi → Şirket sertifikası'ndan yükleyin")
    if isinstance(exc, requests.exceptions.ConnectionError):
        return "Sağlayıcıya bağlanılamadı (DNS / ağ / proxy)"
    if isinstance(exc, requests.exceptions.Timeout):
        return "Sağlayıcı zaman aşımına uğradı"
    if isinstance(exc, requests.exceptions.HTTPError) and exc.response is not None:
        return f"Sağlayıcı HTTP {exc.response.status_code} döndü"
    if isinstance(exc, ValueError):
        return "Sağlayıcının yanıtı JSON değil (Issuer adresi doğru mu?)"
    return str(exc)[:200]


def test(issuer: str) -> dict:
    """Admin 'Test' button: reach discovery + JWKS, report what was found."""
    doc = discovery(issuer, force=True)
    keys = jwks(doc, force=True)
    return {
        "ok": True, "issuer": doc.get("issuer"),
        "authorization_endpoint": doc.get("authorization_endpoint"),
        "token_endpoint": doc.get("token_endpoint"),
        "userinfo_endpoint": doc.get("userinfo_endpoint") or "",
        "end_session_endpoint": doc.get("end_session_endpoint") or "",
        "keys": len((keys or {}).get("keys") or []),
        "issuer_matches": (doc.get("issuer") or "").rstrip("/") == issuer.rstrip("/"),
        "claims_supported": (doc.get("claims_supported") or [])[:40],
    }


# ---------- request helpers ----------
def redirect_uri(cfg: dict, request) -> str:
    """Configured callback URL, else derived from the request (honours the
    X-Forwarded-Proto / -Host headers a reverse proxy sets)."""
    if cfg.get("redirect_uri"):
        return cfg["redirect_uri"]
    h = request.headers
    proto = (h.get("x-forwarded-proto") or request.url.scheme).split(",")[0].strip()
    host = (h.get("x-forwarded-host") or h.get("host") or request.url.netloc).split(",")[0].strip()
    return f"{proto}://{host}{CALLBACK_PATH}"


def _state_serializer():
    return URLSafeTimedSerializer(get_settings().secret_key, salt="sso-state")


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def start(db, request) -> tuple[str, str]:
    """-> (provider authorization URL, signed state cookie value)."""
    cfg = get_config(db)
    if not (cfg["enabled"] and cfg["issuer"] and cfg["client_id"]):
        raise SsoError("disabled")
    doc = discovery(cfg["issuer"])
    state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(48)
    challenge = _b64(hashlib.sha256(verifier.encode()).digest())
    params = {
        "response_type": "code", "client_id": cfg["client_id"],
        "redirect_uri": redirect_uri(cfg, request), "scope": cfg["scopes"],
        "state": state, "nonce": nonce,
        "code_challenge": challenge, "code_challenge_method": "S256",
    }
    sep = "&" if "?" in doc["authorization_endpoint"] else "?"
    url = doc["authorization_endpoint"] + sep + urlencode(params)
    cookie = _state_serializer().dumps({"s": state, "n": nonce, "v": verifier})
    return url, cookie


def claim(claims: dict, path: str):
    """Dotted path into the claims ('realm_access.roles'). A key that itself
    contains dots (Entra / ADFS URIs) is tried whole first."""
    if not path:
        return None
    if path in claims:
        return claims[path]
    cur = claims
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def _norm(g: str) -> str:
    return str(g).strip().strip("/").lower()


def _names(value) -> set:
    """Group / role claim -> normalised names; '/org/admins' also counts as 'admins'."""
    if value is None:
        return set()
    if isinstance(value, str):
        value = [x for x in value.replace(";", ",").split(",")]
    out = set()
    for g in value if isinstance(value, (list, tuple, set)) else [value]:
        n = _norm(g)
        if n:
            out.add(n)
            out.add(n.rsplit("/", 1)[-1])
    return out


def _mapping(cfg: dict) -> dict:
    return {r: {_norm(x) for x in (cfg.get(f"{r}_groups") or "").replace(";", ",").split(",") if _norm(x)}
            for r in ROLES}


def resolve_role(cfg: dict, groups: set):
    """-> (role or None, mapped?) — highest role whose groups match."""
    mp = _mapping(cfg)
    mapped = any(mp.values())
    for r in ("admin", "operator", "viewer"):
        if mp[r] & groups:
            return r, mapped
    return (cfg.get("default_role") or None), mapped


_KTY = {"R": "RSA", "P": "RSA", "E": "EC"}


def _pick_key(keyset: dict, header: dict):
    """The JWKS entry for this token: by kid, else the signing keys of the
    algorithm's key type (encryption keys are skipped)."""
    keys = [k for k in (keyset or {}).get("keys") or []
            if k.get("use", "sig") == "sig" and k.get("kty") == _KTY.get(header["alg"][0])]
    if header.get("kid"):
        keys = [k for k in keys if k.get("kid") == header["kid"]]
    return keys[0] if len(keys) == 1 else None


def _verify_id_token(cfg, doc, id_token, access_token, nonce) -> dict:
    from jose import jwt, JWTError
    try:
        header = jwt.get_unverified_header(id_token)
    except JWTError:
        raise SsoError("token", "ID token okunamadı")
    if header.get("alg") not in ALGORITHMS:
        raise SsoError("token", f"desteklenmeyen imza algoritması: {header.get('alg')}")
    key = _pick_key(jwks(doc), header)
    if key is None:                      # key rotation: refetch JWKS once
        key = _pick_key(jwks(doc, force=True), header)
    if key is None:
        raise SsoError("token", "ID token'ı imzalayan anahtar JWKS'te bulunamadı")
    kw = dict(algorithms=[header["alg"]], audience=cfg["client_id"], issuer=doc["issuer"],
              options={"leeway": 60})
    if access_token:
        kw["access_token"] = access_token
    try:
        claims = jwt.decode(id_token, key, **kw)
    except JWTError as exc:
        raise SsoError("token", f"ID token doğrulanamadı: {exc}"[:300])
    if claims.get("nonce") != nonce:
        raise SsoError("token", "nonce eşleşmedi")
    return claims


def finish(db, request, code: str, state: str, cookie: str) -> tuple:
    """Callback: exchange the code, verify, map the user.
    -> (User, info dict for the audit line)."""
    cfg = get_config(db, with_secret=True)
    if not (cfg["enabled"] and cfg["issuer"] and cfg["client_id"]):
        raise SsoError("disabled")
    try:
        saved = _state_serializer().loads(cookie or "", max_age=STATE_MAX_AGE)
    except SignatureExpired:
        raise SsoError("state", "oturum açma süresi doldu (10 dk)")
    except BadSignature:
        raise SsoError("state", "state çerezi yok ya da geçersiz")
    if not state or not secrets.compare_digest(str(saved.get("s")), str(state)):
        raise SsoError("state", "state eşleşmedi")
    doc = discovery(cfg["issuer"])
    data = {"grant_type": "authorization_code", "code": code,
            "redirect_uri": redirect_uri(cfg, request),
            "code_verifier": saved["v"], "client_id": cfg["client_id"]}
    auth = None
    if cfg.get("client_secret"):
        methods = doc.get("token_endpoint_auth_methods_supported") or ["client_secret_basic"]
        if "client_secret_basic" in methods:
            auth = (cfg["client_id"], cfg["client_secret"])
        else:
            data["client_secret"] = cfg["client_secret"]
    try:
        r = requests.post(doc["token_endpoint"], data=data, auth=auth, timeout=15,
                          verify=outbound.verify(), headers={"Accept": "application/json"})
    except requests.RequestException as exc:
        raise SsoError("provider", friendly_error(exc))
    if r.status_code != 200:
        try:
            err = r.json()
            msg = (err.get("error") or "") + (": " + err["error_description"] if err.get("error_description") else "")
        except ValueError:
            msg = f"HTTP {r.status_code}"
        raise SsoError("provider", f"token alınamadı - {msg}"[:300])
    tok = r.json()
    if not tok.get("id_token"):
        raise SsoError("token", "yanıtta id_token yok (scope 'openid' mi?)")
    claims = _verify_id_token(cfg, doc, tok["id_token"], tok.get("access_token"), saved["n"])

    # Groups often travel only in userinfo (Entra overage, minimal ID tokens).
    groups_claim = (cfg.get("groups_claim") or "").strip()
    need_userinfo = (groups_claim and claim(claims, groups_claim) is None) or \
        claim(claims, cfg.get("username_claim") or "preferred_username") is None
    if need_userinfo and doc.get("userinfo_endpoint") and tok.get("access_token"):
        try:
            ui = requests.get(doc["userinfo_endpoint"], timeout=10, verify=outbound.verify(),
                              headers={"Authorization": "Bearer " + tok["access_token"],
                                       "Accept": "application/json"})
            if ui.status_code == 200:
                info = ui.json()
                if info.get("sub") == claims.get("sub"):
                    claims = {**info, **claims}      # ID token wins, userinfo fills gaps
        except (requests.RequestException, ValueError) as exc:
            logger.info("SSO userinfo not read: %s", exc)
    return map_user(db, cfg, claims)


def map_user(db, cfg: dict, claims: dict) -> tuple:
    """Claims -> User (created / updated). Raises SsoError when refused."""
    uname = None
    for path in (cfg.get("username_claim") or "preferred_username", "preferred_username", "email", "sub"):
        v = claim(claims, path)
        if isinstance(v, str) and v.strip():
            uname = v.strip()
            break
    if not uname:
        raise SsoError("claims", "kullanıcı adı claim'i yok")
    if len(uname) > 64:
        raise SsoError("claims", "kullanıcı adı 64 karakterden uzun")
    groups = _names(claim(claims, cfg.get("groups_claim") or ""))
    role, mapped = resolve_role(cfg, groups)

    user = db.query(User).filter_by(username=uname).first()
    if user is not None and (user.auth_source or "") != "sso" and not cfg.get("link_local"):
        raise SsoError("conflict", f"'{uname}' yerel / LDAP hesabı olarak zaten var")
    if mapped and role is None:
        raise SsoError("norole", f"'{uname}' hiçbir rol grubunda değil")
    created = False
    if user is None:
        if role is None:
            raise SsoError("norole", f"'{uname}' için varsayılan rol yok")
        user = User(username=uname, role=role, auth_source="sso", is_ldap=False,
                    password_hash=None, is_active=True)
        db.add(user)
        created = True
    if not user.is_active:
        raise SsoError("inactive", f"'{uname}' pasif")
    old_role = user.role
    if mapped and role:
        user.role = role                 # provider groups decide on every sign-in
    name = claim(claims, "name") or " ".join(
        x for x in (claim(claims, "given_name"), claim(claims, "family_name")) if isinstance(x, str))
    if isinstance(name, str) and name.strip():
        user.full_name = name.strip()[:128]
    email = claim(claims, "email")
    if isinstance(email, str) and email.strip():
        user.email = email.strip()[:128]
    db.flush()
    return user, {"created": created, "old_role": old_role, "role": user.role,
                  "groups": sorted(groups)[:20], "mapped": mapped}


def logout_url(db, request) -> str:
    """Provider end-session URL when 'also log out of the provider' is on;
    the provider sends the browser back to our login page."""
    try:
        cfg = get_config(db)
        if not (cfg["enabled"] and cfg["logout_idp"] and cfg["issuer"]):
            return ""
        doc = discovery(cfg["issuer"])
        post_logout = redirect_uri(cfg, request).rsplit(CALLBACK_PATH, 1)[0] + "/login"
    except Exception as exc:
        logger.info("SSO logout: provider not reachable: %s", exc)
        return ""
    end = doc.get("end_session_endpoint")
    if not end:
        return ""
    sep = "&" if "?" in end else "?"
    return end + sep + urlencode({"client_id": cfg["client_id"],
                                  "post_logout_redirect_uri": post_logout})
