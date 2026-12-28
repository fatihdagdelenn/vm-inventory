"""
Phase 190 suite: "10.0.0.5 sunucusuna bağlan".

VM -> selected in its platform (console when asked for), host / physical device -> iLO, cluster -> its UI. A page opens by
itself only when exactly one thing was named without doubt.

Run:  PYTHONPATH=. python3 tests/test_assistant_connect.py
"""
import os
import sys

os.environ.setdefault("SECRET_KEY", "assistant-connect-test")
sys.path.insert(0, "tests")
from _actor_harness import make_env  # noqa: E402

make_env("_assistant_connect")
from app.database import SessionLocal  # noqa: E402
from app.models import ClusterLink, Host, HostSupplement, PhysicalDevice, Platform, VirtualMachine  # noqa: E402
from app.services import assistant_answer as aa, assistant_connect as con, assistant_plan as ap, assistant_service as svc  # noqa: E402

db = SessionLocal()
vc = Platform(name="vc-1", type="vcenter", host="vc.example.lan", username="u", enabled=True, instance_uuid="uuid-1")
pv = Platform(name="pve-1", type="proxmox", host="pve.example.lan", port=8006, username="u", enabled=True)
db.add_all([vc, pv])
db.commit()
H = lambda p, n, c, ip, **k: Host(platform_id=p.id, name=n, cluster=c, mgmt_ip=ip, status="online", **k)  # noqa: E731
e1, e2, p1 = H(vc, "esx01.lan", "Merkez", "10.0.1.1", cluster_ref="domain-c8", external_id="host-9"), H(vc, "esx02.lan", "Merkez", "10.0.1.2", cluster_ref="domain-c8"), H(pv, "node1", "Lab", "10.0.2.1")
db.add_all([e1, e2, p1])
db.commit()
db.add_all([HostSupplement(host_id=e1.id, ilo_ip="10.0.9.1"), PhysicalDevice(device_type="server", name="esx02", mgmt_ip="10.0.1.2", ilo_ip="10.0.9.2"),
            PhysicalDevice(device_type="server", name="depo-srv", mgmt_ip="10.0.3.3", ilo_ip="10.0.9.3"), PhysicalDevice(device_type="san_switch", name="san-a", mgmt_ip="10.0.3.4"),
            ClusterLink(name="Lab", url="https://lab.example.lan:8006/")])


def vm(p, h, name, ip, **k):
    db.add(VirtualMachine(platform_id=p.id, name=name, host_id=h.id, cluster=h.cluster, ip_addresses=ip, **{"power_state": "running", "guest_os": "Ubuntu 24.04", **k}))


vm(vc, e1, "web-01", "10.0.0.5", external_id="vm-11", vmid="vm-11")
vm(vc, e1, "web-02", "10.0.0.6", external_id="vm-12", vmid="vm-12")
vm(pv, p1, "db 1&x", "10.0.0.7", external_id="node1/105", vmid="105", vm_kind="qemu", power_state="stopped")
vm(pv, p1, "ct-01", "10.0.0.8", external_id="node1/106", vmid="106", vm_kind="lxc")
vm(pv, p1, "yeni-01", "10.0.0.9", external_id="node1/107", vmid="107")
db.commit()

CONSOLE = "https://vc.example.lan/ui/webconsole.html?vmId=vm-11&vmName=web-01&numMksConnections=0&serverGuid=uuid-1&locale=en-US"
MERKEZ = "https://vc.example.lan/ui/app/cluster;nav=h/urn:vmomi:ClusterComputeResource:domain-c8:uuid-1/summary"
PAGE = "https://vc.example.lan/ui/app/vm;nav=h/urn:vmomi:VirtualMachine:vm-11:uuid-1/summary"


def ask(q, hist=(), lang="tr"):
    done, jid = svc.ask(1, q, list(hist), lang)
    assert jid is None, (q, "went to the model")
    return done


for q, url in (
        ("10.0.0.5 sunucusuna bağlan", PAGE), ("10.0.0.5 makinesine bağlan", PAGE), ("10.0.0.5 hostuna bağlan", PAGE), ("10.0.0.5'e bağlan", PAGE), ("0.0.5 e bağlan", PAGE), ("web-01'e bağlanır mısın", PAGE),
        ("WEB-01'E BAĞLAN", PAGE), ("web-01 konsolunu aç", CONSOLE), ("bağlan web-01", PAGE), ("connect to web-01", PAGE), ("open the console of web-01", CONSOLE), ("web-01'in arayüzünü aç", PAGE), ("web-01 ayarlarını aç", PAGE), ("web-01'in ayarlarını göster", PAGE), ("open the settings of web-01", PAGE), ("web-01 konsoluna bağlan", CONSOLE), ("0.0.5 konsol", CONSOLE),
        ("esx01 ayarlarını aç", "https://vc.example.lan/ui/app/host;nav=h/urn:vmomi:HostSystem:host-9:uuid-1/summary"), ("node1 ayarlarını aç", "https://lab.example.lan:8006/#v1:0:=node%2Fnode1:4::::::::"),
        ("10.0.1.1 hostuna bağlan", "https://10.0.9.1"), ("esx01'e bağlan", "https://10.0.9.1"), ("esx01 ilosuna bağlan", "https://10.0.9.1"), ("esx01 arayüzüne git", "https://10.0.1.1/ui/"),
        ("esx02'ye bağlan", "https://10.0.9.2"),                                                      # iLO from its own physical entry
        ("10.0.3.3 sunucusuna bağlan", "https://10.0.9.3"), ("depo-srv'ye bağlan", "https://10.0.9.3"), ("san-a'ya bağlan", "https://10.0.3.4"), ("node1'e bağlan", "https://10.0.2.1:8006/"),
        ("web-01'in hostuna bağlan", "https://10.0.9.1"), ("web-01'in bulunduğu hosta bağlan", "https://10.0.9.1"), ("web-01 ilosuna bağlan", "https://10.0.9.1"),
        ("Merkez clusterına bağlan", MERKEZ), ("10.0.0.5 clusterına bağlan", MERKEZ), ("web-01'in clusterına bağlan", MERKEZ), ("connect to the cluster of web-01", MERKEZ), ("Lab clusterına git", "https://lab.example.lan:8006/"),
        ("vcenter'a bağlan", "https://vc.example.lan/ui/"), ("pve-1'e bağlan", "https://pve.example.lan:8006/"), ("web-01'in vcenterına bağlan", "https://vc.example.lan/ui/")):
    a = ask(q)
    assert a.get("open") == url and a["links"][0]["items"][0]["u"] == url, (q, a.get("open"), a["text"], a["links"], a["notes"], a["plan"])
    assert not any("Dikkate" in n for n in a["notes"]), (q, a["notes"])
assert ask("10.0.0.7'ye bağlan")["open"] == "https://lab.example.lan:8006/#v1:0:=qemu%2F105:4:::::7::"
a = ask("10.0.0.7 konsolunu aç")
assert a["open"] == "https://lab.example.lan:8006/?console=kvm&novnc=1&vmid=105&vmname=db%201%26x&node=node1&resize=off" and "kapalı" in a["notes"][0], a     # the address users can reach
assert "console=lxc" in ask("ct-01 konsolunu aç")["open"]
print("[1] targets ok")

hist = [{"q": "x", "plan": ap.clean({"target": "vms", "filters": [{"field": "name", "op": "is", "value": "=web-01"}]})}]
assert ask("buna bağlan", hist)["open"] == PAGE and ask("bağlan", hist)["open"] == PAGE and ask("konsolunu aç", hist)["open"] == CONSOLE and ask("ayarlarını aç", hist)["open"] == PAGE and ask("clustera bağlan", hist)["open"] == MERKEZ
# not sure: a choice or a button, never a page by itself
a = ask("web'e bağlan")
assert a["total"] == 2 and not a["open"] and [r["name"] for r in a["links"]] == ["web-01", "web-02"], a
a = ask("clustera bağlan")
assert not a["open"] and len(a["links"]) == 2, a
db.add(VirtualMachine(platform_id=vc.id, name="sandbox-06", host_id=e1.id, cluster="Merkez", external_id="vm-20", power_state="running"))
db.commit()
ap._names["t"] = -1e9                                                 # drop the name cache
a = ask("sandbox-07'ye bağlan")
assert not a["open"], a                                              # a corrected name is not opened
a = ask("web-01 zorglub sunucusuna bağlan")
assert not a["open"], a
a = ask("san-a ilosuna bağlan")
assert not a["open"] and a["links"] and "kayıtlı değil" in a["notes"][0], a      # asked for iLO, there is none
a = ask("yeni-01'e bağlan")
assert a["links"][0]["items"][0]["u"] == "https://lab.example.lan:8006/" or a["links"][0]["items"][0]["u"] == "https://pve.example.lan:8006/", a
assert "senkron" in a["notes"][0]
for q in ("10.9.9.9 sunucusuna bağlan", "exchange sunucusuna bağlan", "internete bağlan", "bağlan"):
    a = ask(q)
    assert not a["links"] and not a.get("open"), (q, a)
for q in ("konsola kim bağlandı", "web-01'e nasıl bağlanırım", "web-01'i aç", "web-01'i kapat", "kapalı makineleri göster", "gitlab makineleri", "ayarla", "who connected to the console"):
    assert con.parse(q) is None, q
assert con.ask(db, "bildirim ayarlarını aç", [], lambda tr, en: tr) is None
print("[2] doubt ok")

# a saved chat shows the links again and opens nothing; the plan is checked
p = ask("web-01'e bağlan")["plan"]
b = aa.run(db, p, "tr", "web-01'e bağlan", "viewer")
assert [i["u"] for i in b["links"][0]["items"]] == [PAGE, CONSOLE] and not b["open"]
assert "act" not in ap.clean({"target": "vms", "act": "open:javascript:x"}) and "act" not in ask("bunlardan kapalı olanlar", [{"q": "x", "plan": p}])["plan"]
db.query(PhysicalDevice).filter(PhysicalDevice.name == "san-a").update({"mgmt_ip": "javascript:alert(1)"})
db.commit()
assert not ask("san-a'ya bağlan").get("open")
print("[3] safety ok")
print("ASSISTANT CONNECT SUITE OK")
