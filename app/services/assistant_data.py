"""Assistant (phase 185): everything the assistant can look at.

One SOURCE per subject. A source loads plain records (dicts); filtering,
sorting, grouping, columns and totals work the same way for all of them, so a
new subject only needs a loader. Counts and hidden clusters follow the pages:
a hidden cluster is left out unless the question names a cluster.
"""
from collections import defaultdict
from datetime import datetime, timedelta

from sqlalchemy import func

from ..core.host_hw import effective_hw, supplements_by_host
from ..core.timezone import to_iso
from ..core.weblinks import address_url, host_ui_url
from ..models import (AuditLog, Backup, CapacitySnapshot, ChangeHistory, Datastore, Host, Network, Platform, Snapshot,
                      Tag, VirtualMachine, VmUsageDaily, vm_tags)
from .notify_events import Filter, _value

# key -> (Turkish label, English label, kind). kind tells the page how to show it.
COLS = {
    "name": ("Ad", "Name", "name"), "ip": ("IP", "IP", "text"), "mac": ("MAC", "MAC", "text"), "dns": ("DNS", "DNS", "text"),
    "os": ("İşletim sistemi", "Operating system", "text"), "kernel": ("Çekirdek", "Kernel", "text"), "arch": ("Mimari", "Architecture", "text"),
    "cluster": ("Cluster", "Cluster", "text"), "host": ("Host", "Host", "text"), "platform": ("Platform", "Platform", "text"),
    "type": ("Tür", "Type", "text"), "datastore": ("Datastore", "Datastore", "text"), "vlan": ("VLAN", "VLAN", "text"),
    "network": ("Ağ", "Network", "text"), "pool": ("Pool", "Pool", "text"), "folder": ("Klasör", "Folder", "text"),
    "owner": ("Sahip", "Owner", "text"), "tag": ("Etiket", "Tag", "text"), "env": ("Ortam", "Environment", "text"),
    "notes": ("Not", "Notes", "text"), "status": ("Durum", "State", "state"), "agent": ("Agent / Tools", "Agent / Tools", "state"),
    "support": ("OS desteği", "OS support", "state"), "support_until": ("Destek bitişi", "Support ends", "date"),
    "vuln": ("Açık zafiyet", "Open vulnerability", "yesno"), "kev": ("İstismar edilen", "Exploited", "yesno"), "cve": ("CVE", "CVE", "text"),
    "open_cves": ("Düzeltilebilir CVE", "Fixable CVEs", "num"), "cpu": ("vCPU", "vCPU", "num"), "ram": ("RAM", "RAM", "gb"),
    "disk": ("Disk", "Disk", "gb"), "cpu_usage": ("CPU kullanımı", "CPU usage", "pct"), "ram_usage": ("RAM kullanımı", "RAM usage", "pct"),
    "disk_usage": ("Disk doluluğu", "Disk usage", "pct"), "ram_free": ("Boş RAM", "Free RAM", "gb"), "disk_free": ("Boş alan", "Free space", "gb"),
    "uptime": ("Çalışma süresi", "Uptime", "days"), "age": ("Yaş", "Age", "days"), "date": ("Tarih", "Date", "date"),
    "vm_count": ("VM", "VMs", "num"), "host_count": ("Host", "Hosts", "num"), "vcpu_ratio": ("vCPU / çekirdek", "vCPU per core", "num"),
    "hardware": ("Donanım", "Hardware", "text"), "cpu_model": ("İşlemci", "CPU model", "text"), "location": ("Konum", "Location", "text"),
    "serial": ("Seri no", "Serial no", "text"), "ilo_ip": ("iLO / iDRAC IP", "iLO / iDRAC IP", "text"), "role": ("Rol", "Role", "text"),
    "brand": ("Marka", "Brand", "text"), "model": ("Model", "Model", "text"), "storage": ("Depo", "Storage", "text"),
    "shared": ("Paylaşımlı", "Shared", "yesno"), "kind": ("Çeşit", "Kind", "text"), "switch": ("Switch", "Switch", "text"),
    "subnet": ("Alt ağ", "Subnet", "text"), "speed": ("Hız", "Speed", "text"), "snapshot": ("Snapshot", "Snapshot", "text"),
    "protected": ("Korumalı", "Protected", "yesno"), "change": ("Olay", "Event", "text"), "user": ("Kim", "Who", "text"),
    "detail": ("Ayrıntı", "Detail", "text"), "severity": ("Önem", "Severity", "state"), "score": ("Puan", "Score", "num"),
    "fixable": ("Düzeltilebilir VM", "Fixable VMs", "num"), "n1": ("N+1", "N+1", "yesno"), "error": ("Hata", "Error", "text"),
    "reason": ("Neden", "Why", "text"), "class": ("Sınıf", "Class", "text"), "vmid": ("VM ID", "VM ID", "text"),
}


def _days(dt, now):
    return max(0, (now - dt).days) if dt else None


def _pct(a, b):
    return round(100 * float(a) / float(b), 1) if a is not None and b else None


def _gb(mb):
    return round(mb / 1024, 1) if mb else None


def _join(*parts):
    return ", ".join(dict.fromkeys(p.strip() for x in parts for p in (x or "").split(",") if p.strip()))


class Ctx:
    """What a loader may need: session, cluster rule, language, role."""

    def __init__(self, db, L, any_cluster=False, days=0, role="viewer"):
        self.db, self.L, self.any, self.days, self.role = db, L, any_cluster, days, role
        self.now, self.flt = datetime.utcnow(), Filter(db)
        self.platforms = {p.id: p for p in db.query(Platform).all()}

    def ok(self, cluster):
        return self.any or self.flt.cluster_ok(cluster)


def vms(c, query=None):
    """`query`: a VirtualMachine query already narrowed by the search engine."""
    from ..api.vms import _agent_state
    V, db = VirtualMachine, c.db
    q = (query if query is not None else db.query(V)).filter(V.is_template == False)  # noqa: E712
    tags = defaultdict(list)
    for vid, name in db.query(vm_tags.c.vm_id, Tag.name).join(Tag, Tag.id == vm_tags.c.tag_id):
        tags[vid].append(name)
    hosts = dict(db.query(Host.id, Host.name).all())
    snaps = {i: str(n) for i, n in db.query(Snapshot.vm_id, func.count(Snapshot.id)).group_by(Snapshot.vm_id) if i}
    rows = q.with_entities(
        V.id, V.vmid, V.name, V.ip_addresses, V.ip_manual, V.mac_addresses, V.dns_servers, V.guest_os, V.support_os, V.kernel, V.arch,
        V.cluster, V.host_id, V.platform_id, V.datastore, V.vlans, V.networks, V.pool, V.folder, V.owner, V.platform_tags, V.environment,
        V.notes, V.guest_notes, V.power_state, V.tools_status, V.tools_version, V.support_status, V.support_until, V.vuln_open, V.vuln_kev,
        V.vuln_top, V.vuln_status, V.cpu_count, V.ram_mb, V.disk_total_gb, V.disk_used_gb, V.cpu_usage_pct, V.ram_usage_mb, V.last_boot,
        V.created_date, V.first_seen, V.vm_kind).order_by(func.lower(V.name)).all()
    out = []
    for v in rows:
        if query is None and not c.ok(v.cluster):
            continue
        p, on = c.platforms.get(v.platform_id), v.power_state == "running"
        out.append({
            "id": v.id, "vmid": v.vmid or "", "name": v.name or "", "ip": v.ip_addresses or v.ip_manual or "", "mac": v.mac_addresses or "",
            "dns": v.dns_servers or "", "os": v.guest_os or "", "os_name": v.support_os or v.guest_os or "", "kernel": v.kernel or "",
            "arch": v.arch or "", "cluster": v.cluster or "", "host": hosts.get(v.host_id, ""), "platform": p.name if p else "",
            "type": p.type if p else "", "datastore": v.datastore or "", "vlan": v.vlans or "", "network": v.networks or "", "pool": v.pool or "",
            "folder": v.folder or "", "owner": v.owner or "", "tag": _join(",".join(tags.get(v.id, ())), v.platform_tags), "env": v.environment or "",
            "notes": " · ".join(x for x in (v.notes, v.guest_notes) if x), "status": v.power_state or "unknown",
            "agent": _agent_state(v.tools_status, p.type if p else ""), "tools_version": v.tools_version or "",
            "support": v.support_status or "unknown", "support_until": to_iso_date(v.support_until), "vuln": "yes" if v.vuln_open else "no",
            "kev": "yes" if v.vuln_kev else "no", "kev_count": v.vuln_kev or 0, "cve": v.vuln_top or "", "vuln_status": v.vuln_status or "",
            "open_cves": v.vuln_open or 0, "cpu": v.cpu_count, "ram": _gb(v.ram_mb), "disk": round(v.disk_total_gb, 1) if v.disk_total_gb else None,
            "cpu_usage": round(v.cpu_usage_pct, 1) if on and v.cpu_usage_pct is not None else None,
            "ram_usage": min(100.0, _pct(v.ram_usage_mb, v.ram_mb) or 0) if on and v.ram_usage_mb is not None and v.ram_mb else None,
            "disk_usage": _pct(v.disk_used_gb, v.disk_total_gb) if v.disk_used_gb else None,
            "uptime": _days(v.last_boot, c.now) if on else None, "age": _days(v.created_date or v.first_seen, c.now),
            "date": to_iso(v.created_date or v.first_seen), "_boot": to_iso(v.last_boot) if on else None, "kind": {"lxc": "LXC", "qemu": "VM"}.get(v.vm_kind or "", ""), "snapshot": snaps.get(v.id, "")})
    return out


def to_iso_date(d):
    return d.isoformat() if d else None


def _vm_stats(c):
    """host id -> (VMs, running, vCPU, RAM MB) and cluster totals share this."""
    V, out = VirtualMachine, {}
    for hid, st, n, cpu, ram in c.db.query(V.host_id, V.power_state, func.count(V.id), func.sum(V.cpu_count), func.sum(V.ram_mb)) \
            .filter(V.is_template == False).group_by(V.host_id, V.power_state):  # noqa: E712
        s = out.setdefault(hid, [0, 0, 0, 0])
        s[0] += n
        if st == "running":
            s[1] += n
            s[2] += int(cpu or 0)
            s[3] += int(ram or 0)
    return out


def hosts(c):
    st, sups, out = _vm_stats(c), supplements_by_host(c.db), []
    for h in c.db.query(Host).order_by(func.lower(Host.name)):
        if not c.ok(h.cluster):
            continue
        p, sup, s = c.platforms.get(h.platform_id), sups.get(h.id), st.get(h.id, (0, 0, 0, 0))
        out.append({
            "id": h.id, "name": h.name or "", "ip": h.mgmt_ip or "", "cluster": h.cluster or "", "platform": p.name if p else "",
            "type": p.type if p else "", "status": h.status or "", "os": h.os_version or "", "cpu": h.cpu_cores, "cpu_model": h.cpu_model or "",
            "ram": _gb(h.ram_total_mb), "ram_free": _gb(max(0, (h.ram_total_mb or 0) - (h.ram_used_mb or 0))) or 0.0,
            "cpu_usage": round(h.cpu_usage_pct, 1) if h.cpu_usage_pct is not None else None, "ram_usage": _pct(h.ram_used_mb, h.ram_total_mb),
            "disk": h.disk_total_gb, "disk_usage": _pct(h.disk_used_gb, h.disk_total_gb), "vm_count": s[0], "running": s[1],
            "vcpu_ratio": round(s[2] / h.cpu_cores, 1) if h.cpu_cores else None, "uptime": _days(h.last_boot, c.now), "hardware": effective_hw(h, sup)["text"],
            "location": (sup.location if sup else "") or "", "serial": (sup.serial_no if sup else "") or "", "ilo_ip": (sup.ilo_ip if sup else "") or "",
            "notes": (sup.notes if sup else "") or "", "_ui": host_ui_url(h, sup.web_url if sup else None), "_bmc": address_url(sup.ilo_ip if sup else None), "_ram": h.ram_total_mb or 0, "_used": h.ram_used_mb or 0, "_vcpu": s[2], "_vram": s[3]})
    return out


def clusters(c):
    groups, out = {}, []
    for h in hosts(c):
        if h["cluster"]:
            groups.setdefault((h["cluster"], h["platform"], h["type"]), []).append(h)
    for (name, plat, typ), hs in sorted(groups.items(), key=lambda x: x[0][0].lower()):
        on = [h for h in hs if h["status"] == "online"]
        ram, used, cores = sum(h["_ram"] for h in on), sum(h["_used"] for h in on), sum(h["cpu"] or 0 for h in on)
        load = [h for h in on if h["cpu_usage"] is not None]
        lc = sum(h["cpu"] or 0 for h in load)
        spare = ram - max((h["_ram"] for h in on), default=0) - used if len(on) > 1 else None
        out.append({
            "name": name, "cluster": name, "platform": plat, "type": typ, "host_count": len(hs), "status": "online" if len(on) == len(hs) else "degraded",
            "vm_count": sum(h["vm_count"] for h in hs), "running": sum(h["running"] for h in hs), "cpu": cores, "ram": _gb(ram), "ram_free": _gb(max(0, ram - used)) or 0.0,
            "ram_usage": _pct(used, ram), "cpu_usage": round(sum(h["cpu_usage"] * (h["cpu"] or 0) for h in load) / lc, 1) if lc else None,
            "vcpu_ratio": round(sum(h["_vcpu"] for h in on) / cores, 1) if cores else None, "n1": "" if spare is None else "yes" if spare >= 0 else "no",
            "_spare": None if spare is None else round(spare / 1024, 1), "_vram": _gb(sum(h["_vram"] for h in on))})
    return out


def datastores(c):
    out, where = [], {n: cl or "" for n, cl in c.db.query(Host.name, Host.cluster)}
    for d in c.db.query(Datastore).order_by(func.lower(Datastore.name)):
        p = c.platforms.get(d.platform_id)
        out.append({
            "id": d.id, "name": d.name or "", "platform": p.name if p else "", "type": p.type if p else "", "kind": d.type or "", "status": d.status or "",
            "shared": "yes" if d.shared else "no", "host": _join(d.host_names, d.node), "cluster": _join(*sorted({where.get(h.strip(), "") for h in f"{d.host_names or ''},{d.node or ''}".split(",")})), "host_count": d.host_count or 0, "disk": d.capacity_gb,
            "disk_free": round((d.capacity_gb or 0) - (d.used_gb or 0), 1), "disk_usage": _pct(d.used_gb or 0, d.capacity_gb), "vm_count": d.vm_count or 0})
    return out


def networks(c):
    db, use = c.db, defaultdict(int)
    for pid, nets in db.query(VirtualMachine.platform_id, VirtualMachine.networks).filter(VirtualMachine.is_template == False):  # noqa: E712
        for n in {x.strip() for x in (nets or "").split(",") if x.strip()}:
            use[(pid, n)] += 1
    hc, out = {(h.platform_id, h.name): h.cluster or "" for h in db.query(Host.platform_id, Host.name, Host.cluster)}, {}
    for n in db.query(Network).order_by(Network.vlan, func.lower(Network.name)):
        cl = hc.get((n.platform_id, n.host_name), "")
        if n.host_name and not c.ok(cl):
            continue
        # the same port group / bridge exists on every host: one record, hosts joined
        key = (n.platform_id, n.name, n.vlan, n.kind, n.host_name if n.kind == "pnic" else "")
        r = out.get(key)
        if not r:
            p = c.platforms.get(n.platform_id)
            r = out[key] = {"name": n.name or "", "vlan": n.vlan or "", "switch": n.vswitch or "", "subnet": n.subnet or "", "kind": n.kind or "portgroup",
                            "mac": n.mac or "", "speed": n.link_speed or "", "platform": p.name if p else "", "type": p.type if p else "",
                            "vm_count": use.get((n.platform_id, n.name), 0), "host": "", "cluster": ""}
        r["host"], r["cluster"] = _join(r["host"], n.host_name), _join(r["cluster"], cl)
    return list(out.values())


def snapshots(c):
    V, S, out = VirtualMachine, Snapshot, []
    for s, cl, vid, owner in c.db.query(S, V.cluster, V.id, V.owner).outerjoin(V, S.vm_id == V.id).order_by(S.created_at):
        if c.ok(cl):
            p = c.platforms.get(s.platform_id)
            out.append({"id": vid, "name": s.vm_name or "", "snapshot": s.name or "", "age": _days(s.created_at, c.now), "date": to_iso(s.created_at), "disk": s.size_gb,
                        "cluster": cl or "", "owner": owner or "", "platform": p.name if p else "", "type": p.type if p else "", "notes": s.description or ""})
    return out


def backups(c):
    V, B, out = VirtualMachine, Backup, []
    for b, cl, vid in c.db.query(B, V.cluster, V.id).outerjoin(V, B.vm_id == V.id).order_by(B.created_at.desc()):
        if c.ok(cl):
            p = c.platforms.get(b.platform_id)
            out.append({"id": vid, "name": b.vm_name or b.vmid or "", "vmid": b.vmid or "", "storage": b.storage or "", "kind": b.source or b.fmt or "", "age": _days(b.created_at, c.now),
                        "date": to_iso(b.created_at), "disk": b.size_gb, "protected": "yes" if b.protected else "no", "notes": b.notes or "", "cluster": cl or "",
                        "platform": p.name if p else "", "type": p.type if p else ""})
    return out


def missing_backup(c):
    """Running VMs without a backup in the last `days` days. Platforms that list
    no backup at all are skipped (vCenter; a token without permission)."""
    last = {(pid, str(vmid)): dt for pid, vmid, dt in c.db.query(Backup.platform_id, Backup.vmid, func.max(Backup.created_at))
            .group_by(Backup.platform_id, Backup.vmid)}
    seen, cut = {pid for pid, _ in last}, c.now - timedelta(days=c.days or 3)
    names = {p.name for p in c.platforms.values() if p.id in seen}
    ids = {p.name: p.id for p in c.platforms.values()}
    out = []
    for v in vms(c):
        dt = last.get((ids.get(v["platform"]), str(v["vmid"])))
        if v["platform"] in names and v["status"] == "running" and not (dt and dt >= cut) and (v["age"] is None or v["age"] >= (c.days or 3)):
            out.append({**v, "date": to_iso(dt), "age": _days(dt, c.now)})
    return out


KINDS = {"created": ("oluşturuldu", "created"), "deleted": ("silindi", "deleted"), "migrated": ("taşındı", "moved"), "stopped": ("durdu", "stopped"),
         "started": ("başladı", "started"), "resources": ("kaynağı değişti", "resized"), "ip": ("IP'si değişti", "IP changed"), "console": ("konsol açıldı", "console opened"),
         "other": ("değişti", "changed")}


def _kind(r):
    if r.change_type in ("created", "deleted", "migrated"):
        return r.change_type
    if r.category == "console":
        return "console"
    if r.field == "power_state":
        return {"stopped": "stopped", "running": "started"}.get(r.new_value, "other")
    if r.field in ("cpu_count", "ram_mb", "disk_total_gb"):
        return "resources"
    return "ip" if r.field == "ip_addresses" else "other"


def changes(c):
    C, out = ChangeHistory, []
    q = c.db.query(C).filter(C.changed_at >= c.now - timedelta(days=c.days or 7)).order_by(C.changed_at.desc())
    label = {"cpu_count": "CPU", "ram_mb": "RAM", "disk_total_gb": "Disk"}
    for r in q.limit(20000):
        if not c.ok(r.cluster) or r.entity_type not in ("vm", "host", "datastore", "network"):
            continue
        k = _kind(r)
        d = c.L(*KINDS[k])
        if k == "resources":
            d = f"{label[r.field]}: {_value(r.field, r.old_value)} → {_value(r.field, r.new_value)}"
        elif k in ("migrated", "ip", "other") and (r.old_value or r.new_value):
            d = (f"{r.field}: " if k == "other" and r.field else "IP: " if k == "ip" else "") + f"{(r.old_value or '—')[:80]} → {(r.new_value or '—')[:80]}"
        p = c.platforms.get(r.platform_id)
        out.append({"name": r.entity_name or "", "kind": r.entity_type, "change": k, "detail": d, "user": r.actor or "", "date": to_iso(r.changed_at), "cluster": r.cluster or "",
                    "host": r.host or "", "platform": p.name if p else "", "type": r.platform_type or ""})
    return out


def physical(c):
    from ..api.physical import list_devices
    kinds = {"server": ("Sunucu", "Server"), "storage": ("Depolama", "Storage"), "san_switch": ("SAN switch", "SAN switch"), "backup": ("Yedekleme", "Backup")}
    return [{"name": d["name"] or "", "kind": c.L(*kinds.get(d["device_type"], (d["device_type"],) * 2)), "status": d.get("status") or "", "role": d.get("role") or "",
             "location": d.get("location") or "", "ip": d.get("mgmt_ip") or "", "ilo_ip": d.get("ilo_ip") or "", "brand": d.get("brand") or "", "model": d.get("model") or "",
             "serial": d.get("serial_no") or "", "cpu_model": d.get("cpu") or "", "ram": d.get("ram_gb"), "os": d.get("os") or "", "notes": d.get("notes") or "", "_ui": d.get("ui_url") or "", "_bmc": d.get("ilo_url") or ""}
            for d in list_devices(q="", device_type="", status="", location="", role="", include_hosts=1, db=c.db, user=None)["items"]]


def platforms(c):
    db = c.db
    hc = dict(db.query(Host.platform_id, func.count(Host.id)).group_by(Host.platform_id).all())
    vc = dict(db.query(VirtualMachine.platform_id, func.count(VirtualMachine.id)).filter(VirtualMachine.is_template == False)  # noqa: E712
              .group_by(VirtualMachine.platform_id).all())
    return [{"name": p.name, "platform": p.name, "type": p.type or "", "status": p.last_sync_status or "", "date": to_iso(p.last_sync),
             "error": (p.last_sync_error or "")[:160] if p.last_sync_status == "error" else "", "location": p.location or "", "env": p.environment or "",
             "host_count": hc.get(p.id, 0), "vm_count": vc.get(p.id, 0)} for p in sorted(c.platforms.values(), key=lambda p: p.name.lower())]


def idle(c):
    from ..api.dashboard import insights
    r = insights(no_local=0, db=c.db, user=None, all_idle=1)
    ids = {v["name"]: v for v in vms(c)}
    c.basis = r["zombie_basis"]
    return [{"id": ids.get(z["name"], {}).get("id"), "name": z["name"], "host": z["host"], "cluster": ids.get(z["name"], {}).get("cluster", ""),
             "owner": ids.get(z["name"], {}).get("owner", ""), "cpu": z["vcpu"], "ram": z["ram_gb"], "disk": z["disk_gb"], "score": z["score"],
             "class": c.L(z["klass"], {"zombie": "Idle for certain"}.get(z["klass_code"], "Probably idle")), "reason": "; ".join(z["reasons"][:2])}
            for z in r["zombies"]]


def audit(c):
    names = {"login": ("giriş", "sign-in"), "login_failed": ("başarısız giriş", "failed sign-in"), "logout": ("çıkış", "sign-out")}
    q = c.db.query(AuditLog).filter(AuditLog.timestamp >= c.now - timedelta(days=c.days or 7)).order_by(AuditLog.timestamp.desc())
    return [{"name": a.username or "—", "user": a.username or "—", "change": c.L(*names[a.action]) if a.action in names else a.action or "", "detail": (a.target or "") if a.action not in names else (a.detail or "")[:120],
             "ip": a.ip_address or "", "date": to_iso(a.timestamp)} for a in q.limit(5000)]


# target -> loader, nouns (tr, en), page, columns always shown, default sort
SOURCES = {
    "vms": (vms, "sanal makine", "virtual machines", "/vms", ("name", "ip", "os", "cluster", "cpu", "ram"), ("name", False)),
    "hosts": (hosts, "host", "hosts", "/hosts", ("name", "cluster", "status", "vm_count", "cpu_usage", "ram_usage"), ("name", False)),
    "clusters": (clusters, "cluster", "clusters", "/topology", ("name", "platform", "host_count", "vm_count", "cpu_usage", "ram_usage", "ram_free", "n1"), ("name", False)),
    "datastores": (datastores, "datastore", "datastores", "/datastores", ("name", "platform", "kind", "disk", "disk_free", "disk_usage"), ("name", False)),
    "networks": (networks, "ağ", "networks", "/networks", ("name", "vlan", "kind", "switch", "platform", "vm_count"), ("vm_count", True)),
    "snapshots": (snapshots, "snapshot", "snapshots", "/snapshots", ("name", "snapshot", "age", "date", "cluster"), ("age", True)),
    "backups": (backups, "yedek", "backups", "/backups", ("name", "date", "age", "storage", "disk", "cluster"), ("age", False)),
    "missing_backup": (missing_backup, "makine", "machines", "/backups", ("name", "cluster", "host", "owner", "date"), ("name", False)),
    "changes": (changes, "kayıt", "records", "/history", ("name", "detail", "user", "date", "cluster"), ("date", True)),
    "physical": (physical, "fiziksel cihaz", "physical devices", "/physical", ("name", "kind", "location", "brand", "model", "ip"), ("name", False)),
    "platforms": (platforms, "platform", "platforms", "/platforms", ("name", "type", "status", "date", "host_count", "vm_count"), ("name", False)),
    "idle": (idle, "boşta görünen makine", "machines that look idle", "/", ("name", "cluster", "cpu", "ram", "disk", "class", "reason"), ("score", True)),
    "audit": (audit, "uygulama kaydı", "application records", "/settings", ("user", "change", "detail", "ip", "date"), ("date", True)),
}


# ---------- pieces of single-object answers ----------
def usage_series(db, vm_id: int, days: int = 30):
    rows = db.query(VmUsageDaily.day, VmUsageDaily.cpu_avg, VmUsageDaily.ram_avg_mb).filter(
        VmUsageDaily.vm_id == vm_id, VmUsageDaily.day >= (datetime.utcnow() - timedelta(days=days)).date()).order_by(VmUsageDaily.day).all()
    return [(d.isoformat(), float(c) if c is not None else None, float(r) if r is not None else None) for d, c, r in rows]


def capacity_series(db, days: int = 90):
    S = CapacitySnapshot
    return [(s.snap_date.isoformat(), _pct(s.datastore_used_gb, s.datastore_capacity_gb), _pct(s.used_ram_mb, s.host_ram_mb), s.used_cpu_pct)
            for s in db.query(S).filter(S.snap_date >= (datetime.utcnow() - timedelta(days=days)).date()).order_by(S.snap_date)]


def vm_extras(db, vm_id: int):
    """Snapshots, last backup and the latest changes of one VM."""
    v = db.query(VirtualMachine).filter_by(id=vm_id).first()
    snaps = db.query(Snapshot).filter(Snapshot.vm_id == vm_id).order_by(Snapshot.created_at.desc()).all()
    backup = db.query(Backup).filter(Backup.platform_id == v.platform_id, Backup.vmid == str(v.vmid)).order_by(Backup.created_at.desc()).first() if v.vmid else None
    lists = bool(db.query(Backup.id).filter(Backup.platform_id == v.platform_id).first())
    log = db.query(ChangeHistory).filter(ChangeHistory.entity_type == "vm", ChangeHistory.entity_name == v.name, ChangeHistory.platform_id == v.platform_id) \
        .order_by(ChangeHistory.changed_at.desc()).limit(200).all()
    return snaps, backup, lists, log
