"""
Phase 181 suite: assistant = model connection + plan + answers from the database.

- a fake OpenAI-compatible server drives the real HTTP code: refused options are
  dropped once and remembered, errors become short texts without the key;
- plans: junk from a weak model is cleaned, filters become valid search tokens,
  wrong place fields are corrected with a note, unknown conditions are reported;
- answers for every target are counted from the database (hidden clusters out);
- jobs: one question per user, other users cannot read it; settings: the key is
  encrypted, never returned and never sent to a changed address;
- every example in the prompt and every check question fits the schema.

Run:  PYTHONPATH=. python3 tests/test_assistant.py
"""
import json
import os
import re
import sys
import threading
import time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cryptography.fernet import Fernet

os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
os.environ["SECRET_KEY"] = "assistant-test"
sys.path.insert(0, "tests")
from _actor_harness import make_env  # noqa: E402

db, ss = make_env("_assistant")
from app.models import (AppSetting, Backup, ChangeHistory, ClusterSetting, Datastore, Host, Platform,  # noqa: E402
                        Snapshot, VirtualMachine)
from app.services import assistant_llm as llm, assistant_plan as ap, assistant_service as svc  # noqa: E402

svc.SessionLocal = ss.SessionLocal


class Fake(BaseHTTPRequestHandler):
    seen, answer, status, refuse, delay = [], "{}", 200, (), 0

    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        self._send(200, {"data": [{"id": "b"}, {"id": "a"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Fake.seen.append((self.path, self.headers.get("Authorization"), body))
        time.sleep(Fake.delay)
        for word in Fake.refuse:
            if word in body or word == (body.get("response_format") or {}).get("type"):
                return self._send(400, {"error": {"message": f"Unsupported parameter: {word}"}})
        if Fake.status != 200:
            return self._send(Fake.status, {"error": {"message": "nope"}})
        self._send(200, {"choices": [{"message": {"content": Fake.answer}}], "usage": {"prompt_tokens": 9, "completion_tokens": 5},
                         "timings": {"predicted_per_second": 7.5}})


srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{srv.server_port}/v1"

# ---------- settings ----------
cfg = llm.merged(llm.config(db), {"url": URL + "/chat/completions/", "model": "m", "key": "sk-secret", "enabled": True, "timeout": "20"})
llm.save(db, cfg)
db.commit()
assert cfg["url"] == URL and llm.config(db)["key"] == "sk-secret"
assert "sk-secret" not in "".join(r.value or "" for r in db.query(AppSetting))
assert "key" not in llm.public(cfg) and llm.public(cfg)["has_key"]
assert llm.merged(cfg, {"model": "n"})["key"] == "sk-secret" and llm.merged(cfg, {"url": "http://other/v1"})["key"] == ""
for bad in ({"url": "file:///etc"}, {"timeout": 5}, {"model": ""}, {"key": "a\nb"}):
    try:
        llm.merged(cfg, bad)
        raise SystemExit(f"accepted {bad}")
    except ValueError:
        pass
print("[1] settings ok")

# ---------- connection ----------
assert llm.list_models(cfg) == ["a", "b"]
Fake.answer = '<think>{"no": 1}</think>```json\n{"target":"vms","filters":[]}\n```'
r = llm.complete(cfg, [{"role": "user", "content": "x"}], ap.PLAN_SCHEMA)
path, auth, body = Fake.seen[-1]
assert path == "/v1/chat/completions" and auth == "Bearer sk-secret" and body["response_format"]["type"] == "json_schema"
assert llm.extract_json(r["text"]) == {"target": "vms", "filters": []} and r["tps"] == 7.5
llm._variants.clear()
Fake.refuse, Fake.seen[:] = ("chat_template_kwargs", "max_tokens", "temperature", "json_schema"), []
llm.complete(cfg, [], ap.PLAN_SCHEMA)
last = Fake.seen[-1][2]
assert len(Fake.seen) == 5 and last["response_format"] == {"type": "json_object"} and "max_completion_tokens" in last
llm.complete(cfg, [], ap.PLAN_SCHEMA)
assert len(Fake.seen) == 6                                   # remembered: no second round of refusals
Fake.refuse = ()
llm._variants.clear()
for code, word in ((401, "anahtarı"), (404, "404"), (429, "429"), (503, "yükleniyor"), (500, "500")):
    Fake.status = code
    try:
        llm.complete(cfg, [], ap.PLAN_SCHEMA)
        raise SystemExit("no error")
    except llm.LlmError as exc:
        assert word in str(exc) and "sk-secret" not in str(exc), exc
Fake.status = 200
for text in ("sorry", "[1,2]", ""):
    try:
        llm.extract_json(text)
        raise SystemExit("no error")
    except llm.LlmError:
        pass
print("[2] connection ok")

# ---------- plans ----------
F = lambda *f: [{"field": a, "op": b, "value": c} for a, b, c in f]  # noqa: E731


def tokens(*f):
    return [ap._token(x) for x in ap.clean({"target": "vms", "filters": F(*f)})["filters"]]


assert tokens(("ram", "gt", "16 GB"), ("ram", "is", ">=1 TB"), ("cpu_usage", "gte", "%80"), ("disk", "lt", "1,5tb")) == \
    ["ram:>16", "ram:>=1024", "cpuuse:>=80", "disk:<1536"]
assert tokens(("os", "is", "windows server 2019"), ("os", "not", "windows"), ("owner", "empty", ""), ("owner", "filled", ""),
              ("tag", "is", "yok"), ("type", "is", "VMware")) == \
    ['os:"windows server 2019"', "-os:windows", "owner:yok", "-owner:yok", "tag:yok", "type:vcenter"]
assert tokens(("kev", "is", "yes"), ("vuln", "is", "no"), ("support", "is", "bitti"), ("status", "is", "kapalı"), ("agent", "is", "none")) == \
    ["kev:evet", "zafiyet:yok", "support:eol", "status:stopped", "agent:none"]
assert tokens(("name", "is", 'a" -os:linux "b')) == ['name:"a -os:linux b"']                  # stays one value
junk = ap.clean({"target": "DROP", "filters": [1, {"field": "x"}, {"field": "ram", "op": "gt", "value": "çok"}, {"field": "os", "op": "gt", "value": ["a", "b"]}],
                 "days": "1e99", "sort": None, "group_by": 5})
assert junk == {"target": "none", "filters": F(("os", "is", "a,b")), "group_by": "", "sort": "", "desc": False, "days": 3650}, junk
assert ap.clean({"filters": "x"})["filters"] == []
assert ap.clean({"target": "datastores", "group_by": "datastore"})["group_by"] == "" and ap.clean({"target": "hosts", "group_by": "cluster"})["group_by"] == "cluster"

shots = re.findall(r"^Q: (.+)\n(\{.+\})$", ap.SYSTEM, re.M)
assert len(shots) == 9
for q, js in shots:
    p = json.loads(js)
    assert set(p) == set(ap.PLAN_SCHEMA["required"]) and ap.clean(p) == p, q
    assert q not in [c[0] for c in ap.CASES]                 # the check must not repeat the prompt
good = {"çalışan windows sunucular": F(("status", "is", "running"), ("os", "is", "windows"))}
case = ap.CASES[0]
assert ap.grade(case, ap.clean({"target": "vms", "filters": good[case[0]]}))
assert not ap.grade(case, ap.clean({"target": "vms", "filters": good[case[0]][:1]}))
assert ap.grade(ap.CASES[-1], ap.clean({"target": "none"})) and not ap.grade(ap.CASES[-1], ap.clean({"target": "vms"}))
R = lambda q, target, *f, **k: ap.repair(ap.clean({"target": target, "filters": F(*f), **k}), q)  # noqa: E731
assert R("windows olan sunucuları listele", "hosts", ("os", "is", "windows"))["target"] == "vms"
assert R("esxi 8 hostlar", "hosts", ("os", "is", "esxi 8"))["target"] == "hosts"
assert R("RAM kullanımı %90 üstünde olan hostlar", "hosts", sort="ram_usage")["filters"] == F(("ram_usage", "gt", "90"))
assert R("cpu kullanımı %10 altında olan makineler", "vms")["filters"] == F(("cpu_usage", "lt", "10"))
assert R("datastores over 80% full", "datastores")["filters"] == F(("disk_usage", "gt", "80"))
assert R("cpu %90 üstü", "vms", ("cpu_usage", "gte", "90"))["filters"] == F(("cpu_usage", "gte", "90"))    # already there
assert R("en çok ram kullanan 5 makine", "vms", sort="ram_usage", desc=True)["limit"] == 5
assert "limit" not in R("16 gb ram olan makineler", "vms", ("ram", "is", "16"))
print("[3] plans ok")

# ---------- answers ----------
now = datetime.utcnow()
p = Platform(name="pve-a", type="proxmox", host="h", username="u")
v = Platform(name="vc-b", type="vcenter", host="h", username="u")
db.add_all([p, v])
db.flush()
h1 = Host(platform_id=p.id, name="node1", cluster="Lab", status="online", cpu_usage_pct=20, ram_total_mb=102400, ram_used_mb=95000)
h2 = Host(platform_id=v.id, name="esx01", cluster="DMZ", status="online", cpu_usage_pct=70, ram_total_mb=102400, ram_used_mb=10000)
h3 = Host(platform_id=v.id, name="esx09", cluster="Gizli", status="offline")
db.add_all([h1, h2, h3])
db.flush()


def vm(name, h, **k):
    x = VirtualMachine(platform_id=h.platform_id, host_id=h.id, cluster=h.cluster, name=name, external_id=name, vmid=name,
                       power_state=k.pop("s", "running"), first_seen=now - timedelta(days=90), **k)
    db.add(x)
    db.flush()
    return x


w1 = vm("win-1", h1, guest_os="Microsoft Windows Server 2019", ram_mb=32768, cpu_count=4, datastore="ds1")
w2 = vm("win-2", h2, guest_os="Microsoft Windows Server 2022", ram_mb=8192, cpu_count=2, owner="ali", s="stopped", datastore="ds1, ds2")
lx = vm("lnx-1", h1, guest_os="Ubuntu 22.04", ram_mb=65536, cpu_count=8)
hd = vm("hidden", h3, guest_os="Ubuntu 22.04", ram_mb=65536)
db.add_all([ClusterSetting(name="Gizli", visible=False),
            Datastore(platform_id=v.id, name="ds1", capacity_gb=100, used_gb=90), Datastore(platform_id=v.id, name="ds2", capacity_gb=100, used_gb=10),
            Snapshot(platform_id=p.id, vm_id=lx.id, vm_name="lnx-1", vm_external_id="lnx-1", name="s", created_at=now - timedelta(days=20)),
            Backup(platform_id=p.id, vm_id=lx.id, vmid="lnx-1", vm_name="lnx-1", created_at=now),
            ChangeHistory(entity_type="vm", entity_name="old-1", platform_id=p.id, change_type="deleted", actor="veli", cluster="Lab", changed_at=now - timedelta(days=2)),
            ChangeHistory(entity_type="vm", entity_name="old-2", platform_id=p.id, change_type="deleted", actor="ayse", cluster="Lab", changed_at=now - timedelta(days=12)),
            ChangeHistory(entity_type="vm", entity_name="lnx-1", platform_id=p.id, change_type="updated", field="ram_mb", old_value="32768", new_value="65536", actor="veli", cluster="Lab", changed_at=now)])
db.commit()


def go(target, *f, lang="tr", **k):
    return ap.run(db, ap.clean({"target": target, "filters": F(*f), **k}), lang)


names = lambda a: [r["title"] for r in a["rows"]]  # noqa: E731
a = go("vms", ("os", "is", "windows"))
assert (a["total"], a["query"], names(a)) == (2, "os:windows", ["win-1", "win-2"]) and "2 sanal makine bulundu, 1 tanesi" in a["text"], a
assert ["RAM", "40 GB"] in a["facts"] and a["url"] == "/vms?q=os%3Awindows"
assert go("vms")["total"] == 3 and go("vms", ("cluster", "is", "Gizli"))["total"] == 1             # same rule as the list page
a = go("vms", group_by="datastore")
assert {g["key"]: g["count"] for g in a["groups"]} == {"ds1": 2, "ds2": 1, "(boş)": 1}
a = go("vms", sort="ram", desc=True)
assert names(a)[0] == "lnx-1" and "order=desc" in a["url"] and a["rows"][0]["value"] == "64 GB RAM"
a = go("vms", ("cluster", "is", "esx01"), lang="en")
assert a["query"] == "host:esx01" and "looked up as host" in a["notes"][0] and a["total"] == 1
assert go("vms", ("cluster", "is", "DMZ'deki"))["query"] == "cluster:DMZ"
a = go("vms", ("vm_count", "gt", "3"))
assert a["total"] == 3 and "uygulanamadı" in a["notes"][0]
a = go("hosts", ("ram_usage", "gt", "90"))
assert names(a) == ["node1"] and go("hosts")["total"] == 2
assert names(go("hosts", sort="cpu_usage", desc=True)) == ["esx01", "node1"]
assert names(go("datastores", ("disk_usage", "gte", "85"))) == ["ds1"]
a = go("changes", ("change", "is", "deleted"))
assert names(a) == ["old-1"] and a["rows"][0]["value"] == "veli" and go("changes", ("change", "is", "deleted"), days=30)["total"] == 2
assert "32 GB → 64 GB" in go("changes", ("user", "is", "veli"), ("change", "is", "resources"))["rows"][0]["sub"]
assert go("snapshots", days=14)["total"] == 1 and go("snapshots", days=30)["total"] == 0 and go("snapshots")["total"] == 1
assert names(go("missing_backup")) == ["win-1 (Lab)"], go("missing_backup")
assert go("missing_backup", ("cluster", "is", "DMZ"))["total"] == 0
assert go("none")["help"]
a = go("vms", ("name", "is", "win-1"))
assert a["text"] == "win-1: 4 vCPU, 32 GB RAM, 0 GB disk, çalışıyor." and ["Host", "node1"] in a["facts"], a
assert "Daha yeni snapshot'ı olan 1 makine" in go("snapshots", days=30)["text"]
db.add(Snapshot(platform_id=v.id, vm_id=hd.id, vm_name="hidden", vm_external_id="hidden", name="s", created_at=now - timedelta(days=99)))
db.commit()
a = go("snapshots", days=30)
assert a["total"] == 0 and "Gizlenmiş cluster'larda 1 makine" in a["notes"][0], a
a = ap.run(db, R("en çok ram kullanan 2 makine", "vms", sort="ram", desc=True))
assert len(a["rows"]) == 2 and a["total"] == 3 and "İlk 2" in a["text"], a
assert go("hosts", ("status", "is", "stopped"))["total"] == 0 and go("hosts", ("status", "is", "running"))["total"] == 2
print("[4] answers ok")

# ---------- jobs ----------
Fake.answer = json.dumps({"target": "vms", "filters": F(("os", "is", "ubuntu")), "group_by": "", "sort": "", "desc": False, "days": 0})


def wait(j, user=1):
    for _ in range(100):
        s = svc.job_view(j, user)
        if s["state"] != "running":
            return s
        time.sleep(.05)
    raise SystemExit("job hangs")


Fake.delay = .4
j = svc.ask(1, "ubuntu makineler", [{"q": "önceki", "plan": {"target": "vms"}, "rows": ["gizli veri"]}], "tr")
try:
    svc.ask(1, "ikinci", [], "tr")
    raise SystemExit("two questions at once")
except svc.Busy:
    pass
assert svc.job_view(j, 2) is None
s = wait(j)
assert s["state"] == "done" and s["result"]["total"] == 1 and s["result"]["plan"]["target"] == "vms", s
sent = json.dumps(Fake.seen[-1][2], ensure_ascii=False)
assert "ubuntu makineler" in sent and "önceki" in sent
assert not any(x in sent for x in ("gizli veri", "lnx-1", "node1", "esx01", "pve-a"))              # no inventory data leaves
Fake.delay = 0
s = wait(svc.check(1))
assert s["result"]["total"] == len(ap.CASES) and s["result"]["ok"] == 0 and len(s["result"]["rows"]) == len(ap.CASES)
Fake.status = 401
s = wait(svc.ask(1, "x", [], "tr"))
assert s["state"] == "error" and "anahtarı" in s["error"]
Fake.status = 200
print("[5] jobs ok")
print("ASSISTANT SUITE OK")
