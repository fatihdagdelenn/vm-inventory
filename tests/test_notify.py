"""
Phase 179 suite: notifications. Every channel is exercised against a real
local server (HTTP + a small SMTP), nothing leaves the machine.

Run:  PYTHONPATH=. python3 tests/test_notify.py
"""
import email
import json
import os
import socketserver
import sys
import threading
import types
from datetime import datetime, timedelta
from email import policy
from http.server import BaseHTTPRequestHandler, HTTPServer

from cryptography.fernet import Fernet

os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
os.environ["SECRET_KEY"] = "notify-test"
os.environ["HTTPS_PROXY"] = os.environ["HTTP_PROXY"] = "http://127.0.0.1:9"      # must be ignored
sys.path.insert(0, "tests")
from _actor_harness import make_env  # noqa: E402

db, ss = make_env("_notify")
from app.models import (AuditLog, Backup, ChangeHistory, ClusterSetting, Datastore, Host,  # noqa: E402
                        NotifyAlert, NotifyChannel, NotifyMessage, NotifyRule, Platform, Snapshot,
                        User, VirtualMachine)
from app.services import notify_events as ne, notify_senders as sn, notify_service as ns  # noqa: E402
import app.api.notify as api  # noqa: E402

ns.SessionLocal = ss.SessionLocal
api.validate_csrf = lambda *a, **k: None
NOW = datetime.utcnow
admin = User(username="boss", role="admin", password_hash="x")
db.add(admin)
db.commit()
REQ = types.SimpleNamespace(client=types.SimpleNamespace(host="10.0.0.9"), headers={}, cookies={})

# ------------------------------------------------------------ fake servers
HITS, REPLY = [], {}


class Web(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _go(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        HITS.append({"m": self.command, "path": self.path, "h": dict(self.headers), "raw": raw,
                     "json": json.loads(raw) if raw else None})
        for part, (status, body, head) in REPLY.items():
            if part in self.path:
                break
        else:
            status, body, head = 200, {"ok": True}, {}
        if callable(status):
            status, body, head = status()
        out = json.dumps(body).encode()
        self.send_response(status)
        for k, v in head.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    do_GET = do_POST = do_PUT = _go


web = HTTPServer(("127.0.0.1", 0), Web)
threading.Thread(target=web.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{web.server_port}"
MAILS, SMTP_MODE = [], {"rcpt": b"250 ok\r\n", "auth": b"235 ok\r\n"}


class Smtp(socketserver.StreamRequestHandler):
    def handle(self):
        self.wfile.write(b"220 test\r\n")
        rcpt = []
        while True:
            line = self.rfile.readline().strip()
            cmd = line.upper()
            if not line or cmd == b"QUIT":
                self.wfile.write(b"221 bye\r\n")
                return
            if cmd.startswith(b"EHLO"):
                self.wfile.write(b"250-test\r\n250 AUTH PLAIN\r\n")
            elif cmd.startswith(b"AUTH"):
                self.wfile.write(SMTP_MODE["auth"])
            elif cmd.startswith(b"RCPT"):
                rcpt.append(line.decode())
                self.wfile.write(SMTP_MODE["rcpt"])
            elif cmd == b"DATA":
                self.wfile.write(b"354 go\r\n")
                buf = b""
                while not buf.endswith(b"\r\n.\r\n"):
                    buf += self.rfile.readline()
                MAILS.append((rcpt, email.message_from_bytes(buf[:-5], policy=policy.default)))
                self.wfile.write(b"250 ok\r\n")
            else:
                self.wfile.write(b"250 ok\r\n")


smtp = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Smtp)
threading.Thread(target=smtp.serve_forever, daemon=True).start()

# ------------------------------------------------------------ 1) channels
MSG = {"title": "Datastore <doluyor> (2)", "severity": "critical", "status": "firing", "event": "datastore_full",
       "lines": [{"text": "ds_1 & co [x]: %97 dolu", "url": "https://inv.lan/datastores"}, {"text": "ds|2 <b>", "url": ""}],
       "more": 3, "more_text": "… ve 3 tane daha", "url": "https://inv.lan/datastores", "open_text": "Aç",
       "footer": "Kural: x"}


def err(ctype, cfg, code=None):
    try:
        sn.send(ctype, cfg, MSG, "u1")
    except sn.SendError as exc:
        return exc
    raise AssertionError("no error")


mail = sn.clean_config("email", {"host": "127.0.0.1", "port": smtp.server_address[1], "security": "none",
                                 "username": "u", "password": "p", "sender": "Envanter <vmi@example.lan>",
                                 "to": "a@example.lan; b@example.lan"})
sn.send("email", mail, MSG, "u1")
rcpt, m = MAILS[-1]
assert len(rcpt) == 2 and "doluyor" in m["Subject"] and m["Auto-Submitted"] == "auto-generated"
assert "%97 dolu" in m.get_body(("plain",)).get_content()
html = m.get_body(("html",)).get_content()
assert "&lt;doluyor&gt;" in html and "ds|2 &lt;b&gt;" in html and 'href="https://inv.lan/datastores"' in html
SMTP_MODE["auth"] = b"535 no\r\n"
e = err("email", mail); assert e.permanent and "parola" in str(e)
SMTP_MODE["auth"] = b"235 ok\r\n"
SMTP_MODE["rcpt"] = b"450 later\r\n"
assert not err("email", mail).permanent
SMTP_MODE["rcpt"] = b"250 ok\r\n"
assert not err("email", {**mail, "port": 9}).permanent                         # nobody listens
# a line break in the title cannot add a header
sn.send("email", mail, {**MSG, "title": "x\r\nBcc: evil@example.lan"}, "u2")
assert MAILS[-1][1]["Bcc"] is None
for bad in ({"to": "nobody"}, {"port": "abc"}, {"security": "magic"}, {"host": ""}):
    try:
        sn.clean_config("email", {**mail, **bad}); raise AssertionError(bad)
    except ValueError:
        pass

# Telegram: api.telegram.org is replaced by the local server
real_http = sn._http
sn._http = lambda method, url, cfg, **k: real_http(method, url.replace("https://api.telegram.org", BASE), cfg, **k)
tg = sn.clean_config("telegram", {"bot_token": "123:ABC", "chat_id": "-100", "topic_id": "7"})
sn.send("telegram", tg, MSG, "u1")
h = HITS[-1]
assert h["path"] == "/bot123:ABC/sendMessage" and h["json"]["message_thread_id"] == 7
assert "Datastore &lt;doluyor&gt;" in h["json"]["text"] and "ds_1 &amp; co" in h["json"]["text"]
REPLY["/bot"] = (429, {"ok": False, "parameters": {"retry_after": 33}}, {})
e = err("telegram", tg); assert e.retry_after == 33 and not e.permanent
REPLY["/bot"] = (401, {"ok": False, "description": "Unauthorized"}, {})
e = err("telegram", tg); assert e.permanent and "token" in str(e) and "123:ABC" not in str(e)
REPLY.clear()

mx = sn.clean_config("matrix", {"homeserver": BASE + "/", "access_token": "tok", "room_id": "!r:hs.lan"})
sn.send("matrix", mx, MSG, "u1")
h = HITS[-1]
assert h["m"] == "PUT" and h["path"] == "/_matrix/client/v3/rooms/%21r%3Ahs.lan/send/m.room.message/u1", h["path"]
assert h["h"]["Authorization"] == "Bearer tok" and h["json"]["format"] == "org.matrix.custom.html"
assert "<li>" in h["json"]["formatted_body"] and "&lt;b&gt;" in h["json"]["formatted_body"]
joined = []


def member():
    if HITS[-1]["m"] == "PUT" and not joined:
        return 403, {"errcode": "M_FORBIDDEN", "error": "not in room"}, {}
    return 200, {"event_id": "$1"}, {}


REPLY["/join/"] = (lambda: (joined.append(1), (200, {}, {}))[1], None, None)
REPLY["/send/"] = (member, None, None)
sn.send("matrix", mx, MSG, "u2")                                                # invited: joins, sends again
assert joined and HITS[-1]["m"] == "PUT"
REPLY.clear()
REPLY["/directory/"] = (200, {"room_id": "!z:hs.lan"}, {})
sn.send("matrix", {**mx, "room_id": "#ops:hs.lan"}, MSG, "u3")
assert "%21z%3Ahs.lan" in HITS[-1]["path"]
REPLY.clear()
REPLY["/_matrix"] = (429, {"errcode": "M_LIMIT_EXCEEDED"}, {"Retry-After": "12"})
assert err("matrix", mx).retry_after == 12
REPLY.clear()

sl = sn.clean_config("slack", {"url": BASE + "/hook/s3cr3t"})
sn.send("slack", sl, MSG, "u1")
t = HITS[-1]["json"]["text"]
assert "<https://inv.lan/datastores|ds_1 &amp; co [x]: %97 dolu>" in t and "ds¦2 &lt;b&gt;" in t, t
REPLY["/hook"] = (500, {}, {})
assert not err("slack", sl).permanent
REPLY["/hook"] = (404, {}, {})
assert err("slack", sl).permanent
REPLY.clear()
sn.send("teams", {"url": BASE + "/wf"}, MSG, "u1")
c = HITS[-1]["json"]["attachments"][0]
assert c["contentType"] == "application/vnd.microsoft.card.adaptive" and c["content"]["actions"][0]["url"] == MSG["url"]
sn.send("webhook", {"url": BASE + "/w", "secret": "k", "bearer": "b"}, MSG, "u9")
import hashlib, hmac  # noqa: E401,E402
h = HITS[-1]
assert h["h"]["X-VMI-Signature"] == "sha256=" + hmac.new(b"k", h["raw"], hashlib.sha256).hexdigest()
assert h["json"]["id"] == "u9" and h["h"]["Authorization"] == "Bearer b"
pub = sn.public_config("telegram", tg)
assert pub["has_bot_token"] and "bot_token" not in pub
assert sn.clean_config("telegram", {"chat_id": "5", "bot_token": ""}, tg)["bot_token"] == "123:ABC"   # kept
print("1) channels ok")

# ------------------------------------------------------------ 2) events
vc = Platform(name="VC", type="vcenter", host="vc.lan", last_sync=NOW(), last_sync_status="success")
pv = Platform(name="PVE", type="proxmox", host="pve.lan", last_sync=NOW(), last_sync_status="success")
db.add_all([vc, pv]); db.commit()
db.add(ClusterSetting(name="Gizli", visible=False))
old = NOW() - timedelta(days=100)


def vm(name, p, vmid, cluster="Prod", **k):
    v = VirtualMachine(platform_id=p.id, vmid=vmid, external_id=(f"n1/{vmid}" if p is pv else vmid), name=name,
                       cluster=cluster, power_state=k.pop("power_state", "running"), first_seen=old,
                       created_date=old, **k)
    db.add(v); db.commit()
    return v


L = ns.translator("tr")
flt = ne.Filter(db)


def run(ev, flt=flt, **p):
    e = ne.EVENTS[ev]
    return e.run(db, {**{k: d[0] for k, d in e.params.items()}, **p}, flt, L)


a = vm("app-01", vc, "vm-1", vuln_kev=2, vuln_top="CVE-2024-1086", support_status="eol", support_os="Ubuntu 18.04")
b = vm("db-01", pv, "100", disk_total_gb=100, disk_used_gb=96)
hid = vm("gizli-01", vc, "vm-2", cluster="Gizli", vuln_kev=1, support_status="eol")
thick = vm("thick-01", vc, "vm-3", disk_total_gb=100, disk_used_gb=100)
assert [i.text for i in run("vuln_kev").values()] == ["app-01 (Prod): CVE-2024-1086 +1 (aktif istismar ediliyor)"]
assert len(run("vuln_kev", ne.Filter(db, clusters="gizli"))) == 1                # named: hidden is included
assert run("vuln_kev", ne.Filter(db, exclude="app-*")) == {}
assert len(run("os_eol")) == 1
assert [i.severity for i in run("vm_disk_full").values()] == ["critical"]        # not the vCenter one
db.add_all([Host(platform_id=vc.id, external_id="h1", name="esx1", cluster="Prod", status="offline"),
            Host(platform_id=vc.id, external_id="h2", name="esx2", cluster="Prod", status="online"),
            Datastore(platform_id=vc.id, name="ds1", capacity_gb=1000, used_gb=900, free_gb=100),
            Datastore(platform_id=vc.id, name="ds2", capacity_gb=1000, used_gb=840, free_gb=160),
            Snapshot(platform_id=vc.id, vm_id=a.id, vm_external_id="vm-1", vm_name="app-01", name="s1",
                     created_at=NOW() - timedelta(days=9)),
            Snapshot(platform_id=vc.id, vm_id=a.id, vm_external_id="vm-1", vm_name="app-01", name="s2",
                     created_at=NOW() - timedelta(days=8)),
            Snapshot(platform_id=vc.id, vm_id=hid.id, vm_external_id="vm-2", vm_name="gizli-01", name="s",
                     created_at=NOW() - timedelta(days=50))])
db.commit()
assert list(run("host_offline")) == [f"host:{vc.id}:h1"]
d = run("datastore_full")
assert {k.split(":")[-1]: i.hold for k, i in d.items()} == {"ds1": False, "ds2": True}
s = run("snapshot_old")
assert len(s) == 1 and "9 gün önce" in list(s.values())[0].text and "(2)" in list(s.values())[0].text
assert run("backup_missing") == {}                                               # no backup visible at all
db.add(Backup(platform_id=pv.id, vmid="999", volid="x", created_at=NOW())); db.commit()
assert [i.text for i in run("backup_missing").values()] == ["db-01 (Prod): hiç yedeği yok"]
db.add(Backup(platform_id=pv.id, vmid="100", volid="y", created_at=NOW() - timedelta(days=1))); db.commit()
assert run("backup_missing") == {}
assert run("sync_failed") == {}
pv.last_sync = NOW() - timedelta(hours=3); pv.last_sync_status = "error"; pv.last_sync_error = "timeout\nx"; db.commit()
assert "3 saat" in run("sync_failed")[f"platform:{pv.id}"].text
pv.last_sync_status = "running"; db.commit()
assert run("sync_failed")[f"platform:{pv.id}"].hold
pv.last_sync, pv.last_sync_status = NOW(), "success"
for _ in range(5):
    db.add(AuditLog(username="admin", action="login_failed", ip_address="10.9.9.9"))
db.commit()
assert len(run("login_failed")) == 1 and run("login_failed", count=6) == {}
print("2) events ok")

# ------------------------------------------------------------ 3) engine
api.put_settings(REQ, {"base_url": "https://inv.lan/", "lang": "tr"}, db=db, user=admin)
ch = api.add_channel(REQ, {"name": "Ops", "type": "slack", "config": {"url": BASE + "/ops"}}, db=db, user=admin)
CH = ch["id"]
assert "url" not in ch["config"] and ch["config"]["has_url"]
raw = db.get(NotifyChannel, CH).config_encrypted
assert "/ops" not in raw


def tick():
    n = len(HITS)
    ns.tick()
    db.expire_all()
    return [h["json"]["text"] for h in HITS[n:]]


ds1 = db.query(Datastore).filter_by(name="ds1").one()
ds2 = db.query(Datastore).filter_by(name="ds2").one()
rule = api.add_rule(REQ, {"event": "datastore_full", "channels": [CH, 999], "repeat_hours": 24}, db=db, user=admin)
assert rule["channels"] == [CH]
out = tick()
assert len(out) == 1 and "ds1: %90 dolu" in out[0] and "ds2" not in out[0] and "https://inv.lan/datastores" in out[0], out
assert tick() == []                                                              # told once
ds1.used_gb = 840; db.commit()
assert tick() == []                                                              # within the slack: still open
ds2.used_gb = 900; ds1.used_gb = 960; db.commit()
out = tick()
assert len(out) == 1 and "(2)" in out[0] and "🔴" in out[0], out                  # new one + ds1 got worse
al = db.query(NotifyAlert).filter_by(resolved_at=None).all()
for x in al:
    x.last_sent = NOW() - timedelta(hours=25)
db.commit()
out = tick(); assert len(out) == 1 and "Sürüyor" in out[0]
ds1.used_gb = ds2.used_gb = 100; db.commit()
out = tick(); assert len(out) == 1 and "✅ Kapandı" in out[0]
assert tick() == []
# history: starts now, groups, waits for a running sync, skips hidden clusters
db.add(ChangeHistory(entity_type="vm", entity_name="gecmis", change_type="deleted", platform_id=vc.id)); db.commit()
api.add_rule(REQ, {"event": "vm_deleted", "channels": [CH]}, db=db, user=admin)
r_res = api.add_rule(REQ, {"event": "vm_resources", "channels": [CH]}, db=db, user=admin)
assert tick() == []
vc.last_sync_status = "running"
db.add_all([ChangeHistory(entity_type="vm", entity_name="web-01", change_type="deleted", platform_id=vc.id,
                          cluster="Prod", actor="ali"),
            ChangeHistory(entity_type="vm", entity_name="web-02", change_type="deleted", platform_id=vc.id, cluster="Prod"),
            ChangeHistory(entity_type="vm", entity_name="g-3", change_type="deleted", platform_id=vc.id, cluster="Gizli"),
            ChangeHistory(entity_type="vm", entity_name="app-01", change_type="updated", field="ram_mb",
                          old_value="8192", new_value="16384", platform_id=vc.id, cluster="Prod", vm_external_id="vm-1")])
db.commit()
assert tick() == []
vc.last_sync_status = "success"; db.commit()
out = tick()
assert len(out) == 2 and "web-01 (Prod) - ali" in out[0] and "web-02" in out[0] and "g-3" not in out[0]
assert "RAM 8 GB → 16 GB" in out[1] and f"focus={a.id}|" in out[1], out
assert tick() == []
# grouping
db.add_all([ChangeHistory(entity_type="vm", entity_name=f"n{i}", change_type="deleted", platform_id=vc.id) for i in range(40)])
db.commit()
out = tick(); assert len(out) == 1 and "(40)" in out[0] and "ve 25 tane daha" in out[0]
# maintenance: silent, and what happened meanwhile is not told later; a lasting condition is
api.post_mute(REQ, {"minutes": 60}, db=db, user=admin)
ds1.used_gb = 900
db.add(ChangeHistory(entity_type="vm", entity_name="bakim", change_type="deleted", platform_id=vc.id)); db.commit()
assert tick() == []
api.post_mute(REQ, {"minutes": 0}, db=db, user=admin)
out = tick(); assert len(out) == 1 and "ds1" in out[0], out
# delivery failure: retried later, others wait behind it, survives; permanent = failed
REPLY["/ops"] = (503, {}, {})
db.add(ChangeHistory(entity_type="vm", entity_name="kuyruk", change_type="deleted", platform_id=vc.id)); db.commit()
assert len(tick()) == 1
m = db.query(NotifyMessage).filter_by(status="queued").one()
assert m.attempts == 1 and m.next_try > NOW() and "503" in m.error and db.get(NotifyChannel, CH).last_error
assert tick() == []                                                              # not due yet
REPLY.clear()
m.next_try = NOW(); uid = m.uid; db.commit()
out = tick(); assert len(out) == 1 and "kuyruk" in out[0]
db.refresh(m); assert m.status == "sent" and m.attempts == 2 and db.get(NotifyChannel, CH).last_error is None
REPLY["/ops"] = (404, {}, {})
db.add(ChangeHistory(entity_type="vm", entity_name="kayip", change_type="deleted", platform_id=vc.id)); db.commit()
tick(); f = db.query(NotifyMessage).filter_by(status="failed").one()
REPLY.clear()
api.retry(f.id, REQ, db=db, user=admin)
assert len(tick()) == 1
# quiet hours: critical passes, the rest waits
c = db.get(NotifyChannel, CH)
from app.core.timezone import now_local  # noqa: E402
c.quiet_from = (now_local() - timedelta(hours=1)).strftime("%H:%M"); c.quiet_to = (now_local() + timedelta(hours=1)).strftime("%H:%M")
db.add(ChangeHistory(entity_type="vm", entity_name="gece", change_type="deleted", platform_id=vc.id)); db.commit()
assert tick() == []
q = db.query(NotifyMessage).filter_by(status="queued").one()
assert timedelta(minutes=55) < q.next_try - NOW() < timedelta(minutes=62), q.next_try - NOW()
ds2.used_gb = 990; db.commit()
out = tick(); assert len(out) == 1 and "ds2" in out[0]
t0 = now_local().replace(hour=23, minute=30)
c.quiet_from, c.quiet_to = "22:00", "07:00"
assert ns.quiet_until(c, t0) and ns.quiet_until(c, t0.replace(hour=6)) and not ns.quiet_until(c, t0.replace(hour=12))
c.quiet_from = c.quiet_to = None
q.status = "sent"; db.commit()
# daily summary once a day
dr = api.add_rule(REQ, {"event": "daily_summary", "channels": [CH], "params": {"hour": now_local().hour}}, db=db, user=admin)
out = tick(); assert len(out) == 1 and "sanal makine" in out[0] and "Açık uyarı: 2" in out[0], out
assert tick() == []
# one broken rule does not stop the others
bad = ne.EVENTS["host_offline"].run
ne.EVENTS["host_offline"].run = lambda *a: 1 / 0
api.add_rule(REQ, {"event": "host_offline", "channels": [CH]}, db=db, user=admin)
api.add_rule(REQ, {"event": "vuln_kev", "channels": [CH]}, db=db, user=admin)
out = tick(); assert len(out) == 1 and "CVE-2024-1086" in out[0]
ne.EVENTS["host_offline"].run = bad
assert len(tick()) == 1
# switched off
api.put_settings(REQ, {"enabled": False}, db=db, user=admin)
ds2.used_gb = 10; db.commit()
assert tick() == []
api.put_settings(REQ, {"enabled": True, "lang": "en"}, db=db, user=admin)
out = tick(); assert len(out) == 1 and "Closed: Datastore filling up" in out[0], out
print("3) engine ok")

# ------------------------------------------------------------ 4) API
o = api.overview(db=db, user=admin)
assert {t for t in o["types"]} == set(sn.SENDERS) and len(o["events"]) == len(ne.EVENTS)
assert BASE + "/ops" not in json.dumps(o)
assert api.preview(REQ, {"event": "vm_deleted"}, db=db, user=admin)["count"] >= 40
assert api.preview(REQ, {"event": "vuln_kev"}, db=db, user=admin)["count"] == 1
for bad in ({"event": "x"}, {"event": "datastore_full", "params": {"pct": 5}}, {"event": "vuln_kev", "repeat_hours": 9999}):
    try:
        api.add_rule(REQ, bad, db=db, user=admin); raise AssertionError(bad)
    except api.HTTPException as exc:
        assert exc.status_code == 400
n = api.add_recommended(REQ, db=db, user=admin)["added"]
assert n == len(ne.RECOMMENDED) - 5, n                                          # existing events skipped
assert api.add_recommended(REQ, db=db, user=admin)["added"] == 0
assert api.test_channel(CH, REQ, db=db, user=admin) == {"ok": True}
REPLY["/ops"] = (403, {}, {})
assert "403" in api.test_channel(CH, REQ, db=db, user=admin)["error"]
REPLY.clear()
assert api.alerts(db=db, user=admin)["total"] >= 2 and api.messages(db=db, user=admin)["items"]
# off -> alerts forgotten; on -> reported afresh
kev = db.query(NotifyRule).filter_by(event="vuln_kev").one()
v = {"event": "vuln_kev", "channels": [CH], "enabled": False}
api.edit_rule(kev.id, REQ, v, db=db, user=admin)
assert db.query(NotifyAlert).filter_by(rule_id=kev.id, resolved_at=None).count() == 0
api.edit_rule(kev.id, REQ, {**v, "enabled": True}, db=db, user=admin)
assert any("CVE-2024-1086" in t for t in tick())
api.delete_channel(CH, REQ, db=db, user=admin)
assert all(json.loads(r.channels_json) == [] for r in db.query(NotifyRule))
api.delete_rule(r_res["id"], REQ, db=db, user=admin)
db.query(NotifyMessage).update({"created_at": NOW() - timedelta(days=40)}); db.commit()
ns.cleanup(db); assert db.query(NotifyMessage).count() == 0
print("4) api ok")
print("NOTIFY SUITE OK")
