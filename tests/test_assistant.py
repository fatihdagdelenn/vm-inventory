"""
Phase 181 / 185 suite: assistant = model connection + plan + answers from the database.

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
                        Network, PhysicalDevice, Snapshot, VirtualMachine)
from app.services import assistant_answer as aa, assistant_llm as llm, assistant_plan as ap, assistant_service as svc  # noqa: E402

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


class Gate(BaseHTTPRequestHandler):
    """A company gateway: only /chat, strict about fields, answers in its own shape."""
    seen, allowed, reply, models = [], {"model", "messages"}, None, False

    def log_message(self, *a):
        pass

    def out(self, code, obj, ctype="application/json"):
        b = obj.encode() if isinstance(obj, str) else json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        self.out(404, {"code": 404, "message": "The requested URL was not found on the server.", "status": "Not Found"})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Gate.seen.append((self.path, body))
        if self.path != "/chat":
            return self.do_GET()
        extra = set(body) - Gate.allowed
        if extra:
            return self.out(422, {"code": 422, "errors": {"json": {k: ["Unknown field."] for k in sorted(extra)}}, "status": "Unprocessable Entity"})
        if body["model"] == "gone":
            return self.out(404, {"message": "Model 'gone' not found"})
        rep = Gate.reply(body) if callable(Gate.reply) else Gate.reply
        self.out(200, rep, "text/event-stream" if isinstance(rep, str) else "application/json")


gate = ThreadingHTTPServer(("127.0.0.1", 0), Gate)
threading.Thread(target=gate.serve_forever, daemon=True).start()
G = f"http://127.0.0.1:{gate.server_port}"
gc, PLAN = {**cfg, "url": G}, '{"target":"vms","filters":[]}'
Gate.reply = {"choices": [{"message": {"content": PLAN}}]}
assert llm.extract_json(llm.complete(gc, [], ap.PLAN_SCHEMA)["text"])["target"] == "vms" and set(Gate.seen[-1][1]) == {"model", "messages"}
n = len(Gate.seen)
llm.complete(gc, [], ap.PLAN_SCHEMA)
assert len(Gate.seen) == n + 1 and Gate.seen[-1][0] == "/chat"                 # path and fields are remembered
n = len(Gate.seen)
llm.complete({**gc, "url": G + "/chat"}, [], ap.PLAN_SCHEMA)
assert {p for p, _b in Gate.seen[n:]} == {"/chat"}                             # full address: nothing else is tried
for shape in ({"message": {"content": PLAN}}, {"response": PLAN}, {"status": "ok", "data": {"answer": PLAN}}, {"result": json.loads(PLAN)},
              'data: {"choices":[{"delta":{"content":"{\\"target\\":\\"vms\\","}}]}\n\ndata: {"choices":[{"delta":{"content":"\\"filters\\":[]}"}}]}\n\ndata: [DONE]\n'):
    Gate.reply = shape
    assert llm.extract_json(llm.complete(gc, [], ap.PLAN_SCHEMA)["text"]) == {"target": "vms", "filters": []}, shape
Gate.allowed = {"model", "messages", "max_tokens", "stream"}
llm._variants.clear()
Gate.reply = lambda b: {"choices": [{"finish_reason": "stop" if b.get("max_tokens", 0) > 1000 else "length", "message": {"content": PLAN if b.get("max_tokens", 0) > 1000 else ""}}]}
assert llm.complete(gc, [], ap.PLAN_SCHEMA)["text"] == PLAN                     # reasoning model: second try with room
for c, word in (({**gc, "model": "gone"}, "gone"), ({**gc, "url": G + "/x"}, "Denenenler")):
    try:
        llm.complete(c, [], ap.PLAN_SCHEMA)
        raise SystemExit("no error")
    except llm.LlmError as exc:
        assert word in str(exc), exc
try:
    llm.list_models(gc)
    raise SystemExit("no error")
except llm.LlmError as exc:
    assert "elle yazın" in str(exc), exc
assert llm.inside(G) and llm.inside("http://10.1.2.3/v1") and not llm.inside("https://8.8.8.8/v1") and not llm.inside("")
llm._variants.clear()
for text in ("sorry", "[1,2]", ""):
    try:
        llm.extract_json(text)
        raise SystemExit("no error")
    except llm.LlmError:
        pass
print("[2] connection ok")

# ---------- plans ----------
F = lambda *f: [{"field": a, "op": b, "value": c} for a, b, c in f]  # noqa: E731
C = lambda target, *f, **k: ap.clean({"target": target, "filters": F(*f), **k})  # noqa: E731
R = lambda q, target, *f, **k: ap.repair(C(target, *f, **k), q)  # noqa: E731


def tokens(*f):
    return [aa._token(x) for x in C("vms", *f)["filters"]]


assert tokens(("ram", "gt", "16 GB"), ("ram", "is", ">=1 TB"), ("cpu_usage", "gte", "%80"), ("disk", "lt", "1,5tb")) == \
    ["ram:>16", "ram:>=1024", "cpuuse:>=80", "disk:<1536"]
assert C("vms", ("uptime", "gt", "1 yıl"), ("age", "lt", "2 hafta"))["filters"] == F(("uptime", "gt", "365"), ("age", "lt", "14"))
assert tokens(("os", "is", "windows server 2019"), ("os", "not", "windows"), ("owner", "empty", ""), ("owner", "filled", ""), ("tag", "is", "yok"), ("type", "is", "VMware")) == \
    ['os:"windows server 2019"', "-os:windows", "owner:yok", "-owner:yok", "tag:yok", "type:vcenter"]
assert tokens(("kev", "is", "yes"), ("vuln", "is", "no"), ("support", "is", "bitti"), ("status", "is", "kapalı"), ("agent", "is", "none")) == \
    ["kev:evet", "zafiyet:yok", "support:eol", "status:stopped", "agent:none"]
assert tokens(("name", "is", 'a" -os:linux "b')) == ['name:"a -os:linux b"']                  # stays one value
junk = ap.clean({"target": "DROP", "filters": [1, {"field": "x"}, {"field": "ram", "op": "gt", "value": "çok"}, {"field": "os", "op": "gt", "value": ["a", "b"]}],
                 "days": "1e99", "sort": None, "group_by": 5, "limit": 99999})
assert junk == {"target": "none", "filters": F(("os", "is", "a,b")), "group_by": "", "sort": "", "desc": False, "days": 3650, "limit": 200}, junk
assert ap.clean({"filters": "x"})["filters"] == []

shots = re.findall(r"^Q: (.+)\n(?:Names: .+\n)?(\{.+\})$", ap.SYSTEM, re.M)
assert len(shots) == len(re.findall("^Q: ", ap.SYSTEM, re.M)) >= 12, len(shots)
for q, js in shots:
    p = json.loads(js)
    assert set(p) == set(ap.PLAN_SCHEMA["required"]) and ap.clean(p) == p, q
    assert q not in [c[0] for c in ap.CASES]                 # the check must not repeat the prompt
assert ap.grade(ap.CASES[0], C("vms", ("status", "is", "running"), ("os", "is", "windows"))) and not ap.grade(ap.CASES[0], C("vms", ("os", "is", "windows")))
assert ap.grade(ap.CASES[-1], C("none")) and not ap.grade(ap.CASES[-1], C("vms"))

assert R("windows olan sunucuları listele", "hosts", ("os", "is", "windows"))["target"] == "vms"
assert R("esxi 8 hostlar", "hosts", ("os", "is", "esxi 8"))["target"] == "hosts"
assert R("RAM kullanımı %90 üstünde olan hostlar", "hosts", sort="ram_usage")["filters"] == F(("ram_usage", "gt", "90"))
assert R("cpu kullanımı %10 altında olan makineler", "vms")["filters"] == F(("cpu_usage", "lt", "10"))
assert R("datastores over 80% full", "datastores")["filters"] == F(("disk_usage", "gt", "80"))
assert R("cpu %90 üstü", "vms", ("cpu_usage", "gte", "90"))["filters"] == F(("cpu_usage", "gte", "90"))    # already there
assert R("en çok ram kullanan 5 makine", "vms", sort="ram_usage", desc=True)["limit"] == 5
assert "limit" not in R("16 gb ram olan makineler", "vms", ("ram", "is", "16"))
# what the question says, when the model gives up or picks a neighbour
for q, want in (("yedeği alınmayan makineler", "missing_backup"), ("machines without a backup", "missing_backup"), ("CVE-2024-1086 hangi makinelerde", "vms"), ("vlan listesi", "networks"),
                ("depolama ne zaman dolar", "capacity"), ("rapor nasıl alırım", "help"), ("genel durum nedir", "summary"), ("bana bir şiir yaz", "none"), ("bugün hava nasıl", "none"),
                ("senkron durumu", "platforms"), ("cihazların seri numarası", "physical")):
    assert R(q, "none")["target"] == want, (q, R(q, "none")["target"])
assert R("boşta duran makineler", "vms")["target"] == "idle" and R("cve-2024-1086 olan sunucular", "vulnerabilities")["filters"] == F(("cve", "is", "CVE-2024-1086"))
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


db.add_all([Network(platform_id=v.id, name="PG-10", vlan="10", kind="portgroup", host_name="esx01"), Network(platform_id=v.id, name="PG-10", vlan="10", kind="portgroup", host_name="esx09"),
            PhysicalDevice(device_type="san_switch", name="san-1", brand="Brocade", location="Rack A", serial_no="SN77")])
w2.networks = "PG-10"
db.commit()


def go(target, *f, lang="tr", q="", role="viewer", **k):
    r = aa.run(db, {"target": target, "filters": F(*f), **k}, lang, q, role)
    json.dumps(r)                                                     # always serialisable
    return r


def ask(q, target="none", *f, **k):
    """The whole path without a model: names, repair, answer."""
    e = ap.ground(db, q)
    plan = ap.apply_names(ap.repair(C(target, *f, **k), q), e, q)
    return aa.run(db, plan, "tr", q, "viewer", e)


def col(a, key):
    i = [c["k"] for c in a["table"]["cols"]].index(key)
    return [r["c"][i] for r in a["table"]["rows"]]


a = go("vms", ("os", "is", "windows"))
assert (a["total"], a["query"], col(a, "name")) == (2, "os:windows", ["win-1", "win-2"]) and a["text"] == "2 sanal makine, 1 tanesi çalışıyor.", a
assert ["RAM", "40 GB"] in a["facts"] and a["url"] == "/vms?q=os%3Awindows" and a["chips"][0]["label"] == "İşletim sistemi: windows"
assert go("vms")["total"] == 3 and go("vms", ("cluster", "is", "Gizli"))["total"] == 1             # same rule as the list page
a = go("vms", group_by="datastore")
assert {g["key"]: g["value"] for g in a["groups"]["items"]} == {"ds1": 2, "ds2": 1, "(boş)": 1}
for g in a["groups"]["items"]:                                        # every bar opens exactly its records
    assert aa.run(db, {"target": "vms", "filters": [g["f"]]})["total"] == g["count"], g
a = go("vms", group_by="cluster", sort="ram", desc=True)
assert [(g["key"], g["value"]) for g in a["groups"]["items"]] == [("Lab", 96.0), ("DMZ", 8.0)] and a["groups"]["measure"] == "toplam RAM"
a = go("vms", sort="ram", desc=True, limit=2)
assert col(a, "name") == ["lnx-1", "win-1"] and "order=desc" in a["url"] and a["total"] == 3
a = go("vms", ("age", "gt", "30"))
assert a["total"] == 3 and a["url"] == "" and "age" in [c["k"] for c in a["table"]["cols"]]        # not a search-box field: no wrong link
a = go("vms", ("vm_count", "gt", "3"))
assert a["total"] == 0 and "bu bilgi sanal makine listesinde yok" in a["text"] and "table" not in a, a          # not the whole list
assert "Uygulanamayan koşul" in go("vms", ("vm_count", "gt", "3"), ("os", "is", "windows"))["notes"][0]
a = go("vms", ("os", "is", "windows"), ("owner", "is", "nobody"))
assert a["total"] == 0 and a["next"][0]["plan"]["filters"] == F(("os", "is", "windows")), a["next"]
print("[4] lists and groups ok")

# names of the inventory: suffix, typo, wrong field, exclusion, two at once
a = ask("win-1'in ramı ne kadar", "hosts")
assert a["target"] == "vms" and a["text"].startswith("win-1 · RAM: 32 GB") and a["profile"][0]["hit"], a["text"]
assert ask("lnx-1 hangi hostta", "hosts")["text"] == "lnx-1 · Host: node1"
a = ask("lnx1 hangi hostta", "hosts")
assert "“lnx1” yok, “lnx-1” olarak arandı." in a["notes"], a
assert ask("esx01 clusterındaki makineler", "vms", ("cluster", "is", "esx01"))["plan"]["filters"] == F(("host", "is", "=esx01"))
assert ask("DMZ'deki makineler", "vms", ("cluster", "is", "DMZ'deki"))["plan"]["filters"] == F(("cluster", "is", "=DMZ"))
assert ask("DMZ dışındaki makineler", "vms")["plan"]["filters"] == F(("cluster", "not", "=DMZ"))
assert ask("Lab ve DMZ makineleri", "vms", ("cluster", "is", "Lab"))["total"] == 3
a = ask("node1 düşerse ne olur")
assert a["target"] == "hosts" and "2 çalışan makine etkilenir" in a["text"] and ask("DMZ nasıl")["target"] == "clusters"
assert not ap.ground(db, "test makineleri listele, web sunucu")                                      # everyday words are not names
assert "node1" not in ap.hint(ap.ground(db, "nod-e1 ram")) and "lnx-1" not in ap.hint(ap.ground(db, "lnx1 ram"))
print("[5] names ok")

a = go("hosts", ("ram_usage", "gt", "90"))
assert a["total"] == 1 and a["text"].startswith("node1") and go("hosts")["total"] == 2 and go("hosts", ("status", "is", "running"))["total"] == 2
assert col(go("hosts", sort="cpu_usage", desc=True), "name") == ["esx01", "node1"]
assert col(go("clusters", sort="ram_free", desc=True), "name") == ["DMZ", "Lab"]
assert go("datastores", ("disk_usage", "gte", "85"))["text"].startswith("ds1")
a = go("networks")
assert a["total"] == 1 and [i["v"] for i in a["profile"] if i["k"] == "vm_count"] == [1]                  # one port group on two hosts = one row; the hidden host is out
a = go("changes", ("change", "is", "deleted"))
assert col(a, "name") == ["old-1"] and col(a, "user") == ["veli"] and go("changes", ("change", "is", "deleted"), days=30)["total"] == 2
assert col(go("changes", ("user", "is", "veli"), ("change", "is", "resources")), "detail") == ["RAM: 32 GB → 64 GB"]
assert {g["key"] for g in go("changes", group_by="change")["groups"]["items"]} == {"silindi", "kaynağı değişti"}
assert go("snapshots", days=14)["total"] == 1 and go("snapshots")["total"] == 1
a = go("snapshots", days=30)
assert a["text"] == "30 günden eski snapshot yok." and a["next"][0]["label"] == "Süre sınırı olmadan: 1", a
assert go("backups")["total"] == 1 and col(go("missing_backup"), "name") == ["win-1"] and go("missing_backup", ("cluster", "is", "DMZ"))["total"] == 0
assert go("physical", ("kind", "is", "switch"))["profile"] and go("physical")["total"] == 4 and go("platforms")["total"] == 2
assert go("vulnerabilities")["total"] == 0 and go("idle")["total"] == 0 and go("capacity")["cards"]
s = go("summary")
assert s["cards"][0]["v"] == "3" and all(aa.run(db, w["plan"])["total"] == w["n"] for w in s["warn"]) and s["warn"], s
assert go("audit")["help"] and "help" not in go("audit", role="admin")                              # admins only
assert go("help", q="vcenter nasıl eklerim")["url"] == "/platforms" and go("none")["help"]
from openpyxl import load_workbook  # noqa: E402
import io  # noqa: E402
w1.notes = "=1+1"
db.commit()
ws = load_workbook(io.BytesIO(aa.excel(db, {"target": "vms", "filters": F(("name", "is", "=win-1"))}))).active
cells = [c for row in ws.iter_rows() for c in row]
assert ws.max_row == 2 and [c.data_type for c in cells if c.value == "=1+1"] == ["s"]                # text, not a formula
print("[6] every subject ok")

# ---------- jobs ----------
Fake.answer = json.dumps({"target": "vms", "filters": F(("os", "is", "ubuntu")), "group_by": "", "sort": "", "desc": False, "days": 0})


def ask_job(*a):
    done, jid = svc.ask(*a)
    assert done is None, "answered without the model"
    return jid


def wait(j, user=1):
    for _ in range(100):
        s = svc.job_view(j, user)
        if s["state"] != "running":
            return s
        time.sleep(.05)
    raise SystemExit("job hangs")


Fake.delay = .4
j = ask_job(1, "ubuntu zorglub makineler", [{"q": "önceki", "typed": True, "plan": {"target": "vms", "filters": F(("cluster", "is", "=pve-gizli"), ("os", "is", "ubuntu"))}, "rows": ["gizli veri"]}], "tr")
try:
    svc.ask(1, "ikinci zorglub", [], "tr")
    raise SystemExit("two questions at once")
except svc.Busy:
    pass
assert svc.job_view(j, 2) is None
s = wait(j)
assert s["state"] == "done" and s["result"]["total"] == 1 and s["result"]["plan"]["target"] == "vms", s
sent = json.dumps(Fake.seen[-1][2], ensure_ascii=False)
assert "ubuntu zorglub makineler" in sent and "önceki" in sent
assert not any(x in sent for x in ("gizli veri", "lnx-1", "node1", "esx01", "pve-a", "pve-gizli")) and re.search(r'value\W+N1\b', sent)              # no inventory data leaves
Fake.delay = 0
# a stand-in for a clicked name comes back as the real one
Fake.answer = json.dumps({"target": "vms", "filters": F(("cluster", "is", "N1")), "group_by": "", "sort": "", "desc": False, "days": 0})
s = wait(ask_job(1, "bunların zorglub olanları", [{"q": "Lab", "typed": False, "plan": {"target": "vms", "filters": F(("cluster", "is", "=Lab"))}}], "tr"))
assert s["result"]["plan"]["filters"] == F(("cluster", "is", "=Lab")) and "Lab" not in json.dumps(Fake.seen[-1][2]["messages"][1:]), s
s = wait(svc.check(1))
assert s["result"]["total"] == len(ap.CASES) and  len(s["result"]["rows"]) == len(ap.CASES)
Fake.status = 401
s = wait(ask_job(1, "zorglub", [], "tr"))
assert s["state"] == "error" and "anahtarı" in s["error"]
Fake.status = 200
print("[7] jobs ok")
print("ASSISTANT SUITE OK")
