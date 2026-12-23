"""
Phase 180 suite: the topology answer holds only relations that exist.

- no invented host-to-host links; hosts, VMs, datastores and networks refer to
  each other by id and every reference resolves;
- hidden clusters (incl. "no cluster") are left out with their VMs and stores;
- a local store name repeated on every node belongs to the VM's own host;
- stores without a mount list learn their hosts from the VMs;
- VLAN names come from the network inventory, a bridge name stands in without VLAN.

Run:  PYTHONPATH=. python3 tests/test_topology.py
"""
import os
import sys

from cryptography.fernet import Fernet

os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
os.environ["SECRET_KEY"] = "topology-test"
sys.path.insert(0, "tests")
from _actor_harness import make_env  # noqa: E402

db, ss = make_env("_topology")
from app.api.clusters import NONE_SENTINEL  # noqa: E402
from app.api.topology import topology  # noqa: E402
from app.models import (Platform, Host, VirtualMachine, Datastore, Network,  # noqa: E402
                        ClusterSetting, HostSupplement)

p = Platform(name="pve", type="proxmox", host="10.0.0.1", username="u", last_sync_status="success")
db.add(p)
db.flush()


def host(name, cluster, **k):
    h = Host(platform_id=p.id, name=name, cluster=cluster, status="online", mgmt_ip=k.pop("ip", None), **k)
    db.add(h)
    db.flush()
    return h


def vm(name, h, **k):
    v = VirtualMachine(platform_id=p.id, host_id=h.id if h else None, name=name, external_id=name,
                       power_state=k.pop("power", "running"), **k)
    db.add(v)
    db.flush()
    return v


a = host("n1", "Lab", ip="10.0.0.11", ram_total_mb=1000, ram_used_mb=250, cpu_usage_pct=12.6)
b = host("n2", "Lab")
old = host("old1", "Old")
solo = host("solo", None)
db.add(HostSupplement(host_id=a.id, brand="Dell", model="R750", web_url="https://ui.example.lan/"))
db.add_all([
    Datastore(platform_id=p.id, name="local", node="n1", shared=False, host_names="n1", capacity_gb=100, used_gb=95),
    Datastore(platform_id=p.id, name="local", node="n2", shared=False, host_names="n2", capacity_gb=100, used_gb=5),
    Datastore(platform_id=p.id, name="ceph", shared=True, host_names="n1,n2,old1", capacity_gb=0, used_gb=0),
    Datastore(platform_id=p.id, name="legacy", shared=True, capacity_gb=10, used_gb=1),       # no mount list
    Datastore(platform_id=p.id, name="only-old", shared=True, host_names="old1"),
    Network(platform_id=p.id, name="vmbr0.20", vlan="20", kind="bridge", host_name="n1"),
    Network(platform_id=p.id, name="eno1", kind="pnic", host_name="n1", link_speed="25 Gb/s"),
])
v1 = vm("v1", a, datastore="local, ceph", vlans="20,20", networks="vmbr0", ram_mb=100, ram_usage_mb=130,
        ip_addresses="10.1.1.5, fe80::1")
v2 = vm("v2", b, datastore="local,legacy,gone", networks="vmbr1", ip_manual="10.9.9.9", power="stopped",
        ram_mb=100, ram_usage_mb=50)
vm("v3", old, datastore="only-old")
vm("tmpl", a, is_template=True)
vm("orphan", None)
v4 = vm("v4", solo)
db.commit()


def get():
    m = topology(db=db, user=None)
    hs, ds, ns = ({x["id"] for x in m[k]} for k in ("hosts", "datastores", "networks"))
    for v in m["vms"]:                                           # every reference resolves
        assert v["h"] in hs and set(v["ds"]) <= ds and set(v["nt"]) <= ns, v
    for d in m["datastores"]:
        assert d["hosts"] and set(d["hosts"]) <= hs, d
    return m, {v["n"]: v for v in m["vms"]}, {(d["name"], tuple(d["hosts"])): d for d in m["datastores"]}


m, vs, ds = get()
assert "edges" not in m and set(vs) == {"v1", "v2", "v3", "v4"}                 # no template, no orphan
h1 = next(h for h in m["hosts"] if h["name"] == "n1")
assert (h1["cpu"], h1["ram"], h1["hw"], h1["url"]) == (13, 25, "Dell R750", "https://ui.example.lan/"), h1
assert h1["nics"] == [{"name": "eno1", "speed": "25 Gb/s"}]
print("[1] hosts, NICs, references ok")

assert vs["v1"]["ds"] == [ds[("local", (a.id,))]["id"], ds[("ceph", (a.id, b.id, old.id))]["id"]]
assert vs["v2"]["ds"] == [ds[("local", (b.id,))]["id"], ds[("legacy", (b.id,))]["id"]]      # learned, unknown name dropped
assert ds[("ceph", (a.id, b.id, old.id))]["pct"] is None                       # no division by zero
print("[2] datastore relations ok")

nets = {n["id"]: n for n in m["networks"]}
assert [nets[i]["vlan"] for i in vs["v1"]["nt"]] == ["20"] and nets[vs["v1"]["nt"][0]]["names"] == ["vmbr0.20"]
assert [nets[i]["names"] for i in vs["v2"]["nt"]] == [["vmbr1"]]
assert vs["v1"]["ip"] == "10.1.1.5" and vs["v2"]["ip"] == "10.9.9.9"
assert vs["v1"]["ru"] == 100 and vs["v2"]["ru"] is None                        # capped; a stopped VM has no usage
print("[3] networks, IPs, usage ok")

db.add_all([ClusterSetting(name="Old", visible=False), ClusterSetting(name=NONE_SENTINEL, visible=False)])
db.commit()
m, vs, ds = get()
assert set(vs) == {"v1", "v2"} and {h["name"] for h in m["hosts"]} == {"n1", "n2"}
assert ("ceph", (a.id, b.id)) in ds and not any(k[0] == "only-old" for k in ds)
print("[4] hidden clusters ok")
print("TOPOLOGY SUITE OK")
