"""
Phase 186 suite: the assistant understands the question itself.

- assistant_questions.txt: some 380 questions as people type them, with the plan
  read from the words alone (no model, no database);
- words nobody defined are looked up in the inventory; a word in the wrong field
  is moved to the right one and the answer says so;
- the model is asked only for open words and cannot overrule the question;
- a condition is never dropped silently.

Run:  PYTHONPATH=. python3 tests/test_assistant_read.py
"""
import os
import sys
import time
from datetime import datetime, timedelta

os.environ.setdefault("SECRET_KEY", "assistant-read-test")
sys.path.insert(0, "tests")
from _actor_harness import make_env  # noqa: E402

make_env("_assistant_read")
from app.database import SessionLocal  # noqa: E402
from app.models import Host, Platform, VirtualMachine  # noqa: E402
from app.services import assistant_plan as ap, assistant_service as svc, assistant_understand as und  # noqa: E402
from app.services.assistant_llm import LlmError  # noqa: E402
from app.services.assistant_read import read  # noqa: E402

# ---------- the words alone ----------
KNOWN = {"web-05": "name", "web-01": "name", "web-02": "name", "gitlab-01": "name", "db-pg-01": "name", "app-05": "name", "esx-e01": "host", "esx-e02": "host", "esx-e03": "host",
         "pve-w01": "host", "PROD-East": "cluster", "pve-west": "cluster", "DMZ": "cluster", "vsanDatastore-East": "datastore", "ceph-west": "datastore"}


def short(q):
    r = read(q, [(q[q.lower().find(k.lower()):][:len(k)], v, k, False) for k, v in KNOWN.items() if k.lower() in q.lower()])
    p = r.plan()
    out = [p["target"] + ("" if r.explicit else "?")] + [f"{f['field']} {f['op']} {f['value']}".strip() for f in p["filters"]]
    out += ["by " + p["group_by"]] if p["group_by"] else []
    out += ["sort " + p["sort"] + (" desc" if p["desc"] else "")] if p["sort"] else []
    out += [f"days {p['days']}"] if p["days"] else []
    out += [f"limit {r.limit}"] if r.limit else []
    out += [":".join(r.calc)] if r.calc else []
    out += ["same " + r.same] if r.same else []
    out += ["? " + " ".join(r.unread)] if r.unread else []
    return "; ".join(out)


rows = [x.rstrip("\n").split(" => ") for x in open("tests/assistant_questions.txt", encoding="utf-8") if x.strip() and not x.startswith("#")]
bad = [(q, want, short(q)) for q, want in rows if short(q) != want]
assert len(rows) > 370 and not bad, "\n".join(f"{q}\n  want {w}\n  got  {g}" for q, w, g in bad)
# without Turkish letters, in capitals
for a, b in (("kapalı sunucuları göster", "kapali sunuculari goster"), ("işletim sistemi dağılımı", "isletim sistemi dagilimi"), ("sahibi olmayan makineler", "SAHİBİ OLMAYAN MAKİNELER"),
             ("en çok ram kullanan 5 makine", "EN ÇOK RAM KULLANAN 5 MAKİNE")):
    assert short(a) == short(b), (a, short(a), short(b))
t = time.time()
for q in ("a" * 500, "test " * 100, "16 gb " * 80, "ve " * 160, "\"" * 500, "adında " * 70, "% 5 " * 120, "'" * 200 + "x", "en çok " * 70, "1 ile " * 80):
    s0 = time.time()
    read(q)
    assert time.time() - s0 < 3, (q[:20], time.time() - s0)
# no word may vanish: a name in front of "server" is a condition or stays open
WORDS = open("tests/assistant_words.txt", encoding="utf-8").read().split()
for w in WORDS:
    for q in (w + " sunucularını getir", w + " makineleri"):
        r = read(q)
        assert (w in r.unread or any(w in f["value"] for f in r.filters)) and not r.fixed, (q, r.plan(), r.unread, r.fixed)
    for q in (w + " adı geçen makineleri getir", "adında " + w + " geçen sunucular"):
        assert [f["value"] for f in read(q).filters if f["field"] == "name"] == [w], (q, read(q).plan())
print(f"[1] {len(rows)} questions ok, odd input {time.time() - t:.1f} s")

# ---------- with an inventory ----------
db, now = SessionLocal(), datetime.utcnow()
v = Platform(name="vc-1", type="vcenter", host="h", username="u", enabled=True)
db.add(v)
db.commit()
h1, h2 = Host(platform_id=v.id, name="esx01", cluster="Merkez", status="online", mgmt_ip="10.1.1.1", hw_model="HPE ProLiant DL360"), Host(platform_id=v.id, name="esx02", cluster="Yedek", status="online", hw_model="Dell R750")
db.add_all([h1, h2])
db.commit()


def vm(name, host=h1, os_="Ubuntu 24.04.5 LTS", s="running", **k):
    db.add(VirtualMachine(platform_id=v.id, vmid=name, name=name, host_id=host.id, cluster=host.cluster, guest_os=os_, power_state=s, created_date=now - timedelta(days=90),
                          **{"cpu_count": 4, "ram_mb": 8090, "disk_total_gb": 50.0, **k}))


vm("alitest01-sl0", datastore="ds1, ds2")
vm("alitest02-sl0", h2, s="stopped")
vm("kafka-a", owner="veri", ram_mb=65536)
vm("web-01", owner="ali", environment="production")
vm("web-02", h2, "Microsoft Windows Server 2019 (64-bit)", owner="ali", environment="production", s="stopped")
vm("eski-c7", os_="CentOS Linux 7 (Core)", ip_addresses="10.0.0.5")
vm("dup-1", ip_addresses="10.0.0.5")
vm("ip-50", ip_addresses="10.0.0.50")
db.commit()
model = {"answer": None, "calls": 0}


def fake(cfg, msgs, schema):
    model["calls"] += 1
    if model["answer"] is None:
        raise LlmError("no answer")
    import json
    return {"text": json.dumps(model["answer"]), "seconds": .1, "tokens_in": 1, "tokens_out": 1, "tps": 1}


svc.complete = fake
P = lambda target="vms", *f, **k: {"target": target, "filters": [{"field": a, "op": b, "value": c} for a, b, c in f], "group_by": "", "sort": "", "desc": False, "days": 0, **k}  # noqa: E731


def ask(q, hist=(), need_model=False, state="done"):
    n = model["calls"]
    done, jid = svc.ask(1, q, list(hist), "tr")
    if jid:
        while svc.job_view(jid, 1)["state"] == "running":
            time.sleep(.02)
        j = svc.job_view(jid, 1)
        assert j["state"] == state, j
        done = j["result"] or j["error"]
    assert (model["calls"] > n) == need_model, (q, "model asked" if model["calls"] > n else "model not asked")
    return done


def got(a):
    i = [c["k"] for c in a["table"]["cols"]].index("name") if a.get("table") else 0
    return sorted(r["c"][i] for r in a["table"]["rows"]) if a.get("table") else []


# the three questions of the first real use
model["answer"] = P("vms", ("env", "is", "test"))
for q in ("test adındaki makineleri getir", "test adındaki sunucuları getir", "adında teste benzer isim geçen sunucuları getir", "test makineleri", "adı test olan sunucular", "TEST ADINDAKİ MAKİNELER"):
    a = ask(q)
    assert got(a) == ["alitest01-sl0", "alitest02-sl0"] and a["chips"][0]["label"].lower() == "ad: test", (q, a["chips"], got(a))
assert ask("test adındaki makineleri getir")["text"] == "Adında “test” geçen 2 sanal makine, 1 tanesi çalışıyor."
assert got(ask("test ortamındaki makineler")) == ["alitest01-sl0", "alitest02-sl0"] and "Ortam alanında “test” yok" in ask("test ortamındaki makineler")["notes"][0]
print("[2] names ok")

assert got(ask("kafka")) == [] and ask("kafka")["text"].startswith("kafka-a") and ask("kafak makineleri", need_model=True)["text"].startswith("kafka-a")
assert ask("ali'nin kapalı makineleri")["text"].startswith("web-02") and ask("hpe sunucular")["target"] == "hosts"
assert ask("8 gb ramlı makineler")["total"] == 7 and ask("centos 7 makineler")["text"].startswith("eski-c7") and ask("windows 2019 olanlar")["text"].startswith("web-02")
assert ask("10.0.0.5")["total"] == 2 and ask("aynı ip'yi kullanan makineler")["groups"]["items"][0]["count"] == 2      # 10.0.0.50 is another address
assert ask("web-01 ile aynı hosttaki makineler")["total"] == 6 and ask("web ile başlayan makineler")["total"] == 2
assert got(ask("Merkez clusterında olmayan makineler")) == ["alitest02-sl0", "web-02"] and got(ask("vms not in Merkez")) == ["alitest02-sl0", "web-02"]
assert ask("web-01 açık mı")["text"].startswith("Evet.") and ask("web-02 açık mı")["text"].startswith("Hayır.")
assert ask("toplam makine ramı ne kadar")["text"].startswith("Toplam RAM") and ask("en çok ramı olan makine")["text"].startswith("En yüksek RAM: kafka-a (64 GB)")
hist = [{"q": "web makineleri", "typed": True, "plan": P("vms", ("name", "is", "web"))}]
assert ask("bunlardan kapalı olanlar", hist)["text"].startswith("web-02") and ask("peki windows olanlar", hist)["text"].startswith("web-02") and ask("kapalı makineler", hist)["total"] == 2
print("[3] lookups ok")

# subject and asked place
for who, name in (("10.0.0.50", "ip-50"), ("ip-50", "ip-50"), ("kafka", "kafka-a")):
    for ask_, want in (("hangi cluster da", "Cluster: Merkez"), ("hangi clusterda", "Cluster: Merkez"), ("hangi platformda", "Platform: vc-1"), ("platformu ne", "Platform: vc-1"), ("hangi hostta", "Host: esx01"), ("nerede", "Cluster: Merkez")):
        t = ask(who + " " + ask_)["text"]
        assert t.startswith(name) and want in t, (who, ask_, t)
assert ask("10.1.1.1 hangi clusterda")["text"].startswith("esx01") and "Cluster: Merkez" in ask("esx01 hangi clusterda")["text"]         # a host's address
assert ask("10.9.9.9 hangi platformda")["text"].startswith("Envanterde 10.9.9.9 adresi yok")
a = ask("web hangi clusterda")
assert "Merkez (1)" in a["text"] and "Yedek (1)" in a["text"] and got(a) == ["web-01", "web-02"], a["text"]
assert ask("web-01 proxmoxta mı")["text"].startswith("Hayır.") and ask("web-01 ubuntu mu")["text"].startswith("Evet.") and ask("web-01 Yedek clusterında mı")["text"].startswith("Hayır.")
assert ask("10.0.0.5 ve 10.0.0.50 hangi makineler")["total"] == 3
# part of an address
for q in ("0.50 hangi clusterda", ".0.50 hangi clusterda", "0.0.50 hangi clusterda", "50 hangi clusterda", "ip'si 50 ile biten makine", "50 ile biten ipler", "0.50 kimin"):
    assert ask(q)["text"].startswith("ip-50"), (q, ask(q)["text"])
assert ask("1.10 hangi platformda")["total"] == 0 and ask("10.0.0 bloğu hangi clusterda")["total"] == 3
assert ask("ubuntu 24.04 makineler")["total"] == 6 and ask("diski 49.90 gb üstü makineler")["total"] == 8                       # versions and sizes stay what they are
assert ask("zorglub hangi clusterda")["total"] == 0 and ask("77.77 hangi platformda")["total"] == 0                              # the model cannot know these
assert ask("5 makine göster")["plan"]["limit"] == 5 and ask("5 makine göster")["total"] == 8
# a name is no typo; what starts alike is offered
a = ask("exchange adı geçen makineleri getir")
assert a["target"] == "vms" and a["total"] == 0 and a["text"] == "Adında “exchange” geçen makine yok."
a = ask("kafein adı geçen makineler")
assert a["next"][0]["label"] == "Adında “kaf” geçenler (1)", a["next"]
print("[4] subjects ok")

# the model may fill a gap, not overrule the question or add to it
model["answer"] = P("hosts", ("status", "is", "running"), ("env", "is", "production"), ("name", "filled", ""), sort="ram")
a = ask("kapalı zorglub makineler", need_model=True)
assert a["target"] == "vms" and [f["value"] for f in a["plan"]["filters"]] == ["stopped"] and a["total"] == 2, a["plan"]
model["answer"] = P("vms", ("status", "is", "suspended"))
assert ask("uyuyakalmış makineler", need_model=True)["plan"]["filters"] == P("vms", ("status", "is", "suspended"))["filters"]
model["answer"] = P("vms")
a = ask("kapalı zorglub makineler", need_model=True)
assert "Dikkate alınmayan: “zorglub”" in a["notes"], a["notes"]                                  # said, not swallowed
a = ask("zorglub makineler", need_model=True)
assert "zorglub" in a["text"] and a["total"] == 0 and a["next"][0]["label"] == "Hepsini göster (8)", a          # not the whole list
model["answer"] = P("none")
assert ask("bugün hava nasıl", need_model=True)["help"] and ask("merhaba")["target"] == "none"
model["answer"] = None                                                                            # model down
a = ask("kapalı zorglub makineler", need_model=True)
assert a["total"] == 2 and "Model yanıt vermedi" in a["notes"][0] and ask("kapalı makineler")["total"] == 2
assert ask("zorglub", need_model=True, state="error") == "no answer"
print("[5] model limits ok")
print("ASSISTANT READ SUITE OK")
