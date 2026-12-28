"""Assistant (phase 185): plan -> answer, read from the local database.

select() finds the records of a plan, run() turns them into what the page
shows: a sentence, totals, a table or bars, or the profile of one object. It
also returns the plan itself, the conditions as removable chips and sensible
next steps, all of which work without the model.
"""
import io
import re
from collections import OrderedDict
from datetime import datetime
from urllib.parse import urlencode

from ..core.search import OS_ALIASES, NUM_RE, NUMERIC_MAP, STATUS_MAP, SUPPORT_MAP, _field_condition, apply_vm_search
from ..models import VirtualMachine, VmVuln
from . import assistant_data as data
from .assistant_data import COLS, SOURCES, Ctx
from .assistant_help import find as find_help
from .assistant_plan import MAX_LIMIT, NUMERIC, clean

ROWS = 10
YES = {"yes", "true", "evet", "var", "1", "open"}
CMP = {"gt": ">", "gte": ">=", "lt": "<", "lte": "<=", "is": "=", "not": "="}
TO_SEARCH = {"cpu_usage": "cpuuse", "ram_usage": "ramuse", "disk_usage": "diskuse", "vuln": "zafiyet", "open_cves": "acikcve"}
VM_SORT_URL = {"name": "name", "cpu": "cpu_count", "ram": "ram_mb", "disk": "disk_total_gb", "cpu_usage": "cpu_usage", "ram_usage": "ram_usage",
               "disk_usage": "disk_usage", "open_cves": "vuln"}
# the same idea has another column name in some subjects
ALIAS = {"hosts": {"host": "name"}, "clusters": {"cluster": "name"}, "datastores": {"datastore": "name", "storage": "name"}, "networks": {"network": "name"},
         "platforms": {"platform": "name"}, "backups": {"datastore": "storage", "type": "kind"}, "snapshots": {"ram_usage": "age"}, "changes": {"owner": "user", "type": "kind"},
         "audit": {"owner": "user"}, "physical": {"host": "name", "type": "kind", "os": "os"}, "missing_backup": {}, "idle": {}}


def fmt(v, kind, L):
    """Plain text of a value (sentences; the table is formatted in the page)."""
    if v in (None, ""):
        return "—"
    dec = lambda x: x.replace(".", L(",", "."))  # noqa: E731
    if kind == "gb":
        return dec(f"{v / 1024:.1f}") + " TB" if v >= 1024 else dec(f"{v:g}") + " GB"
    if kind == "pct":
        return L(f"%{v:.0f}", f"{v:.0f}%")
    if kind == "days":
        return f"{v} " + L("gün", "days")
    if kind == "yesno":
        return L("evet", "yes") if v == "yes" else L("hayır", "no")
    if kind == "date":
        return L(".".join(reversed(str(v)[:10].split("-"))), str(v)[:10])
    if kind == "state":
        return {"running": L("çalışıyor", "running"), "stopped": L("kapalı", "stopped"), "suspended": L("askıda", "suspended"), "online": L("çevrimiçi", "online"),
                "offline": L("erişilemiyor", "not reachable"), "maintenance": L("bakımda", "in maintenance"), "eol": L("bitti", "ended"), "soon": L("yakında bitiyor", "ending soon"),
                "supported": L("destekli", "supported"), "extended": L("uzatılmış", "extended"), "unknown": L("bilinmiyor", "unknown"), "none": L("yok", "none"), "success": L("başarılı", "ok"), "error": L("hatalı", "failed"),
                "degraded": L("eksik host", "host missing"), "critical": L("kritik", "critical"), "high": L("yüksek", "high"), "medium": L("orta", "medium"), "low": L("düşük", "low"),
                "active": L("aktif", "active")}.get(v, str(v))
    return dec(f"{v:g}") if isinstance(v, float) else str(v)


# ---------- finding records ----------
LISTS = ("datastore", "network", "vlan", "tag", "ip", "mac")


def _token(f):
    """One filter -> one token of the VM search box, or None."""
    field, op, val = f["field"], f["op"], f["value"]
    key, neg = TO_SEARCH.get(field, field), "-" if op in ("not", "filled") else ""
    if field in ("vuln", "kev"):
        yes = {"empty": False, "filled": True}.get(op, (val.lower() in YES) != (op == "not"))
        return key + ":" + (("var" if yes else "yok") if field == "vuln" else ("evet" if yes else "hayir"))
    if op in ("empty", "filled"):
        return f"{neg}{key}:yok"
    if field in NUMERIC:
        return f"{'-' if op == 'not' else ''}{key}:{CMP[op]}{val}"
    parts = [p.strip() for p in val.split(",") if p.strip()]
    if field in ("status", "support"):
        words = STATUS_MAP if field == "status" else SUPPORT_MAP
        parts = [words.get(p.lower(), p.lower()) for p in parts]
    if field == "type":
        parts = [re.sub(r"^=?(vmware|vsphere|esxi)$", "vcenter", p.lower()) for p in parts]
    val = ",".join(parts)
    return None if not val else f'{neg}{key}:"{val}"' if re.search(r"\s", val) else f"{neg}{key}:{val}"


def _os(want, text):
    """"centos 7" fits "CentOS Linux 7 (Core)", "ubuntu 22" fits "Ubuntu 22.04"; "linux" is a family."""
    if want in OS_ALIASES:
        return any(a in text for a in OS_ALIASES[want])
    rx = ".*".join(r"(?<![\d.])" + re.escape(w) + r"(?!\d)" if w[0].isdigit() else re.escape(w) for w in want.split())
    return re.search(rx, text) is not None


def _match(rec, f):
    v, op, val = rec.get(f["field"]), f["op"], f["value"]
    if op in ("empty", "filled"):
        return (v in (None, "", "unknown")) == (op == "empty")
    if f["field"] in NUMERIC:
        if v is None:
            return False
        x = float(val)
        return {"gt": v > x, "gte": v >= x, "lt": v < x, "lte": v <= x, "is": round(v) == round(x), "not": round(v) != round(x)}[op]
    text = str(v or "").lower()
    if f["field"] == "os" and "=" not in val:
        return any(_os(p.strip().lower(), text) for p in val.split(",") if p.strip()) != (op == "not")
    if f["field"] in ("ip", "ilo_ip") and "=" not in val and "*" not in val:       # whole numbers: "26.21" is not in "26.212"
        return any(re.search(r"(?<!\d)" + re.escape(p.strip()) + (r"(?!\d)" if p.strip()[-1:].isdigit() else ""), text) for p in val.split(",") if p.strip()) != (op == "not")
    if "*" in val and f["field"] == "ip":
        ips = [x.strip() for x in text.split(",")]
        return any(x.endswith(p.strip().lstrip("*")) if p.strip().startswith("*") else x.startswith(p.strip().rstrip("*")) for x in ips for p in val.split(",") if p.strip("* ")) != (op == "not")
    if "*" in val:
        hit = any(text.startswith(p.rstrip("*")) if p.endswith("*") else text.endswith(p.lstrip("*")) if p.startswith("*") else p in text
                  for p in (p.strip().lower() for p in val.split(",")) if p.strip("*"))
        return hit != (op == "not")
    hit = any((text == p[1:] or p[1:] in [x.strip() for x in text.split(",")]) if p.startswith("=") else p in text
              for p in (p.strip().lower() for p in val.split(",")) if p)
    return hit != (op == "not")


def fits(target, rec, f):
    """Does one record meet one condition?"""
    return _match(rec, _prepare(target, f))


def _prepare(target, f):
    """Words of the question -> words of the records."""
    f = {**f, "field": ALIAS.get(target, {}).get(f["field"], f["field"])}
    v = f["value"].lower()
    if f["field"] == "status":
        f["value"] = {"hosts": {"running": "online", "stopped": "offline"}, "platforms": {"offline": "error", "failed": "error", "online": "success", "ok": "success"}}.get(target, {}).get(v, f["value"])
    if f["field"] == "type":
        f["value"] = re.sub(r"\b(vmware|vsphere|esxi)\b", "vcenter", v)
    if f["field"] in ("shared", "protected", "n1", "kev", "vuln") and f["op"] in ("is", "not"):
        f["value"] = "yes" if v in YES else "no"
    if target == "physical" and f["field"] == "kind":
        f["value"] = ",".join({"server": "sunucu,server", "storage": "depolama,storage", "switch": "switch", "san": "switch", "backup": "yedek,backup"}.get(p.strip(), p) for p in v.split(","))
    return f


def select(db, plan, L, role="viewer", cache=None):
    """-> (records, conditions not applied, search text, everything applied in the link?)"""
    target, bad = plan["target"], []
    fs = [_prepare(target, f) for f in plan["filters"]]
    any_cluster = any(f["field"] == "cluster" or (target == "clusters" and f["field"] == "name") for f in fs)
    c = Ctx(db, L, any_cluster, plan["days"], role)
    loader, key = SOURCES[target][0], (target, any_cluster, plan["days"])
    q, tokens, rest, narrow = "", [], [], []
    if target == "vms":
        exact = []
        for f in fs:
            if f["field"] in ("ram", "disk") and f["op"] == "is":           # 7.9 GB is an "8 GB" machine
                v = float(f["value"])
                exact += [{**f, "op": op, "value": f"{x:.1f}"} for op, x in (("gte", v - max(.3, v * .03)), ("lte", v + max(.3, v * .03)))]
            else:
                exact.append(f)
        for f in exact:
            if f["field"] == "os" and "=" not in f["value"] and re.search(r"\d", f["value"]):
                narrow.append(f)
                if f["op"] == "not":
                    continue
                f = {**f, "value": ",".join(re.split(r"\s*\d", p)[0].strip() or p.strip() for p in f["value"].split(","))}
            if f["field"] == "ip" and "=" not in f["value"] and "*" not in f["value"]:
                narrow.append(f)
                if f["op"] == "not":
                    continue
            if "*" in f["value"]:
                narrow.append(f)
                if f["op"] == "not":
                    continue
                f = {**f, "value": f["value"].replace("*", "")}
            if f["field"] in LISTS and "=" in f["value"]:
                # one VM can hold several of these ("ds1, ds2"): search wide, then keep the exact ones
                narrow.append(f)
                if f["op"] == "not":
                    continue
                f = {**f, "value": f["value"].replace("=", "")}
            exact_os = f["field"] == "os" and f["value"].startswith("=")      # a bar of "by OS"
            f = {**f, "field": "os_name"} if exact_os else f
            tok = None if exact_os else _token(f) if f["field"] in ("vuln", "kev", "cve") or f["field"] not in ("uptime", "age", "date", "dns", "arch", "support_until", "tag", "notes") else None
            m = re.match(r'-?(\w+):"?([^"]*)"?$', tok) if tok else None
            if m and (m.group(1) not in NUMERIC_MAP or NUM_RE.match(m.group(2)) or m.group(2) == "yok") and _field_condition(m.group(1), m.group(2)) is not None:
                tokens.append(tok)
            else:
                rest.append(f)
        q = " ".join(dict.fromkeys(tokens))
        if q:
            from ..api.clusters import hidden_vm_filter
            base = db.query(VirtualMachine)
            cond = None if any_cluster else hidden_vm_filter(db, VirtualMachine)
            recs = loader(c, apply_vm_search(base if cond is None else base.filter(cond), q))
        elif cache is not None and key in cache:
            recs = cache[key]
        else:
            recs = loader(c)
    else:
        rest = fs
        recs = cache[key] if cache is not None and key in cache else loader(c)
    if cache is not None and not q:
        cache[key] = recs
    if target == "vms" and any(f["field"] == "severity" for f in rest):
        for f in [f for f in rest if f["field"] == "severity"]:
            ids = {i for i, in db.query(VmVuln.vm_id).filter(VmVuln.closed_at.is_(None), VmVuln.severity.in_([p.strip().lower() for p in f["value"].split(",")])).distinct()}
            recs = [r for r in recs if (r["id"] in ids) != (f["op"] == "not")]
        rest, sev = [f for f in rest if f["field"] != "severity"], True
    else:
        sev = False
    if target in ("snapshots", "backups", "idle") and recs and "id" in recs[0]:
        ask = {f["field"] for f in rest} | {plan["group_by"], plan["sort"]} - {""}
        if any(k in COLS and k not in recs[0] for k in ask):                # a snapshot's machine may be asked for too
            vm = {v["id"]: v for v in data.vms(Ctx(db, L, True))}
            recs = [{**vm[r["id"]], **r} for r in recs if r["id"] in vm]
    known = set(recs[0]) if recs else None
    use = []
    for f in rest:
        if known is not None and f["field"] not in known:
            bad.append(f)
        else:
            use.append(f)
    recs = [r for r in recs if all(_match(r, f) for f in use)]
    wide = len(recs)
    recs = [r for r in recs if all(_match(r, f) for f in narrow)]
    if rest and target == "vms" and all(f["field"] in ("tag", "notes") for f in rest):
        # platform tags and guest notes count here too; the page link is only right when its search finds the same
        q2 = " ".join([q] + [_token({**f, "value": f["value"].replace("=", "")}) or "" for f in rest]).strip()
        if len(recs) == wide and len(loader(c, apply_vm_search(db.query(VirtualMachine), q2))) == len(recs):
            q, rest = q2, []
    rest = rest or sev or len(recs) != wide                 # the list page would show more: no link
    if target == "snapshots" and plan["days"]:
        recs = [r for r in recs if (r["age"] or 0) >= plan["days"]]
    if target == "backups" and plan["days"]:
        recs = [r for r in recs if r["age"] is not None and r["age"] <= plan["days"]]
    s, desc = (ALIAS.get(target, {}).get(plan["sort"], plan["sort"]), plan["desc"]) if plan["sort"] else SOURCES[target][5]
    if recs and s in recs[0]:
        have = [r for r in recs if r[s] not in (None, "")]
        have.sort(key=lambda r: r[s].lower() if isinstance(r[s], str) else r[s], reverse=desc)
        recs = have + [r for r in recs if r[s] in (None, "")]
    return recs, bad, q, not rest


# ---------- pieces ----------
def _cond_text(f, L):
    label, kind = (COLS[f["field"]][0 if L("tr", "en") == "tr" else 1], COLS[f["field"]][2]) if f["field"] in COLS else (f["field"], "text")
    if f["op"] in ("empty", "filled"):
        return label + ": " + (L("boş", "empty") if f["op"] == "empty" else L("dolu", "filled"))
    v = " / ".join(p.strip().lstrip("=") for p in f["value"].split(","))
    if "*" in v:
        v = (L("başı ", "starts with ") if v.endswith("*") else L("sonu ", "ends with ")) + v.replace("*", "")
    if f["field"] in NUMERIC:
        v = fmt(float(f["value"]), "num" if kind == "num" else kind, L) if kind != "days" else f"{float(f['value']):g} " + L("gün", "days")
        return f"{label} {({'is': '=', 'not': '≠', 'gt': '>', 'gte': '≥', 'lt': '<', 'lte': '≤'})[f['op']]} {v}"
    if kind in ("state", "yesno"):
        v = fmt({"evet": "yes", "var": "yes", "true": "yes"}.get(v.lower(), v.lower()), kind, L)
    return f"{label}{' ≠ ' if f['op'] == 'not' else ': '}{v}"


def _chips(plan, L):
    lab = lambda k: COLS[k][0 if L("tr", "en") == "tr" else 1] if k in COLS else k  # noqa: E731
    out = [{"t": "f", "i": i, "label": _cond_text(f, L)} for i, f in enumerate(plan["filters"])]
    if 0 < plan["days"] < 3650 and plan["target"] in ("changes", "snapshots", "backups", "missing_backup", "audit"):
        d = plan["days"]
        out.append({"t": "d", "label": L(f"{d} günden eski", f"older than {d} days") if plan["target"] == "snapshots" else L(f"son {d} gün", f"last {d} days")})
    if plan["group_by"]:
        out.append({"t": "g", "label": L("gruplama: ", "by ") + lab(plan["group_by"])})
    if plan["sort"]:
        out.append({"t": "s", "label": L("sıralama: ", "sorted by ") + lab(plan["sort"]) + (" ↓" if plan["desc"] else " ↑")})
    return out


def _totals(target, recs, L):
    s = lambda k: sum(r.get(k) or 0 for r in recs)  # noqa: E731
    gb = lambda v: fmt(round(v, 1), "gb", L)  # noqa: E731
    if target in ("vms", "idle"):
        return [["vCPU", f"{s('cpu'):,}".replace(",", L(".", ","))], ["RAM", gb(s("ram"))], ["Disk", gb(s("disk"))]]
    if target == "hosts":
        return [["VM", str(s("vm_count"))], [L("Çekirdek", "Cores"), str(s("cpu"))], ["RAM", gb(s("ram"))], [L("Boş RAM", "Free RAM"), gb(s("ram_free"))]]
    if target == "clusters":
        return [["Host", str(s("host_count"))], ["VM", str(s("vm_count"))], [L("Boş RAM", "Free RAM"), gb(s("ram_free"))]]
    if target == "datastores":
        return [[L("Kapasite", "Capacity"), gb(s("disk"))], [L("Boş", "Free"), gb(s("disk_free"))]]
    if target == "backups":
        return [[L("Toplam boyut", "Total size"), gb(s("disk"))], [L("Makine", "Machines"), str(len({(r["platform"], r["name"]) for r in recs}))]]
    if target == "changes":
        n = OrderedDict()
        for r in recs:
            n[r["change"]] = n.get(r["change"], 0) + 1
        return [[L(*data.KINDS[k]), str(v)] for k, v in sorted(n.items(), key=lambda x: -x[1])] if len(n) > 1 else []
    return []


def _groups(recs, plan, L):
    g, m = plan["group_by"], plan["sort"] if plan["sort"] in NUMERIC else ""
    field = ALIAS.get(plan["target"], {}).get(g, g)
    src = "os_name" if g == "os" and "os_name" in recs[0] else field
    if src not in recs[0]:
        return None
    mean, bag = m.endswith("_usage") or m in ("vcpu_ratio", "uptime", "age"), {}
    for r in recs:
        vals = [x.strip() for x in str(r[src] or "").split(",")] if src in ("datastore", "vlan", "network", "tag", "ip") else [str(r[src] or "")]
        for v in set(vals):
            bag.setdefault(v, []).append(r)
    if g == "ip":                                       # only addresses used more than once
        bag = {k: rs for k, rs in bag.items() if k and len(rs) > 1}
    out = []
    for k, rs in bag.items():
        val = [r.get(m) for r in rs if r.get(m) is not None] if m else None
        size = len(rs) if not m else round(sum(val) / len(val), 1) if mean and val else round(sum(val), 1) if val else 0
        # every bar can be opened: "=" keeps it to exactly these records
        kind = COLS.get(field, ("", "", "text"))[2]
        shown = L(*data.KINDS[k]) if g == "change" and k in data.KINDS else fmt(k, kind, L) if k else L("(boş)", "(empty)")
        out.append({"key": shown, "count": len(rs), "value": size, "f": {"field": g, "op": "is" if k else "empty", "value": "=" + k if k else ""}})
    out.sort(key=lambda x: (-x["value"] if plan["desc"] or not m else x["value"], x["key"].lower()))
    lab = COLS[m] if m else None
    return {"items": out, "kind": lab[2] if lab else "num", "measure": "" if not lab else (L("ortalama ", "average ") if mean else L("toplam ", "total ")) + lab[0 if L("tr", "en") == "tr" else 1]}


def _table(target, recs, plan, L, limit, asked=()):
    base = list(SOURCES[target][4])
    extra = [ALIAS.get(target, {}).get(f["field"], f["field"]) for f in plan["filters"]] + [ALIAS.get(target, {}).get(plan["sort"], plan["sort"])]
    cols = [k for k in base if k in recs[0]]
    for k in dict.fromkeys(extra):
        if k in COLS and k in recs[0] and k not in cols:
            cols.insert(min(len(cols), 3), k)
    extra += [k for k in asked if k in COLS and k in recs[0]]
    for k in extra:                                     # "makinelerin sahipleri": the asked property is a column
        if k in COLS and k in recs[0] and k not in cols:
            cols.insert(1, k)
    drop = [k for k in ("platform", "kind", "switch", "host", "ip") if k in cols and k not in extra]
    while len(cols) > 8 and drop:
        cols.remove(drop.pop())
    lang = 0 if L("tr", "en") == "tr" else 1
    rows = []
    for r in recs[:limit]:
        row = {"c": [r[k] for k in cols]}
        if r.get("id") and target in ("vms", "snapshots", "backups", "missing_backup", "idle"):
            row["vm"] = r["id"]
        elif target == "hosts":
            row["url"] = f"/topology#h{r['id']}"
        elif target == "datastores":
            row["url"] = f"/topology#d{r['id']}"
        if target in ("hosts", "clusters", "datastores", "platforms"):
            row["ask"] = {"target": target, "filters": [{"field": "name", "op": "is", "value": "=" + r["name"]}]}
        if target in ("vms", "hosts"):
            row["state"] = r["status"]
        rows.append(row)
    return {"cols": [{"k": k, "l": COLS[k][lang], "t": COLS[k][2]} for k in cols], "rows": rows}


# ---------- one object ----------
ASK = [("ram", r"\bram|bellek|memory"), ("cpu", r"\bv?cpu|işlemci|çekirdek say"), ("disk", r"\bdisk"), ("ip", r"\bip\b|\bip[' ]?(?:si|sini|adres)|\bip(?:ler|leri|lerini|si|sini)\b"), ("mac", r"\bmac\b"),
       ("dns", r"\bdns"), ("host", r"\bhost|hangi (?:fiziksel|esxi|node)|nere(?:de|si)|which node|\bwhere\b"), ("cluster", r"cluster|nere(?:de|si)|\bwhere\b"), ("datastore", r"datastore|hangi depo"),
       ("vlan", r"vlan"), ("network", r"\bağ|network"), ("os", r"işletim sistem|\bos\b|operating"), ("kernel", r"kernel|çekirdek sür"), ("owner", r"sahib|sahip|kime ait|kimin|owner|\bowns"),
       ("uptime", r"uptime|kaç gündür (?:açık|çalış)|ne zaman (?:açıl|başla|reboot|yeniden)|en son ne zaman (?:açıl|kapan)"), ("created", r"ne zaman (?:oluştur|kurul|açılmış)|kim (?:oluştur|kur|aç)|who created|when .*created"),
       ("backup", r"yede[kğ]|backup"), ("snap", r"snapshot"), ("cves", r"cve|zafiyet|açı[kğ](?:lar|ı var)|vulnerab"), ("support", r"destek|support|eol"), ("agent", r"agent|tools"),
       ("notes", r"\bnot(?:u|lar|es)?\b|açıklama"), ("tag", r"etiket|\btag"), ("status", r"açık mı|kapalı mı|çalışıyor mu|durum|is .* (?:running|up)|status"), ("pool", r"pool"), ("folder", r"klasör|folder"),
       ("platform", r"platform|vcenter|vmware|proxmox|nere(?:de|si)|\bwhere\b"), ("vm_count", r"kaç (?:makine|vm|sunucu)|how many"), ("ram_free", r"boş ram|free ram"), ("disk_free", r"boş (?:alan|yer)|free space"), ("hardware", r"donanım|model|hardware"),
       ("serial", r"seri"), ("location", r"nere(?:de|si)|\bwhere\b|konum|lokasyon|dolap|rack|location"), ("log", r"değiş|geçmiş|history|changed"), ("vmid", r"vm ?id")]


def _asked(question):
    q = question.lower()
    return [k for k, rx in ASK if re.search(rx, q)]


def _item(k, v, L, kind=None, label=None):
    c = COLS.get(k, (k, k, "text"))
    return {"k": k, "l": label or c[0 if L("tr", "en") == "tr" else 1], "v": v, "t": kind or c[2]}


def _profile(db, target, r, question, L, out):
    """Everything known about one VM / host / cluster / datastore..., asked parts first."""
    skip = {"id", "cve", "vuln", "kev", "date", "age", "_boot", "kev_count", "vuln_status", "tools_version", "os_name", "open_cves", "name", "running", "error"} if target == "vms" else {"id", "name", "running", "status" if target == "clusters" else ""}
    items = [_item(k, r[k], L) for k in COLS if k in r and k not in skip and r[k] not in (None, "", "unknown")]
    if target == "vms":
        snaps, backup, lists, log = data.vm_extras(db, r["id"])
        now = datetime.utcnow()
        made = next((x for x in log if x.change_type == "created"), None)
        if r["date"]:
            items.append(_item("created", fmt(r["date"], "date", L) + (f" · {made.actor}" if made and made.actor else ""), L, "text", L("Oluşturulma", "Created")))
        items.append(_item("snap", L("yok", "none") if not snaps else f"{len(snaps)} · " + L("en eskisi ", "oldest ") + fmt(data._days(min(s.created_at for s in snaps if s.created_at), now), "days", L)
                           if any(s.created_at for s in snaps) or not snaps else str(len(snaps)), L, "text", "Snapshot"))
        items.append(_item("backup", (fmt(data._days(backup.created_at, now), "days", L) + L(" önce", " ago") + (f" · {backup.storage}" if backup.storage else "")) if backup and backup.created_at
                           else L("yok", "none") if lists else L("bu platformdan yedek bilgisi gelmiyor", "this platform reports no backups"), L, "text", L("Son yedek", "Last backup")))
        cv = {"evaluated": (L(f"{r['open_cves']} düzeltilebilir", f"{r['open_cves']} fixable") + (L(f", {r['kev_count']} istismar edilen", f", {r['kev_count']} exploited") if r["kev_count"] else "")) if r["open_cves"] else L("düzeltilecek açık yok", "nothing to fix")}
        items.append(_item("cves", cv.get(r["vuln_status"], L("değerlendirilemedi", "not evaluated")), L, "text", L("Zafiyet", "Vulnerabilities")))
        out["log"] = [{"date": data.to_iso(x.changed_at), "who": x.actor or "", "text": _log_text(x, L)} for x in log[:5]]
        pts = data.usage_series(db, r["id"])
        if len(pts) > 2:
            out["series"] = {"x": [p[0] for p in pts], "lines": [{"l": "CPU", "y": [p[1] for p in pts]}, {"l": "RAM", "y": [data._pct(p[2], (r["ram"] or 0) * 1024) for p in pts]}],
                             "title": L("Son 30 gün, günlük ortalama", "Last 30 days, daily average")}
        out["vm"] = r["id"]
    if target == "platforms" and r.get("error"):
        out["notes"].append(r["error"])
    if target in ("hosts", "clusters"):
        for i in items:
            i["l"] = L("Çekirdek", "Cores") if i["k"] == "cpu" else i["l"]
    items = [i for i in items if not (target == "clusters" and i["k"] == "cluster") and not (target == "platforms" and i["k"] == "platform")]
    if target == "hosts" and r["running"]:
        rest = [h for h in data.hosts(Ctx(db, L, True)) if r["cluster"] and h["cluster"] == r["cluster"] and h["id"] != r["id"] and h["status"] == "online"]
        free = round(sum(h["_ram"] - h["_used"] for h in rest) / 1024, 1)
        need = round(r["_used"] / 1024, 1)
        out["notes"].append(L(f"Bu host düşerse {r['running']} çalışan makine etkilenir.", f"If this host fails, {r['running']} running machines are affected.") + (
            L(f" Gereken RAM {fmt(need, 'gb', L)}, diğer host'larda boş {fmt(free, 'gb', L)}: {'sığar' if free >= need else 'sığmaz'}.",
              f" RAM needed {fmt(need, 'gb', L)}, free on the other hosts {fmt(free, 'gb', L)}: {'fits' if free >= need else 'does not fit'}.") if rest and need else ""))
    ask = [k for k in _asked(question) if k != {"hosts": "host", "clusters": "cluster", "datastores": "datastore", "platforms": "platform"}.get(target)]
    for i in items:
        i["hit"] = i["k"] in ask or (i["k"] == "ram_usage" and "ram" in ask and target == "vms") or (i["k"] == "cpu_usage" and "cpu" in ask and target == "vms")
    items.sort(key=lambda i: not i["hit"])
    hits = [i for i in items if i["hit"]]
    if hits and len(hits) <= 5:
        out["text"] = f"{r['name']} · " + ", ".join(f"{i['l']}: {fmt(i['v'], i['t'], L)}" for i in hits)
        up, ql = r.get("status") in ("running", "online", "success"), question.lower()
        if re.search(r"(?:çalış|calis|açık|acik|ayakta)\w* m[ıiuü]|^is .*(?:running|up|on)\b", ql):
            out["text"] = L("Evet. " if up else "Hayır. ", "Yes. " if up else "No. ") + out["text"]
        elif re.search(r"kapal[ıi] m[ıi]|^is .*(?:stopped|off|down)\b", ql):
            out["text"] = L("Hayır. " if up else "Evet. ", "No. " if up else "Yes. ") + out["text"]
    elif target == "vms":
        out["text"] = f"{r['name']}: {r['cpu'] or '?'} vCPU, {fmt(r['ram'], 'gb', L)} RAM, {fmt(r['disk'], 'gb', L)} disk, {fmt(r['status'], 'state', L)}."
    else:
        out["text"] = r["name"] + ": " + ", ".join(f"{i['l']} {fmt(i['v'], i['t'], L)}" for i in items if i["k"] in ("host_count", "vm_count", "cpu_usage", "ram_usage", "disk_usage", "disk_free", "status"))
    if target == "vms" and "created" in ask and not (made and made.actor) and re.search(r"\bkim\b|\bwho\b", question.lower()):
        out["notes"].append(L("Kimin oluşturduğu kayıtlı değil; uygulama bunu yalnız izlemeye başladıktan sonraki işlemler için bilir.", "Who created it is not recorded; that is known only for events since the application started watching."))
    if hits and target == "hosts" and not re.search(r"düş|çök|dus|cok|kapan|kapat|bak[ıi]m|maint|fail|down|sığ|sig", question.lower()):
        out["notes"] = [n for n in out["notes"] if not n.startswith(("Bu host", "If this host"))]
    if "log" in ask and out.get("log"):
        out["text"] = r["name"] + " · " + L("son değişiklik: ", "last change: ") + out["log"][0]["text"] + (f" ({out['log'][0]['who']})" if out["log"][0]["who"] else "")
    if target in ("hosts", "clusters") and re.search(r"düş(er|se)|çök|kapan[ıi]rsa|kapat[ıi]rsa|bak[ıi]ma|maintenance|gider?se|kaybed|fails?\b|goes down|lose", question.lower()):
        fall = next((n for n in out["notes"] if n.startswith(("Bu host", "If this host"))), None)
        if fall:
            out["text"] = f"{r['name']} · {fall}"
            out["notes"].remove(fall)
    if target == "clusters" and r["_spare"] is not None:
        a = fmt(abs(r["_spare"]), "gb", L)
        out["notes"].append(L(f"En büyük host düşerse kullanılan RAM sığar, {a} boş kalır.", f"RAM in use still fits if the largest host fails, {a} stays free.") if r["_spare"] >= 0
                            else L(f"En büyük host düşerse {a} RAM eksik kalır.", f"{a} of RAM is missing if the largest host fails."))
    out["profile"] = items


def _log_text(x, L):
    k = data._kind(x)
    if x.field and k not in ("created", "deleted"):
        name = {"cpu_count": "CPU", "ram_mb": "RAM", "disk_total_gb": "Disk", "power_state": L("durum", "state"), "ip_addresses": "IP"}.get(x.field, x.field)
        conv = (lambda v: data._value(x.field, v)) if x.field in ("cpu_count", "ram_mb", "disk_total_gb") else (lambda v: (v or "—")[:50])
        return f"{name}: {conv(x.old_value)} → {conv(x.new_value)}"
    return L(*data.KINDS[k])


# ---------- answers of their own shape ----------
def _p(target, *filters, **k):
    return clean({"target": target, "filters": [{"field": a, "op": b, "value": c} for a, b, c in filters], **k})


def _summary(db, L, role):
    cache, cards, warn = {}, [], []
    vm, *_ = select(db, _p("vms"), L, role, cache)
    ho, *_ = select(db, _p("hosts"), L, role, cache)
    ds, *_ = select(db, _p("datastores"), L, role, cache)
    run_, used, ram = sum(1 for v in vm if v["status"] == "running"), sum(h["_used"] for h in ho), sum(h["_ram"] for h in ho)
    cap, free = sum(d["disk"] or 0 for d in ds), sum(d["disk_free"] or 0 for d in ds)
    cards = [{"l": L("Sanal makine", "Virtual machines"), "v": str(len(vm)), "s": L(f"{run_} çalışıyor", f"{run_} running"), "plan": _p("vms")},
             {"l": "Host", "v": str(len(ho)), "s": L(f"{sum(h['status'] == 'online' for h in ho)} çevrimiçi", f"{sum(h['status'] == 'online' for h in ho)} online"), "plan": _p("hosts")},
             {"l": L("RAM kullanımı", "RAM usage"), "v": fmt(data._pct(used, ram), "pct", L), "s": L("boş ", "free ") + fmt(round((ram - used) / 1024, 1), "gb", L), "plan": _p("clusters", sort="ram_free", desc=True)},
             {"l": L("Depolama", "Storage"), "v": fmt(data._pct(cap - free, cap), "pct", L), "s": L("boş ", "free ") + fmt(round(free, 1), "gb", L), "plan": _p("datastores", sort="disk_usage", desc=True)}]
    checks = [(2, L("platformun son senkronu başarısız", "platforms with a failed sync"), _p("platforms", ("status", "is", "error"))),
              (2, L("host erişilemiyor", "hosts not reachable"), _p("hosts", ("status", "is", "offline"))),
              (2, L("makinede istismar edilen açık var", "machines with an exploited vulnerability"), _p("vms", ("kev", "is", "yes"))),
              (1, L("datastore %85 üstünde dolu", "datastores more than 85% full"), _p("datastores", ("disk_usage", "gt", "85"), sort="disk_usage", desc=True)),
              (1, L("cluster en büyük host'unu kaybederse RAM yetmez", "clusters lack RAM if the largest host fails"), _p("clusters", ("n1", "is", "no"))),
              (1, L("makinenin işletim sistemi desteği bitmiş", "machines with an unsupported OS"), _p("vms", ("support", "is", "eol"))),
              (1, L("çalışan makinenin 3 gündür yedeği yok", "running machines without a backup for 3 days"), _p("missing_backup", days=3)),
              (0, L("snapshot 30 günden eski", "snapshots older than 30 days"), _p("snapshots", days=30)),
              (0, L("çalışan makinede agent yok", "running machines without an agent"), _p("vms", ("status", "is", "running"), ("agent", "is", "none"))),
              (0, L("makinenin sahibi yazılmamış", "machines without an owner"), _p("vms", ("owner", "empty", "")))]
    for sev, text, p in checks:
        n = len(select(db, p, L, role, cache)[0])
        if n:
            warn.append({"sev": sev, "n": n, "text": text, "plan": p})
    head = [w for w in warn if w["sev"]]
    return {"cards": cards, "warn": warn, "total": len(warn), "text": L(f"{len(vm)} makine, {len(ho)} host. " + (f"{len(head)} konu dikkat istiyor." if head else "Acil bir şey yok."),
            f"{len(vm)} machines, {len(ho)} hosts. " + (f"{len(head)} things need attention." if head else "Nothing urgent."))}


def _capacity(db, L):
    from ..api.dashboard import insights
    fc, cards, soon = insights(no_local=0, db=db, user=None, all_idle=0)["forecast"], [], []
    for k, name in (("disk", L("Depolama", "Storage")), ("ram", "RAM"), ("cpu", "CPU")):
        d = fc[k]
        left = d["days_left"]
        cards.append({"l": name, "v": fmt(d["used_pct"], "pct", L), "s": L(f"bu hızla {left} gün yeter", f"{left} days left at this rate") if left is not None else L("veri toplanıyor", "collecting data") if d["status"] == "collecting" else L("dolma eğilimi yok", "no upward trend"),
                      "tone": {"crit": "bad", "warn": "warn"}.get(d["status"], "")})
        if left is not None:
            soon.append((left, name))
    pts = data.capacity_series(db)
    out = {"cards": cards, "total": 1, "text": (L("Bu gidişle önce ", "At this rate ") + min(soon)[1] + L(f" dolar: yaklaşık {min(soon)[0]} gün.", f" runs out first: about {min(soon)[0]} days.")) if soon
           else L("Tahmin için henüz yeterli gün yok.", "Not enough days for a forecast yet.") if fc["method"] == "collecting" else L("Şu an dolma eğilimi görünmüyor.", "No resource is heading for its limit."),
           "notes": [L("Tahmin, son 30 günün kullanımından düz çizgiyle hesaplanır.", "The forecast is a straight line through the last 30 days of usage.")]}
    if len(pts) > 2:
        out["series"] = {"x": [p[0] for p in pts], "lines": [{"l": L("Depolama", "Storage"), "y": [p[1] for p in pts]}, {"l": "RAM", "y": [p[2] for p in pts]}, {"l": "CPU", "y": [p[3] for p in pts]}], "title": L("Doluluk", "Usage")}
    return out


def _cves(db, plan, L, limit, notes):
    from .vuln_service import cve_page
    get = lambda k: next((f["value"].lstrip("=") for f in plan["filters"] if f["field"] == k and f["op"] == "is"), "")  # noqa: E731
    sev, kev = get("severity").split(",")[0].lower(), get("kev").lower() in YES
    for f in plan["filters"]:
        if f["field"] not in ("severity", "kev", "cve", "name", "score") or (f["op"] != "is" and f["field"] != "score"):
            notes.append(L(f"Uygulanamayan koşul: {_cond_text(f, L)}. CVE listesi yalnız önem, istismar ve CVE numarasına göre süzülür.", f"Not applied: {_cond_text(f, L)}. The CVE list filters by severity, exploited and CVE id only."))
    sevs = [s.strip() for s in get("severity").lower().split(",") if s.strip() in ("critical", "high", "medium", "low")]
    score = next((f for f in plan["filters"] if f["field"] == "score"), None)
    if len(sevs) > 1 or score:
        items, _n = cve_page(db, q=get("cve") or get("name"), kev_only=kev, severity="", page=1, per_page=None)
        items = [i for i in items if (not sevs or i.get("severity") in sevs) and (not score or _match({"score": i.get("score")}, score))]
        items, total = items[:limit], len(items)
    else:
        items, total = cve_page(db, q=get("cve") or get("name"), kev_only=kev, severity=sev if sev in ("critical", "high", "medium", "low") else "", page=1, per_page=limit)
    cols = [("cve", "CVE", "CVE", "text"), ("severity", "Önem", "Severity", "state"), ("score", "Puan", "Score", "num"), ("kev", "İstismar edilen", "Exploited", "yesno"),
            ("vms", "Etkilenen VM", "Affected VMs", "num"), ("fixable", "Düzeltilebilir VM", "Fixable VMs", "num"), ("summary", "Açıklama", "Summary", "text")]
    lang = 1 if L("tr", "en") == "tr" else 2
    rows = [{"c": [("yes" if i.get(k) else "no") if k == "kev" else (i.get(k) or "")[:140] if k == "summary" else i.get(k) for k, *_ in cols],
             "ask": {"target": "vms", "filters": [{"field": "cve", "op": "is", "value": i["cve"]}]}} for i in items]
    p = {"q": get("cve") or get("name"), "kev": "1" if kev else "", "severity": sev}
    return {"total": total, "table": {"cols": [{"k": c[0], "l": c[lang], "t": c[3]} for c in cols], "rows": rows} if rows else None, "url": "/vulns?" + urlencode({k: v for k, v in p.items() if v}),
            "text": L(f"Makinelerinizi etkileyen {total} CVE var.", f"{total} CVEs affect your machines.") if total else L("Bu koşula uyan açık CVE yok.", "No open CVE matches.")}


def _next(target, plan, total, L, single):
    """Follow-ups that make sense here; clicking one needs no model."""
    def alt(label, **k):
        p = {**plan, **k}
        p.pop("limit", None)
        return {"label": label, "plan": p}
    if target == "vms" and total > 1:
        return [n for n in (alt(L("Cluster'a göre", "By cluster"), group_by="cluster", sort=""), alt(L("İşletim sistemine göre", "By OS"), group_by="os", sort=""), alt(L("En çok RAM kullananlar", "Highest RAM usage"), group_by="", sort="ram_usage", desc=True),
                            alt(L("En uzun süredir açık olanlar", "Longest uptime"), group_by="", sort="uptime", desc=True), alt(L("Kapalı olanlar", "Only stopped"), filters=[f for f in plan["filters"] if f["field"] != "status"] + _p("vms", ("status", "is", "stopped"))["filters"]))
                if {k: n["plan"][k] for k in ("group_by", "sort", "filters")} != {k: plan[k] for k in ("group_by", "sort", "filters")}][:4]
    name = next((f["value"] for f in plan["filters"] if f["field"] in ("name", "host", "cluster", "datastore")), None)
    if target in ("hosts", "clusters", "datastores") and single and name:
        f = {"hosts": "host", "clusters": "cluster", "datastores": "datastore"}[target]
        out = [{"label": L("Makineleri", "Its machines"), "plan": _p("vms", (f, "is", name))}, {"label": L("En çok RAM kullanan makineleri", "Machines using most RAM"), "plan": _p("vms", (f, "is", name), sort="ram_usage", desc=True)}]
        if target == "clusters":
            out += [{"label": L("Host'ları", "Its hosts"), "plan": _p("hosts", ("cluster", "is", name))}, {"label": L("Son değişiklikler", "Recent changes"), "plan": _p("changes", ("cluster", "is", name), days=7)}]
        return out
    if target == "vms" and single and name:
        return [{"label": L("Son 30 gündeki değişiklikler", "Changes in the last 30 days"), "plan": _p("changes", ("name", "is", name), days=30)}, {"label": L("Yedekleri", "Its backups"), "plan": _p("backups", ("name", "is", name))},
                {"label": "Snapshot", "plan": _p("snapshots", ("name", "is", name))}]
    if target == "hosts" and total > 1:
        return [alt(L("En dolu olanlar", "Fullest first"), sort="ram_usage", desc=True, group_by=""), alt(L("En çok boş RAM", "Most free RAM"), sort="ram_free", desc=True, group_by="")]
    if target == "clusters" and total > 1:
        return [alt(L("En çok boş RAM", "Most free RAM"), sort="ram_free", desc=True), alt(L("vCPU yoğunluğu", "vCPU density"), sort="vcpu_ratio", desc=True)]
    if target == "changes" and total:
        return [alt(L("Kim yaptı", "By user"), group_by="user", sort=""), alt(L("Olay türüne göre", "By event"), group_by="change", sort=""), alt(L("Son 30 gün", "Last 30 days"), days=30)]
    if target == "datastores" and total > 1:
        return [alt(L("En dolu olanlar", "Fullest first"), sort="disk_usage", desc=True), {"label": L("Ne zaman dolar?", "When does it run out?"), "plan": _p("capacity")}]
    return []


# ---------- entry points ----------
def run(db, plan, lang="tr", question="", role="viewer", ents=()):
    def L(tr, en):
        return en if lang == "en" else tr
    plan = clean(plan)
    if plan.get("act"):                                  # a saved "bağlan": the links again, nothing opens by itself
        from .assistant_connect import run as links
        return links(db, plan, L, role)
    target, notes = plan["target"], []
    limit = plan.get("limit") or ROWS
    for text, _k, real, typo in ents:
        if typo:
            notes.append(L(f"“{text}” yok, “{real}” olarak arandı.", f"There is no “{text}”; searched for “{real}”."))
    out = {"target": target, "plan": plan, "notes": notes, "text": "", "total": 0}
    if target in ("none", "help"):
        topic = find_help(question) if target == "help" else None
        if topic:
            title, steps = topic["en" if lang == "en" else "tr"]
            return {**out, "text": title, "steps": steps, "url": topic["url"], "total": 1}
        return {**out, "help": True, "text": L("Bunu envanterden cevaplayamam.", "The inventory cannot answer that."), "steps": [
            L("Makineler, host'lar, cluster'lar, datastore'lar, ağlar, snapshot ve yedekler, değişiklik geçmişi, zafiyetler, fiziksel cihazlar, kapasite.",
              "Machines, hosts, clusters, datastores, networks, snapshots and backups, change history, vulnerabilities, physical devices, capacity."),
            L("Uygulamanın kullanımı: \"platform nasıl eklenir\" gibi.", "How to use the application, such as \"how do I add a platform\".")]}
    if target == "summary":
        r = _summary(db, L, role)
        return {**out, **r}
    if target == "capacity":
        r = _capacity(db, L)
        return {**out, **r, "url": "/", "notes": notes + r["notes"]}
    if target == "audit" and role != "admin":
        return {**out, "help": True, "text": L("Uygulama kayıtlarını yalnız yöneticiler görebilir.", "Only administrators can see the application records.")}
    if target == "vulnerabilities":
        r = _cves(db, plan, L, min(limit, 100), notes)
        return {**out, **r, "chips": _chips(plan, L), "limit": limit}

    cache = {}
    recs, bad, q, linked = select(db, plan, L, role, cache)
    for f in bad:
        notes.append(L(f"Uygulanamayan koşul: {_cond_text(f, L)}", f"Not applied: {_cond_text(f, L)}"))
    total, (_ld, tr, en, page, _c, _s) = len(recs), SOURCES[target]
    out.update(total=total, chips=_chips(plan, L), query=q, limit=limit, url=page)
    if target == "vms":
        s = VM_SORT_URL.get(plan["sort"], "")
        out["url"] = "/vms?" + urlencode({k: v for k, v in (("q", q), ("sort", s), ("order", ("desc" if plan["desc"] else "asc") if s else "")) if v}) if linked else ""
    if target == "idle" and total and recs[0]["score"] is None:
        notes.append(L("Henüz günlük kullanım verisi birikmedi; yalnız anlık CPU'ya bakıldı.", "No daily usage data yet; judged by current CPU only."))
    if target == "missing_backup":
        notes.append(L("Yedekler yalnız Proxmox / PBS'ten okunur; vCenter makineleri burada yoktur.", "Backups are read from Proxmox / PBS only; vCenter machines are not included."))
    if not total:
        d = plan["days"]
        out["text"] = {"changes": L(f"Son {d or 7} günde böyle bir kayıt yok.", f"No such record in the last {d or 7} days.") if d < 3650 else L("Böyle bir kayıt yok.", "No such record."), "missing_backup": L("Yedeği eksik çalışan makine yok.", "No running machine lacks a backup."),
                       "snapshots": L(f"{d} günden eski snapshot yok.", f"No snapshot is older than {d} days.") if d and not plan["filters"] else L("Snapshot yok.", "No snapshots.")}.get(
                           target, L(f"Bu koşullara uyan {tr} yok.", f"No {en} match."))
        out["next"] = _loosen(db, plan, L, role, cache)
        return out
    if bad and len(bad) == len(plan["filters"]) and not (plan["sort"] or plan["group_by"] or plan["days"]):
        # nothing of the question applies to this list: showing all of it would look like an answer
        what = ", ".join(_cond_text(f, L) for f in bad)
        return {**out, "total": 0, "url": "", "text": L(f"{what}: bu bilgi {tr} listesinde yok.", f"{what}: not known for {en}."), "notes": notes[:-len(bad)],
                "next": [{"label": L(f"Hepsini göster ({total})", f"Show all ({total})"), "plan": {**plan, "filters": []}}]}
    if total == 1 and target in ("vms", "hosts", "clusters", "datastores", "networks", "platforms", "physical"):
        _profile(db, target, recs[0], question, L, out)
        out["chips"] = [c for c in out["chips"] if c["t"] != "g"]
        if re.search(r"\bkaç (?:tane )?(?:makine|sunucu|vm|host|cluster|datastore)|how many", question.lower()):
            out["text"] = L(f"1 {tr}. ", "One. ") + out["text"]
        out["next"] = _next(target, plan, 1, L, True)
        return out
    out["facts"] = _totals(target, recs, L)
    lead = _lead(target, recs, plan, question, L)
    if target == "vms":
        on = sum(1 for r in recs if r["status"] == "running")
        asked_state = any(f["field"] == "status" for f in plan["filters"])
        nm = [f for f in plan["filters"] if f["field"] == "name" and f["op"] == "is" and not f["value"].startswith("=")]
        who = "" if not nm else _name_phrase(nm[0]["value"], "tr") + " "
        who = who[:1].upper() + who[1:]
        state_tr, state_en = ("hepsi çalışıyor", "all running") if on == total else ("hiçbiri çalışmıyor", "none running") if not on else (f"{on} tanesi çalışıyor", f"{on} running")
        en = en if not nm else en + " " + _name_phrase(nm[0]["value"], "en")
        out["text"] = L(f"{who}{total} {tr}" + ("." if asked_state else f", {state_tr}."), f"{total} {en}" + ("." if asked_state else f", {state_en}."))
        fam = next((f for f in plan["filters"] if f["field"] == "os" and f["op"] == "is" and "," in f["value"] and "=" not in f["value"]), None)
        if fam:
            out["text"] += " " + ", ".join(f"{p.strip().title()}: {sum(_os(p.strip().lower(), r['os'].lower()) for r in recs)}" for p in fam["value"].split(",")) + "."
        if re.search(r"yüzde kaç|yuzde kac|% ?kaç|what percent", question.lower()) and plan["filters"]:
            whole = len(select(db, {**plan, "filters": []}, L, role)[0])
            out["text"] += L(f" {whole} makinenin %{100 * total / whole:.0f}'i." if whole else "", f" {100 * total / whole:.0f}% of {whole} machines." if whole else "")
    elif target == "snapshots":
        m = len({(r["platform"], r["name"]) for r in recs})
        out["text"] = L(f"{m} makinede {total} snapshot var.", f"{total} snapshots on {m} machines.")
    elif target == "changes":
        out["text"] = L(f"Son {plan['days'] or 7} günde {total} kayıt.", f"{total} records in the last {plan['days'] or 7} days.") if plan["days"] < 3650 else L(f"{total} kayıt.", f"{total} records.")
    elif target == "missing_backup":
        out["text"] = L(f"Son {plan['days'] or 3} günde yedeği alınmamış {total} çalışan makine var.", f"{total} running machines have no backup in the last {plan['days'] or 3} days.")
    else:
        out["text"] = L(f"{total} {tr}.", f"{total} {en}.")
    out["text"] = (lead + " " if lead else "") + out["text"]
    asked = _asked(question)
    where = re.search(r"hang[iı]|nere(?:de|si)|kim|which|what|where|who", question.lower())
    listed = plan["group_by"] and where and not plan["sort"] and total <= 20 and plan["group_by"] not in ("ip", "status")
    if listed or (where and not plan["group_by"] and not plan.get("calc")):
        out["text"] += _shared(recs, [plan["group_by"]] if listed else asked, plan, L)
    if listed:
        out["chips"] = [c for c in out["chips"] if c["t"] != "g"]
    if plan["group_by"] and not listed:
        g = _groups(recs, plan, L)
        if g and not g["items"]:
            out.update(total=0, facts=[], text=L("Aynı IP'yi kullanan makine yok.", "No two machines share an IP address."))
            return out
        if g:
            if plan["group_by"] == "ip":
                out["text"] = L(f"{len(g['items'])} IP adresi birden fazla makinede görünüyor.", f"{len(g['items'])} IP addresses appear on more than one machine.")
            top = next((x for x in g["items"] if x["f"]["value"]), g["items"][0])
            if (plan["desc"] or not plan["sort"]) and top["value"] and any(x["value"] < top["value"] for x in g["items"]):
                v = fmt(top["value"], g["kind"], L)
                out["text"] += L(f" En {'yüksek' if g['kind'] == 'pct' else 'çok'}: {top['key']} ({v}).", f" {'Highest' if g['kind'] == 'pct' else 'Most'}: {top['key']} ({v}).")
            out["groups"] = g
            out["next"] = _next(target, plan, total, L, False)
            return out
        notes.append(L("Bu listede o gruplama yok.", "This list cannot be grouped that way."))
    out["table"] = _table(target, recs, plan, L, limit, ([plan["group_by"]] if listed else []) + asked)
    out["next"] = _next(target, plan, total, L, False)
    return out


def _shared(recs, keys, plan, L):
    """"kafka hangi clusterda": the asked property of several records in one sentence."""
    out, used = "", {f["field"] for f in plan["filters"]} | {{"clusters": "cluster", "platforms": "platform", "hosts": "host", "datastores": "datastore", "networks": "network"}.get(plan["target"], "")}
    for k in [k for k in dict.fromkeys(keys) if k in COLS and COLS[k][2] == "text" and k in recs[0] and k not in used][:3]:
        n = OrderedDict()
        for r in recs:
            for v in {x.strip() for x in str(r[k] or "").split(",")}:
                n[v] = n.get(v, 0) + 1
        if len(n) <= 6:
            lab = COLS[k][0 if L("tr", "en") == "tr" else 1]
            top = sorted(n.items(), key=lambda x: -x[1])
            out += f" {lab}: " + (", ".join(f"{v or L('(boş)', '(empty)')} ({c})" for v, c in top) if len(n) > 1 else (top[0][0] or "—")) + "."
    return out


def _name_phrase(v, lang):
    word = " / ".join(p.strip("*") for p in v.split(","))
    if lang == "en":
        return ("starting with" if v.endswith("*") else "ending with" if v.startswith("*") else "with") + f" “{word}”" + ("" if "*" in v else " in the name")
    return (f"adı “{word}” ile başlayan" if v.endswith("*") else f"adı “{word}” ile biten" if v.startswith("*") else f"adında “{word}” geçen")


def _lead(target, recs, plan, question, L):
    """The sentence that answers "how much in total", "which one is the highest", "is there any"."""
    q, lang = question.lower(), 0 if L("tr", "en") == "tr" else 1
    if plan.get("calc"):
        fn, k = plan["calc"].split(":")
        vals = [r[k] for r in recs if r.get(k) is not None]
        if vals and k in COLS:
            lab, kind = COLS[k][lang], COLS[k][2]
            lab = L("Boyut", "Size") if k == "disk" and target in ("backups", "snapshots") else lab
            lab = L("Çekirdek", "Cores") if k == "cpu" and target in ("hosts", "clusters") else lab
            v = sum(vals) if fn == "sum" else sum(vals) / len(vals)
            return (L("Toplam ", "Total ") if fn == "sum" else L("Ortalama ", "Average ")) + f"{lab}: {fmt(round(v, 1) if kind != 'num' or fn == 'avg' else int(v), kind, L)}."
    k = plan["sort"]
    if k in COLS and not plan["group_by"] and k not in ("name", "date") and len(recs) > 1 and recs[0].get(k) is not None:
        lab, kind = COLS[k][lang], COLS[k][2]
        if k == "age":
            how = L("En eski" if plan["desc"] else "En yeni", "Oldest" if plan["desc"] else "Newest")
        elif k == "uptime":
            how = L("En uzun süredir açık" if plan["desc"] else "En son açılan", "Longest running" if plan["desc"] else "Last started")
        else:
            many = kind == "num" and k != "vcpu_ratio"
            how = L(("En çok " if many else "En yüksek ") if plan["desc"] else "En az " if many else "En düşük ", ("Most " if many else "Highest ") if plan["desc"] else "Fewest " if many else "Lowest ") + lab
        return f"{how}: {recs[0]['name']} ({fmt(recs[0][k], kind, L)})."
    if re.search(r"var m[ıi]\b|\b(?:is|are) there\b|do we have any", q):
        return L("Evet.", "Yes.")
    return ""


def _loosen(db, plan, L, role, cache):
    """Nothing found: which single condition is in the way?"""
    out = []
    if len(plan["filters"]) == 1 and plan["filters"][0]["field"] in NUMERIC and plan["filters"][0]["field"] in COLS:
        f = plan["filters"][0]
        big = f["op"] not in ("lt", "lte")
        name = COLS[f["field"]][0 if L("tr", "en") == "tr" else 1]
        return [{"label": L(f"{name}: en {'yüksek' if big else 'düşük'} olanlar", f"{name}: {'highest' if big else 'lowest'}"), "plan": {**plan, "filters": [], "sort": f["field"], "desc": big}}]
    if len(plan["filters"]) + bool(plan["days"]) < 1 or len(plan["filters"]) > 5:
        return out
    for i, f in enumerate(plan["filters"]):
        p = {**plan, "filters": [x for j, x in enumerate(plan["filters"]) if j != i]}
        n = len(select(db, p, L, role, cache)[0])
        if n and p["filters"]:
            out.append({"label": L(f"“{_cond_text(f, L)}” olmadan: {n}", f"Without “{_cond_text(f, L)}”: {n}"), "plan": p})
    if plan["days"] and plan["target"] in ("snapshots", "changes", "backups"):
        p = {**plan, "days": 0 if plan["target"] != "changes" else 365}
        n = len(select(db, p, L, role, cache)[0])
        if n:
            out.append({"label": L(f"Süre sınırı olmadan: {n}" if not p["days"] else f"Son 1 yılda: {n}", f"Without the time limit: {n}" if not p["days"] else f"In the last year: {n}"), "plan": p})
    return out[:4]


def excel(db, plan, lang="tr", role="viewer") -> bytes:
    """All records of a plan as a workbook (every known column that has data)."""
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font

    def L(tr, en):
        return en if lang == "en" else tr
    plan = clean(plan)
    if plan["target"] == "vulnerabilities":
        t = _cves(db, plan, L, 100000, [])["table"] or {"cols": [], "rows": []}
        head, rows = [c["l"] for c in t["cols"]], [r["c"] for r in t["rows"]]
    else:
        recs = select(db, plan, L, role)[0]
        first = SOURCES[plan["target"]][4]
        cols = [k for k in list(first) + [k for k in COLS if k not in first] if recs and k in recs[0] and any(r[k] not in (None, "") for r in recs)]
        head, rows = [COLS[k][1 if lang == "en" else 0] for k in cols], [[fmt(r[k], COLS[k][2], L) if COLS[k][2] in ("state", "yesno") and r[k] not in (None, "") else r[k] for k in cols] for r in recs]
    wb = Workbook(write_only=True)
    ws = wb.create_sheet(L("Asistan", "Assistant"))
    ws.freeze_panes = "A2"
    for i in range(len(head)):
        ws.column_dimensions[chr(65 + i) if i < 26 else "A" + chr(39 + i)].width = 22

    def cell(v, bold=False):
        c = WriteOnlyCell(ws, value=re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", v)[:32000] if isinstance(v, str) else v)
        if isinstance(v, str):
            c.data_type = "s"                                   # "=..." stays text
        if bold:
            c.font = Font(bold=True)
        return c
    ws.append([cell(h, True) for h in head])
    for r in rows:
        ws.append([cell(v) for v in r])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
