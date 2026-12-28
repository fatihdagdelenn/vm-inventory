"""Assistant (phase 190): "10.0.0.5 sunucusuna bağlan", "connect to web-05".

Finds the thing like any other question and answers with links to where one
works on it:

- VM: selected in vSphere / Proxmox, where its settings are; its console only
  when the word "console" is said (phase 191, the user's choice);
- hypervisor host or physical device: iLO / iDRAC / BMC when an address is
  recorded in the physical inventory, else its own web UI;
- "ayarlarını aç": a VM or host selected in vSphere / Proxmox;
- cluster, platform: the management UI.

"web-05'in clusterına bağlan" goes to the place the machine is in. The
assistant opens a page, nothing more: it holds no session and no password for
these systems. The model is never involved.
"""
import re

from ..core.cluster_links import ClusterLinker, platform_ui_url
from ..models import Host, PhysicalDevice, Platform, VirtualMachine
from ..core.weblinks import address_url
from . import assistant_answer as answer
from . import assistant_data as data
from . import assistant_plan as ap
from . import assistant_understand as und
from .assistant_read import fold

MAX_ROWS = 12
_WHAT = r"(?:konsol|console|ilo|idrac|bmc|ipmi|(?:web |yonetim )?(?:arayuz|panel|sayfa)|ayar(?!la)|ayarlar|settings?|web ui|ui)"
_ASK = r"(?:\s*(?:mi(?:sin|siniz)|misin|miyim|musun))?"
_TR = re.compile(r"(?:\bbaglan(?:ir|abilir|mak ist\w*|alim|sana|in|iniz|ayim|ti(?:si)?(?:ni|sini|sina|ya)? (?:ac|kur|git)\w*)?" + _ASK +
                 r"|\b" + _WHAT + r"[\w']*\s+(?:ac|git|goster|getir)(?:ar|er|ir|sana|sene|in|iniz)?" + _ASK + r"|\b[\w.\-']+[ae]\s+(?:git|gidelim|gitsene|gotur|yonlendir)|\bkonsol(?:u)?)\s*(?:lutfen)?\s*[.!?]*$")
_EN = re.compile(r"^\s*(?:please\s+|can you\s+|could you\s+)?(?:connect(?:\s+me)?(?:\s+to)?|(?:open|launch|show)(?=.*\b" + _WHAT + r"\b)|go\s+to|take\s+me\s+to)\s+(?:the\s+)?")
_FIRST = re.compile(r"^\s*baglan\s+(?=\S)")
_NOISE = re.compile(r"\b(?:baglan\w*|ac|acar|git|gitsene|gidelim|gotur|yonlendir|lutfen|misin|musun|miyim|misiniz|ssh|rdp|ile|please|console|konsol[\w']*|ilo(?:'?[a-z]{0,6})?|idrac[\w']*|bmc[\w']*|ipmi[\w']*|(?:web\s+|yonetim\s+)?arayuz[\w']*|(?:yonetim\s+)?panel[\w']*|ayar(?:i|ini|ina|lar|lari|larini|larina)?|settings?|sayfa(?:'?[a-z]{0,6})?|web ui|ui|goster|getir)(?![\w\-])")
_PLACE = (("cluster", r"cluster[\w']*|kume(?:ye|sine)?"), ("platform", r"platform[\w']*|vcenter[\w']*|vsphere[\w']*|proxmox[\w']*|pve(?:'?[a-z]{0,3})?"), ("host", r"host[\w']*|hipervizor\w*|hypervisor|esxi?(?:'?[a-z]{0,6})?|node(?:'?[a-z]{0,4})?"))


def parse(question: str):
    """-> (what is to be opened, place, "of" form?, the rest of the question) or None."""
    f = fold(question)
    if re.search(r"\bnasil\b|\bkim(?:ler)?\b|\bne zaman\b|\bhow\b|\bwho\b|\bwhen\b", f) or len(f) != len(question):
        return None
    if not (_TR.search(f) or _EN.search(f) or _FIRST.search(f)):
        return None
    what = "console" if re.search(r"\bkonsol|\bconsole", f) else "bmc" if re.search(r"\b(?:ilo|idrac|bmc|ipmi)(?![\w\-]*\d)", f) else "set" if re.search(r"\bayar(?:i|ini|ina|lar|lari|larini|larina)?\b|\bsettings?\b", f) else "ui" if re.search(r"\b(?:arayuz|panel|sayfa|web ui\b|ui\b)", f) else "auto"
    rest, masked = question, f
    for rx in (_EN, _NOISE, re.compile(r"^\s*(?:of|for|to)\s+|\b(?:of|for)\b(?=\s+\S+\s*$)")):
        for m in list(rx.finditer(masked)):
            rest = rest[:m.start()] + " " * (m.end() - m.start()) + rest[m.end():]
            masked = masked[:m.start()] + " " * (m.end() - m.start()) + masked[m.end():]
    place, at = "", -1
    for k, rx in _PLACE:
        for m in re.finditer(r"(?<![\w\-.])(?:" + rx + r")(?![\w\-])", masked):
            if m.start() > at:
                place, at = k, m.start()
    of = at > 0 and re.search(r"(?:'?n?[iu]n|\bbulundugu|\bcalistigi|\bbagli oldugu|\boldugu)\s*$", masked[:at]) is not None or re.search(r"\b(?:host|cluster|platform|node) of\b", f) is not None
    for m in list(re.finditer(r"\b(?:bulundugu|calistigi|bagli oldugu|oldugu|uzerinde)\b", masked)):
        rest = rest[:m.start()] + " " * (m.end() - m.start()) + rest[m.end():]
    return what, place, bool(of), re.sub(r"\s+", " ", rest).strip(" .!?")


def _subject(db, rest, history, L, role):
    """The records the sentence is about -> (plan, understood, words not used)."""
    if not re.search(r"\w", rest) or re.fullmatch(r"(?:buna|ona|bu(?:nun|raya)?|onun|suna|bu makine(?:ye|nin)?|it|this|that)?(?:\s*(?:sunucu|makine|vm|machine|server)[\w']*)?", fold(rest)):
        last = next((h for h in reversed(history or []) if isinstance(h, dict) and isinstance(h.get("plan"), dict)), None)
        return (ap.clean(last["plan"]) if last else None), None, []
    u = und.first(db, rest, [], L, role)
    plan, left = und.finish(u, rest, L)
    return plan, u, left


def ask(db, question, history, L, role="viewer"):
    """The answer to a "connect" sentence, or None when it is none."""
    p = parse(question)
    if not p:
        return None
    what, place, of, rest = p
    words = fold(rest)
    bare = place and re.fullmatch(r"(?:(?:onun|bunun|bu|its|the)\s+)?(?:" + dict(_PLACE)[place] + r")", words) is not None
    plan, u, left = None, None, []
    if bare and not (place == "platform" and not words.startswith("platform")):
        plan, _u, _l = _subject(db, "", history, L, role)                    # "clustera bağlan" after a question about a machine
        of = bool(plan)
    if plan is None and bare:
        kind = "vcenter" if re.match(r"(?:\w+\s+)?v(?:center|sphere)", words) else "proxmox" if re.match(r"(?:\w+\s+)?(?:proxmox|pve)", words) else ""
        plan = ap.clean({"target": place + "s", "filters": [{"field": "type", "op": "is", "value": kind}] if kind else []})
        place = ""
    elif plan is None:
        plan, u, left = _subject(db, rest, history, L, role)
    if plan is None or plan["target"] not in ("vms", "hosts", "physical", "clusters", "platforms", "datastores", "networks"):
        return _say(L("Neye bağlanacağımı anlayamadım. Makine adını ya da IP'sini yazın: “web-01'e bağlan”.", "Connect to what? Give a name or an IP address: “connect to web-01”."))
    named = bool(plan["filters"]) and not (u and u.lost)
    if not named and u is not None:
        if what == "set":                                                # "bildirim ayarlarını aç": about the application, not a machine
            return None
        lost = ", ".join(f"“{w}”" for w in u.lost) if u.lost else ""
        return _say(L(f"Envanterde {lost} ile eşleşen bir şey bulamadım." if lost else "Neye bağlanacağımı anlayamadım. Makine adını ya da IP'sini yazın.", f"Nothing in the inventory matches {lost}." if lost else "Connect to what? Give a name or an IP address."))
    if place == "host" and plan["target"] == "vms" and not of:
        place = ""                                                       # "10.0.0.5 hostuna": the word is loose, the address is a VM's
    if plan["target"] == {"cluster": "clusters", "host": "hosts", "platform": "platforms"}.get(place):
        place = ""
    plan = ap.clean({"target": plan["target"], "filters": plan["filters"], "act": f"open:{what}:{place}"})
    out = run(db, plan, L, role, True)
    if u:
        # The word for the place is used here, so "not used" about it alone is no news. Anything else that is unsure
        # (a corrected name, an ignored word) means: show the button, do not open somebody else's console.
        open_words = [w for w in left if not any(re.fullmatch(rx, fold(w)) for _k, rx in _PLACE)]
        typo = [e for e in u.ents if e[3]] + u.r.fixed
        notes_ = [n for n in u.notes if open_words or not n.startswith(("Dikkate alınmayan", "Not used"))]
        if open_words or typo or notes_:
            out["open"] = ""
        out["notes"] = [L(f"“{t}” yok, “{real}” bulundu. Doğruysa düğmeye basın.", f"There is no “{t}”; found “{real}”. If that is right, use the button.") for t, _k, real, bad in u.ents if bad] + notes_ + out["notes"]
    if re.search(r"\b(?:ssh|rdp)\b", fold(question)) and out["links"]:
        out["notes"].append(L("SSH / RDP oturumu açılamaz; web konsolu ya da arayüzü açılır.", "SSH / RDP sessions cannot be opened from here; the web console or UI is."))
    return out


def _say(text):
    return {"target": "none", "total": 0, "text": text, "chips": [], "notes": [], "facts": [], "url": "", "links": [], "next": [], "help": True, "plan": ap.clean({"target": "none"})}


def _row(name, sub, state, items):
    seen, keep = set(), []
    for label, url in items:
        if url and url not in seen and re.match(r"https?://", url, re.I):
            seen.add(url)
            keep.append({"l": label, "u": url})
    return {"name": name, "sub": sub, "state": state, "items": keep}


def run(db, plan, L, role="viewer", fresh=False):
    """Links for a plan with act = "open:<what>:<place>". `fresh`: the user has just asked, so the page may open by itself."""
    _open, what, place = plan["act"].split(":")
    recs = answer.select(db, {**plan, "group_by": "", "sort": ""}, L, role)[0]
    target, notes, rows = plan["target"], [], []
    linker = ClusterLinker(db)
    pid = {p.name: p.id for p in db.query(Platform)}
    ctx = data.Ctx(db, L, True)
    hosts = None

    def host_of(r):
        nonlocal hosts
        hosts = {(h["platform"], h["name"]): h for h in data.hosts(ctx)} if hosts is None else hosts
        return hosts.get((r.get("platform"), r.get("host")))

    total = len(recs)
    if place == "cluster":
        keys = list(dict.fromkeys((r.get("cluster") or "", r.get("platform") or "") for r in recs if r.get("cluster")))
        if not keys and recs:
            notes.append(L("Cluster'ı kayıtlı değil.", "No cluster is recorded for it."))
        recs, target = [{"name": c, "platform": p} for c, p in keys], "clusters"
    elif place == "platform":
        keys = list(dict.fromkeys(r.get("platform") or "" for r in recs if r.get("platform")))
        recs, target = [{"name": p, "platform": p} for p in keys], "platforms"
    elif place == "host" or (what == "bmc" and target == "vms"):
        got = [h for h in (host_of(r) for r in recs) if h]
        recs, target = list({h["id"]: h for h in got}.values()), "hosts"
    n = len(recs)

    if target == "vms":
        vms = {v.id: v for v in db.query(VirtualMachine).filter(VirtualMachine.id.in_([r["id"] for r in recs[:MAX_ROWS]]))}
        for r in recs[:MAX_ROWS]:
            v = vms[r["id"]]
            page = L("Proxmox'ta aç", "Open in Proxmox") if r["type"] == "proxmox" else L("vSphere'de aç", "Open in vSphere")
            items = [(page, linker.vm_url(v)), (L("Konsol", "Console"), linker.console_url(v, r["host"]))]
            items = items[::-1] if what == "console" else items
            row = _row(r["name"], " · ".join(x for x in ((r["ip"] or "").split(",")[0], r["host"], r["cluster"]) if x), r["status"], items)
            if not row["items"]:
                row = _row(r["name"], row["sub"], r["status"], [(L("Platform arayüzü", "Platform UI"), platform_ui_url(linker.platforms.get(v.platform_id)))])
                notes.append(L("Makinenin sayfası için gereken bilgi henüz gelmemiş; platformu bir kez senkronlayın.", "What the address of the machine needs has not been synced yet; sync the platform once."))
            rows.append(row)
        if n == 1 and recs[0]["status"] != "running" and what == "console":
            notes.append(L("Makine kapalı; konsolda görüntü olmayabilir.", "The machine is not running; the console may be empty."))
    elif target in ("hosts", "physical"):
        extra = None
        for r in recs[:MAX_ROWS]:
            bmc = r["_bmc"]
            if not bmc and target == "hosts":                # the server may have its own entry in the physical inventory
                extra = db.query(PhysicalDevice).filter(PhysicalDevice.ilo_ip.isnot(None), PhysicalDevice.ilo_ip != "").all() if extra is None else extra
                short = r["name"].split(".")[0].lower()
                d = next((d for d in extra if (d.mgmt_ip and r["ip"] and d.mgmt_ip.strip() == r["ip"].strip()) or (d.name or "").split(".")[0].lower() == short), None)
                bmc = address_url(d.ilo_ip) if d else ""
            ui = (L("Host arayüzü", "Host UI") if target == "hosts" else L("Web arayüzü", "Web UI"), r["_ui"])
            items = [("iLO / iDRAC", bmc), ui]
            tree = ("", "")
            if target == "hosts":
                tree = (L("Proxmox'ta aç", "Open in Proxmox") if r["type"] == "proxmox" else L("vSphere'de aç", "Open in vSphere"), linker.host_url(db.get(Host, r["id"])))
            rows.append(_row(r["name"], " · ".join(x for x in (r["ip"], r.get("cluster") or r.get("location"), r.get("hardware") or " ".join(x for x in (r.get("brand"), r.get("model")) if x)) if x), r["status"], ([tree] + items if what == "set" else (items[::-1] if what == "ui" else items) + [tree])))
            if n == 1 and not bmc and what not in ("ui", "set"):
                notes.append(L("iLO / iDRAC adresi kayıtlı değil. Fiziksel Envanter'de eklerseniz bir dahakine oraya bağlanırım.", "No iLO / iDRAC address is recorded. Add it in the physical inventory and the next “connect” goes there."))
    elif target == "clusters":
        rows = [_row(r["name"], r["platform"], "", [(L("Cluster arayüzü", "Cluster UI"), linker.url(pid.get(r["platform"]), r["name"]))]) for r in recs[:MAX_ROWS]]
    elif target == "platforms":
        rows = [_row(r["name"], "", "", [(L("Yönetim arayüzü", "Management UI"), platform_ui_url(linker.platforms.get(pid.get(r["name"]))))]) for r in recs[:MAX_ROWS]]

    kind = {"vms": L("makine", "machines"), "hosts": "host" if L("tr", "en") == "tr" else "hosts", "physical": L("fiziksel cihaz", "devices"), "clusters": "cluster" if L("tr", "en") == "tr" else "clusters", "platforms": "platform" if L("tr", "en") == "tr" else "platforms"}.get(target)
    first = rows[0]["items"][0] if n == 1 and rows and rows[0]["items"] else None
    if kind is None:
        text = L("Datastore ve ağların bağlanılacak bir arayüzü yok.", "Datastores and networks have no UI of their own to connect to.")
    elif not n:
        what_ = ", ".join(answer._cond_text(f, L) for f in plan["filters"])
        text = L(f"Bağlanacak bir şey bulamadım ({what_}).", f"Found nothing to connect to ({what_}).") if not total else L("Bağlanılacak yer kayıtlı değil.", "Where to connect is not recorded.")
    elif n > 1:
        text = L(f"{n} {kind} uyuyor. Hangisine bağlanayım?", f"{n} {kind} match. Which one?")
        if n > MAX_ROWS:
            notes.append(L(f"İlk {MAX_ROWS} tanesi gösteriliyor; adı biraz daha yazın.", f"The first {MAX_ROWS} are shown; type more of the name."))
    elif first:
        text = f"{rows[0]['name']} · {first['l']}"
    else:
        text = L(f"{recs[0]['name']} için kayıtlı bir adres yok.", f"No address is recorded for {recs[0]['name']}.")
    return {"target": plan["target"], "total": n, "text": text, "chips": [c for c in answer._chips(plan, L) if c["t"] == "f"], "notes": list(dict.fromkeys(notes)), "facts": [], "url": "", "links": [r for r in rows if r["items"]], "next": [],
            "open": first["u"] if first and fresh and not (what == "bmc" and not first["l"].startswith("iLO")) else "", "plan": plan}
