"""
Phase 176 suite: cluster UI links, physical device clone, OpenID Connect SSO.

- cluster links: platform UI roots (vCenter /ui/, Proxmox :8006, ports, IPv6),
  vSphere Client cluster deep link from the synced MoRef + instanceUuid,
  manual override, /api/clusters list + PUT /link, VM list `cluster_url`;
- clone: create with `cloned_from` keeps the source in the device history;
- SSO: a local fake provider (RSA key, JWKS, signed ID tokens) drives the real
  start -> callback path: state / nonce / PKCE, signature + audience checks,
  group -> role mapping, userinfo fallback, local-account conflict, the login
  routes, settings save (secret encrypted) and logout.

Run:  PYTHONPATH=. python3 tests/test_sso_links.py
"""
import base64
import json
import os
import sys
import time
import types
from urllib.parse import parse_qs, urlsplit

from cryptography.fernet import Fernet

os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
os.environ["SECRET_KEY"] = "sso-test"
sys.path.insert(0, "tests")
from _actor_harness import make_env, FakeCollector, run_sync  # noqa: E402

db, ss = make_env("_sso_links")
import requests  # noqa: E402
from app.models import (Platform, Host, VirtualMachine, ClusterLink, User,  # noqa: E402
                        PhysicalDevice, PhysicalDeviceHistory, AuditLog)
from app.core import cluster_links as cl  # noqa: E402
from app.services import sso_service as sso  # noqa: E402

NS = types.SimpleNamespace


class Req:
    """Just enough of a Starlette Request for the code under test."""

    def __init__(self, headers=None, cookies=None, scheme="http", netloc="inv.lan:8000"):
        self.headers = {k.lower(): v for k, v in (headers or {}).items()}
        self.cookies = cookies or {}
        self.url = NS(scheme=scheme, netloc=netloc)
        self.client = NS(host="10.0.0.9")
        self.state = NS()


# ------------------------------------------------------------ 1) cluster links
P = cl.platform_ui_url
assert P(NS(type="vcenter", host="vc.lan", port=443)) == "https://vc.lan/ui/"
assert P(NS(type="vcenter", host="vc.lan", port=8443)) == "https://vc.lan:8443/ui/"
assert P(NS(type="proxmox", host="pve1.lan", port=8006)) == "https://pve1.lan:8006/"
assert P(NS(type="proxmox", host="pve1.lan", port=None)) == "https://pve1.lan:8006/"
assert P(NS(type="proxmox", host="pve1.lan:8443", port=8006)) == "https://pve1.lan:8443/"
assert P(NS(type="proxmox", host="fd00::5", port=8006)) == "https://[fd00::5]:8006/"
assert P(NS(type="vcenter", host="", port=443)) == ""
assert P(NS(type="vcenter", host="javascript:alert(1)", port=443)) == ""
deep = cl.vcenter_cluster_url(NS(type="vcenter", host="vc.lan", port=443,
                                 instance_uuid="056a402b-2b3d-4f74-93f7-fa818adff697"), "domain-c8")
assert deep == ("https://vc.lan/ui/app/cluster;nav=h/urn:vmomi:ClusterComputeResource:"
                "domain-c8:056a402b-2b3d-4f74-93f7-fa818adff697/summary"), deep
assert cl.vcenter_cluster_url(NS(type="vcenter", host="vc.lan", port=443, instance_uuid=""), "domain-c8") == ""

# sync stores the MoRef per host and the instanceUuid on the platform
pv = Platform(name="East vCenter", type="vcenter", host="vc.lan", port=443)
pp = Platform(name="PVE West", type="proxmox", host="pve1.lan", port=8006)
db.add_all([pv, pp]); db.commit()
fc = FakeCollector(
    hosts=[{"external_id": "host-1", "name": "esx1", "cluster": "Prod", "cluster_ref": "domain-c8", "status": "online"},
           {"external_id": "host-2", "name": "esx2", "cluster": "", "cluster_ref": None, "status": "online"}],
    vms=[{"external_id": "vm-1", "name": "app-01", "host_name": "esx1", "cluster": "Prod", "power_state": "poweredOn"},
         {"external_id": "vm-2", "name": "solo-01", "host_name": "esx2", "cluster": "", "power_state": "poweredOn"}])
fc.instance_uuid = "056a402b-2b3d-4f74-93f7-fa818adff697"
run_sync(ss, pv.id, fc)
fp = FakeCollector(hosts=[{"external_id": "pve1", "name": "pve1", "cluster": "west", "status": "online"}],
                   vms=[{"external_id": "pve1/100", "name": "db-01", "host_name": "pve1", "cluster": "west",
                         "power_state": "running"}])
run_sync(ss, pp.id, fp)
db.expire_all()
assert db.get(Platform, pv.id).instance_uuid == fc.instance_uuid
assert db.query(Host).filter_by(name="esx1").one().cluster_ref == "domain-c8"
lk = cl.ClusterLinker(db)
assert lk.url(pv.id, "Prod") == deep
assert lk.url(pp.id, "west") == "https://pve1.lan:8006/"
assert lk.url(pv.id, "") == ""
db.add(ClusterLink(name="west", url="https://pve-vip.lan:8006/")); db.commit()
assert cl.ClusterLinker(db).url(pp.id, "west") == "https://pve-vip.lan:8006/"

# API: list + PUT /link + VM list / detail
import app.api.clusters as capi  # noqa: E402
import app.api.vms as vapi  # noqa: E402
capi.validate_csrf = lambda *a, **k: None
capi.log_audit = lambda *a, **k: None
admin = User(username="boss", role="admin", password_hash="x"); db.add(admin); db.commit()
items = {c["name"]: c for c in capi.list_clusters(db=db, user=admin)["items"]}
assert items["Prod"]["url"] == deep and items["Prod"]["web_url"] == "" and items["Prod"]["url_auto"] == deep
assert items["west"]["web_url"] == "https://pve-vip.lan:8006/" and items["west"]["url_auto"] == "https://pve1.lan:8006/"
assert "url" not in items["__none__"] or items["__none__"].get("url", "") == ""
r = capi.set_link(capi.LinkPayload(name="Prod", url="vc-ui.lan/ui/"), Req(), db=db, user=admin)
assert r["web_url"] == "https://vc-ui.lan/ui/" and r["url"] == "https://vc-ui.lan/ui/", r
try:
    capi.set_link(capi.LinkPayload(name="Prod", url="javascript:alert(1)"), Req(), db=db, user=admin)
    raise AssertionError("bad url accepted")
except capi.HTTPException as exc:
    assert exc.status_code == 400
r = capi.set_link(capi.LinkPayload(name="Prod", url=""), Req(), db=db, user=admin)
assert r["web_url"] == "" and r["url"] == deep and db.query(ClusterLink).filter_by(name="Prod").count() == 0
res = vapi.list_vms(q="", db=db, user=admin)
urls = {v["name"]: v["cluster_url"] for v in res["items"]}
assert urls == {"app-01": deep, "solo-01": "", "db-01": "https://pve-vip.lan:8006/"}, urls
vm = db.query(VirtualMachine).filter_by(name="app-01").one()
assert vapi.get_vm(vm.id, db=db, user=admin)["cluster_url"] == deep

# VM links (phase 178)
MOREF = "vm-1"
vdeep = f"https://vc.lan/ui/app/vm;nav=h/urn:vmomi:VirtualMachine:{MOREF}:{fc.instance_uuid}/summary"
V = {v.name: v for v in db.query(VirtualMachine).all()}
lk = cl.ClusterLinker(db)
assert lk.vm_url(V["app-01"]) == vdeep, lk.vm_url(V["app-01"])
assert lk.vm_url(V["solo-01"]).endswith("/summary")          # standalone host, no cluster
assert lk.vm_url(V["db-01"]) == ""                           # guest type not synced yet: no link
fp2 = FakeCollector(hosts=[{"external_id": "pve1", "name": "pve1", "cluster": "west", "status": "online"}],
                    vms=[{"external_id": "pve1/100", "vmid": "100", "vm_kind": "qemu", "name": "db-01",
                          "host_name": "pve1", "cluster": "west", "power_state": "running"},
                         {"external_id": "pve1/101", "vmid": "101", "vm_kind": "lxc", "name": "ct-01",
                          "host_name": "pve1", "cluster": "west", "power_state": "running"}])
run_sync(ss, pp.id, fp2)
db.expire_all()
V = {v.name: v for v in db.query(VirtualMachine).all()}
lk = cl.ClusterLinker(db)                                    # manual address of "west" is used
assert lk.vm_url(V["db-01"]) == "https://pve-vip.lan:8006/#v1:0:=qemu%2F100:4:::::7::", lk.vm_url(V["db-01"])
assert lk.vm_url(V["ct-01"]) == "https://pve-vip.lan:8006/#v1:0:=lxc%2F101:4::::::20:", lk.vm_url(V["ct-01"])
assert lk.auto(pp.id, "west") == "https://pve1.lan:8006/"
db.add(ClusterLink(name="Prod", url="https://portal.lan/vmware")); db.commit()
assert cl.ClusterLinker(db).vm_url(V["app-01"]) == vdeep     # not a vSphere Client address: ignored
db.query(ClusterLink).filter_by(name="Prod").update({"url": "https://vc-out.lan/ui/app/cluster;nav=h/x"}); db.commit()
assert cl.ClusterLinker(db).vm_url(V["app-01"]) == vdeep.replace("vc.lan", "vc-out.lan")
db.query(ClusterLink).filter_by(name="Prod").delete(); db.commit()
res = {v["name"]: v["ui_url"] for v in vapi.list_vms(q="", db=db, user=admin)["items"]}
assert res["app-01"] == vdeep and res["ct-01"].endswith(":20:")
assert vapi.get_vm(V["app-01"].id, db=db, user=admin)["ui_url"] == vdeep
db.get(Platform, pv.id).instance_uuid = None; db.commit()
assert cl.ClusterLinker(db).vm_url(V["app-01"]) == ""
print("1) cluster and VM links ok")

# ------------------------------------------------------------ 2) clone
import app.api.physical as papi  # noqa: E402
papi.validate_csrf = lambda *a, **k: None
papi.log_audit = lambda *a, **k: None
src = papi.create_device(Req(), {"device_type": "server", "name": "r750-01", "brand": "Dell",
                                 "model": "PowerEdge R750", "serial_no": "ABC123"}, db=db, user=admin)
cp = papi.create_device(Req(), {"device_type": "server", "name": "r750-02", "brand": "Dell",
                                "model": "PowerEdge R750", "cloned_from": "r750-01"}, db=db, user=admin)
assert cp["name"] == "r750-02" and cp["serial_no"] is None
h = db.query(PhysicalDeviceHistory).filter_by(device_id=cp["id"]).one()
ch = json.loads(h.changes)
assert ch["cloned_from"] == [None, "r750-01"] and "cloned_from" not in [c.name for c in PhysicalDevice.__table__.columns]
assert list(ch)[0] == "cloned_from"
h0 = json.loads(db.query(PhysicalDeviceHistory).filter_by(device_id=src["id"]).one().changes)
assert "cloned_from" not in h0
print("2) clone ok")

# ------------------------------------------------------------ 3) SSO
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402
from cryptography.hazmat.primitives import serialization  # noqa: E402
from jose import jwt  # noqa: E402

ISS = "https://kc.lan/realms/infra"
key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                        serialization.NoEncryption()).decode()
pem_other = other.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode()


def b64u(n):
    return base64.urlsafe_b64encode(n.to_bytes((n.bit_length() + 7) // 8, "big")).rstrip(b"=").decode()


pub = key.public_key().public_numbers()
JWKS = {"keys": [
    {"kty": "RSA", "use": "enc", "kid": "enc-1", "n": b64u(pub.n), "e": b64u(pub.e), "alg": "RSA-OAEP"},
    {"kty": "RSA", "use": "sig", "kid": "k1", "n": b64u(pub.n), "e": b64u(pub.e), "alg": "RS256"},
    {"kty": "EC", "use": "sig", "kid": "ec1", "crv": "P-256", "x": "AA", "y": "AA"},
]}
DISC = {"issuer": ISS, "authorization_endpoint": ISS + "/protocol/openid-connect/auth",
        "token_endpoint": ISS + "/protocol/openid-connect/token",
        "userinfo_endpoint": ISS + "/protocol/openid-connect/userinfo",
        "end_session_endpoint": ISS + "/protocol/openid-connect/logout",
        "jwks_uri": ISS + "/protocol/openid-connect/certs",
        "token_endpoint_auth_methods_supported": ["client_secret_basic", "client_secret_post"]}
PROVIDER = {"claims": {}, "userinfo": None, "sign": pem, "aud": "vm-inventory", "nonce": None,
            "posts": [], "token_status": 200}


class Resp:
    def __init__(self, body, status=200):
        self._b, self.status_code = body, status

    def json(self):
        return self._b

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(response=self)


def fake_get(url, **kw):
    if url == ISS + "/.well-known/openid-configuration":
        return Resp(DISC)
    if url == DISC["jwks_uri"]:
        return Resp(JWKS)
    if url == DISC["userinfo_endpoint"]:
        assert kw["headers"]["Authorization"] == "Bearer at-123"
        return Resp(PROVIDER["userinfo"]) if PROVIDER["userinfo"] else Resp({}, 401)
    raise requests.ConnectionError("blocked " + url)


def fake_post(url, data=None, auth=None, **kw):
    assert url == DISC["token_endpoint"]
    PROVIDER["posts"].append({"data": dict(data), "auth": auth})
    if PROVIDER["token_status"] != 200:
        return Resp({"error": "invalid_grant", "error_description": "Code not valid"}, PROVIDER["token_status"])
    now = int(time.time())
    claims = {"iss": ISS, "aud": PROVIDER["aud"], "sub": "u-1", "iat": now, "exp": now + 300,
              "nonce": PROVIDER["nonce"], **PROVIDER["claims"]}
    tok = jwt.encode(claims, PROVIDER["sign"], algorithm="RS256", headers={"kid": "k1"},
                     access_token="at-123")
    return Resp({"id_token": tok, "access_token": "at-123", "token_type": "Bearer"})


sso.requests.get = fake_get
sso.requests.post = fake_post

# claim paths / group names / roles
assert sso.claim({"realm_access": {"roles": ["a"]}}, "realm_access.roles") == ["a"]
assert sso.claim({"http://schemas/x.y": 1}, "http://schemas/x.y") == 1
assert sso._names(["/ops/Admins", "dev"]) == {"ops/admins", "admins", "dev"}
assert sso._names("a, b;c") == {"a", "b", "c"}

# settings: validation, secret encrypted, booleans
try:
    sso.save_config(db, {"enabled": True, "issuer": "", "client_id": ""})
    raise AssertionError("enabled without issuer accepted")
except ValueError:
    pass
try:
    sso.save_config(db, {"issuer": "ftp://x"})
    raise AssertionError("ftp issuer accepted")
except ValueError:
    pass
cfg = sso.save_config(db, {"enabled": True, "issuer": ISS + "/", "client_id": "vm-inventory",
                           "client_secret": "s3cret", "scopes": "profile email",
                           "admin_groups": "vmi-admins", "operator_groups": "/ops/vmi-ops",
                           "viewer_groups": "", "default_role": "viewer",
                           "redirect_uri": "https://inv.example.lan/auth/sso/callback"})
assert cfg["issuer"] == ISS and cfg["has_secret"] and cfg["enabled"] is True and "client_secret" not in cfg
assert cfg["scopes"] == "openid profile email"
from app.models import AppSetting  # noqa: E402
raw = db.query(AppSetting).filter_by(key="sso_client_secret").one().value
assert raw and "s3cret" not in raw
assert sso.get_config(db, with_secret=True)["client_secret"] == "s3cret"
assert sso.public_info(db) == {"enabled": True, "label": "", "local_collapsed": False}


def login(claims, userinfo=None, tamper=None):
    """Run start + callback; returns (user, info) or raises SsoError."""
    PROVIDER.update(claims=claims, userinfo=userinfo)
    url, cookie = sso.start(db, Req())
    q = parse_qs(urlsplit(url).query)
    assert q["redirect_uri"] == ["https://inv.example.lan/auth/sso/callback"]
    assert q["code_challenge_method"] == ["S256"] and q["scope"] == ["openid profile email"]
    PROVIDER["nonce"] = q["nonce"][0]
    state = q["state"][0]
    if tamper:
        state, cookie = tamper(state, cookie)
    out = sso.finish(db, Req(), "code-1", state, cookie)
    post = PROVIDER["posts"][-1]
    assert post["auth"] == ("vm-inventory", "s3cret") and "client_secret" not in post["data"]
    import hashlib
    v = post["data"]["code_verifier"]
    assert sso._b64(hashlib.sha256(v.encode()).digest()) == q["code_challenge"][0]
    db.commit()
    return out


def refused(code, *a, **k):
    try:
        login(*a, **k)
    except sso.SsoError as exc:
        db.rollback()
        assert exc.code == code, (exc.code, exc.detail)
        return exc.detail
    raise AssertionError("not refused, expected " + code)


u, info = login({"preferred_username": "ayse", "name": "Ayşe Yılmaz", "email": "ayse@x.lan",
                 "groups": ["/ops/vmi-ops"]})
assert info["created"] and u.role == "operator" and u.auth_source == "sso" and u.full_name == "Ayşe Yılmaz"
assert u.password_hash is None and not u.is_ldap
u, info = login({"preferred_username": "ayse", "groups": ["vmi-admins", "/ops/vmi-ops"]})
assert not info["created"] and u.role == "admin" and info["old_role"] == "operator"
u, _ = login({"preferred_username": "ayse", "groups": []})
assert u.role == "viewer"                                  # no group -> default role
# groups only in userinfo
u, _ = login({"preferred_username": "mehmet"}, userinfo={"sub": "u-1", "groups": ["vmi-admins"]})
assert u.role == "admin"
# userinfo for another subject is ignored
u, _ = login({"preferred_username": "zeynep"}, userinfo={"sub": "someone-else", "groups": ["vmi-admins"]})
assert u.role == "viewer"
# default "refuse"
sso.save_config(db, {"default_role": ""})
refused("norole", {"preferred_username": "ali", "groups": ["random"]})
assert db.query(User).filter_by(username="ali").count() == 0
sso.save_config(db, {"default_role": "viewer"})
# local account with the same name
refused("conflict", {"preferred_username": "boss", "groups": ["vmi-admins"]})
sso.save_config(db, {"link_local": True})
u, _ = login({"preferred_username": "boss", "groups": ["vmi-admins"]})
assert u.id == admin.id and u.auth_source is None
sso.save_config(db, {"link_local": False})
# inactive
ay = db.query(User).filter_by(username="ayse").one(); ay.is_active = False; db.commit()
refused("inactive", {"preferred_username": "ayse"})
ay.is_active = True; db.commit()
# token checks: wrong audience, wrong signing key, bad nonce, state mismatch, expired state
PROVIDER["aud"] = "someone-else"
assert "audience" in refused("token", {"preferred_username": "ayse"}).lower()
PROVIDER["aud"] = "vm-inventory"
PROVIDER["sign"] = pem_other
assert "doğrulanamadı" in refused("token", {"preferred_username": "ayse"})
PROVIDER["sign"] = pem
refused("state", {"preferred_username": "ayse"}, tamper=lambda s, c: ("other-state", c))
refused("state", {"preferred_username": "ayse"}, tamper=lambda s, c: (s, c + "x"))
orig_nonce_post = fake_post


def bad_nonce_post(url, data=None, auth=None, **kw):
    PROVIDER["nonce"] = "wrong"
    return orig_nonce_post(url, data, auth, **kw)


sso.requests.post = bad_nonce_post
assert "nonce" in refused("token", {"preferred_username": "ayse"})
sso.requests.post = fake_post
PROVIDER["token_status"] = 400
assert "invalid_grant" in refused("provider", {"preferred_username": "ayse"})
PROVIDER["token_status"] = 200
refused("claims", {"preferred_username": "", "email": "", "sub": ""})
# client_secret_post when basic is not offered
DISC["token_endpoint_auth_methods_supported"] = ["client_secret_post"]
sso._cache.clear()
PROVIDER.update(claims={"preferred_username": "ayse"}, userinfo=None)
url, cookie = sso.start(db, Req())
q = parse_qs(urlsplit(url).query); PROVIDER["nonce"] = q["nonce"][0]
sso.finish(db, Req(), "c", q["state"][0], cookie); db.commit()
assert PROVIDER["posts"][-1]["auth"] is None and PROVIDER["posts"][-1]["data"]["client_secret"] == "s3cret"
DISC["token_endpoint_auth_methods_supported"] = ["client_secret_basic"]
sso._cache.clear()
# redirect uri derived from proxy headers when not configured
assert sso.redirect_uri({}, Req(headers={"X-Forwarded-Proto": "https", "X-Forwarded-Host": "inv.example.lan"})) \
    == "https://inv.example.lan/auth/sso/callback"
assert sso.redirect_uri({}, Req()) == "http://inv.lan:8000/auth/sso/callback"
# test endpoint helper
t = sso.test(ISS)
assert t["ok"] and t["keys"] == 3 and t["issuer_matches"] and t["end_session_endpoint"]
try:
    sso.test("https://unreachable.lan")
    raise AssertionError
except requests.ConnectionError as exc:
    assert "bağlanılamadı" in sso.friendly_error(exc)
print("3) sso flow ok")

# ------------------------------------------------------------ 4) routes
import app.api.auth as aapi  # noqa: E402
from app.core.security import session_data  # noqa: E402
resp = aapi.sso_login(Req(), db=db)
assert resp.status_code == 303 and resp.headers["location"].startswith(DISC["authorization_endpoint"])
setc = resp.headers["set-cookie"]
assert "sso_state=" in setc and "HttpOnly" in setc and "Path=/auth/sso" in setc and "samesite=lax" in setc.lower()
cookie = setc.split("sso_state=", 1)[1].split(";", 1)[0]
q = parse_qs(urlsplit(resp.headers["location"]).query)
PROVIDER.update(claims={"preferred_username": "ayse", "groups": ["vmi-admins"]}, nonce=q["nonce"][0])
resp = aapi.sso_callback(Req(cookies={"sso_state": cookie}), code="c", state=q["state"][0], db=db)
assert resp.status_code == 303 and resp.headers["location"] == "/", resp.headers
cookies = resp.headers.getlist("set-cookie")
sess = [c for c in cookies if c.startswith("session=")][0].split("=", 1)[1].split(";", 1)[0]
assert session_data(sess).get("sso") is True
assert db.query(AuditLog).filter_by(username="ayse", action="login").count() >= 1
# provider error -> login page with code, audit row
resp = aapi.sso_callback(Req(), error="access_denied", error_description="User cancelled", db=db)
assert resp.headers["location"] == "/login?sso_error=idp"
assert db.query(AuditLog).filter(AuditLog.action == "login_failed",
                                 AuditLog.detail.like("sso idp%")).count() == 1
# logout: ends the provider session only when switched on
resp = aapi.logout(Req(cookies={"session": sess}), db=db)
assert resp.headers["location"] == "/login"
sso.save_config(db, {"logout_idp": True})
resp = aapi.logout(Req(cookies={"session": sess}), db=db)
loc = resp.headers["location"]
assert loc.startswith(DISC["end_session_endpoint"]) and \
    parse_qs(urlsplit(loc).query)["post_logout_redirect_uri"] == ["https://inv.example.lan/login"], loc
# a local session never goes to the provider
from app.core.security import create_session_token  # noqa: E402
resp = aapi.logout(Req(cookies={"session": create_session_token(admin)}), db=db)
assert resp.headers["location"] == "/login"
# disabled -> button gone, start refused
sso.save_config(db, {"enabled": False})
assert sso.public_info(db)["enabled"] is False
resp = aapi.sso_login(Req(), db=db)
assert resp.headers["location"] == "/login?sso_error=disabled"
# admin API
import app.api.sso as sapi  # noqa: E402
sapi.validate_csrf = lambda *a, **k: None
sapi.log_audit = lambda *a, **k: None
g = sapi.get_sso(Req(), db=db, user=admin)
assert "client_secret" not in g and g["has_secret"] and g["sso_users"] >= 3
try:
    sapi.put_sso(Req(), {"default_role": "root"}, db=db, user=admin)
    raise AssertionError
except sapi.HTTPException as exc:
    assert exc.status_code == 400
g = sapi.put_sso(Req(), {"clear_secret": True}, db=db, user=admin)
assert not g["has_secret"]
assert sapi.test_sso(Req(), {"issuer": "https://unreachable.lan"}, db=db, user=admin)["ok"] is False
print("4) routes ok")

print("SSO + CLUSTER LINK + CLONE SUITE OK")
