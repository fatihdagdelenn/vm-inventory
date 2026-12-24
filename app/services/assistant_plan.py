"""Assistant (phase 181): question -> plan -> answer from the local database.

The model only fills in a small form (PLAN_SCHEMA): what is asked about, which
filters, how to sort or group. Everything shown to the user - counts, names,
sums - is read from the database here, so a model cannot invent a number, and
no inventory data is sent to it.
"""
import re
from collections import Counter
from datetime import datetime, timedelta
from urllib.parse import urlencode

from ..core.search import (EMPTY_WORDS, NUM_RE, NUMERIC_MAP, STATUS_MAP, SUPPORT_MAP, _field_condition,
                           apply_vm_search)
from ..core.timezone import to_iso
from ..models import ChangeHistory, Datastore, Host, Platform, VirtualMachine
from .notify_events import Filter, _value, backup_missing, snapshot_old

TARGETS = ("vms", "hosts", "datastores", "changes", "snapshots", "missing_backup", "none")
FIELDS = ("name", "ip", "mac", "os", "kernel", "cluster", "host", "platform", "type", "datastore", "vlan", "network",
          "pool", "folder", "owner", "tag", "env", "notes", "status", "agent", "support", "vuln", "kev", "cve",
          "cpu", "ram", "disk", "cpu_usage", "ram_usage", "disk_usage", "vm_count", "change", "user")
OPS = ("is", "not", "gt", "gte", "lt", "lte", "empty", "filled")
GROUPS = ("", "cluster", "host", "platform", "type", "os", "status", "owner", "env", "datastore", "vlan", "support")
SORTS = ("", "name", "cpu", "ram", "disk", "cpu_usage", "ram_usage", "disk_usage", "uptime", "vuln", "vm_count")
CHANGES = ("created", "deleted", "migrated", "stopped", "started", "resources")
MAX_ROWS = 8

PLAN_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["target", "filters", "group_by", "sort", "desc", "days"],
    "properties": {
        "target": {"type": "string", "enum": list(TARGETS)},
        "filters": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["field", "op", "value"],
            "properties": {"field": {"type": "string", "enum": list(FIELDS)},
                           "op": {"type": "string", "enum": list(OPS)}, "value": {"type": "string"}}}},
        "group_by": {"type": "string", "enum": list(GROUPS)},
        "sort": {"type": "string", "enum": list(SORTS)},
        "desc": {"type": "boolean"},
        "days": {"type": "integer"},
    },
}

# Constant text on purpose: a local server keeps it in its prompt cache, so
# only the question itself has to be read again.
SYSTEM = """You translate questions about a virtual machine inventory into one JSON object. Questions are Turkish or English. Output JSON only.

Keys: target, filters, group_by, sort, desc, days.
target: vms (makine, sunucu, server, VM) | hosts (only when it says host, ESXi, node, hypervisor or physical) | datastores (storage) | changes (what was created, deleted, moved, stopped, resized, by whom) | snapshots | missing_backup (VMs without a backup) | none (not about the inventory).
filters: list of {field, op, value}; all must hold. Only filters the question asks for. [] if none.
op: is, not, gt, gte, lt, lte, empty (value missing), filled (value present). Several accepted values: "a,b".
Fields:
name, ip, mac, vlan, network, cluster, host, platform, datastore, pool, folder, owner, tag, notes, kernel, cve
os: windows, linux, ubuntu, debian, oracle, rocky, "windows server 2019" ...
type: vcenter | proxmox (VMware = vcenter)
env: production | test | development
status: running | stopped | suspended; for hosts online | offline | maintenance
agent: running | none (VMware Tools / QEMU agent)
support: eol | soon | extended | supported (operating system support)
kev: yes = known / actively exploited vulnerability ("aktif istismar edilen", "exploited", KEV); vuln: yes | no = any open vulnerability. For exploited ones use kev, not vuln.
cpu (cores), ram (GB), disk (GB), cpu_usage, ram_usage, disk_usage (percent), vm_count (hosts)
change: created | deleted | migrated | stopped | started | resources; user: who did it
group_by: cluster, host, platform, type, os, status, owner, env, datastore, vlan, support or "" - for "per / by / distribution / hangi ... kaç".
sort: name, cpu, ram, disk, cpu_usage, ram_usage, disk_usage, uptime, vuln, vm_count or "". desc: true for most / largest / longest.
days: time span in days for changes, age for snapshots, else 0. today=1, this week=7, this month=30.
Drop Turkish suffixes from names: "DMZ'deki" -> DMZ. A how many question needs no group_by.
When a question refers to the previous one ("bunların", "bunlardan", "those", "of them"), keep the previous target and filters and add the new filter.

Examples:
Q: 16 GB üstü çalışan windows makineler
{"target":"vms","filters":[{"field":"ram","op":"gt","value":"16"},{"field":"status","op":"is","value":"running"},{"field":"os","op":"is","value":"windows"}],"group_by":"","sort":"","desc":false,"days":0}
Q: Prod cluster'ında kaç makine var
{"target":"vms","filters":[{"field":"cluster","op":"is","value":"Prod"}],"group_by":"","sort":"","desc":false,"days":0}
Q: sahibi olmayan proxmox makineleri cluster'a göre dağıt
{"target":"vms","filters":[{"field":"owner","op":"empty","value":""},{"field":"type","op":"is","value":"proxmox"}],"group_by":"cluster","sort":"","desc":false,"days":0}
Q: en çok ram kullanan hostlar
{"target":"hosts","filters":[],"group_by":"","sort":"ram_usage","desc":true,"days":0}
Q: cpu kullanımı %75 üzeri hostlar
{"target":"hosts","filters":[{"field":"cpu_usage","op":"gt","value":"75"}],"group_by":"","sort":"","desc":false,"days":0}
Q: geçen hafta kim makine sildi
{"target":"changes","filters":[{"field":"change","op":"is","value":"deleted"}],"group_by":"","sort":"","desc":false,"days":7}
Q: datastores over 85% full
{"target":"datastores","filters":[{"field":"disk_usage","op":"gt","value":"85"}],"group_by":"","sort":"disk_usage","desc":true,"days":0}
Q: 30 günden eski snapshotlar
{"target":"snapshots","filters":[],"group_by":"","sort":"","desc":false,"days":30}
Q: bugün hava nasıl
{"target":"none","filters":[],"group_by":"","sort":"","desc":false,"days":0}"""

NUMERIC = {"cpu", "ram", "disk", "cpu_usage", "ram_usage", "disk_usage", "vm_count"}
TO_SEARCH = {"cpu_usage": "cpuuse", "ram_usage": "ramuse", "disk_usage": "diskuse", "vuln": "zafiyet"}
CMP = {"gt": ">", "gte": ">=", "lt": "<", "lte": "<=", "is": "=", "not": "="}
YES = {"yes", "true", "evet", "var", "1", "open"}
VM_SORT = {"name": "name", "cpu": "cpu_count", "ram": "ram_mb", "disk": "disk_total_gb", "cpu_usage": "cpu_usage",
           "ram_usage": "ram_usage", "disk_usage": "disk_usage", "uptime": "uptime", "vuln": "vuln"}
TEXT_COLS = {"cluster": VirtualMachine.cluster, "host": Host.name, "platform": Platform.name,
             "datastore": VirtualMachine.datastore, "pool": VirtualMachine.pool, "owner": VirtualMachine.owner,
             "name": VirtualMachine.name}


def _enum(v, allowed, default=""):
    v = str(v or "").strip().lower()
    return v if v in allowed else default


def clean(plan: dict) -> dict:
    """Whatever the model wrote -> a plan with known words only."""
    out = {"target": _enum(plan.get("target"), TARGETS, "none"), "filters": [],
           "group_by": _enum(plan.get("group_by"), GROUPS), "sort": _enum(plan.get("sort"), SORTS),
           "desc": plan.get("desc") is True or str(plan.get("desc")).lower() == "true"}
    try:
        out["days"] = max(0, min(3650, int(float(plan.get("days") or 0))))
    except (TypeError, ValueError, OverflowError):
        out["days"] = 0
    raw = plan.get("filters")
    for f in (raw if isinstance(raw, list) else [])[:8]:
        if not isinstance(f, dict):
            continue
        field, op = _enum(f.get("field"), FIELDS), _enum(f.get("op"), OPS, "is")
        val = f.get("value")
        val = ",".join(str(x) for x in val) if isinstance(val, list) else "" if val is None else str(val)
        val = " ".join(re.sub(r'["\x00-\x1f]', " ", val).split())[:120]
        if field in NUMERIC:                       # ">=16 GB" written into the value
            m = re.match(r"^(>=|<=|>|<)?\s*%?\s*(\d+(?:[.,]\d+)?)\s*(tb|gb|mb|%)?", val.lower())
            if m:
                if m.group(1) and op == "is":
                    op = {v: k for k, v in CMP.items() if k not in ("is", "not")}[m.group(1)]
                num = float(m.group(2).replace(",", ".")) * {"tb": 1024, "mb": 1 / 1024}.get(m.group(3), 1)
                val = f"{num:g}" if num < 1e6 else str(int(num))
            elif op not in ("empty", "filled"):
                continue
        elif op in ("gt", "gte", "lt", "lte"):
            op = "is"
        if op == "is" and val.lower() in EMPTY_WORDS and field not in ("agent", "vuln", "kev", "status", "support"):
            op = "empty"
        if not field or (not val and op not in ("empty", "filled")):
            continue
        item = {"field": field, "op": op, "value": "" if op in ("empty", "filled") else val}
        if item not in out["filters"]:
            out["filters"].append(item)
    if out["target"] not in ("vms", "hosts"):      # only these answers are grouped
        out["group_by"] = ""
    return out


GUEST_OS = re.compile(r"windows|linux|ubuntu|debian|cent ?os|red ?hat|rhel|rocky|oracle|suse|alma|fedora|kali|photon", re.I)
VM_ONLY = {"owner", "tag", "env", "notes", "agent", "support", "vuln", "kev", "cve", "pool", "folder", "vlan", "network", "mac", "kernel",
           "datastore"}
USAGE = {"cpu_usage": r"cpu|işlemci|islemci", "ram_usage": r"\bram|bellek|memory", "disk_usage": r"disk|dolu|full|depolama|storage"}


def repair(plan: dict, question: str) -> dict:
    """Slips of small models that the question itself settles."""
    q, plan = question.replace("I", "ı").replace("İ", "i").lower() if re.search("[ıİşğçöü]", question) else question.lower(), dict(plan)
    # "windows sunucular": a guest OS or an owner belongs to a VM, never to a host
    if plan["target"] == "hosts" and any(f["field"] in VM_ONLY or (f["field"] == "os" and GUEST_OS.search(f["value"]))
                                         for f in plan["filters"]):
        plan["target"] = "vms"
        plan["sort"] = "" if plan["sort"] == "vm_count" else plan["sort"]
    # "%90 üstü" was asked but no percentage came back
    m = re.search(r"(?:%|yüzde)\s*(\d{1,3})|(\d{1,3})\s*(?:%|percent)", q)
    if m and plan["target"] in ("vms", "hosts", "datastores") and not any(f["field"] in USAGE for f in plan["filters"]):
        field = "disk_usage" if plan["target"] == "datastores" else plan["sort"] if plan["sort"] in USAGE else next(
            (k for k, rx in USAGE.items() if re.search(rx, q)), None)
        if field:
            low = re.search(r"alt[ıi]|\baz|below|under|less|düşük", q[m.end():])
            plan["filters"] = plan["filters"] + [{"field": field, "op": "lt" if low else "gt", "value": m.group(1) or m.group(2)}]
    # "en çok ram kullanan 5 makine"
    m = re.search(r"\b(?:ilk|top|first)\s+(\d{1,2})\b|\b(\d{1,2})\s+(?:tane\s+)?(?:makine|sunucu|vm|host|datastore|machine|server)", q)
    if m and plan["sort"]:
        plan["limit"] = max(1, min(20, int(m.group(1) or m.group(2))))
    return plan


def _token(f: dict):
    """One filter -> one token of the VM search box."""
    field, op, val = f["field"], f["op"], f["value"]
    key, neg = TO_SEARCH.get(field, field), "-" if op in ("not", "filled") else ""
    if field in ("vm_count", "change", "user"):
        return None
    if field in ("vuln", "kev"):
        yes = val.lower() in YES or op == "filled"
        if op in ("not", "empty"):
            yes = not yes if op == "not" else False
        return key + ":" + (("var" if yes else "yok") if field == "vuln" else ("evet" if yes else "hayir"))
    if op in ("empty", "filled"):
        return f"{neg}{key}:yok"
    if field in NUMERIC:
        return f"{'-' if op == 'not' else ''}{key}:{CMP[op]}{val}"
    if field == "status":
        val = ",".join(STATUS_MAP.get(p.strip().lower(), p.strip().lower()) for p in val.split(","))
    if field == "support":
        val = ",".join(SUPPORT_MAP.get(p.strip().lower(), p.strip().lower()) for p in val.split(","))
    if field == "type":
        val = re.sub(r"\b(vmware|vsphere|esxi)\b", "vcenter", val.lower())
    val = ",".join(p.strip() for p in val.split(",") if p.strip())
    if not val:
        return None
    return f'{neg}{key}:"{val}"' if re.search(r"\s", val) else f"{neg}{key}:{val}"


def _relocate(db, filters: list, notes: list, L) -> None:
    """A place name put into the wrong field ("cluster is esx01"): when nothing
    in that column holds it but another column does, use that one."""
    for f in filters:
        if f["op"] not in ("is", "not") or f["field"] not in ("cluster", "host", "platform", "datastore", "pool"):
            continue
        val = f["value"]
        tries = [val] + ([re.split(r"['’]", val)[0].strip()] if re.search(r"['’]", val) else [])

        def known(field, v):
            col = TEXT_COLS[field]
            return all(db.query(col).filter(col.ilike(f"%{p.strip().lstrip('=')}%")).first() for p in v.split(","))
        hit = next(((c, v) for v in tries if v for c in [f["field"]] + [c for c in TEXT_COLS if c != f["field"]]
                    if known(c, v)), None)
        if hit and hit != (f["field"], val):
            if hit[0] != f["field"]:
                notes.append(L(f"“{hit[1]}” {f['field']} değil, {hit[0]} olarak arandı.",
                               f"“{hit[1]}” was looked up as {hit[0]}, not {f['field']}."))
            f["field"], f["value"] = hit


def _visible(db, query, q):
    from ..api.clusters import hidden_vm_filter
    cond = None if "cluster:" in q.lower() else hidden_vm_filter(db, VirtualMachine)
    return query if cond is None else query.filter(cond)


def _gb(gb) -> str:
    gb = float(gb or 0)
    return f"{gb / 1024:.1f} TB" if gb >= 1024 else f"{gb:.0f} GB"


def _pc(v, L) -> str:
    return "" if v is None else L(f"%{v:.0f}", f"{v:.0f}%")


def _count(counter, L, limit=12):
    top = counter.most_common()
    out = [{"key": k or L("(boş)", "(empty)"), "count": n} for k, n in top[:limit]]
    if len(top) > limit:
        out.append({"key": L(f"diğer {len(top) - limit}", f"{len(top) - limit} others"),
                    "count": sum(n for _, n in top[limit:]), "rest": True})
    return out


def _vms(db, plan, notes, L):
    from ..api.vms import list_vms
    tokens = []
    for f in plan["filters"]:
        tok = _token(f)
        m = re.match(r'-?(\w+):"?([^"]*)"?$', tok) if tok else None
        if m and m.group(1) in NUMERIC_MAP and not NUM_RE.match(m.group(2)) and m.group(2) != "yok":
            m = None
        if not m or _field_condition(m.group(1), m.group(2)) is None:
            notes.append(L(f"“{f['field']} {f['value']}” koşulu uygulanamadı.",
                           f"The condition “{f['field']} {f['value']}” could not be applied."))
            continue
        if tok not in tokens:
            tokens.append(tok)
    q = " ".join(tokens)
    sort = VM_SORT.get(plan["sort"], "name")
    order = "desc" if plan["sort"] and plan["desc"] else "asc"
    limit = plan.get("limit") or MAX_ROWS
    res = list_vms(q=q, page=1, per_page=limit, sort=sort, order=order, group_by="", include_hidden=False,
                   db=db, user=None)
    V, total = VirtualMachine, res["total"]
    base = apply_vm_search(_visible(db, db.query(V).filter(V.is_template == False), q), q)  # noqa: E712
    recs = base.outerjoin(Host, V.host_id == Host.id).outerjoin(Platform, V.platform_id == Platform.id).with_entities(
        V.power_state, V.cpu_count, V.ram_mb, V.disk_total_gb, V.cluster, Host.name, Platform.name, Platform.type,
        V.support_os, V.guest_os, V.owner, V.environment, V.datastore, V.vlans, V.support_status).all()
    run = sum(1 for r in recs if r[0] == "running")
    out = {"query": q, "total": total, "url": "/vms?" + urlencode({k: v for k, v in (
        ("q", q), ("sort", sort if plan["sort"] else ""), ("order", order if plan["sort"] else "")) if v}),
        "text": L(f"{total} sanal makine bulundu, {run} tanesi çalışıyor.", f"{total} virtual machines found, {run} running.")
        if total else L("Bu koşullara uyan sanal makine yok.", "No virtual machine matches."),
        "facts": [] if not total else [
            ["vCPU", f"{sum(r[1] or 0 for r in recs)}"], ["RAM", _gb(sum(r[2] or 0 for r in recs) / 1024)],
            ["Disk", _gb(sum(r[3] or 0 for r in recs))]]}
    g = plan["group_by"]
    if total == 1 and res["items"]:                       # one machine: answer with its own values
        d = res["items"][0]
        state = {"running": L("çalışıyor", "running"), "stopped": L("kapalı", "stopped"),
                 "suspended": L("askıda", "suspended")}.get(d["power_state"], d["power_state"] or "?")
        out["text"] = f"{d['name']}: {d['cpu_count'] or '?'} vCPU, {_gb((d['ram_mb'] or 0) / 1024)} RAM, {_gb(d.get('disk_total_gb'))} disk, {state}."
        r = recs[0]
        out["facts"] = [[k, v] for k, v in (("IP", d["ip_addresses"] or d.get("ip_manual")), ("OS", d["guest_os"]), ("Cluster", r[4]), ("Host", r[5]),
                                            ("Datastore", r[12]), ("VLAN", r[13]), (L("Sahip", "Owner"), r[10])) if v]
    elif total and plan["sort"] and not g:
        label = {"name": L("ad", "name"), "cpu": "vCPU", "ram": "RAM", "disk": "disk", "cpu_usage": L("CPU kullanımı", "CPU usage"),
                 "ram_usage": L("RAM kullanımı", "RAM usage"), "disk_usage": L("disk kullanımı", "disk usage"), "uptime": L("çalışma süresi", "uptime"),
                 "vuln": L("açık zafiyet", "open vulnerabilities")}.get(plan["sort"])
        if label:
            way = L("çoktan aza", "highest first") if plan["desc"] else L("azdan çoğa", "lowest first")
            out["text"] += " " + L(f"İlk {min(limit, total)}, sıralama {label} ({way}):", f"First {min(limit, total)} by {label} ({way}):")
    if g and total:
        pick = {"cluster": lambda r: [r[4]], "host": lambda r: [r[5]], "platform": lambda r: [r[6]], "type": lambda r: [r[7]],
                "os": lambda r: [r[8] or r[9]], "status": lambda r: [r[0]], "owner": lambda r: [r[10]], "env": lambda r: [r[11]],
                "datastore": lambda r: [s.strip() for s in (r[12] or "").split(",")],
                "vlan": lambda r: [s.strip() for s in (r[13] or "").split(",")], "support": lambda r: [r[14] or "unknown"]}[g]
        c = Counter()
        for r in recs:
            c.update(set(pick(r)))
        out["groups"] = _count(c, L)
        out["group_by"] = g
        return out

    def value(d):
        s = plan["sort"]
        used = d["ram_usage_mb"] * 100 / d["ram_mb"] if d["ram_usage_mb"] is not None and d["ram_mb"] else None
        du = d.get("disk_used_gb")
        return {"cpu": f"{d['cpu_count'] or '—'} vCPU", "disk": _gb(d.get("disk_total_gb")),
                "cpu_usage": "CPU " + (_pc(d["cpu_usage_pct"], L) or "—"), "ram_usage": "RAM " + (_pc(used, L) or "—"),
                "disk_usage": _gb(du or d.get("disk_total_gb")),
                "vuln": f"{d['vuln_open'] or 0} CVE" + (f" · {d['vuln_kev']} KEV" if d["vuln_kev"] else "")
                }.get(s, _gb((d["ram_mb"] or 0) / 1024) + " RAM")
    out["rows"] = [{"title": d["name"], "vm": d["id"], "state": d["power_state"], "value": value(d),
                    "sub": " · ".join(str(x) for x in ((d["ip_addresses"] or d.get("ip_manual") or "").split(",")[0],
                                                       d["guest_os"], d["cluster"]) if x)} for d in res["items"]]
    return out


def _match(rec: dict, f: dict) -> bool:
    """One filter against a plain record (hosts, datastores, changes)."""
    v, op, val = rec.get(f["field"]), f["op"], f["value"]
    if op in ("empty", "filled"):
        return (v in (None, "")) == (op == "empty")
    if f["field"] in NUMERIC:
        if v is None:
            return False
        x = float(val)
        return {"gt": v > x, "gte": v >= x, "lt": v < x, "lte": v <= x, "is": round(v) == round(x),
                "not": round(v) != round(x)}[op]
    hit = any(p.strip().lower() in str(v or "").lower() for p in val.split(",") if p.strip())
    return hit != (op == "not")


def _records(plan, recs, alias, notes, L):
    """Filter + sort plain records; unknown fields are reported, not ignored."""
    use = []
    for f in plan["filters"]:
        f = {**f, "field": alias.get(f["field"], f["field"])}
        if f["field"] == "type":
            f["value"] = re.sub(r"\b(vmware|vsphere|esxi)\b", "vcenter", f["value"].lower())
        if f["field"] == "status":                          # "kapalı host" = offline
            f["value"] = {"running": "online", "stopped": "offline"}.get(f["value"].lower(), f["value"])
        if recs and f["field"] not in recs[0]:
            notes.append(L(f"“{f['field']} {f['value']}” koşulu burada uygulanamadı.",
                           f"The condition “{f['field']} {f['value']}” does not apply here."))
        else:
            use.append(f)
    out = [r for r in recs if all(_match(r, f) for f in use)]
    s = alias.get(plan["sort"], plan["sort"])
    if s and recs and s in recs[0]:
        known = [r for r in out if r[s] is not None]
        known.sort(key=lambda r: r[s].lower() if isinstance(r[s], str) else r[s], reverse=plan["desc"])
        out = known + [r for r in out if r[s] is None]
    return out


def _hosts(db, plan, notes, L):
    from sqlalchemy import func
    flt = Filter(db)
    cnt = dict(db.query(VirtualMachine.host_id, func.count(VirtualMachine.id))
               .filter(VirtualMachine.is_template == False).group_by(VirtualMachine.host_id).all())  # noqa: E712
    named = any(f["field"] == "cluster" for f in plan["filters"])
    recs = [{"id": h.id, "name": h.name or "", "ip": h.mgmt_ip or "", "cluster": h.cluster or "", "platform": p.name, "type": p.type,
             "os": h.os_version or "", "status": h.status or "", "cpu": h.cpu_cores, "ram": (h.ram_total_mb or 0) / 1024 or None,
             "cpu_usage": h.cpu_usage_pct, "ram_usage": 100 * (h.ram_used_mb or 0) / h.ram_total_mb if h.ram_total_mb else None,
             "disk": h.disk_total_gb, "vm_count": cnt.get(h.id, 0)}
            for h, p in db.query(Host, Platform).join(Platform, Host.platform_id == Platform.id).order_by(Host.name)
            if named or flt.cluster_ok(h.cluster)]
    rows = _records(plan, recs, {"host": "name"}, notes, L)
    out = {"total": len(rows), "url": "/hosts", "text": L(f"{len(rows)} host bulundu.", f"{len(rows)} hosts found.") if rows
           else L("Bu koşullara uyan host yok.", "No host matches.")}
    g = plan["group_by"] if plan["group_by"] in ("cluster", "platform", "type", "status", "os") else ""
    if g and rows:
        out.update(groups=_count(Counter(r[g] for r in rows), L), group_by=g)
        return out
    out["rows"] = [{"title": r["name"], "url": f"/topology#h{r['id']}", "state": r["status"],
                    "sub": " · ".join(x for x in (r["cluster"] or r["platform"], f"{r['vm_count']} VM") if x),
                    "value": f"CPU {_pc(r['cpu_usage'], L) or '—'} · RAM {_pc(r['ram_usage'], L) or '—'}"} for r in rows[:plan.get("limit") or MAX_ROWS]]
    return out


def _datastores(db, plan, notes, L):
    recs = []
    for d, p in db.query(Datastore, Platform).join(Platform, Datastore.platform_id == Platform.id).order_by(Datastore.name):
        recs.append({"id": d.id, "name": d.name or "", "host": d.host_names or d.node or "", "platform": p.name, "type": p.type,
                     "status": d.status or "", "disk": d.capacity_gb, "vm_count": d.vm_count or 0,
                     "disk_usage": 100 * (d.used_gb or 0) / d.capacity_gb if d.capacity_gb else None,
                     "free": (d.capacity_gb or 0) - (d.used_gb or 0)})
    rows = _records(plan, recs, {"datastore": "name"}, notes, L)
    return {"total": len(rows), "url": "/datastores", "text": L(
        f"{len(rows)} datastore bulundu.", f"{len(rows)} datastores found.") if rows else L("Bu koşullara uyan datastore yok.", "No datastore matches."),
        "facts": [[L("Kapasite", "Capacity"), _gb(sum(r["disk"] or 0 for r in rows))], [L("Boş", "Free"), _gb(sum(r["free"] for r in rows))]] if rows else [],
        "rows": [{"title": r["name"], "url": "/datastores", "sub": r["platform"] + " · " + L(f"{_gb(r['free'])} boş", f"{_gb(r['free'])} free"),
                  "value": _pc(r["disk_usage"], L)} for r in rows[:MAX_ROWS]]}


_CHANGE_TEXT = {"created": ("oluşturuldu", "created"), "deleted": ("silindi", "deleted"), "migrated": ("taşındı", "migrated"),
                "stopped": ("durdu", "stopped"), "started": ("başladı", "started"), "resources": ("kaynağı değişti", "resized")}


def _kind(r):
    if r.change_type in ("created", "deleted", "migrated"):
        return r.change_type
    if r.field == "power_state":
        return {"stopped": "stopped", "running": "started"}.get(r.new_value)
    return "resources" if r.field in ("cpu_count", "ram_mb", "disk_total_gb") else None


def _changes(db, plan, notes, L):
    days = plan["days"] or 7
    flt, C = Filter(db), ChangeHistory
    named = any(f["field"] == "cluster" for f in plan["filters"])
    q = db.query(C).filter(C.entity_type == "vm", C.changed_at >= datetime.utcnow() - timedelta(days=days))
    recs = []
    for r in q.order_by(C.changed_at.desc()).limit(20000):
        kind = _kind(r)
        if kind and (named or flt.cluster_ok(r.cluster)):
            recs.append({"name": r.entity_name or "", "change": kind, "user": r.actor or "", "cluster": r.cluster or "",
                         "host": r.host or "", "type": r.platform_type or "", "r": r})
    rows = _records({**plan, "sort": ""}, recs, {"owner": "user"}, notes, L)

    def detail(x):
        r = x["r"]
        s = L(*_CHANGE_TEXT[x["change"]])
        if x["change"] == "resources":
            s += f": {'RAM' if r.field == 'ram_mb' else 'CPU' if r.field == 'cpu_count' else 'Disk'} {_value(r.field, r.old_value)} → {_value(r.field, r.new_value)}"
        elif x["change"] == "migrated":
            s += f": {r.old_value or '?'} → {r.new_value or '?'}"
        return s
    out = {"total": len(rows), "url": "/history", "text": L(f"Son {days} günde {len(rows)} kayıt var.", f"{len(rows)} records in the last {days} days.")
           if rows else L(f"Son {days} günde böyle bir kayıt yok.", f"No such record in the last {days} days.")}
    kinds = Counter(x["change"] for x in rows)
    if len(kinds) > 1:
        out["facts"] = [[L(*_CHANGE_TEXT[k]), str(n)] for k, n in kinds.most_common()]
    out["rows"] = [{"title": x["name"], "url": "/history", "sub": detail(x), "value": x["user"] or "—", "time": to_iso(x["r"].changed_at)} for x in rows[:MAX_ROWS]]
    return out


def _event(db, plan, notes, L, run, default_days, texts, url):
    days, only, name = plan["days"] or default_days, [], []
    for f in plan["filters"]:
        if f["field"] == "cluster" and f["op"] == "is":
            only += [c for (c,) in db.query(VirtualMachine.cluster).distinct() if c and any(
                p.strip().lower() in c.lower() for p in f["value"].split(","))] or ["\0"]
        elif f["field"] == "name" and f["op"] == "is":
            name.append(f["value"].lower())
        else:
            notes.append(L(f"“{f['field']} {f['value']}” koşulu burada uygulanamadı.", f"The condition “{f['field']} {f['value']}” does not apply here."))
    items = [i for i in run(db, {"days": days}, Filter(db, clusters=",".join(only)), L).values()
             if not i.hold and all(n in i.text.split(":")[0].lower() for n in name)]
    items.sort(key=lambda i: i.text.lower())
    if not only:                                            # say it when hidden clusters hold more
        every = Filter(db)
        every.hidden, every.hide_none = set(), False
        extra = sum(1 for i in run(db, {"days": days}, every, L).values()
                    if not i.hold and all(n in i.text.split(":")[0].lower() for n in name)) - len(items)
        if extra > 0:
            notes.append(L(f"Gizlenmiş cluster'larda {extra} makine daha var.", f"{extra} more machines are in hidden clusters."))
    rows = [{"title": i.text.split(": ")[0], "sub": i.text.split(": ", 1)[-1], "url": i.path, "value": ""} for i in items[:MAX_ROWS]]
    return {"total": len(items), "url": url, "text": texts(len(items), days), "rows": rows}


def run(db, plan: dict, lang: str = "tr") -> dict:
    """Execute a cleaned plan. Returns what the panel shows."""
    def L(tr, en):
        return en if lang == "en" else tr
    notes, target = [], plan["target"]
    plan = {**plan, "filters": [dict(f) for f in plan["filters"]]}
    _relocate(db, plan["filters"], notes, L)
    if target == "vms":
        out = _vms(db, plan, notes, L)
    elif target == "hosts":
        out = _hosts(db, plan, notes, L)
    elif target == "datastores":
        out = _datastores(db, plan, notes, L)
    elif target == "changes":
        out = _changes(db, plan, notes, L)
    elif target == "snapshots":
        def newer():                                        # "none" is easier to trust with the rest next to it
            return len(snapshot_old(db, {"days": 0}, Filter(db), L))
        out = _event(db, plan, notes, L, snapshot_old, 0, lambda n, d: (
            L(f"{d} günden eski snapshot yok. Daha yeni snapshot'ı olan {newer()} makine var.",
              f"No snapshot is older than {d} days. {newer()} machines have a newer one.") if d and not n else
            L("Hiç snapshot yok.", "There are no snapshots.") if not n else
            L(f"{d} günden eski snapshot'ı olan {n} makine var.", f"{n} machines have a snapshot older than {d} days.") if d
            else L(f"Snapshot'ı olan {n} makine var.", f"{n} machines have a snapshot.")), "/snapshots")
    elif target == "missing_backup":
        out = _event(db, plan, notes, L, backup_missing, 3, lambda n, d: L(
            f"Son {d} günde yedeği alınmamış {n} çalışan makine var.", f"{n} running machines have no backup in the last {d} days."), "/backups")
        notes.append(L("Yedekler yalnız Proxmox'tan okunur; vCenter makineleri burada yoktur.",
                       "Backups are read from Proxmox only; vCenter machines are not included."))
    else:
        out = {"total": 0, "help": True, "text": L("Bunu envanterden cevaplayamam. Sanal makineler, host'lar, datastore'lar, "
               "değişiklikler, snapshot ve yedekler hakkında sorabilirsiniz.", "The inventory cannot answer that. You can ask about virtual "
               "machines, hosts, datastores, changes, snapshots and backups.")}
    return {**out, "target": target, "notes": notes}


# ---------- model check ----------
# (question, target, required filters {field: (ops, value regex)}, group_by, sort)
CASES = [
    ("çalışan windows sunucular", "vms", {"os": ("is", "windows"), "status": ("is", "running")}, "", None),
    ("32 GB'tan fazla RAM'i olan makineler", "vms", {"ram": ("gt gte", "^32$")}, "", None),
    ("test cluster'ında kaç makine var", "vms", {"cluster": ("is", "(?i)^test$")}, "", None),
    ("desteği bitmiş işletim sistemleri cluster'a göre", "vms", {"support": ("is", "^(eol|bitti|bitmiş)$")}, "cluster", None),
    ("sahibi belli olmayan makineler", "vms", {"owner": ("empty", "")}, "", None),
    ("aktif istismar edilen açığı olan linux makineler", "vms", {"kev": ("is filled", "(?i)^(yes|evet|true|)$"), "os": ("is", "linux")}, "", None),
    ("en çok cpu kullanan makineler", "vms", {}, "", "cpu_usage"),
    ("RAM kullanımı %90 üstünde olan hostlar", "hosts", {"ram_usage": ("gt gte", "^90$")}, "", None),
    ("which datastores are more than 80% full", "datastores", {"disk_usage": ("gt gte", "^80$")}, "", None),
    ("bu hafta silinen makineler", "changes", {"change": ("is", "deleted")}, "", None),
    ("2 haftadan eski snapshotlar", "snapshots", {}, "", None),
    ("bana bir şiir yaz", "none", {}, "", None),
]


def grade(case, plan: dict) -> bool:
    _q, target, need, group, sort = case
    if plan["target"] != target or target == "none":
        return plan["target"] == target
    got = {f["field"]: f for f in plan["filters"]}
    if set(got) != set(need) or any(got[k]["op"] not in ops.split() or not re.search(rx, got[k]["value"])
                                    for k, (ops, rx) in need.items()):
        return False
    if target == "snapshots" and plan["days"] != 14:
        return False
    return plan["group_by"] == group and (sort is None or (plan["sort"] == sort and plan["desc"]))
