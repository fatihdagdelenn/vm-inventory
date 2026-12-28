"""Assistant (phase 181, rewritten in 185): question -> plan.

The model only fills in a small form (PLAN_SCHEMA). Three things around it are
done here without a model, because the question itself settles them:
- ground(): names that exist in the inventory are recognised in the question
  (also with a Turkish suffix or a typo) and put into the right field;
- repair(): percentages, "5 machines", subjects a small model mixes up;
- clean(): only known words get through, units become GB and days.
The answer is built from the database in assistant_answer.py.
"""
import difflib
import re
import threading
import time

from ..core.search import EMPTY_WORDS
from ..models import Datastore, Host, Network, PhysicalDevice, Platform, Tag, VirtualMachine
from .assistant_read import known_word

TARGETS = ("vms", "hosts", "clusters", "datastores", "networks", "snapshots", "backups", "missing_backup", "changes", "vulnerabilities", "physical",
           "platforms", "idle", "capacity", "summary", "audit", "help", "none")
FIELDS = ("name", "ip", "mac", "dns", "os", "kernel", "arch", "cluster", "host", "platform", "type", "datastore", "vlan", "network", "pool", "folder",
          "owner", "tag", "env", "notes", "status", "agent", "support", "vuln", "kev", "cve", "severity", "open_cves", "cpu", "ram", "disk", "cpu_usage",
          "ram_usage", "disk_usage", "ram_free", "disk_free", "uptime", "age", "vm_count", "host_count", "vcpu_ratio", "change", "user", "kind", "brand",
          "model", "serial", "location", "storage", "shared", "vmid", "n1", "ilo_ip", "role", "switch", "subnet", "score", "snapshot", "protected", "hardware",
          "cpu_model", "error")
OPS = ("is", "not", "gt", "gte", "lt", "lte", "empty", "filled")
GROUPS = ("", "cluster", "host", "platform", "type", "os", "status", "owner", "env", "datastore", "vlan", "network", "pool", "folder", "tag", "agent", "support",
          "kernel", "change", "user", "brand", "model", "location", "kind", "storage", "severity", "cve", "name", "ip")
NUMERIC = {"open_cves", "cpu", "ram", "disk", "cpu_usage", "ram_usage", "disk_usage", "ram_free", "disk_free", "uptime", "age", "vm_count", "host_count",
           "vcpu_ratio", "score"}
SORTS = ("", "name", "date") + tuple(sorted(NUMERIC))
MAX_LIMIT = 200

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
SYSTEM = """You translate questions about a virtual machine inventory (VMware vCenter + Proxmox) into one JSON object. Questions are Turkish or English. Output JSON only.

Keys: target, filters, group_by, sort, desc, days.
target, what the answer lists:
vms = virtual machines (makine, sunucu, server, VM)
hosts = hypervisor servers, only for host, ESXi, node
clusters = clusters, free capacity per cluster
datastores = storage areas, how full
networks = VLANs, port groups, bridges, NICs
snapshots; backups = existing backups, last backup; missing_backup = VMs without a backup
changes = history: who created, deleted, moved, stopped, resized something and when
vulnerabilities = list of CVEs (for "which machines have CVE..." use vms)
physical = devices, racks, serial numbers, storage arrays, SAN switches, iLO
platforms = vCenter / Proxmox connections and their sync state
idle = unused, idle, zombie VMs
capacity = when does storage / RAM run out, growth, trend
summary = general state, what needs attention
audit = who signed in to this application, settings changes
help = how to do something in this application
none = not about any of these
filters: list of {field, op, value}; all must hold. Only what the question asks for. [] if none.
op: is, not, gt, gte, lt, lte, empty (value missing), filled (value present). Several accepted values: "a,b".
Fields for vms: name, ip, mac, dns, os, kernel, arch, cluster, host, platform, datastore, vlan, network, pool, folder, owner, tag, env (production|test|development), notes, status (running|stopped|suspended), type (vcenter|proxmox; VMware = vcenter), agent (running|none), support (eol|soon|extended|supported), kev yes = actively exploited vulnerability ("aktif istismar edilen"), vuln yes|no = any open vulnerability, cve, open_cves, cpu (cores), ram, disk (GB), cpu_usage, ram_usage, disk_usage (percent), uptime, age (days).
hosts and clusters also: ram_free (GB), vm_count, vcpu_ratio, hardware, status online|offline|maintenance, n1 no = cannot lose a host.
datastores: disk_free (GB), disk_usage, kind, shared yes|no. backups: storage. physical: kind, brand, model, serial, location, ilo_ip.
vulnerabilities: severity (critical|high|medium|low), kev yes. platforms: status error|success.
changes: change = created|deleted|migrated|stopped|started|resources|ip|console; user = who did it.
group_by: for "per / by / distribution / göre dağılım". With group_by, sort = the measure to add up (ram, cpu, disk) or "" to count.
sort + desc: desc true for most / largest / longest / fullest.
days: time span for changes and audit, age for snapshots and missing_backup, else 0. today=1, this week=7, this month=30, a year=365.
Drop Turkish suffixes from names: "DMZ'deki" -> DMZ. "Names:" lists words of the question that are known names; use them in that field.
A question about one property of one machine (its RAM, IP, host, owner) only needs the name filter.
When a question refers to the previous one ("bunların", "bunlardan", "those", "of them"), keep the previous target and filters and add the new filter.

Examples:
Q: 16 GB üstü çalışan windows makineler
{"target":"vms","filters":[{"field":"ram","op":"gt","value":"16"},{"field":"status","op":"is","value":"running"},{"field":"os","op":"is","value":"windows"}],"group_by":"","sort":"","desc":false,"days":0}
Q: web-07 hangi hostta
Names: web-07 = name
{"target":"vms","filters":[{"field":"name","op":"is","value":"web-07"}],"group_by":"","sort":"","desc":false,"days":0}
Q: Prod cluster'ında kaç makine var
Names: Prod = cluster
{"target":"vms","filters":[{"field":"cluster","op":"is","value":"Prod"}],"group_by":"","sort":"","desc":false,"days":0}
Q: sahibi olmayan proxmox makineleri cluster'a göre dağıt
{"target":"vms","filters":[{"field":"owner","op":"empty","value":""},{"field":"type","op":"is","value":"proxmox"}],"group_by":"cluster","sort":"","desc":false,"days":0}
Q: total RAM per owner
{"target":"vms","filters":[],"group_by":"owner","sort":"ram","desc":true,"days":0}
Q: cpu kullanımı %75 üzeri hostlar
{"target":"hosts","filters":[{"field":"cpu_usage","op":"gt","value":"75"}],"group_by":"","sort":"","desc":false,"days":0}
Q: yeni makineyi hangi cluster'a koyayım
{"target":"clusters","filters":[],"group_by":"","sort":"ram_free","desc":true,"days":0}
Q: geçen hafta kim makine sildi
{"target":"changes","filters":[{"field":"change","op":"is","value":"deleted"}],"group_by":"","sort":"","desc":false,"days":7}
Q: 30 günden eski snapshotlar
{"target":"snapshots","filters":[],"group_by":"","sort":"","desc":false,"days":30}
Q: kritik cve'ler
{"target":"vulnerabilities","filters":[{"field":"severity","op":"is","value":"critical"}],"group_by":"","sort":"","desc":false,"days":0}
Q: kullanıcı nasıl eklerim
{"target":"help","filters":[],"group_by":"","sort":"","desc":false,"days":0}
Q: bugün hava nasıl
{"target":"none","filters":[],"group_by":"","sort":"","desc":false,"days":0}"""


# ---------- clean ----------
_UNIT = {"tb": 1024, "gb": 1, "mb": 1 / 1024, "%": 1, "yıl": 365, "yil": 365, "year": 365, "ay": 30, "month": 30, "hafta": 7, "week": 7, "gün": 1, "gun": 1, "day": 1}
_NUM = re.compile(r"^(>=|<=|>|<|=)?\s*%?\s*(\d+(?:[.,]\d+)?)\s*(tb|gb|mb|%|yıl|yil|year|ay|month|hafta|week|gün|gun|day)?", re.I)
_CMP = {">": "gt", ">=": "gte", "<": "lt", "<=": "lte", "=": "is"}


def _enum(v, allowed, default=""):
    v = str(v or "").strip().lower()
    return v if v in allowed else default


def _int(v, top):
    try:
        return max(0, min(top, int(float(v or 0))))
    except (TypeError, ValueError, OverflowError):
        return 0


def clean(plan: dict) -> dict:
    """Whatever the model (or the page) sent -> a plan with known words only."""
    out = {"target": _enum(plan.get("target"), TARGETS, "none"), "filters": [], "group_by": _enum(plan.get("group_by"), GROUPS),
           "sort": _enum(plan.get("sort"), SORTS), "desc": plan.get("desc") is True or str(plan.get("desc")).lower() == "true", "days": _int(plan.get("days"), 3650)}
    if plan.get("limit"):
        out["limit"] = max(1, _int(plan["limit"], MAX_LIMIT))
    if re.fullmatch(r"open:(?:auto|console|bmc|ui|set):(?:|cluster|host|platform)", str(plan.get("act") or "")):
        out["act"] = plan["act"]                                        # "web-05'e bağlan" (assistant_connect)
    m = re.fullmatch(r"(sum|avg):(\w+)", str(plan.get("calc") or ""))
    if m and m.group(2) in NUMERIC:
        out["calc"] = m.group()
    raw = plan.get("filters")
    for f in (raw if isinstance(raw, list) else [])[:12]:
        if not isinstance(f, dict):
            continue
        field, op, val = _enum(f.get("field"), FIELDS), _enum(f.get("op"), OPS, "is"), f.get("value")
        val = ",".join(str(x) for x in val) if isinstance(val, list) else "" if val is None else str(val)
        val = " ".join(re.sub(r'["\x00-\x1f]', " ", val).split())[:120]
        if field in NUMERIC and op not in ("empty", "filled"):
            m = _NUM.match(val.lower())                        # ">=16 GB", "%80", "1 yıl"
            if not m:
                continue
            if m.group(1) and op == "is":
                op = _CMP[m.group(1)]
            num = float(m.group(2).replace(",", ".")) * _UNIT.get(m.group(3) or "", 1)
            val = f"{num:g}" if num < 1e6 else str(int(num))
        elif op in ("gt", "gte", "lt", "lte") and field not in NUMERIC:
            op = "is"
        if op == "is" and val.lower() in EMPTY_WORDS and field not in ("agent", "vuln", "kev", "status", "support", "shared", "n1", "protected"):
            op = "empty"
        if not field or (not val and op not in ("empty", "filled")):
            continue
        item = {"field": field, "op": op, "value": "" if op in ("empty", "filled") else val}
        if item not in out["filters"]:
            out["filters"].append(item)
    return out


# ---------- names of the inventory ----------
_names = {"t": 0.0, "db": None, "map": {}, "long": []}
_lock = threading.Lock()
KIND_ORDER = ("cluster", "host", "datastore", "platform", "name", "device", "pool", "network", "tag", "owner")
# words that may also be somebody's cluster or tag name: only with the subject beside them
PLAIN = {"test", "prod", "production", "dev", "web", "db", "app", "backup", "yedek", "local", "linux", "windows", "server", "sunucu", "makine", "all", "default", "lab",
         "admin", "root", "cluster", "host", "vm", "network", "storage", "ubuntu", "debian", "oracle", "proxmox", "vcenter", "vmware", "node", "new", "old", "yeni", "eski"}
_SUFFIX = re.compile(r"(?:['’](\w{1,8})|(?<=\w)(?:n?deki|n?daki|teki|taki|n?den|n?dan|ten|tan|n?de|n?da|te|ta|n?in|n?ın|n?un|n?ün|y?i|y?ı|y?u|y?ü|y?e|y?a))$", re.I)


def names(db) -> tuple:
    """lowercase name -> [(kind, real name)], refreshed every minute."""
    with _lock:
        bind = str(db.get_bind().url)
        if _names["db"] == bind and time.monotonic() - _names["t"] < 60:
            return _names["map"], _names["long"]
    V, found = VirtualMachine, {}
    V_ok = V.is_template == False  # noqa: E712

    def add(kind, value, real=None):
        value = (value or "").strip()
        if len(value) > 2:
            lst = found.setdefault(value.lower(), [])
            if all(k != kind for k, _ in lst):
                lst.append((kind, real or value))
    for (n,) in db.query(V.cluster).filter(V_ok).distinct().all() + db.query(Host.cluster).distinct().all():
        add("cluster", n)
    for (n,) in db.query(Host.name):
        add("host", n)
        if n and not re.match(r"^\d+(\.\d+){3}$", n):
            add("host", n.split(".")[0], n)
    for model, kind in ((Datastore.name, "datastore"), (Platform.name, "platform"), (PhysicalDevice.name, "device"), (Tag.name, "tag"), (Network.name, "network")):
        for (n,) in db.query(model).distinct():
            add(kind, n)
    for (n,) in db.query(V.name).filter(V_ok):
        add("name", n)
    for col, kind in ((V.pool, "pool"), (V.owner, "owner")):
        for (n,) in db.query(col).filter(V_ok).distinct():
            add(kind, n)
    for lst in found.values():
        lst.sort(key=lambda x: KIND_ORDER.index(x[0]))
    spaced = sorted((k for k in found if re.search(r"\s", k)), key=len, reverse=True)
    with _lock:
        _names.update(t=time.monotonic(), db=bind, map=found, long=spaced)
    return found, spaced


_KIND_WORD = {"cluster": "cluster", "host": r"host|esxi|node|hipervizör", "datastore": r"datastore|depo|disk alan", "platform": "platform|vcenter|proxmox",
              "name": "makine|sunucu|vm|server|machine", "pool": "pool|havuz", "network": r"network|ağ|vlan|port ?group|bridge", "tag": "tag|etiket", "owner": "sahib|sahip|owner|kişi",
              "device": "cihaz|device|depolama|switch"}


def _bare(name: str) -> str:
    return re.sub(r"[\s.\-_]", "", name)


def ground(db, question: str) -> list:
    """[(words in the question, kind, real name, typo?)]"""
    known, spaced = names(db)
    q, out, used = question.lower(), [], []

    def beside(kind, a, b):
        return re.search(r"\b(?:" + _KIND_WORD[kind] + ")", q[max(0, a - 14):a] + " " + q[b:b + 16])

    def take(text, a, b, key, typo=False):
        options = known[key]
        kind, real = next((o for o in options if beside(o[0], a, b)), options[0])
        if (key in PLAIN or known_word(key)) and not beside(kind, a, b):
            return False
        if kind in ("tag", "owner", "network", "pool") and len(key) < 4 and not beside(kind, a, b):
            return False
        out.append((text, kind, real, typo))
        used.append((a, b))
        return True
    for key in spaced:
        a = q.find(key)
        if a >= 0 and not any(a < y and a + len(key) > x for x, y in used):
            take(question[a:a + len(key)], a, a + len(key), key)
    for m in re.finditer(r"[\w][\w.\-]*(?:['’]\w+)?", q):
        a, b, word = m.start(), m.end(), m.group().rstrip(".-")
        if any(a < y and b > x for x, y in used):
            continue
        base = _SUFFIX.sub("", word)
        hit = next((w for w in (word, base) if w in known), None)
        if hit:
            take(question[a:a + len(hit)], a, b, hit)
        elif len(base) > 3 and re.search(r"[a-z]\d", base) and len(same := [k for k in known if _bare(k) == _bare(base)]) == 1:
            take(question[a:a + len(base)], a, b, same[0], True)                     # "web07" for "web-07"
        elif len(base) > 4 and re.search(r"[\d\-_]", base) and not re.fullmatch(r"[\d.\-_%]+|cve-.*|\d+\s*[a-z]{1,3}", base) and not any(base in k for k in known):
            near = difflib.get_close_matches(base, known, n=1, cutoff=0.84)
            if near:
                take(question[a:a + len(base)], a, b, near[0], True)
    return out[:6]


def hint(ents: list) -> str:
    """Line for the model: only words the user typed, never a name from the database."""
    return "\nNames: " + ", ".join(f"{t} = {'name' if k == 'device' else k}" for t, k, _r, _typo in ents) if ents else ""


# ---------- repair ----------
GUEST_OS = re.compile(r"windows|linux|ubuntu|debian|cent ?os|red ?hat|rhel|rocky|oracle|suse|alma|fedora|kali|photon", re.I)
VM_ONLY = {"owner", "tag", "env", "agent", "support", "vuln", "kev", "cve", "pool", "folder", "vlan", "network", "mac", "kernel", "datastore", "open_cves", "age"}
USAGE = {"cpu_usage": r"cpu|işlemci|islemci", "ram_usage": r"\bram|bellek|memory", "disk_usage": r"disk|dolu|full|depolama|storage"}
CUES = [("snapshots", r"snapshot|anlık görüntü"), ("backups", r"yede[kğ]|backup"), ("vulnerabilities", r"\bcve|zafiyet|güvenlik açığ|vulnerab"),
        ("idle", r"zombi|atıl|\bidle\b|unused"), ("datastores", r"datastore|depolama alan"), ("networks", r"\bvlan|\bağ(?:lar|ı|da)?\b|port ?group|networks?\b"),
        ("platforms", r"senkron|\bsync|platform"), ("capacity", r"kapasite|ne zaman dol|capacity|forecast|run out"), ("physical", r"seri n(o|u)|fiziksel|\bcihaz|\bilo\b|idrac|san switch|serial"),
        ("clusters", r"cluster"), ("hosts", r"\bhost|esxi|\bnode"), ("changes", r"kim .*(sil|oluştur|değiş|taşı|kapat|aç)|who (deleted|created|changed|moved)"),
        ("summary", r"genel durum|özet|neye dikkat|overview|what needs attention"), ("vms", r"makine|sunucu|\bvm|server|machine")]


def low(q: str) -> str:
    return (q.replace("İ", "i").replace("I", "ı") if re.search("[ıİşğçöüŞĞÇÖÜ]", q) else q).lower()


def repair(plan: dict, question: str) -> dict:
    """Slips of small models that the question itself settles."""
    from .assistant_help import find
    q, plan = low(question), dict(plan)
    fs = plan["filters"]
    howto = re.search(r"\bnasıl\b|\bnereden\b|how (do|to|can)|where (do|can)", q)
    if plan["target"] == "none":
        if howto and find(question):
            plan["target"] = "help"
        else:
            plan["target"] = next((k for k, rx in CUES if re.search(rx, q)), "none")
    if plan["target"] == "help" and not howto and not find(question):
        plan["target"] = next((k for k, rx in CUES if re.search(rx, q)), "none")
    if plan["target"] in ("vms", "backups", "none") and re.search(r"(yede[kğ]|backup).{0,14}(olmayan|yok|alınma|eksik)|(without|no|missing) (a )?backup", q):
        plan["target"], fs = "missing_backup", [f for f in fs if not (f["field"] in ("storage", "date", "age") or f["op"] in ("empty",))]
    if plan["target"] == "vms" and re.search(r"zombi|zombie|\batıl\b|boşta (duran|çalışan|görünen)|\bidle\b", q):
        plan["target"] = "idle"
    # "windows sunucular": a guest OS or an owner belongs to a VM, never to a host
    if plan["target"] == "hosts" and any(f["field"] in VM_ONLY or (f["field"] == "os" and GUEST_OS.search(f["value"])) for f in fs):
        plan["target"] = "vms"
        plan["sort"] = "" if plan["sort"] == "vm_count" else plan["sort"]
    cves = re.findall(r"cve-\d{4}-\d{3,7}", q)
    if cves and not any(f["field"] == "cve" for f in fs):
        fs = [f for f in fs if "cve-" not in f["value"].lower()] + [{"field": "cve", "op": "is", "value": ",".join(c.upper() for c in cves)}]
        if plan["target"] not in ("vms", "vulnerabilities"):
            plan["target"] = "vms"
    if cves and re.search(r"hangi|makine|sunucu|\bvm|machine|server|which", q):
        plan["target"] = "vms"
    # "%90 üstü" was asked but no percentage came back
    m = re.search(r"(?:%|yüzde)\s*(\d{1,3})|(\d{1,3})\s*(?:%|percent)", q)
    if m and plan["target"] in ("vms", "hosts", "datastores", "clusters") and not any(f["field"] in USAGE for f in fs):
        field = "disk_usage" if plan["target"] == "datastores" else plan["sort"] if plan["sort"] in USAGE else next(
            (k for k, rx in USAGE.items() if re.search(rx, q)), None)
        if field:
            less = re.search(r"alt[ıi]|\baz|below|under|less|düşük", q[m.end():])
            fs = fs + [{"field": field, "op": "lt" if less else "gt", "value": m.group(1) or m.group(2)}]
    # "en çok ram kullanan 5 makine"
    m = re.search(r"\b(?:ilk|top|first|en \w+(?: \w+){0,2}) (\d{1,2})\b|\b(\d{1,2})\s+(?:tane\s+)?(?:makine|sunucu|vm|host|datastore|cluster|machine|server)", q)
    if m and plan["sort"] and not plan["group_by"]:
        plan["limit"] = max(1, min(50, int(m.group(1) or m.group(2))))
    plan["filters"] = fs
    return plan


NEGATED = re.compile(r"^\W*(?:['’]?\w{0,4}\s+)?(?:dışında|dışındaki|hariç|haricinde|except|other than|olmayan)")


def apply_names(plan: dict, ents: list, question: str) -> dict:
    """Put the recognised names into the plan, whatever the model did with them."""
    plan, q = dict(plan), question.lower()
    fs = [dict(f) for f in plan["filters"]]
    if not ents or plan["target"] in ("help", "audit", "none") and plan["target"] != "none":
        return plan
    kinds = {k for _t, k, _r, _ in ents}
    if plan["target"] in ("none", "summary"):
        plan["target"] = next((t for k, t in (("name", "vms"), ("host", "hosts"), ("cluster", "clusters"), ("datastore", "datastores"), ("platform", "platforms"), ("device", "physical"))
                               if k in kinds), "vms")
    if "name" in kinds and plan["target"] in ("hosts", "clusters", "datastores", "networks", "platforms", "capacity") and "host" not in kinds:
        plan["target"] = "vms"                                  # "web-07 hangi hostta"
    if plan["target"] == "vms" and kinds == {"device"}:
        plan["target"] = "physical"
    own = {"hosts": "host", "clusters": "cluster", "datastores": "datastore", "platforms": "platform", "networks": "network", "physical": "device"}.get(plan["target"])
    for text, kind, real, _typo in ents:
        field = "name" if kind == own or kind in ("name", "device") else kind
        t = text.lower()
        hit = [f for f in fs if f["op"] in ("is", "not") and f["value"] and (t in f["value"].lower() or (len(f["value"]) > 2 and f["value"].lower().lstrip("=") in t))]
        if hit:
            f = hit[0]
            parts = [p.strip() for p in f["value"].split(",")]
            f["value"] = ",".join("=" + real if t in p.lower() or p.lower().lstrip("=") in t else p for p in parts) if len(parts) > 1 else "=" + real
            if len(parts) == 1 or kind == "cluster":
                f["field"] = field
            fs = [x for x in fs if x is f or x not in hit]
        elif plan["target"] not in ("capacity",):
            after = q[q.find(t) + len(t):][:30]
            old = next((f for f in fs if f["field"] == field and f["op"] == "is" and f["value"]
                        and (f["value"].startswith("=") or f["value"].lower() in q)), None)
            if old and "=" + real not in old["value"]:
                old["value"] += ",=" + real                      # "A ve B cluster'ları"
            elif not old:
                fs.append({"field": field, "op": "not" if NEGATED.search(after) else "is", "value": "=" + real})
    plan["filters"] = fs
    return plan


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
    ("1 yıldan uzun süredir açık kalan makineler", "vms", {"uptime": ("gt gte", "^36[05]$")}, "", None),
    ("işletim sistemi dağılımı", "vms", {}, "os", None),
    ("cluster başına toplam disk", "vms", {}, "cluster", "disk"),
    ("RAM kullanımı %90 üstünde olan hostlar", "hosts", {"ram_usage": ("gt gte", "^90$")}, "", None),
    ("hangi cluster'da en çok boş ram var", "clusters", {}, "", "ram_free"),
    ("which datastores are more than 80% full", "datastores", {"disk_usage": ("gt gte", "^80$")}, "", None),
    ("vlan listesi", "networks", {}, "", None),
    ("bu hafta silinen makineler", "changes", {"change": ("is", "deleted")}, "", None),
    ("2 haftadan eski snapshotlar", "snapshots", {}, "", None),
    ("yedeği alınmayan makineler", "missing_backup", {}, "", None),
    ("yüksek önemdeki açıklar", "vulnerabilities", {"severity": ("is", "high")}, "", None),
    ("dell marka fiziksel sunucular", "physical", {"brand": ("is", "(?i)dell")}, "", None),
    ("senkronu hata veren platformlar", "platforms", {"status": ("is", "error")}, "", None),
    ("boşta duran makineler", "idle", {}, "", None),
    ("depolama ne zaman dolar", "capacity", {}, "", None),
    ("rapor nasıl alırım", "help", {}, "", None),
    ("bana bir şiir yaz", "none", {}, "", None),
]


def grade(case, plan: dict) -> bool:
    _q, target, need, group, sort = case
    if plan["target"] != target or target in ("none", "help", "capacity", "idle", "missing_backup"):
        return plan["target"] == target
    got = {f["field"]: f for f in plan["filters"]}
    if target == "physical":
        got.pop("kind", None)                                   # "sunucular" as a kind is fine
    if set(got) != set(need) or any(got[k]["op"] not in ops.split() or not re.search(rx, got[k]["value"]) for k, (ops, rx) in need.items()):
        return False
    if target == "snapshots" and plan["days"] != 14:
        return False
    return (plan["group_by"] if target == "vms" else "") == group and (sort is None or (plan["sort"] == sort and (plan["desc"] or bool(group))))
