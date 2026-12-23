"""What can be notified (phase 179).

Three kinds of event:
- state    a condition that holds or not (datastore above 85%). Evaluated every
           minute from the local database; reported when it starts, repeated
           if asked, closed when it ends.
- history  something that happened (VM deleted), read from change_history.
- daily    one summary a day.

Everything is read from the inventory's own tables - no extra load on
vCenter / Proxmox. Objects of hidden clusters are left out unless the rule
names their cluster.
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from fnmatch import fnmatch
from typing import Callable

from sqlalchemy import func

from ..core.timezone import now_local
from ..models import (AuditLog, Backup, ChangeHistory, Datastore, Host, NotifyAlert, NotifyRule,
                      Platform, Snapshot, VirtualMachine)

SEVERITIES = ("info", "warning", "critical")


@dataclass
class Item:
    text: str
    path: str = ""
    severity: str = "warning"
    hold: bool = False            # keeps an open alert open, never opens a new one


@dataclass
class Event:
    key: str
    kind: str                     # state | history | daily
    title: tuple                  # (tr, en)
    run: Callable                 # state: (db, params, flt, L) -> {key: Item}
    params: dict = field(default_factory=dict)      # name -> (default, min, max); bool default = switch
    repeat: int = 0               # suggested repeat_hours
    resolves: bool = True
    clustered: bool = True        # cluster filter applies
    path: str = "/"               # page of the "+N more" link


class Filter:
    """Cluster + name filter of a rule."""

    def __init__(self, db, clusters: str = "", exclude: str = ""):
        from ..api.clusters import NONE_SENTINEL, hidden_cluster_names
        self.only = {c.strip().lower() for c in (clusters or "").split(",") if c.strip()}
        self.exclude = [p.strip().lower() for p in (exclude or "").split(",") if p.strip()]
        hidden = hidden_cluster_names(db)
        self.hidden = {h.lower() for h in hidden if h != NONE_SENTINEL}
        self.hide_none = NONE_SENTINEL in hidden

    def cluster_ok(self, cluster) -> bool:
        c = (cluster or "").strip().lower()
        if self.only:
            return c in self.only
        return not (c in self.hidden or (not c and self.hide_none))

    def name_ok(self, name) -> bool:
        n = (name or "").lower()
        return not any(fnmatch(n, p) for p in self.exclude)

    def __call__(self, name, cluster) -> bool:
        return self.cluster_ok(cluster) and self.name_ok(name)


def _vm_key(vm) -> str:
    # vmid, not the row id: a Proxmox migration creates a new row
    return f"vm:{vm.platform_id}:{vm.vmid or vm.external_id}"


def _vm_path(vm) -> str:
    return f"/vms?focus={vm.id}"


def _where(cluster) -> str:
    return f" ({cluster})" if cluster else ""


def _age(dt, L) -> str:
    mins = max(0, int((datetime.utcnow() - dt).total_seconds() // 60))
    if mins < 120:
        return f"{mins} " + L("dakika", "minutes")
    if mins < 2880:
        return f"{mins // 60} " + L("saat", "hours")
    return f"{mins // 1440} " + L("gün", "days")


def _vms(db):
    return db.query(VirtualMachine).filter(VirtualMachine.is_template == False)  # noqa: E712


# ---------- state events ----------
def sync_failed(db, p, flt, L):
    out = {}
    cut = datetime.utcnow() - timedelta(minutes=p["minutes"])
    for pl in db.query(Platform).filter(Platform.enabled == True):  # noqa: E712
        since = pl.last_sync or pl.created_at
        if not flt.name_ok(pl.name) or not since or since > cut:
            continue
        if pl.last_sync_status not in ("error", "running"):
            continue
        reason = " ".join((pl.last_sync_error or "").split())[:140]
        out[f"platform:{pl.id}"] = Item(
            f"{pl.name}: " + (L("son başarılı senkronizasyon ", "last successful sync ") + _age(since, L)
                              + L(" önce", " ago") if pl.last_sync else L("hiç senkronize olamadı", "never synced"))
            + (f" - {reason}" if reason else ""), "/platforms", "critical",
            # a retry in progress neither proves nor clears the failure
            hold=pl.last_sync_status == "running")
    return out


def host_offline(db, p, flt, L):
    out = {}
    q = db.query(Host, Platform.name).join(Platform, Host.platform_id == Platform.id) \
          .filter(Platform.enabled == True, Host.status == "offline")  # noqa: E712
    for h, pname in q:
        if flt(h.name, h.cluster):
            out[f"host:{h.platform_id}:{h.external_id}"] = Item(
                f"{h.name}{_where(h.cluster)} - {pname}: " + L("erişilemiyor", "not reachable"),
                "/hosts", "critical")
    return out


def datastore_full(db, p, flt, L):
    out = {}
    q = db.query(Datastore).join(Platform, Datastore.platform_id == Platform.id) \
          .filter(Platform.enabled == True, Datastore.capacity_gb > 0)  # noqa: E712
    for d in q:
        pct = 100.0 * (d.used_gb or 0) / d.capacity_gb
        if pct < p["pct"] - 2 or not flt.name_ok(d.name):
            continue
        free = d.free_gb if d.free_gb is not None else d.capacity_gb - (d.used_gb or 0)
        size = f"{free / 1024:.1f} TB" if free >= 1024 else f"{free:.0f} GB"
        out[f"ds:{d.platform_id}:{d.node or ''}:{d.name}"] = Item(
            f"{d.name}{_where(d.node)}: " + L(f"%{pct:.0f} dolu, boş alan ", f"{pct:.0f}% full, free ") + size,
            "/datastores", "critical" if pct >= 95 else "warning",
            hold=pct < p["pct"])                 # 2 points of slack: no open/close ping-pong
    return out


def vm_disk_full(db, p, flt, L):
    """Proxmox only: the guest agent reports real usage. vCenter reports the
    space the VM occupies on the datastore, which is ~100% for thick disks."""
    out = {}
    q = _vms(db).join(Platform, VirtualMachine.platform_id == Platform.id) \
        .filter(Platform.type == "proxmox", VirtualMachine.disk_total_gb > 0, VirtualMachine.disk_used_gb > 0)
    for v in q:
        pct = 100.0 * v.disk_used_gb / v.disk_total_gb
        if pct >= p["pct"] - 2 and flt(v.name, v.cluster):
            out[_vm_key(v)] = Item(f"{v.name}{_where(v.cluster)}: "
                                   + L(f"disk %{pct:.0f} dolu", f"disk {pct:.0f}% full"), _vm_path(v),
                                   "critical" if pct >= 95 else "warning", hold=pct < p["pct"])
    return out


def snapshot_old(db, p, flt, L):
    out = {}
    cut = datetime.utcnow() - timedelta(days=p["days"])
    q = db.query(Snapshot.vm_name, Snapshot.platform_id, Snapshot.vm_external_id, VirtualMachine.cluster,
                 VirtualMachine.id, func.min(Snapshot.created_at), func.count(Snapshot.id)) \
          .outerjoin(VirtualMachine, Snapshot.vm_id == VirtualMachine.id) \
          .filter(Snapshot.created_at < cut) \
          .group_by(Snapshot.vm_name, Snapshot.platform_id, Snapshot.vm_external_id,
                    VirtualMachine.cluster, VirtualMachine.id)
    for name, pid, ext, cluster, vid, oldest, n in q:
        if flt(name, cluster):
            # node/vmid -> vmid: survives a Proxmox migration
            key = (ext or name or "").rsplit("/", 1)[-1]
            out[f"snap:{pid}:{key}"] = Item(
                f"{name}{_where(cluster)}: " + L(f"{_age(oldest, L)} önce alınmış snapshot",
                                                 f"snapshot taken {_age(oldest, L)} ago")
                + (f" ({n})" if n > 1 else ""), f"/vms?focus={vid}" if vid else "/snapshots", "warning")
    return out


def backup_missing(db, p, flt, L):
    """Running Proxmox VMs without a recent backup. A platform that lists no
    backup at all is skipped: that is a missing permission, not 200 VMs."""
    out = {}
    cut = datetime.utcnow() - timedelta(days=p["days"])
    last = {}
    for pid, vmid, dt in db.query(Backup.platform_id, Backup.vmid, func.max(Backup.created_at)) \
                           .group_by(Backup.platform_id, Backup.vmid):
        last[(pid, str(vmid))] = dt
    platforms = {pid for pid, _ in last}
    if not platforms:
        return out
    q = _vms(db).filter(VirtualMachine.platform_id.in_(platforms), VirtualMachine.power_state == "running")
    for v in q:
        dt = last.get((v.platform_id, str(v.vmid)))
        born = v.created_date or v.first_seen
        if (dt and dt >= cut) or (born and born > cut) or not flt(v.name, v.cluster):
            continue
        out[_vm_key(v)] = Item(f"{v.name}{_where(v.cluster)}: " + (
            L("son yedek ", "last backup ") + _age(dt, L) + L(" önce", " ago") if dt
            else L("hiç yedeği yok", "no backup")), _vm_path(v), "warning")
    return out


def vuln_kev(db, p, flt, L):
    out = {}
    for v in _vms(db).filter(VirtualMachine.vuln_kev > 0):
        if flt(v.name, v.cluster):
            out[_vm_key(v)] = Item(
                f"{v.name}{_where(v.cluster)}: " + (v.vuln_top or "KEV")
                + (f" +{v.vuln_kev - 1}" if v.vuln_kev > 1 else "") + L(" (aktif istismar ediliyor)",
                                                                        " (actively exploited)"),
                _vm_path(v), "warning")
    return out


def os_eol(db, p, flt, L):
    out = {}
    states = ["eol"] + (["soon"] if p["soon"] else [])
    for v in _vms(db).filter(VirtualMachine.support_status.in_(states)):
        if flt(v.name, v.cluster):
            end = v.support_until.strftime("%d.%m.%Y") if v.support_until else ""
            what = L("desteği bitti", "out of support") if v.support_status == "eol" \
                else L("desteği bitiyor", "support ends soon")
            out[_vm_key(v) + ":" + v.support_status] = Item(
                f"{v.name}{_where(v.cluster)}: {v.support_os or v.guest_os or 'OS'} {what}"
                + (f" ({end})" if end else ""), _vm_path(v), "warning" if v.support_status == "eol" else "info")
    return out


def login_failed(db, p, flt, L):
    out = {}
    cut = datetime.utcnow() - timedelta(minutes=p["minutes"])
    q = db.query(AuditLog.username, AuditLog.ip_address, func.count(AuditLog.id)) \
          .filter(AuditLog.action == "login_failed", AuditLog.timestamp >= cut) \
          .group_by(AuditLog.username, AuditLog.ip_address)
    for user, ip, n in q:
        if n >= p["count"]:
            out[f"login:{user}:{ip}"] = Item(
                f"{user or '?'} @ {ip or '?'}: " + L(f"{p['minutes']} dakikada {n} başarısız giriş",
                                                     f"{n} failed sign-ins in {p['minutes']} minutes"),
                "/settings", "critical")
    return out


# ---------- history events ----------
_FIELDS = {"cpu_count": ("CPU", ""), "ram_mb": ("RAM", "ram"), "disk_total_gb": ("Disk", " GB")}


def _value(fieldname, v) -> str:
    unit = _FIELDS[fieldname][1]
    try:
        x = float(v)
    except (TypeError, ValueError):
        return str(v or "—")
    if unit == "ram":
        return f"{x / 1024:g} GB" if x >= 1024 else f"{x:g} MB"
    return f"{x:g}{unit}"


def _history(rows, L, text, severity):
    out = []
    for r, vid in rows:
        who = f" - {r.actor}" if r.actor else ""
        out.append(Item(f"{r.entity_name}{_where(r.cluster)}{text(r)}{who}",
                        f"/vms?focus={vid}" if vid else "/history", severity))
    return out


def _q_created(q):
    return q.filter(ChangeHistory.change_type == "created")


def _q_deleted(q):
    return q.filter(ChangeHistory.change_type == "deleted")


def _q_stopped(q):
    return q.filter(ChangeHistory.field == "power_state", ChangeHistory.new_value == "stopped")


def _q_resources(q):
    return q.filter(ChangeHistory.field.in_(list(_FIELDS)), ChangeHistory.change_type == "updated")


def _q_migrated(q):
    return q.filter(ChangeHistory.change_type == "migrated")


HISTORY = {
    "vm_created": (_q_created, lambda L: lambda r: "", "info"),
    "vm_deleted": (_q_deleted, lambda L: lambda r: "", "warning"),
    "vm_stopped": (_q_stopped, lambda L: lambda r: "", "warning"),
    "vm_resources": (_q_resources, lambda L: lambda r: f": {_FIELDS[r.field][0]} {_value(r.field, r.old_value)}"
                                                       f" → {_value(r.field, r.new_value)}", "info"),
    "vm_migrated": (_q_migrated, lambda L: lambda r: f": {r.old_value or '?'} → {r.new_value or '?'}", "info"),
}


def history_items(db, event: str, flt, L, after_id: int = None, upto_id: int = None, since=None) -> list:
    narrow, text, severity = HISTORY[event]
    q = narrow(db.query(ChangeHistory).filter(ChangeHistory.entity_type == "vm"))
    if after_id is not None:
        q = q.filter(ChangeHistory.id > after_id, ChangeHistory.id <= upto_id)
    if since is not None:
        q = q.filter(ChangeHistory.changed_at >= since)
    rows = [r for r in q.order_by(ChangeHistory.id).limit(5000) if flt(r.entity_name, r.cluster)]
    ids = {}
    exts = {r.vm_external_id for r in rows if r.vm_external_id}
    for i in range(0, len(exts), 500):
        for vid, pid, ext in db.query(VirtualMachine.id, VirtualMachine.platform_id, VirtualMachine.external_id) \
                               .filter(VirtualMachine.external_id.in_(sorted(exts)[i:i + 500])):
            ids[(pid, ext)] = vid
    return _history([(r, ids.get((r.platform_id, r.vm_external_id))) for r in rows], L, text(L), severity)


# ---------- daily ----------
def daily_summary(db, p, flt, L) -> list:
    since = datetime.utcnow() - timedelta(hours=24)
    out = []
    vms = [v for v in db.query(VirtualMachine.name, VirtualMachine.cluster, VirtualMachine.power_state)
           .filter(VirtualMachine.is_template == False) if flt(v[0], v[1])]  # noqa: E712
    running = sum(1 for v in vms if v[2] == "running")
    out.append(Item(L(f"{len(vms)} sanal makine, {running} çalışıyor", f"{len(vms)} VMs, {running} running"),
                    "/vms", "info"))
    names = {"vm_created": ("oluşturulan", "created"), "vm_deleted": ("silinen", "deleted"),
             "vm_resources": ("CPU / RAM / disk değişikliği", "CPU / RAM / disk changes"),
             "vm_migrated": ("taşınan", "migrated")}
    parts = []
    for ev, (tr, en) in names.items():
        n = len(history_items(db, ev, flt, L, since=since))
        if n:
            parts.append(f"{n} {L(tr, en)}")
    out.append(Item(L("Son 24 saat: ", "Last 24 hours: ") + (", ".join(parts) or L("değişiklik yok", "no changes")),
                    "/history", "info"))
    bad = sync_failed(db, {"minutes": 60}, flt, L)
    out.append(Item(L("Senkronizasyon: ", "Synchronization: ") + (
        L(f"{len(bad)} platformda sorun", f"problem on {len(bad)} platforms") if bad
        else L("sorunsuz", "fine")), "/platforms", "warning" if bad else "info"))
    full = [i for i in datastore_full(db, {"pct": 85}, flt, L).values() if not i.hold]
    if full:
        out.append(Item(L("Dolmak üzere olan datastore: ", "Datastores filling up: ") + str(len(full)),
                        "/datastores", "warning"))
        out += sorted(full, key=lambda i: i.severity)[:5]
    n_open = db.query(func.count(NotifyAlert.id)).join(NotifyRule, NotifyAlert.rule_id == NotifyRule.id) \
        .filter(NotifyAlert.resolved_at.is_(None), NotifyRule.enabled == True).scalar() or 0  # noqa: E712
    out.append(Item(L("Açık uyarı: ", "Open alerts: ") + str(n_open), "/settings#tabNotify", "info"))
    return out


EVENTS = {e.key: e for e in (
    Event("sync_failed", "state", ("Platform senkronize olamıyor", "Platform sync failing"), sync_failed,
          {"minutes": (45, 5, 1440)}, 12, clustered=False, path="/platforms"),
    Event("host_offline", "state", ("Host erişilemiyor", "Host not reachable"), host_offline,
          {}, 12, path="/hosts"),
    Event("datastore_full", "state", ("Datastore doluyor", "Datastore filling up"), datastore_full,
          {"pct": (85, 50, 100)}, 24, clustered=False, path="/datastores"),
    Event("vm_disk_full", "state", ("VM diski doluyor", "VM disk filling up"), vm_disk_full,
          {"pct": (90, 50, 100)}, 24, path="/vms?sort=disk_usage&order=desc"),
    Event("backup_missing", "state", ("Yedeği olmayan VM", "VM without a recent backup"), backup_missing,
          {"days": (3, 1, 90)}, 24, path="/backups"),
    Event("snapshot_old", "state", ("Eski snapshot", "Old snapshot"), snapshot_old,
          {"days": (7, 1, 365)}, 168, path="/snapshots"),
    Event("vuln_kev", "state", ("Aktif istismar edilen açık", "Actively exploited vulnerability"), vuln_kev,
          {}, 168, path="/vms?q=kev:evet"),
    Event("os_eol", "state", ("İşletim sistemi desteği", "Operating system support"), os_eol,
          {"soon": (True, None, None)}, 0, path="/vms?q=destek:eol,yakinda"),
    Event("login_failed", "state", ("Başarısız giriş denemeleri", "Failed sign-in attempts"), login_failed,
          {"count": (5, 2, 100), "minutes": (10, 1, 1440)}, 0, resolves=False, clustered=False, path="/settings"),
    Event("vm_deleted", "history", ("VM silindi", "VM deleted"), None, path="/history"),
    Event("vm_created", "history", ("VM oluşturuldu", "VM created"), None, path="/history"),
    Event("vm_stopped", "history", ("VM kapandı", "VM powered off"), None, path="/history"),
    Event("vm_resources", "history", ("CPU / RAM / disk değişti", "CPU / RAM / disk changed"), None, path="/history"),
    Event("vm_migrated", "history", ("VM taşındı", "VM migrated"), None, path="/history"),
    Event("daily_summary", "daily", ("Günlük özet", "Daily summary"), daily_summary,
          {"hour": (8, 0, 23)}, 0, resolves=False, path="/"),
)}

# "Add recommended rules": useful without being noisy
RECOMMENDED = ("sync_failed", "host_offline", "datastore_full", "backup_missing", "vuln_kev",
               "vm_deleted", "login_failed", "daily_summary")


def clean_params(event: str, given: dict) -> dict:
    out = {}
    for name, (default, lo, hi) in EVENTS[event].params.items():
        v = (given or {}).get(name, default)
        if isinstance(default, bool):
            out[name] = bool(v)
            continue
        try:
            v = int(v)
        except (TypeError, ValueError):
            raise ValueError("Sayı girin")
        if not lo <= v <= hi:
            raise ValueError(f"Değer {lo}-{hi} arasında olmalı")
        out[name] = v
    return out


def today() -> str:
    return now_local().strftime("%Y-%m-%d")
