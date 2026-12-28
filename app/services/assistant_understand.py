"""Assistant (phase 186): question -> plan, in three steps.

1. assistant_read reads the words it knows (no model).
2. Words it does not know are looked up in the inventory: "kafka makineleri".
3. Only if words are still open is the model asked, and of its answer only the
   parts that rest on those open words are used. It cannot overrule what the
   question says plainly, nor add conditions nobody asked for.
Whatever stays unused is named in the answer.
"""
import difflib
import re

from . import assistant_answer as answer
from . import assistant_plan as ap
from .assistant_data import SOURCES, Ctx
from .assistant_read import ENV, fold, known_word, read

VM_LIKE = ("vms", "missing_backup", "idle", "snapshots", "backups")
WHOLE = ("cluster", "env", "tag", "owner", "pool", "platform")             # a value of its own beats a part of a name
PART = ("name", "tag", "env", "cluster", "folder", "pool", "owner", "host", "os", "platform", "datastore", "network", "notes", "dns")
OTHER = {"physical": ("name", "brand", "model", "location", "role", "kind", "os", "serial"), "hosts": ("name", "hardware", "cluster", "os", "cpu_model", "platform"),
         "clusters": ("name", "platform"), "datastores": ("name", "kind", "cluster", "host", "platform"), "networks": ("name", "switch", "kind", "cluster", "host", "platform"),
         "platforms": ("name", "location", "env"), "changes": ("name", "user", "cluster", "host", "detail", "platform")}
SAME = {"kubernetes": ("k8s",), "k8s": ("kubernetes", "kube"), "veritabani": ("db", "sql"), "database": ("db", "sql"), "posta": ("mail",), "eposta": ("mail",), "izleme": ("monitor",), "postgres": ("pg",), "postgresql": ("postgres", "pg"),
        "exchange": ("exch", "mbx"), "sharepoint": ("sp-", "shp"), "antivirus": ("av-",), "active": ("dc-",), "domain": ("dc-",), "yedekleme": ("backup",)}
_END = re.compile(r"(?:l[ae]r(?:i(?:n[ae]?|ni)?|d[ae](?:ki)?)?|n?[iu]n|[dt][ae](?:ki)?(?:l[ae]r)?|y?[iu]|y?[ae])$")
ENUM = {"status", "agent", "support", "kev", "vuln", "severity", "shared", "n1", "change", "kind", "protected"}


class Finder:
    """Looks words up in the records of the current subject."""

    def __init__(self, db, role="viewer"):
        self.db, self.role, self.cache = db, role, {}

    def records(self, target):
        if target not in self.cache:
            c = Ctx(self.db, lambda tr, en: tr, True, 3650 if target == "changes" else 0, self.role)
            self.cache[target] = SOURCES[target][0](c)
        return self.cache[target]

    def find(self, target, word, typo=False):
        """-> [(field, op value, records)] best first."""
        base = "vms" if target in VM_LIKE else target
        fields = PART if base == "vms" else OTHER.get(base)
        if not fields:
            return []
        key = ("folded", base)
        if key not in self.cache:
            self.cache[key] = [(r, {k: fold(str(r.get(k) or "")) for k in fields if k in r}) for r in self.records(base)]
        recs = self.cache[key]
        w = fold(word).split("'")[0]
        tries = [w]
        for least in (3, 4):
            short = _END.sub("", tries[-1])
            if len(short) >= least and short != tries[-1]:
                tries.append(short)
        tries += [x for t in list(tries) for x in SAME.get(t, ())]
        for t in tries:
            hits = {}
            alias = fold(ENV.get(t, t))
            for r, f in recs:
                for k in fields:
                    v = f.get(k)
                    if not v or (k == "os" and len(t) < 3):
                        continue
                    if k in WHOLE and (alias if k == "env" else t) in [x.strip() for x in v.split(",")]:
                        hits.setdefault((k, 0), []).append(r)
                    elif k == "os" and not known_word(t):
                        if re.search(r"\b" + re.escape(t), v):
                            hits.setdefault((k, 1), []).append(r)
                    elif len(t) <= 3:
                        if re.search(r"(?<![a-z0-9])" + re.escape(t), v):
                            hits.setdefault((k, 1), []).append(r)
                    elif t in v:
                        hits.setdefault((k, 1), []).append(r)
            if not hits:
                continue
            strong = {k: v for k, v in hits.items() if k[1] == 0 or k[0] == "name"}
            order = sorted(strong or hits, key=lambda k: (-len(hits[k]), k[0] != "name", fields.index(k[0])))
            order += [k for k in sorted(hits, key=lambda k: -len(hits[k])) if k not in order]
            out, seen = [], set()
            for k, whole in order:
                if k in seen:
                    continue
                seen.add(k)
                rs = hits[(k, whole)]
                real = str(rs[0].get(k))
                if whole == 0:
                    v = next((x.strip() for x in real.split(",") if fold(x.strip()) == (alias if k == "env" else t)), real)
                    out.append((k, "=" + v, len(rs)))
                else:
                    i = fold(real).find(t)
                    v = real[i:i + len(t)]
                    starts = len(t) <= 3 and k == "name" and all(fold(str(r.get(k))).startswith(t) for r in rs)
                    out.append((k, v + "*" if starts else v, len(rs)))
            return out
        if typo and len(w) >= 4:
            words = {}
            for r, f in recs:
                for k in fields[:7]:
                    for part in re.split(r"[^a-z0-9]+", f.get(k) or ""):
                        if len(part) >= 4 and not known_word(part):
                            words[part] = k
            words = {k: v for k, v in words.items() if k[0] == w[0]}
            near = difflib.get_close_matches(tries[-1], words, n=1, cutoff=0.8) or difflib.get_close_matches(w, words, n=1, cutoff=0.8)
            return self.find(target, near[0]) if near else []
        return []


def close_names(fd, word):
    """Nothing is called "exchange": what starts like it? -> [(part, machines)]"""
    w = fold(word).split("'")[0]
    for n in range(min(len(w) - 1, 6), 2, -1):
        hits = [r for r in fd.records("vms") if re.search(r"(?<![a-z])" + re.escape(w[:n]), fold(r["name"]))]
        if hits:
            i = fold(hits[0]["name"]).find(w[:n])
            return [(hits[0]["name"][i:i + n], len(hits))]
    return []


def _named(plan, field, op, value):
    f = {"field": field, "op": op, "value": value}
    return {**plan, "filters": plan["filters"] + [f]} if f not in plan["filters"] else plan


def resolve(fd, plan, words, explicit, others, typo=False, notes=None, L=None):
    """Open words -> conditions. Returns (plan, words still open)."""
    left, i = [], 0
    while i < len(words):
        w, hit, n = words[i], None, 1
        if w.isdigit() and 1 < len(w) < 4 and plan["target"] in ("vms",) + PLACES and not plan["filters"]:
            f = {"field": "ip", "op": "is", "value": "*." + w}                    # "212 hangi clusterda"
            if _has(fd, "vms", f) or _has(fd, "hosts", f):
                plan = _named(plan, "ip", "is", f["value"])
                i += 1
                continue
        if fold(w) in ("en", "cok", "not", "no", "degil", "haric", "olmayan", "except", "fazla") or fold(w).replace("\x02", "").strip() == "" or (w.isdigit() and plan["target"] != "networks"):
            left.append(w)
            i += 1
            continue
        target = plan["target"]
        if i + 1 < len(words):                                          # "ci runner" -> ci-runner
            for sep in "-_ .":
                hit = fd.find(target, w + sep + words[i + 1])
                if hit:
                    n = 2
                    break
        hit = hit or fd.find(target, w)
        if not hit and (target in ("vms",) + PLACES or not explicit) and not plan["filters"]:
            for t in ("vms", "hosts", "physical", "datastores", "clusters", "networks"):   # "hpe sunucular", "kafka hangi clusterda"
                hit = fd.find(t, w) if t != target else None
                if hit:
                    plan = {**plan, "target": t, "group_by": AS_FIELD[target] if t == "vms" and target in PLACES and not plan["group_by"] else plan["group_by"], "sort": plan["sort"] if t == "vms" and target == "vms" else ""}
                    break
        if not hit and typo:
            hit = fd.find(target, w, True)
            if hit and notes is not None:
                notes.append(L(f"“{w}” yok, “{hit[0][1].strip('=*')}” olarak arandı.", f"There is no “{w}”; searched for “{hit[0][1].strip('=*')}”."))
        if hit:
            k, v, _n = hit[0]
            old = next((f for f in plan["filters"] if f["field"] == k and f["op"] == "is"), None)
            if old and old["value"] != v:
                old["value"] += "," + v if old["value"].startswith("=") == v.startswith("=") else ""
            elif not old:
                plan = _named(plan, k, "is", v)
            others += [(k, h) for h in hit[1:4]]
        else:
            left += words[i:i + n]
        i += n
    return plan, left


def merge(plan, r, model):
    """Take from the model only what the open words can carry."""
    open_ = [fold(w).split("'")[0] for w in r.unread]
    used = set()
    if not r.explicit and model["target"] != "none":
        plan["target"] = model["target"]
    have = {f["field"] for f in plan["filters"]}
    for f in model["filters"]:
        if f["field"] in have or f["op"] in ("empty", "filled") and f["field"] in ("name", "cluster", "host", "os"):
            continue
        vals = [v for v in re.split(r"[,\s]+", fold(f["value"]).replace("=", "")) if v]
        if f["field"] in ENUM or f["op"] in ("empty", "filled"):
            root = [w for w in open_ if len(w) > 2 and not w.isdigit()]
            if root:
                plan["filters"].append(f)
                used.update(root)
            continue
        hit = {w for w in open_ for v in vals if w == v or (len(v) > 2 and len(w) > 2 and (w.startswith(v) or v.startswith(w)))}
        if hit:
            plan["filters"].append(f)
            used |= hit
    for k in ("group_by", "sort"):
        if not plan[k] and model[k]:
            plan[k] = model[k]
            plan["desc"] = model["desc"] if k == "sort" else plan["desc"]
    if not plan["days"] and model["days"] and any(re.search(r"\d", w) for w in open_):
        plan["days"] = model["days"]
    return plan, [w for w in r.unread if fold(w).split("'")[0] not in used]


def follow_up(plan, r, history):
    """ "bunlardan kapalı olanlar": the previous conditions stay, the new ones are added."""
    last = next((h for h in reversed(history or []) if isinstance(h, dict) and isinstance(h.get("plan"), dict)), None)
    if not last:
        return plan, False
    prev = ap.clean(last["plan"])
    if prev["target"] not in SOURCES or prev["target"] == "audit":
        return plan, False
    named = any(e[1] in ("name", "host", "cluster") for e in r.ents)
    if not (r.follow or (not r.explicit and not named and (plan["filters"] or plan["sort"] or plan["group_by"]))):
        return plan, False
    new = {f["field"] for f in plan["filters"]}
    same = not r.explicit or plan["target"] in ("vms", prev["target"])
    out = {**prev, "filters": [f for f in prev["filters"] if f["field"] not in new] + plan["filters"], "group_by": plan["group_by"]}
    if not same:
        out.update(target=plan["target"], sort="", desc=False, days=0)
        if prev["target"] in VM_LIKE and plan["target"] in ("snapshots", "backups", "changes", "missing_backup", "idle"):
            pass
        elif prev["target"] != "vms":
            out["filters"] = [{**f, "field": {"hosts": "host", "clusters": "cluster", "datastores": "datastore"}.get(prev["target"], "name")} if f["field"] == "name" else f for f in out["filters"]]
    if plan["sort"] or plan["group_by"]:
        out.update(sort=plan["sort"], desc=plan["desc"])
    if plan["days"]:
        out["days"] = plan["days"]
    out.pop("act", None)
    for k in ("limit", "calc"):
        out.pop(k, None)
        if plan.get(k):
            out[k] = plan[k]
    return out, True


def relocate(fd, plan, L, notes, ents):
    """Nothing found because the word belongs to another field: "Ortam: test" -> names with "test"."""
    if plan["target"] not in SOURCES or plan["target"] == "audit":
        return plan
    real = {e[2].lower() for e in ents}
    out = {**plan, "filters": [dict(f) for f in plan["filters"]]}
    changed = False
    for f in out["filters"]:
        v = f["value"].strip("=*")
        if f["op"] != "is" or f["field"] in ap.NUMERIC or f["field"] in ENUM | {"type", "cve", "vlan", "ip", "mac"} or "," in v or v.lower() in real:
            continue
        base = "vms" if plan["target"] in VM_LIKE else plan["target"]
        g = {**f, "field": answer.ALIAS.get(base, {}).get(f["field"], f["field"])}
        recs = fd.records(base)
        if not recs or g["field"] not in recs[0] or any(answer._match(x, g) for x in recs):
            continue
        if base in PLACES and g["field"] == "name" and not fd.find(base, v) and fd.find("vms", v):
            k, val, _n = fd.find("vms", v)[0]                             # "k8s node'ları" are machines here
            notes.append(L(f"Adında “{v}” geçen {answer.SOURCES[base][1]} yok; makinelere bakıldı.", f"No {base[:-1]} is named “{v}”; looked at machines."))
            return {**plan, "target": "vms", "filters": [{"field": k, "op": "is", "value": val} if x is f else x for x in out["filters"]]}
        hit = fd.find(plan["target"], v) or fd.find(plan["target"], v, True)
        if hit and hit[0][0] != f["field"] or hit and hit[0][1].strip("=*").lower() != v.lower():
            lab = lambda k: answer.COLS[k][0 if L("tr", "en") == "tr" else 1]  # noqa: E731
            old, new = f["field"], hit[0]
            f["field"], f["value"] = new[0], new[1]
            notes.append(L(f"{lab(old)} alanında “{v}” yok; {lab(new[0])} alanında “{new[1].strip('=*')}” bulundu.", f"No “{v}” under {lab(old)}; found “{new[1].strip('=*')}” under {lab(new[0])}."))
            changed = True
    return out if changed else plan


PLACES = ("clusters", "hosts", "datastores", "platforms", "networks")
AS_FIELD = {"clusters": "cluster", "hosts": "host", "datastores": "datastore", "platforms": "platform", "networks": "network"}


def _identity(plan):
    """Conditions that point at one thing: an exact name, a full address."""
    return [f for f in plan["filters"] if f["op"] == "is" and "," not in f["value"] and (
        (f["field"] in ("name", "ip", "host", "datastore", "cluster", "network") and f["value"].startswith("=")) or (f["field"] == "mac" and len(f["value"]) == 17))]


def _has(fd, target, f):
    base = "vms" if target in VM_LIKE else target
    recs = fd.records(base)
    k = answer.ALIAS.get(base, {}).get(f["field"], f["field"])
    return bool(recs) and k in recs[0] and any(answer._match(r, {**f, "field": k}) for r in recs)


def subject(fd, plan):
    """ "10.0.0.5 hangi cluster'da", "esx-02 hangi platformda": the place is asked,
    the subject is the thing named by the other conditions."""
    target = plan["target"]
    if target not in PLACES + ("vms", "physical"):
        return plan
    # an address may belong to a machine, a host or a device
    for f in plan["filters"]:
        if f["field"] in ("ip", "mac") and f["op"] == "is" and not _has(fd, target, f):
            for t, k in (("vms", f["field"]), ("hosts", "ip"), ("physical", "ip"), ("physical", "ilo_ip"), ("networks", "mac")):
                if (k == "mac") == (f["field"] == "mac") and _has(fd, t, {**f, "field": k}):
                    f["field"] = k
                    return {**plan, "target": t, "group_by": "" if t != "vms" else plan["group_by"] or AS_FIELD.get(target, "")}
    if target not in PLACES or not plan["filters"]:
        return plan
    recs = fd.records(target)
    alias = answer.ALIAS.get(target, {})
    bad = [f for f in plan["filters"] if f["field"] not in ap.NUMERIC and recs and alias.get(f["field"], f["field"]) not in recs[0]]
    if not bad:
        return plan
    fields = {f["field"] for f in bad}
    new = next((t for t, k in (("hosts", {"host"}), ("datastores", {"datastore"}), ("networks", {"network", "vlan"}), ("clusters", {"cluster"})) if fields <= k), "vms")
    if new == target:
        return plan
    if new == "networks" and not any(r.get(AS_FIELD[target]) for r in fd.records("networks") if all(answer._match(r, {**f, "field": "name" if f["field"] == "network" else f["field"]}) for f in bad)):
        new = "vms"                                     # the platform does not tell; its machines do
    own = AS_FIELD.get(new)
    fs = [{**f, "field": "name"} if f["field"] == own else f for f in plan["filters"]]
    return {**plan, "target": new, "filters": fs, "sort": "" if plan["sort"] else "", "group_by": AS_FIELD[target] if new == "vms" and not plan["group_by"] else plan["group_by"]}


def yes_no(u, plan, question):
    """ "web-05 ubuntu mu", "is web-05 on proxmox": test the conditions, show the thing."""
    ident = _identity(plan)
    if plan["target"] not in ("vms",) + PLACES or len(ident) == 0:
        return plan
    one = next((f for f in ident if f["field"] in ("name", "ip", "mac")), None)
    rest = [f for f in plan["filters"] if f is not one]
    if not one or not rest:
        return plan
    q = fold(question)
    if re.search(r"\bm[iu](?:dir|ydi|yim)?\s*[?.!]*$|^(?:is|does|do|are|has)\b", q) and not re.search(r"\bm[iu]\b.*\bm[iu]\b", q):
        u.test = [f for f in rest if f["op"] in ("is", "not")]
    elif {f["field"] for f in rest} != {"type"}:
        return plan
    return {**plan, "filters": [one], "group_by": ""}


class Understood:
    def __init__(self):
        self.lost, self.test = [], []
        self.plan, self.notes, self.others, self.open, self.ents, self.sure = None, [], [], [], [], False


def first(db, question, history, L, role="viewer"):
    """Everything that works without the model."""
    u, fd = Understood(), Finder(db, role)
    r = read(question, ap.ground(db, question), lambda w: any(fd.find(t, w) for t in ("vms", "hosts", "physical", "datastores", "networks")))
    u.r, u.fd, u.ents = r, fd, r.ents
    plan = ap.clean({**r.plan(), "target": r.target or "vms"})
    if r.target != "help":
        plan = ap.apply_names(plan, list(r.ents), question)
        for f in plan["filters"]:
            if f["op"] == "is" and f["value"].lstrip("=") in r.negs:
                f["op"] = "not"
        if r.same:
            me = next((v for v in fd.records("vms") if v["name"] == next(e[2] for e in r.ents if e[1] == "name")), None)
            if me and me.get(r.same):
                plan["filters"] = [f for f in plan["filters"] if f["field"] not in ("name", r.same)] + [{"field": r.same, "op": "is", "value": "=" + str(me[r.same]).split(",")[0]}]
    plan, followed = follow_up(plan, r, history)
    r.explicit = r.explicit or followed
    if r.target not in ("help", "summary", "capacity"):
        plan, r.unread = resolve(fd, plan, r.unread, r.explicit, u.others)
        plan = yes_no(u, subject(fd, plan), question)
    if plan["target"] == "changes" and not plan["days"] and any(f["field"] == "name" for f in plan["filters"]):
        plan["days"] = 3650                                             # "sandbox makinelerini kim oluşturdu": ever
    # a comparable word on its own ("kafka") is a question too
    when_only = not r.explicit and not r.ents and {f["field"] for f in plan["filters"]} <= {"age"}     # "bugün hava nasıl"
    u.bare = when_only and not (plan["sort"] or plan["group_by"] or plan.get("calc"))
    anything = r.explicit or (plan["filters"] and not when_only) or plan["sort"] or plan["group_by"] or plan.get("calc")
    u.notes = [L(*n) for n in r.notes] + [L(f"“{a}” → “{b}” olarak okundu.", f"Read “{a}” as “{b}”.") for a, b in r.fixed]
    if plan["group_by"] == "network" and "vlan" in fold(question):
        plan["group_by"] = "vlan"
    u.plan, u.open, u.sure = plan, r.unread, bool(anything) and not r.unread
    if not anything and not r.unread:
        u.plan, u.sure = ap.clean({"target": "none"}), True                  # "merhaba"
    # An address, a number or the thing asked for in "X hangi cluster'da" is only known here: the model
    # would think for a minute and could not add anything.
    place = r.explicit and len(r.unread) == 1 and re.search(r"hangi|nere(?:de|si)|kimin|kime|which|where|whose", fold(question))
    u.ask_model = not (r.unread and (place or all(re.search(r"\d", w) for w in r.unread)))
    return u


def finish(u, question, L, model=None):
    """Combine with the model's plan (None: it was not asked or did not answer)."""
    r, plan, left = u.r, u.plan, list(u.open)
    if model is not None:
        if u.bare and model["target"] in ("none", "help"):
            return ap.clean({"target": model["target"]}), []
        plan, left = merge(plan, r, model)
        plan = ap.clean(plan)
    if left:
        plan, left = resolve(u.fd, plan, left, r.explicit, u.others, True, u.notes, L)
    plan = relocate(u.fd, plan, L, u.notes, u.ents)
    plan = yes_no(u, subject(u.fd, plan), question) if plan["target"] in SOURCES else plan
    skip = [w.replace("\x02", "") for w in left]
    if skip and plan["target"] in SOURCES and not (plan["filters"] or plan["sort"] or plan["group_by"] or plan["days"] or plan.get("calc")):
        u.lost = skip                                                       # "macos makineler": not the whole list
    elif skip and plan["target"] not in ("none", "help"):
        u.notes.append(L("Dikkate alınmayan: ", "Not used: ") + ", ".join(f"“{w}”" for w in skip))
    return plan, skip


def alternatives(u, plan, L):
    """ "Ortam: test (14)" next to an answer about names with "test"."""
    out, seen = [], {(f["field"], f["value"]) for f in plan["filters"]}
    for first_field, (k, v, n) in u.others:
        if (k, v) in seen or k in ("notes", "dns", "os"):
            continue
        seen.add((k, v))
        fs = [f for f in plan["filters"] if f["field"] != first_field] + [{"field": k, "op": "is", "value": v}]
        label = answer.COLS[k][0 if L("tr", "en") == "tr" else 1]
        out.append({"label": f"{label}: {v.strip('=*')} ({n})", "plan": {**plan, "filters": fs}})
    return out[:2]
