"""Assistant (phase 186): reads the question itself, word by word, without a model.

Each rule takes the words it understands out of the question and adds a piece of
the plan. What remains is the measure of understanding:
- nothing left: the plan is complete and is answered at once, no model needed;
- something left: looked up in the inventory (assistant_service.resolve), then the
  model is asked, and only its conditions that rest on the remaining words count.

The text is folded to plain ASCII letters one to one, so "isletim sistemi" and
"İşletim sistemi" are the same and positions still point into the original.
"""
import difflib
import re

_FOLD = str.maketrans("ıİşŞğĞüÜöÖçÇâÂîÎûÛ’‘`´", "iissgguuooccaaiiuu''''")


def fold(s: str) -> str:
    return "".join((c.translate(_FOLD).lower() or " ")[0] for c in s)


W = r"[a-z0-9][\w.\-/*]*"
SFX = r"(?:'?[a-z]{0,14})"
_WORDNUM = {"bir": 1, "iki": 2, "uc": 3, "dort": 4, "bes": 5, "alti": 6, "yedi": 7, "sekiz": 8, "dokuz": 9, "on": 10, "onbes": 15, "yirmi": 20, "otuz": 30,
            "one": 1, "two": 2, "three": 3, "a": 1}
_TUNIT = {"saat": 1 / 24, "hour": 1 / 24, "gun": 1, "day": 1, "hafta": 7, "week": 7, "ay": 30, "month": 30, "yil": 365, "sene": 365, "year": 365}
TIME = (r"(?P<n>\d+(?:[.,]\d+)?|" + "|".join(sorted(_WORDNUM, key=len, reverse=True)) + r")\s*(?:tam\s+)?(?P<u>saat|hours?|gun|days?|hafta|weeks?|ay|months?|yil|sene|years?)"
        r"(?P<x>'?(?:luk|lik|dir|dur|tir|tur|dan|den|tan|ten|da|de|ta|te|in|un|unu|ini|u|yi|i|a|e)?)\b")

# field -> words (folded). Order matters: the first match of a longer word wins.
NOUN = {
    "cluster": r"cluster|kume(?=l|s|\b)", "host": r"hosts?(?=\b|'|[ltudiasn])|esxi?(?=\b|'|l)|hipervizor|hypervisor|node(?=\b|'|s|l|d|u)", "platform": r"platform",
    "datastore": r"data ?store|depolama alan|disk alan|depo(?=\b|'|da|su|nun|lar)|lun(?=\b|'|l)", "vlan": r"vlan", "network": r"network|port ?group|bridge|ag(?=\b|'|a\b|i\b|da|in|lar)", "pool": r"resource pool|pool|havuz",
    "folder": r"klasor|folder|dizin", "owner": r"sahi[bp]|owner|sorumlu|owns|ekip|ekib|takim|team|birim", "tag": r"etiket|tag(?=\b|'|s|i|l|g)", "env": r"ortam(?!al)|environment|env\b",
    "os": r"isletim sistem|operating system|os(?=\b|'|u\b|e\b|lar)|dagitim(?=\b|l|a\b)|distro", "type": r"platform tur|platform tip|sanallastirma", "status": r"calisma durum|guc durum|power state",
    "support": r"destek durum|support status", "kernel": r"kernel|cekirdek surum", "user": r"kullanici|kisi|user|kim(?=e gore)", "brand": r"marka|brand|vendor|uretici", "model": r"model(?=\b|'|i|e|l)",
    "location": r"lokasyon|konum|location|dolap|kabin|rack", "severity": r"onem|severity|seviye|kritiklik", "change": r"olay tur|islem tur|event type", "storage": r"yedek depo|backup storage",
    "agent": r"agent|vmware tools|tools", "ip": r"ip(?=\b|'|s|l|n)", "mac": r"mac(?=\b|'|i)", "dns": r"dns", "notes": r"aciklama|not(?=u|lar|\b)|notes?", "serial": r"seri no|seri num\w+|serial",
}
GROUPABLE = ("severity", "change", "storage", "status", "support", "kernel", "type", "cluster", "host", "platform", "datastore", "vlan", "network", "pool", "folder", "owner", "tag", "env", "os",
             "user", "brand", "model", "location", "agent")
METRIC = {
    "disk_free": r"bos (?:disk )?(?:alan|yer)\w*|free (?:disk )?space|bos disk\w*|bos depolama\w*|bos kapasite\w*", "ram_free": r"bos (?:ram|bellek)\w*|free (?:ram|memory)|musait (?:ram|bellek)\w*",
    "ram": r"(?:ram(?:'?[a-z]{0,8})?\b|bellek\w*|hafiza\w*|memory)(?:\s+(?:miktar|boyut|kapasite)\w*)?", "vcpu_ratio": r"vcpu orani|overcommit|vcpu yogunlu\w*", "cpu": r"(?:v?cpu(?:'?[a-z]{0,8})?\b|islemci\w*|cekirdek\w*|cores?\b)(?:\s+(?:sayi|aded|miktar)\w*)?",
    "disk": r"disk(?:'?[a-z]{0,8})?\b|depolama\w*|hdd|storage|kapasite\w*|boyut\w*", "uptime": r"uptime|calisma sure\w*|acik kalma\w*",
    "open_cves": r"cve\w*|zafiyet\w*|guvenlik aci\w*|acig[a-z]*|aciklari?\b|vulnerabilit\w+", "score": r"cvss|skor\w*|puan\w*|score",
    "vm_count": r"(?:sanal )?(?:makine|makina|sunucu|vm)(?:'?[a-z]{0,8})?\b|machines?|vms|servers?",
}
USE = r"kullan\w*|tuket\w*|yiyen|yiyo\w*|harc[ai]\w*|somur\w*|using|usage|uses?|utili\w+|consum\w+|doluluk\w*|dolu(?:lar|su)?\b|full|yuk(?:u|unde|lu)?\b|yogun\w*|loads?\b"
OSES = (r"windows server|windows|win(?=\s*(?:20|1[01]))|ubuntu|debian|cent ?os|red ?hat(?: enterprise)?(?: linux)?|rhel|rocky(?: linux)?|oracle linux|oel|suse|sles|alma(?: ?linux)?|fedora|kali|photon|freebsd|pardus|linux")
OSNAME = {"win": "windows", "rhel": "red hat", "oel": "oracle linux", "sles": "suse", "cent os": "centos", "redhat": "red hat", "almalinux": "alma", "alma linux": "alma", "rocky linux": "rocky"}
STEM_VM = r"(?:sanal )?(?:makine|makina|sunucu)|vm(?=\b|'|s|l)|virtual (?:machine|server)|machine|server|bilgisayar"
HEADS = [  # target, words; tried in this order on every position
    ("physical", r"fiziksel (?:sunucu|cihaz|envanter|makine|makina|donanim|server)|physical (?:server|device|machine)|cihaz|devices?|san switch|donanim envanter\w*|ilo(?=\b|')|idrac"),
    ("snapshots", r"snap ?shot|snap(?=\b|'|l)|anlik goruntu"), ("backups", r"yede[kg]|backup"), ("vulnerabilities", r"cve(?=\b|'|l|s)|zafiyet|guvenlik aci[kg]\w*|vulnerabilit|aciklar(?=\b|i\b|in\b)"),
    ("clusters", r"cluster|kume(?=l|\b)"), ("hosts", NOUN["host"]), ("datastores", r"data ?store|depolama alan|disk alan|depo(?=\b|'|lar|da)|storages?\b|lun(?=\b|'|l)"),
    ("networks", r"vlan|port ?group|network|bridge|ag(?=\b|'|lar)"), ("platforms", r"platform|vcenter(?='?lar|'?ler|s\b)|proxmox(?='?lar|'?ler)"), ("vms", STEM_VM)]
NEG = (r"(?:belli |kurulu |tanimli |atanmis |girilmis |yazili |mevcut )?(?:olmayan|degil)\w*|yok\w*|bos(?:\b| olan\w*)|girilmemis\w*|girilmeyen\w*|yazilmamis\w*|yazilmayan\w*|atanmamis\w*|atanmayan\w*|tanimsiz\w*|"
       r"belirsiz\w*|bilinmeyen\w*|eksik\w*|gelmeyen\w*|gorunmeyen\w*|alinamayan\w*|kurulmamis\w*|calismayan\w*|pasif\w*|is (?:empty|missing)|missing|empty|not installed")
POS = r"(?:belli |kurulu |tanimli |atanmis |girilmis |yazili )?(?:olan\w*|var\b)|girilmis\w*|yazili\w*|dolu\b|kurulu\w*|calisan\w*|bulunan\w*|iceren\w*"
ENV = {"test": "test", "prod": "production", "production": "production", "canli": "production", "uretim": "production", "dev": "development", "development": "development", "gelistirme": "development",
       "staging": "staging", "uat": "uat", "preprod": "preprod", "lab": "lab"}
LISTWORD = r"(?:\s*(?:,|veya|ya da|yada|ve|or|and|ile)\s*)"
# Words that carry no condition. Whole forms, no open ends: "ver\\w*" would swallow "veritabani", and a
# swallowed word means a wrong answer without a warning (tests/test_assistant_read.py tries hundreds).
_CASE = r"(?:y?[iuae]|n?[iu]n|[dt][ae]n?|[dt][ae]ki|s[iu]|s[iu]n[iae]?|l[ae]r|l[ae]r[iuae]|l[ae]r[iu]n[iae]?|l[ae]r[dt][ae]n?|m[iu]z|[iu]m[iu]z)?"
STOP = re.compile(r"^(?:%s)$" % "|".join((
    # question and request verbs
    r"getir(?:ir|in|iniz|sene|irmisin|ebilir|mek|dim)?", r"goster(?:ir|in|iniz|sene|irmisin|ebilir|mek|ge)?", r"liste(?:le|leyin|ler|sini|si|leyebilir|leme|lemek|yi|)?", r"listel(?:er|iyor)", r"sirala(?:r|yin|mak|ma)?", r"grupla(?:r|yin|mak|yarak|ma)?",
    r"dagit(?:ir|in|mak)?", r"ver(?:ir|in|iniz|sene|irmisin|ebilir|mek|irsen|din|ilen|elim)?", r"bul(?:un|ur|sana|mak|ursan|abilir|unan|unanlar)?", r"ara(?:t|yip|mak|r|yin)?", r"cikar(?:in|ir|t|mak|sana)?", r"say(?:i|isi|isini|ilari|imiz|iniz|sana|ar)?", r"soyle(?:r|yin|sene|yebilir)?",
    r"bak(?:ar|in|ip|sana|mak|alim|abilir)?", r"iste(?:rim|r|dim|sem|yorum)", r"istiyor(?:um|uz)", r"istedi(?:gim|gimiz)", r"yap(?:ar|an|anlar|ilan|mak|iyor|sana)?", r"et(?:mek|er|en|enler|sene|iyor)?", r"ed(?:er|en|ilen|ilmis|iyor|ebilir)", r"soru(?:yorum|m)?", r"ilgili", r"yazan(?:lar)?", r"merak", r"anlat", r"ac(?:iklar)?",
    r"kullan(?:an|anlar|iyor|iyorlar|ilan|mak|ir)", r"calistir(?:an|anlar|iyor)", r"barindir(?:an|anlar|iyor)", r"tut(?:an|anlar|uyor|ulan)", r"kal(?:an|anlar|di|mis|iyor)", r"alin(?:an|anlar|mis|di)", r"dur(?:an|anlar|uyor)", r"bagla(?:n|ndi|nan|nanlar|nmis)", r"baglan(?:di|an|anlar|mis)?",
    # question words
    r"ne(?:ler|leri|dir|lerdir|yi|ye|yin|den)?", r"nere(?:de|den|ye|si|sinde|deki|lerde)?", r"hangi(?:si|leri|sinde|lerinde|sinin|lerinin|ler)?", r"kim(?:in|ler|lerin|e|de|den|i|dir)?", r"nasil", r"kac(?:i|inci|tir|ar|ini|inin|tane|lik)?", r"m[iu](?:dir|dur|yiz|sin|sun|y[iu]z|ydi|ydu)?", r"acaba", r"yuzde(?:si|sini|kac)?",
    # being, having, quantity
    r"ola(?:n|nlar|nlari|nlarin|rak|nlarda|ndan|ni|nin|nlarini|bilir|cak)", r"olur(?:mu)?", r"ol(?:du|dugu|dugunu|mus|sun|mak|up|sa)", r"var(?:mi|dir|sa|mis|olan)?", r"tum(?:u|unu|unun|unde)?", r"hep(?:si|sini|sinin)?", r"butun(?:u|unu)?", r"her", r"herhangi", r"toplam(?:i|da|inda|lari)?", r"toplu", r"tane(?:si|sini|sinin|dir)?", r"aded?(?:i|ini|t)?", r"tek", r"tekil", r"hic(?:bir|biri)?",
    r"daha", r"sadece", r"yalniz(?:ca)?", r"mevcut", r"simdi(?:ki|lik)?", r"su", r"o", r"bu(?:nu|nun|ndan|nda|rada|radaki|ra)?", r"sunu?", r"onlar", r"an(?:da|daki|lik)?", r"hala", r"yine", r"ayrica", r"ama", r"ancak", r"fakat", r"hem", r"gore", r"ait", r"icin(?:de|deki|dekiler)?", r"uzerinde(?:ki|kiler)?", r"altinda(?:ki|kiler)?", r"ile", r"ve", r"veya", r"ya", r"yada", r"bir(?:i|er|ini|az|den)?", r"diye", r"gibi", r"sonra", r"once", r"beri",
    r"d[ae]", r"ki", r"kadar(?:dir|lik)?", r"olmak", r"uzere", r"sahip", r"lutfen", r"rica", r"bana", r"bize", r"ben(?:im|i|de)?", r"biz(?:im|de|e|deki)?", r"eli(?:mizde|mde|nizde|mizdeki)", r"sistem(?:de|deki|ler|leri|imizde|lerde|lerin|imizdeki)?", r"envanter(?:de|i|deki|imizde|den)?", r"durum(?:u|da|daki|lari|larini|unu|unda|undaki)?", r"bilgi(?:si|leri|sini|lerini|ler)?", r"deta[yl](?:i|lari|li|larini|ini)?", r"ozellik(?:leri|ler|lerini)?",
    r"tablo(?:su|sunu|olarak)?", r"rapor(?:u|unu|la)?", r"excel(?:i|e|de|olarak)?", r"ad(?:i|lari|larini|ini)?", r"is(?:im|mi|imleri|mini|imler|imlerini)", r"yer(?:i|de|leri|ler)?", r"alan(?:i|lar|lari|da)?", r"yol(?:u|la)?", r"gun(?:u|luk|dur|un)?", r"[tg]b", r"[dt][ae]ki(?:ler|lerin)?", r"[dt][ae]n?", r"n?[iu]n", r"l[ae]r(?:i|in|de|ini)?", r"y?l[ae]", r"y?[iu]", r"l[iu]", r"y?[ae]",
    r"merhaba", r"selam(?:lar)?", r"hey", r"peki", r"yardim(?:ci|et)?", r"tesekkur(?:ler)?", r"sag ?ol(?:un)?", r"tamam", r"gunaydin",
    # English
    r"show", r"list", r"get", r"find", r"give", r"me", r"us", r"all", r"the", r"an?", r"of", r"in", r"on", r"at", r"to", r"with", r"that", r"which", r"are", r"is", r"was", r"were", r"how", r"many", r"much", r"what(?:'?s)?", r"who", r"whose", r"where", r"please", r"and", r"or", r"have", r"has", r"having", r"do", r"does", r"did", r"there", r"any", r"currently", r"now", r"right", r"our", r"my", r"we", r"i", r"but",
    r"can", r"you", r"from", r"for", r"by", r"their", r"its?", r"total", r"count", r"number", r"tell", r"about", r"every", r"each", r"be", r"been", r"located", r"hosted", r"want", r"need", r"see", r"sort(?:ed)?", r"order(?:ed)?", r"group(?:ed)?", r"status", r"info(?:rmation)?", r"details?", r"most", r"more", r"than", r"percent(?:age)?", r"since", r"taken", r"help", r"thanks?", r"hello", r"hi", r"only", r"also")))
ENDING = r"(?:'?(?:s|" + _CASE[3:-2] + r"|lik|luk|[iu]m[iu]z[iu]?n?|l[ae]r[iu]m[iu]z|[iu]m))?"
# words a typo is corrected to
VOCAB = ("makine makineler makineleri makinelerin sunucu sunucular sunuculari sunucularin listele getir goster cluster clusterlar clusterlari host hostlar hostlari datastore datastorelar snapshot snapshotlar snapshotlari yedek yedekler yedegi "
         "yedekleri yedeklenmeyen windows ubuntu debian centos linux proxmox vmware vcenter calisan kapali kapatilan olmayan sahibi sahip etiket etiketi isletim sistemi kullanim kullanimi kullanan bellek islemci cekirdek zafiyet zafiyetler "
         "kritik platform platformlar kapasite adinda adindaki isminde ismindeki isimli gecen baslayan biten iceren ustunde altinda fazla toplam ortalama dagilimi silinen silen olusturulan olusturan degisen degisiklik degisiklikler tasinan "
         "senkron fiziksel cihaz cihazlar depolama desteklenmeyen destegi bitmis ortam ortami machines machine servers running stopped snapshots backups clusters hosts datastores without between unsupported vulnerabilities deleted created "
         "changed usage memory bosta duran gereksiz ozet durum erisilemeyen doluluk").split()
_VOCAB = frozenset(VOCAB)


_KNOWN = "(?:" + "|".join([*NOUN.values(), STEM_VM, OSES, *(rx for _t, rx in HEADS), *METRIC.values(), USE, NEG]) + "|toplam|ortalama|uygun|son|dolu|bos|acik|kapali|calisan|duran|silinen|kritik|yuksek|dusuk|orta|eski|yeni|buyuk|kucuk|" \
    r"fiziksel|sanal|vmware|vsphere|vcenter|proxmox|pve|esxi?|askida|bakimdaki|paylasimli|yerel|lokal|local|shared|lxc|online|offline|running|stopped|idle|critical(?=s)|physical|virtual|son|ilk|bugun\w*|dun\w*|hafta\w*|ay\b|gun\w*|yil\w*)" + SFX


def known_word(w: str) -> bool:
    w = fold(w)
    return w in _VOCAB or bool(STOP.match(w)) or bool(re.fullmatch(_KNOWN, w))


class Read:
    """The result: what was understood, and the words that were not."""

    def __init__(self):
        self.target, self.explicit, self.filters = "", False, []
        self.group, self.sort, self.desc, self.days, self.limit = "", "", False, 0, 0
        self.unread, self.follow, self.calc, self.fixed, self.notes, self.ents = [], False, None, [], [], []
        self.negs, self.same = [], ""

    def plan(self) -> dict:
        p = {"target": self.target or "vms", "filters": [dict(f) for f in self.filters], "group_by": self.group, "sort": self.sort, "desc": self.desc, "days": int(self.days)}
        if self.limit:
            p["limit"] = self.limit
        if self.calc:
            p["calc"] = ":".join(self.calc)
        return p

    def add(self, field, op, value=""):
        f = {"field": field, "op": op, "value": str(value)}
        if f not in self.filters:
            self.filters.append(f)


class _Reader:
    def __init__(self, question, ents):
        self.q, self.f = question, fold(question)
        self.s, self.r, self.ents = self.f, Read(), []
        self.force, self.verbs, self.span, self.older, self.younger, self.during = "", [], 0, None, None, None
        self.en = bool(re.search(r"\b(?:the|which|what|how|show|list|with|without|who|are|is|of|in|by|per|more|than|machines?|servers?|vms|hosts|over|above|below|last|and|all|top|most|older|running|stopped)\b", self.f)) \
            and not re.search(r"[ıİşŞğĞçÇöÖüÜ]", question) and not re.search(r"\b(?:olan|kac|goster|listele|getir|hangi|makine\w*|sunucu\w*|gore|var|ve|ile|en|adin\w*|isim\w*)\b|l[ae]r(?:i|in)?\b", self.f)
        self.all_ents = ents

    # ---- helpers ----
    def eat(self, m, g=0):
        a, b = m.span(g)
        self.s = self.s[:a] + "\x01" * (b - a) + self.s[b:]

    def find(self, rx):
        return re.search(rx, self.s)

    def take(self, rx):
        m = self.find(rx)
        if m:
            self.eat(m)
        return m

    def raw(self, m, g):
        return self.q[m.start(g):m.end(g)]

    def words(self, text):
        """"test, dev veya 'uat'" -> "test,dev,uat"."""
        parts = [re.sub(r"['’].*$", "", p.strip().strip("\"“”")) for p in re.split(r"\s*(?:,|\bveya\b|\bya da\b|\byada\b|\bve\b|\bor\b|\band\b)\s*", text, flags=re.I)]
        return ",".join(dict.fromkeys(p for p in parts if p))

    # ---- rules ----
    def name_patterns(self):
        """A name described by the user: contains / starts with / ends with."""
        if self.take(r"\b(?:active directory|aktif dizin|domain controller\w*|etki alani (?:denetleyici\w*|sunucu\w*))"):
            self.r.unread.append("domain")
            self.r.explicit = True
        m = self.find(r"\b(?P<g>not|aciklama|etiket|klasor|sahi[bp]|tag|note)\w*(?:nda|nde|da|de|in|s)\s+(?P<w>" + W + r")\s+(?:kelimesi\s+)?(?:gecen|yazan|olan|bulunan|iceren|yazili)\w*") or self.find(r"\b(?P<g>note|tag)s?\s+(?:contain\w*|includ\w*|with)\s+(?P<w>" + W + r")")
        if m and not re.fullmatch(NEG, m.group("w")):
            self.r.add({"not": "notes", "note": "notes", "aciklama": "notes", "klasor": "folder", "etiket": "tag", "tag": "tag"}.get(m.group("g"), "owner"), "is", self.raw(m, "w"))
            self.eat(m)
        QW = r"(?:[\"“][^\"”]{1,40}[\"”]|'[^']{2,40}'|" + W + ")"
        L = "(?P<w>" + QW + "(?:" + LISTWORD + QW + "){0,4}?)"
        apo = r"(?:'?(?:y?l[ae]|n?[iu]n?))?"
        nm = r"(?:(?:makine|sunucu|vm|host|datastore|cluster)\w*\s+)?(?:ad(?:lar)?(?:in(?:in|da|daki)?|i(?:nin)?)?|ism?i?m?(?:ler)?(?:i(?:n(?:in|de|deki)?)?|inde)?|name|hostname)(?:\s+(?:icinde|icerisinde))?(?:\s+(?:rakam|sayi|harf|kelime)\w*)?"
        end = r"\s*(?:adi|ismi|adinda|isminde|kelimesi|ifadesi|ibaresi|yazisi|harfi|harfleri)?\s*"
        rules = [
            ("s", r"\b(?:" + nm + r"\s+)?" + L + apo + end + r"(?:ile|la|le)?\s*basla\w*"), ("e", r"\b(?:" + nm + r"\s+)?" + L + apo + end + r"(?:ile|la|le)?\s*(?:biten\w*|bitiyor\w*|sonlanan\w*)(?!\s*(?:destek|isletim))"),
            ("s", r"\b(?:(?:whose )?names?\s+)?(?:starts?|starting|begins?|beginning)\s+with\s+" + L), ("e", r"\b(?:(?:whose )?names?\s+)?(?:ends?|ending)\s+with\s+" + L),
            ("c", r"\b" + nm + r"\s+" + L + r"(?:'?[ae]|'?y[ae])?\s+benzer\w*(?:\s+(?:isim|ad)\w*)?(?:\s+(?:gecen|olan)\w*)?"), ("c", r"\b" + L + r"(?:'?[ae]|'?y[ae])?\s+benze(?:r|yen)\w*(?:\s+(?:isim|ad)\w*)?(?:\s+(?:gecen|olan)\w*)?"),
            ("c", r"\b" + nm + r"\s+" + L + end + r"(?:gecen|gecer|gecenler|olan|olanlar|iceren|bulunan|barindiran|yazan|var)\w*"), ("c", r"\b" + L + end + r"(?:gecen|iceren|yazan)\w*(?:\s+(?:isim|ad)\w*)?"),
            ("c", r"\b" + L + r"\s+(?:ad|isim|ism)(?:li|ina|inda|indaki|iyla|inde|indeki|iyle|daki)\w*(?:\s+(?:olan|gecen|sahip)\w*)?"),
            ("c", r"\b(?:named|called)\s+(?:like\s+)?" + L), ("c", r"\b(?:whose\s+)?names?\s+(?:contains?|containing|includes?|including|has|have|with|like|is)\s+" + L), ("c", r"\b(?:containing|contains?)\s+" + L), ("c", r"\bwith\s+" + L + r"\s+in\s+(?:the\s+|their\s+)?names?"),
            ("c", r"\b(?:makine|sunucu|vm)\s+ad(?:i|lari)\s*[:=]\s*" + L)]
        for kind, rx in rules:
            m = self.find(rx)
            if not m:
                continue
            w = self.raw(m, "w")
            fw = fold(w).strip("\"'“” ")
            # "ip adresi 10. ile başlayan", "etiketi X olan": another field owns the value
            before = self.s[:m.start("w")]
            if re.search(r"\b(?:ip|mac|dns|vlan|seri|etiket|sahi[bp]|not|aciklama|klasor|ortam|cve)\w*(?:\s+(?:adres|no|numara)\w*)?\s*$", before) or not self.words(w) or re.search(r"^\d+(?:\.\d+)+", fw):
                continue
            first = fw.split()[0]
            if re.fullmatch(r"\d*|[iu]|y?[iu]|gb|tb|yuzde|\d+'?\w{0,3}", first) and not re.match(nm, m.group()) or re.search(r"(?:[\d%']|\bgb|\btb)\s*$", before) and kind == "c":
                continue
            if first in ("yeniden", "tekrar") or re.match(r"(?:gb|tb)'", fw) or kind == "c" and (first in ("yeniden", "ne", "bu", "su", "ayni", "hangi", "en", "snapshot", "yedek", "windows", "linux", "ip", "olan", "hic", "ne") or re.fullmatch(NEG, fw) or re.match(r"(?:olmayan|belli|yok|bos)\b", fw)):
                continue
            val = self.words(w)
            if re.search(r"benzer", m.group()) and "'" not in fw and len(val) > 4 and val[-1:] in "ae":
                val = val[:-2] if fold(val[-2:]) in ("ye", "ya") else val[:-1]       # "teste benzer"
            parts = val.split(",")
            val = ",".join(p + "*" if kind == "s" else "*" + p if kind == "e" else p for p in parts)
            tail = re.match(r"\s*(cluster|host|datastore|platform|etiket|klasor|pool)\w*(?:daki|deki|taki|teki|da|de|a ait|nin|nun|in|un)\b(?=.*\w)", self.s[m.end():])
            neg = re.search(r"(?:gecmeyen|icermeyen|olmayan|baslamayan|bitmeyen)\w*$", m.group()) or re.match(r"\s*(?:olmayan|haric|disinda)\w*", self.s[m.end():])
            self.eat(m)
            if tail:
                self.r.add({"etiket": "tag", "klasor": "folder"}.get(tail.group(1), tail.group(1)), "is", val)
                a = m.end()
                self.s = self.s[:a] + "\x01" * tail.end() + self.s[a + tail.end():]
            else:
                self.r.add("name", "not" if neg else "is", val)
                self.take(r"^\x01*\s*(?:olmayan|haric|disinda)\w*") if neg else None
        for m in re.finditer(r"[\"“]([^\"”]{2,60})[\"”]", self.s):
            self.r.add("name", "is", self.raw(m, 1).strip())
            self.eat(m)
        m = self.find(r"\b(?:" + nm + r")\s+(?P<w>" + W + r")\s+(?:gecmeyen|icermeyen|olmayan)\w*")
        if m and not known_word(self.raw(m, "w")):
            self.r.add("name", "not", self.raw(m, "w"))
            self.eat(m)

    def entities(self):
        low = self.q.lower()
        for e in self.all_ents:
            if e[1] in ("tag", "owner", "pool") and fold(e[0]) in ("critical", "high", "medium", "low", "kritik") and re.search(r"cve|zafiyet|vulnerab|guvenlik aci", self.f):
                continue
            a = low.find(e[0].lower())
            if a < 0 or len(low) != len(self.s) or "\x01" in self.s[a:a + len(e[0])]:
                continue
            end = a + len(e[0])
            suffix = re.match(r"'?[a-z]{0,8}\b", self.s[end:])
            end += suffix.end() if suffix else 0
            kw = {"cluster": NOUN["cluster"], "host": NOUN["host"], "datastore": NOUN["datastore"], "platform": r"platform|vcenter|proxmox", "pool": NOUN["pool"], "network": NOUN["network"] + "|vlan", "tag": NOUN["tag"],
                  "owner": NOUN["owner"], "name": STEM_VM, "device": r"cihaz|device"}[e[1]]
            m = re.match(r"\s*(?:adli |isimli )?(?:" + kw + ")" + SFX + r"(?=\s|$|[?.,!])", self.s[end:])
            loc = m and re.search(r"(?:d[ae]|t[ae]|d[ae]ki|t[ae]ki|d[ae]n|in|un|[ae]|li|lu)$", m.group())
            if m and (loc or e[1] in ("name", "tag", "owner", "pool", "network", "device")) and not re.search(r"l[ae]r$", m.group()):
                end += m.end()
            nb = re.search(r"\b(?:not|outside|except|excluding|other than|but not)\s+(?:(?:in|on|from|of|for)\s+)?(?:the\s+)?(?:(?:" + kw + r")\s+)?$", self.s[:a])
            if nb:
                self.r.negs.append(e[2])
                a = nb.start()
            pre = re.search(r"\b(?:" + kw + r")(?:'?[iu]|s[iu])?\s*$", self.s[:a])
            a = pre.start() if pre and e[1] != "name" else a
            neg = re.match(r"\s*(?:disinda\w*|haric\w*|haricinde\w*|olmayan\w*)", self.s[end:])
            end += neg.end() if neg else 0
            if neg:
                self.r.negs.append(e[2])
            self.s = self.s[:a] + "\x01" * (end - a) + self.s[end:]
            self.ents.append(e)

    def codes(self):
        cv = re.findall(r"cve-\d{4}-\d{3,7}", self.s)
        if cv:
            self.r.add("cve", "is", ",".join(c.upper() for c in cv))
            self.s = re.sub(r"cve-\d{4}-\d{3,7}" + SFX, lambda m: "\x01" * len(m.group()), self.s)
        m = self.find(r"(?:\bip[\w']*(?:\s+adres\w*)?\s+)?(?<![\w.])(?P<v>\d{1,3}\.\d{1,3}(?:\.\d{1,3}){0,2}\.?)(?P<p>/\d{1,2})?(?![\w.]*\d)(?:\s*(?:ile basla\w*|blog\w*|networ\w*|subnet\w*|agi\w*|ip[\w']*(?:\s*adres\w*)?|adres(?:i|li|ine|inin)?\b|olan|ile))*")
        if m and (m.group("v").count(".") >= 2 or re.search(r"\bip|/\d|blog|subnet", m.group())):
            v = m.group("v")
            if m.group("p"):
                keep = max(1, int(m.group("p")[1:]) // 8)
                if keep < 4:
                    v = ".".join(v.rstrip(".").split(".")[:keep]) + "."
            vals = ["=" + v if v.count(".") == 3 and not v.endswith(".") else v]
            self.eat(m)
            while True:                                 # several addresses in one question
                m = self.find(r"(?:\s*(?:,|\bve\b|\bveya\b|\band\b|\bor\b)\s*)?(?<![\w.])(?P<v>\d{1,3}(?:\.\d{1,3}){3})(?![\w.]*\d)")
                if not m or len(vals) > 20:
                    break
                vals.append("=" + m.group("v"))
                self.eat(m)
            self.r.add("ip", "is", ",".join(dict.fromkeys(vals)))
        m = self.find(r"(?:\bip[\w']*(?:\s+adres\w*)?\s+)?(?<![\w.])(?P<v>\d{1,3}\.\d{1,3})\.?\s*(?:ile|la|le)\s+basla\w*")
        if m:
            self.r.add("ip", "is", m.group("v") + ".*")
            self.eat(m)
        OCT = r"\.?(?P<v>\d{1,3}(?:\.\d{1,3}){0,2})"
        m = self.find(r"\bip[\w']*(?:\s+adres\w*)?\s+(?:sonu\s+)?" + OCT + r"\s*(?:ile\s+)?(?:bit|sonlan)\w*") or self.find(r"(?<![\w.])" + OCT + r"\s*(?:ile\s+)?(?:bit|sonlan)\w*\s+(?:olan\s+)?ip[\w']*(?:\s+adres\w*)?") \
            or self.find(r"\bsonu\s+" + OCT + r"\s+olan\s+ip[\w']*") or self.find(r"\bips?\w*\s+ending\s+(?:with|in)\s+" + OCT)
        if m:
            self.r.add("ip", "is", "*." + m.group("v"))
            self.eat(m)
        m = self.find(r"(?:\bmac\w*(?:\s+adres\w*)?\s+)?\b(?P<v>[0-9a-f]{2}(?::[0-9a-f]{2}){2,5})\b(?:\s+olan)?")
        if m:
            self.r.add("mac", "is", m.group("v"))
            self.eat(m)

    def howto(self):
        from .assistant_help import find
        if re.search(r"\bkim(?:ler)?\b.*[ae]bilir\b|\bwho can\b", self.f) and find(self.q):
            self.force, self.s = "help", ""
        elif re.search(r"\bnasil\b(?!\s*(?:$|\?))|\bnereden\b|\bnasil\b.*\b(?:ekle|kur|al|yap|ayarla|degistir|sil)|how (?:do|to|can)|where (?:do|can)", self.f) and not self.ents and find(self.q):
            self.force = "help"
            self.s = ""
        elif re.search(r"\b(?:ekle|bagla|kur|ayarla|tanimla|gizle|degistir)(?:rim|riz|yebilir|nir|mek|ma\b|mak)\w*", self.f) and find(self.q) and not self.ents:
            self.force = "help"
            self.s = ""

    def subjects(self):
        """Phrases that settle the subject on their own."""
        for target, rx in (
                ("missing_backup", r"(?:\b(?:hic |son )?(?:yede[kg]|backup)\w*\s+(?:hic\s+)?(?:olmayan|alinma\w*|alinmiyor|yok|eksik|bulunmayan|gecik\w*)\w*)|yedeklen(?:me|mi)\w*|yedeksiz\w*|(?:without|no|missing|lacking)\s+(?:an?\s+|any\s+)?(?:recent\s+)?backups?|not backed up"),
                ("backups", r"\byede[kg]\w*(?= boyut)"),
                ("platforms", r"\b(?:son )?(?:senkron|sync)(?:u|un|lar|iz\w*|s|ed)?\b(?:\s+ne zaman\w*)?(?!\s*(?:aralik|sure|et\b|baslat))"),
                ("clusters", r"\bn\s?\+\s?1\w*(?:\s+(?:olmayan|saglamayan|yok)\w*)?|yedeklili\w*|(?:bir|a|one) (?:host|node)\w* (?:cok|dus|kapan|gid|kayb|fail|goes)\w*(?:\s+\w+)*|(?:host|sunucu) kayb\w*(?:\s+\w+)?"),
                ("place", r"\byeni (?:bir )?(?:makine|sunucu|vm)\w*\s+(?:nereye|(?:hangi [\w']+)\s+(?:kur|koy|ac|olustur)\w*|icin\s+(?:yer|en uygun)\w*)(?:\s+\w+)?|\bwhere (?:should|can) (?:i|we) (?:put|place|create)\b.*|\bnereye (?:koy|kur|ac)\w*|\b(?:en )?uygun (?:cluster|host)\w*|(?:hangi|which) (?:cluster|host)\w*(?:'?[aey]\w?)? (?:koy|kur|ac)\w*"),
                ("ipdup", r"\b(?:ayni|cakisan|ortak|duplicate|same)\s+ip\w*(?:'?\w+)?(?:\s+(?:adres\w*))?(?:\s+(?:kullanan|sahip|olan)\w*)?|\bip (?:cakisma|conflict)\w*"),
                ("idle", r"\bzombi\w*|\bzombie\w*|\batil\b|bos(?:ta|una|a) (?:duran|calisan|gorunen|yere)\w*|\bidle\b|\bunused\b|gereksiz\w*|(?:kaynak )?israf\w*(?:\s+(?:eden|yapan)\w*)?|kullanilmayan\w*|kullanilmiyor|is yapmayan\w*|bos bos\w*"),
                ("capacity", r"ne zaman (?:dol\w*|bit\w*|tuken\w*)|kac gun(?:e| sonra)? (?:dol|yet|kal)\w*|(?:kapasite|buyume|doluluk)\w* (?:tahmin|trend|egilim|ongoru)\w*|(?<!disk )(?<!ram )(?<!lama )kapasite(?:miz)?\w*(?= (?:nasil|yeter|durum)|\s*$)|capacity(?: forecast| trend)?|forecast|run(?:s|ning)? out|yeter(?:li)? mi"),
                ("summary", r"genel (?:durum|bakis|ozet)\w*|\bozet(?!le)\w*|neye dikkat\w*(?: etme\w*)?|dikkat edilmesi\w* gereken\w*|ne(?:ler)? sorun(?:lu)?\b|sorun\w* var mi|overview|summary|what needs attention|neler oluyor|her sey yolunda mi"),
                ("audit", r"(?:kim(?:ler)? )?(?:giris yap\w*|login ol\w*|oturum ac\w*)|basarisiz (?:giris|oturum|login)\w*|audit(?: log\w*)?|failed (?:log|sign)[- ]?ins?|who (?:signed|logged) in|uygulama kayit\w*")):
            m = self.find(rx)
            if m:
                self.eat(m)
                if target == "place":
                    self.force, self.r.sort, self.r.desc = "hosts" if re.search(r"host", self.f) else "clusters", "ram_free", True
                    self.s = re.sub(r"\byeni\b|\b(?:bos|kur|koy|ac)\w*", lambda x: "\x01" * len(x.group()), self.s)
                    return
                if target == "ipdup":
                    self.r.group = "ip"
                    return
                if target == "idle" and re.search(r"\b(?:" + NOUN["vlan"] + "|" + NOUN["network"] + "|" + NOUN["datastore"] + ")", self.f):
                    self.r.add("vm_count", "is", "0")
                    return
                self.force = target
                if target == "clusters" and re.search(r"olmayan|saglamayan|yok|without", self.f):
                    self.r.add("n1", "is", "no")
                if target in ("summary", "capacity"):
                    self.s = re.sub(r"\b(?:depolama|storage|ram|cpu|disk|bellek|datastore|alan|ile|bu gidisle|the|does|when|will|we|of)\w*", lambda x: "\x01" * len(x.group()), self.s)
                if target == "missing_backup":
                    self.take(r"\b(?:yede[kg]|backup)\w*")
                return

    def times(self):
        def days(m):
            n = m.group("n")
            n = _WORDNUM.get(n) or float(n.replace(",", "."))
            return max(1, round(n * next(v for k, v in _TUNIT.items() if m.group("u").startswith(k))))
        more = r"(?:\s*(?:daha\s+)?(?:eski|uzun|fazla|once|ustu|uzeri|buyuk|ustunde|uzerinde|asan|gecen)\w*(?:\s+(?:sure\w*|zaman\w*))?)"
        less = r"(?:\s*(?:daha\s+)?(?:yeni|kisa|az|genc|alti|altinda)\w*(?:\s+(?:sure\w*|zaman\w*))?)"
        for attr, rx in (("older", r"\b(?:older|more|longer|over|greater)(?:\s+than)?\s+" + TIME + r"(?:\s+(?:old|ago))?"), ("younger", r"\b(?:newer|less|younger|under|shorter)\s+than\s+" + TIME),
                         ("span", r"\b(?:son|gecen|gectigimiz|last|past|previous|within|in the last|in the past|in)\s+" + TIME + r"(?:\s+(?:icinde|boyunca)\w*)?"), ("older", r"\b(?:en az\s+)?" + TIME + more), ("younger", r"\b" + TIME + less),
                         ("during", r"\b(?:for\s+)?" + TIME + r"(?:\s+(?:boyunca|suredir|suresince))?"), ):
            m = self.find(rx)
            if m and not (attr == "during" and not (m.group("x").strip("'") in ("dir", "dur", "tir", "tur", "luk", "lik") or re.search(r"boyunca|suredir|\bfor\b", m.group()))):
                setattr(self, attr, days(m))
                self.eat(m)
        for rx, n in ((r"\bbugun\w*|\btoday\b", 1), (r"\bdun\w{0,3}\b|\byesterday\b", 2), (r"\b(?:bu|son|gecen|gectigimiz|this|last|past)\s+(?:hafta|week)\w*", 7), (r"\b(?:bu|son|gecen|gectigimiz|this|last|past)\s+(?:ay|month)(?:ki|da|dan|in|s)?\b", 30),
                      (r"\b(?:bu|son|gecen|gectigimiz|this|last|past)\s+(?:yil|sene|year)\w*", 365), (r"\bson (?:gunler|zamanlar)\w*|\byakin zamanda|\brecently|\byakinlarda", 30)):
            m = self.find(rx)
            if m:
                self.span = self.span or n
                self.eat(m)
        if self.older or self.younger or self.during:
            self.take(r"\bsure(?:dir|den|yle)\w*")

    def operating_systems(self):
        # "ESXi 7 host'lar"
        m = self.find(r"\b(?P<o>esxi?|proxmox|pve)\s+(?:surum\w*\s+|versiyon\w*\s+|version\s+)?(?P<v>\d+(?:\.\d+)*)\b(?:\s+olan\w*)?")
        if m:
            self.r.add("os", "is", ("esxi " if m.group("o").startswith("es") else "") + m.group("v"))
            self.eat(m)
            self.force = self.force or "hosts"
        def value(m):
            name = OSNAME.get(m.group("o").strip(), m.group("o").strip())
            ver = re.sub(r"\s+", " ", (m.group("v") or "").strip())
            if name == "windows" and re.match(r"20\d\d", ver):
                name = "windows server"
            return (name.replace("redhat", "red hat") + " " + ver).strip()
        one = r"(?P<o>" + OSES + r")(?:\s*(?:surum\w*|versiyon\w*|release)?\s*(?P<v>\d{1,4}(?:\.\d{1,2})?(?:\s?r2)?(?!\s*(?:gb|tb|cpu|vcpu|gun|ay\b|hafta|yil|cekirdek|tane|adet|core|%|ram|days?)))\b)?"
        got = {"is": [], "not": []}
        for _ in range(5):
            m = self.find(r"\b(?P<pre>(?:(?:not|non|except|excluding|without|other than)[\s-]+)?)" + one + r"(?P<suf>'?(?:lar|ler|li|lu|i|u|si|in|un|dan|den|a|e|larin|lerin|lari|leri)?)\b(?:\s+(?:isletim sistem\w*|os\b|kurulu\w*|yuklu\w*|tabanli\w*|kullanan\w*|calistiran\w*))?(?P<post>\s+(?:olmayan|disinda|haric|haricinde|degil)\w*)?(?:\s+olan(?:lar\w*)?\b)?")
            if not m:
                break
            more, name = [], re.sub(r"\s*[\d.].*$", "", value(m)) if m.group("v") else ""
            while name:                                                 # "windows 2012 ve 2016"
                x = re.match(r"\s*(?:,|ve|veya|ya da|and|or)\s*(\d{1,4}(?:\.\d{1,2})?(?:\s?r2)?)\b(?!\s*(?:gb|tb|v?cpu|gun|cekirdek|%))", self.s[m.end():] if not more else self.s[more[-1][1]:])
                if not x:
                    break
                more.append((name + " " + x.group(1), (more[-1][1] if more else m.end()) + x.end()))
            got["not" if m.group("pre").strip() or m.group("post") else "is"] += [v for v, _e in more]
            if more:
                self.s = self.s[:m.end()] + "\x01" * (more[-1][1] - m.end()) + self.s[more[-1][1]:]
            got["not" if m.group("pre").strip() or m.group("post") else "is"].append(value(m))
            self.eat(m)
        for op, vals in got.items():
            if vals:
                self.r.add("os", op, ",".join(dict.fromkeys(vals)))
        if len(got["is"]) > 1 and re.search(r"\bkac\b.*\bkac\b|\bm[iu]\b.*\bm[iu]\b|\bvs\b|how many.*how many|\bor\b.*\?", self.f):
            self.take(r"\bdaha (?:cok|fazla)\b|\bcogunluk\w*")
        if got["is"] or got["not"]:
            self.take(r"\b(?:isletim sistem|operating system)\w*(?:\s+olan\w*)?")

    def security(self):
        if self.take(r"(?:aktif(?: olarak)?\s+|bilinen\s+)?(?:istismar|somur)\s*(?:ed|edil)\w*(?:\s+(?:aci[kg]\w*|zafiyet\w*|cve\w*))?(?:\s+(?:olan|bulunan|var)\w*)?|(?:actively |known )?exploit\w*(?:\s+vulnerabilit\w+)?|\bkev\b(?:\s+(?:olan|listesi)\w*)?"):
            self.r.add("kev", "is", "yes")
        sev = []
        for w, rx in (("critical", r"kritik|critical"), ("high", r"yuksek|high"), ("medium", r"orta|medium"), ("low", r"dusuk|low")):
            m = self.find(r"\b(?:" + rx + r")\w{0,3}(?:\s+(?:onem\w*|seviye\w*|derece\w*|severity|risk\w*))*(?=(?:\s+(?:ve|veya|and|or)\s+[\w\x01]+)?\s*(?:cve|zafiyet|aci[kg]|guvenlik aci|vulnerab|onem|\x01))")
            if m and re.search(r"cve|zafiyet|aci[kg]|vulnerab|onem|severity", self.f):
                sev.append(w)
                self.eat(m)
        self.sev = ",".join(sev)
        m = self.find(r"\b(?:destegi|destek suresi|support|omru|end of (?:life|support)|eol|desteklenmeyen|desteksiz|unsupported|destek)\w*(?:\s+(?:isletim sistem\w*|artik))?(?:\s+(?P<w>bitmis|biten|bitti|dolmus|dolan|sona er\w*|kalmayan|olmayan|kalkan|kalkmis|bitecek|bitmek|bitiyor|yakinda|suren|devam|olan|var|uzatil\w*|ended|ending|ends|expired|extended)\w*)?(?:\s+(?P<w2>bitecek|bitiyor|biten|bitmek uzere|eden|ediyor|uzere|soon|olan)\w*)?")
        if m and (m.group("w") or re.search(r"eol|end of|desteklenmeyen|desteksiz|unsupported", m.group())):
            t = m.group() + (" yakinda" if re.search(r"yakinda", self.f) else "")
            self.r.add("support", "is", "soon" if re.search(r"bitecek|bitiyor|uzere|yakinda|ending|soon", t) else "extended" if re.search(r"uzatil|extended", t) else "supported" if re.search(r"suren|devam|\bolan\b|\bvar\b", t) and not re.search(r"olmayan", t) else "eol")
            self.eat(m)
            self.take(r"\byakinda\b|\bsoon\b")
        elif self.take(r"\beski (?:isletim sistem|os)\w*(?:li|lu)?(?:\s+(?:olan|kullanan)\w*)?|guncelligini yitir\w*"):
            self.r.add("support", "is", "eol")
        m = self.find(r"\b(?:guvenlik )?(?:zafiyet|acig|vulnerab)\w*\s+(?P<n>olmayan|yok|bulunmayan)\w*|\bwithout vulnerabilit\w+")
        if m:
            self.r.add("vuln", "is", "no")
            self.eat(m)
        else:
            m = self.find(r"\b(?:guvenlik )?(?:zafiyetli\w*|(?:zafiyet|acig|cve)\w*\s+(?:olan|bulunan|barindiran|tasiyan|var)\w*|vulnerable|(?:with|having) (?:open )?vulnerabilit\w+)")
            if m and not re.search(r"en (?:cok|fazla|az)\s*$|(?:fazla|az|\d)\s*$", self.s[:m.start()]):
                if self.sev:
                    self.r.add("vuln", "is", "yes")
                    self.r.add("severity", "is", self.sev)
                    self.sev = ""
                else:
                    self.r.add("vuln", "is", "yes")
                self.eat(m)

    def history_verbs(self):
        """Who did what, when."""
        r = self.r
        m = self.find(r"\b(?P<w>" + W + r")(?:'?n?[iu]n)?\s+(?:kullanicisinin\s+)?(?P<v>sildig|olusturdug|actig|kapattig|degistirdig|tasidig|yaptig|kurdug|baslattig)i\w*") or \
            self.find(r"\b(?P<v>deleted|created|stopped|started|changed|moved|migrated|done|made)\s+by\s+(?P<w>" + W + r")")
        if m and m.group("w") not in ("kim", "kimin", "whom", "who") and not known_word(m.group("w")):
            w = self.raw(m, "w")
            r.add("user", "is", re.sub(r"(?:'|’).*$|(?<=\w{3})n?[ıiuü]n$", "", w))
            self.eat(m, "w")
        who = self.find(r"\bkim(?:ler)?\b(?!e ait|in)|\bwho\b|\bkim tarafindan")
        verbs = (("deleted", r"sil(?:in|di|en|mis|ig|me)\w*|kaldiril\w*|yok ol\w*|delet\w+|remov\w+"), ("migrated", r"tasi(?:n(?!maz)|di|yan|mis|dig|ma)\w*|vmotion\w*|migrat\w*|migrasyon\w*|\bmoved\b|goc(?:en|tu|mus|ettir\w*)"),
                 ("resources", r"(?:kaynag|kaynak|ram|cpu|disk|bellek)[\w']*\s+(?:degis\w*|artir\w*|arttir\w*|artan\w*|azal\w*|buyut\w*|dusur\w*|yuksel\w*|guncellen\w*)|resiz\w+|resource changes?"), ("ip", r"ip[\w']*(?:\s+adres\w*)?\s+degis\w*|ip changes?"), ("console", r"konsol\w*(?:\s+(?:ac|baglan|eris)\w*)?|console\w*"),
                 ("created", r"olusturul\w*|olustur\w*|olusan\w*|yarat\w*|kurulan\w*|kuruldu|kurdu|eklenen\w*|eklendi|creat\w+|added|newly|yeni (?:acilan|gelen)\w*"), ("stopped", r"kapat(?!ilma)\w*|kapanan\w*|kapandi|durdur\w*|duran\w*|durmus|shut ?down\w*|powered off|stopped"),
                 ("started", r"baslat(?!ilma)\w*|baslayan|acil(?:an|di|mis)\w*|\bact(?:i|ig)\w*|acan\w*|yeniden basla(?!tilma)\w*|(?:reboot|restart)\w*(?! (?:edil|ol)me)|powered on|started"), ("", r"degis(?:en|ti|mis|iklik|im|tir)\w*|changes?\b|changed|history|gecmis\w*|islemler\w*|hareket\w*|olaylar\w*|ne yap\w*|modified"))
        hits = []
        for k, rx in verbs:
            m = self.find(r"\b(?:" + rx + r")")
            if m:
                hits.append((k, m))
        if not hits:
            if who:
                return                              # "bu makine kimin" and the like
            return
        kinds = [k for k, _ in hits if k]
        if any(e[1] == "name" for e in self.ents) and ("ne zaman" in self.f or kinds == ["created"] or re.search(r"\bwhen\b", self.f)) and not self.span:
            for _k, m in hits:                      # "web-07 ne zaman oluşturuldu": the profile tells it
                self.eat(m)
            self.take(r"\bne zaman\b|\bkim\w*\b|\bwhen\b|\bwho\b")
            self.take(r"\ben son\b")
            return
        # "kapanan makineler" without a time or a person is a state; "son 1 ayda kurulan" is an age
        dated = self.span or who or any(f["field"] == "user" for f in r.filters)
        if kinds == ["created"] and not who and not any(f["field"] == "user" for f in r.filters):
            self.eat(hits[0][1])
            if self.span:
                r.add("age", "lte", self.span)
                self.span = 0
            if not self.find(r"\ben (?:son|yeni|eski)|\bson \d"):
                r.sort, r.desc = "age", False
            return
        if set(kinds) <= {"stopped", "started"} and kinds and not dated:
            if re.search(r"en son", self.f):
                self.force = "changes"
            elif self.ents:
                pass
            else:
                r.add("status", "is", "stopped" if kinds[0] == "stopped" else "running")
                self.eat(hits[0][1])
                return
        self.force = "changes"
        if kinds:
            r.add("change", "is", ",".join(kinds))
        for _k, m in hits:
            self.eat(m)
        self.take(r"\bkim(?:ler)?\b(?: tarafindan)?|\bwho\b")
        self.take(r"\bne zaman\b|\ben son\b|\bwhen\b|\blatest\b")
        if self.older and not self.span:
            self.span, self.older = self.older, None

    def grouping(self):
        r = self.r
        if self.take(r"\b(?:kimin|kimde|kimlerin)\s+(?:kac|ne kadar)\w*|\bwho (?:has|owns) (?:how many|the most)"):
            r.group = "owner"
            return
        if self.take(r"\ben (?:cok|fazla) snap ?shot\w*(?:\s+olan)?|\bsnap ?shot\w* en (?:cok|fazla)(?:\s+olan)?"):
            self.force, r.group = "snapshots", "name"
            return
        if self.force == "changes" and self.take(r"\ben (?:cok|fazla)\b"):
            r.group = "user" if re.search(r"\bkim\b|\bwho\b", self.f) else "name"
            return
        nouns = {g: NOUN[g] for g in GROUPABLE}
        for g, rx in nouns.items():
            n = r"(?:" + rx + r")"
            m = self.find(r"\b" + n + SFX + r"\s+gore(?!\s*(?:sirala|diz|buyuk|kucuk|azalan|artan))(?:\s+(?:grupla|dagit|ayir|topla(?!m)|dagilim|kir)\w*)?") or self.find(r"\b" + n + SFX + r"\s+(?:bazinda\w*|bazli|basina|dagilim\w*|kirilim\w*|distribution|breakdown)") \
                or self.find(r"\b(?:her(?: bir)?)\s+" + n + SFX + r"(?:\s+(?:icin|uzerinde\w*|kac|ne kadar))?") or self.find(r"\b(?:grouped by|group by|by|per|each|for each|for every)\s+" + n + r"\w*\b")
            if m and not (g == "user" and re.search(r"\bby\s+user\s+\w", m.group())):
                r.group = g
                self.eat(m)
                self.take(r"\b(?:dagilim|grupla|dagit|kirilim|distribution)\w*")
                return
            # "windows makineler hangi cluster'larda"
            m = self.find(r"\b(?:hangi|which)\s+" + n + r"'?(?:l[ae]r)?(?:in|un)?[dt][ae]\b")
            if m and (self.f.count("kac") or self.r.filters or re.search(r"\b(?:" + STEM_VM + r")\w*", self.s[:m.start()])) and not re.search(r"\ben (?:cok|fazla|az|bos|dolu)", self.f) and not any(e[1] == "name" for e in self.ents):
                r.group = g
                self.eat(m)
                return

    def metric(self, a, b, reach=34, skip=()):
        """Metric word closest to the span a..b (a word after it is preferred on a tie)."""
        best = None
        for k, rx in METRIC.items():
            if k in skip:
                continue
            for m in re.finditer(r"\b(?:" + rx + ")", self.s):
                after = m.start() >= b
                between = self.s[b:m.start()] if after else self.s[m.end():a]
                d = len(between.strip()) + (0.5 if after else 0)
                if (not after and m.end() > a) or d > reach or re.search(r"\b(?:ve|and|veya|or)\b|,|\d", between):
                    continue
                if best is None or d < best[0]:
                    best = (d, k, m)
        return best

    def usage_near(self, m):
        return re.search(r"^\s*(?:" + USE + ")", self.s[m.end():]) or re.search(r"(?:" + USE + r")\s*$", self.s[:m.start()])

    def eat_metric(self, best):
        _d, k, m = best
        u = self.usage_near(m)
        self.eat(m)
        if u:
            a = m.end() if self.s[m.end():].lstrip().startswith(u.group().strip()) else None
            if a is not None:
                self.s = self.s[:a] + "\x01" * u.end() + self.s[a + u.end():]
            else:
                self.s = re.sub(re.escape(u.group().rstrip()) + r"(?=\s*\x01)", lambda x: "\x01" * len(x.group()), self.s, count=1)
        return k, bool(u)

    def order(self):
        """en çok / top 5 / ... göre sırala."""
        r = self.r
        m = self.find(r"\b(?P<w>[\w']+(?: [\w']+)?)\s+gore\s+(?:(?P<d>azalan|artan|buyukten|kucukten|coktan|azdan)\w*(?:\s+(?:kucuge|buyuge|sira\w*|aza|coga))?\s*)?(?:sirala\w*|diz\w*)?") or self.find(r"\b(?:(?:sort(?:ed)?|order(?:ed)?|rank(?:ed)?)\s+)?by\s+(?=(?:" + "|".join(METRIC.values()) + r"|name|age|date|most|highest))(?P<w>\w+(?: (?!in\b|on\b)\w+)?)(?:\s+(?P<d>asc|desc)\w*)?")
        if m:
            word = m.group("w")
            if not self.en and " " in word and not re.match(r"(?:bos|disk|ram|cpu|calisma|vcpu|cve|zafiyet|bellek|islemci|(?:makine|vm|sunucu) say)", word):
                word = word.split()[-1]
            best = next(((0, k, x) for k, rx in METRIC.items() for x in [re.search(r"\b(?:" + rx + ")", word)] if x), None)
            if best or re.search(r"\b(?:ad|isim|ism|name|tarih|yas|date|age)", word):
                k = best[1] if best else "name" if re.search(r"ad|is[im]|name", word) else "age"
                if k in ("cpu", "ram", "disk") and (re.search(r"\b(?:" + USE + ")", m.group()) or re.match(r"\s*(?:" + USE + ")", self.s[m.end():])):
                    k += "_usage"
                r.sort, r.desc = k, k not in ("name", "age") and (m.group("d") or "") not in ("artan", "kucukten", "azdan", "asc")
                self.eat(m)
                self.sup = True
                self.take(r"\b(?:sirala|diz|azalan|artan|buyukten|kucuge)\w*")
        self.take(r"\b(?:buyukten kucuge|coktan aza|azalan\w*)(?:\s+sira\w*)?")
        m = self.find(r"\b(?:en\s+(?P<a>cok|fazla|yuksek|buyuk|dolu|uzun|eski|yogun|kalabalik|az|dusuk|kucuk|bos|kisa|yeni|son|musait|rahat|guclu|zayif|riskli|guvensiz|tehlikeli|acikli|savunmasiz)\w*|(?P<b>most|highest|largest|biggest|fullest|longest|oldest|busiest|top|least|lowest|smallest|newest|latest|emptiest|fewest)\b)(?!\s+\d+(?:[.,]\d+)?\s*(?:gb|tb|%|v?cpu|cekirdek|core|makinesi|makinasi|sunucusu|vm'?i))(?:\s+(?P<n>\d{1,3})\b)?")
        self.sup = bool(m)
        if m:
            adj, less = m.group("a") or m.group("b"), (m.group("a") or m.group("b")) in ("az", "dusuk", "kucuk", "bos", "kisa", "yeni", "son", "zayif", "least", "lowest", "smallest", "newest", "latest", "fewest", "emptiest")
            if m.group("n"):
                r.limit = int(m.group("n"))
            whole = self.find(r"\b(?:hangi|which)\s+(?:" + NOUN["host"] + "|" + NOUN["cluster"] + "|" + NOUN["datastore"] + "|" + NOUN["owner"] + ")") is not None
            count = re.match(r"\s*(?:sanal )?(?:makine|makina|sunucu|vm|machines?|servers?)(?:'?[a-z]{0,8})?\s+(?:olan|barindiran|bulunan|calistiran|tasiyan|iceren|var|sahip|ait|on)\w*", self.s[m.end():])
            best = self.metric(m.start(), m.end(), 26, () if count or (whole and adj in ("cok", "fazla", "most")) else ("vm_count",))
            self.eat(m)
            if best:
                k, use = self.eat_metric(best)
                if k == "disk" and adj not in ("dolu", "fullest"):
                    self.take(r"\b(?:" + USE + r")")
                elif k in ("cpu", "ram", "disk") and (use or adj in ("yogun", "busiest", "dolu", "fullest") or re.search(r"\b(?:" + USE + r")", self.s) and not re.search(r"\bolan\b", self.s)):
                    k += "_usage"
                    self.take(r"\b(?:" + USE + r")")
                elif k in ("cpu", "ram", "disk") and adj == "bos" and k != "cpu":
                    k, less = k + "_free", False
                r.sort, r.desc = k, not less
            elif self.force != "changes":
                self.adj = (adj, less)
        if not r.sort and not m:                         # "çok RAM yiyen", "CPU'su çok yüksek"
            m = self.find(r"\b(?:cok|fazla|yuksek|asiri|high|heavy)\s+(?P<k>ram|cpu|disk|bellek|islemci|memory)[\w']*\s+(?:" + USE + r"|yuksek)(?:\s+olan\w*)?") or self.find(r"\b(?P<k>ram|cpu|disk|bellek|islemci)[\w']*(?:\s+(?:" + USE + r"))?\s+(?:cok|asiri|fazla|yuksek|sismis|sisen|tavan)\w*(?:\s+(?:yuksek|fazla|dolu|yogun|yap\w*))?(?:\s+olan\w*)?(?!\s*\d)")
            if m:
                k = {"bellek": "ram", "memory": "ram", "islemci": "cpu"}.get(m.group("k"), m.group("k"))
                r.sort, r.desc, self.sup = k + "_usage", True, True
                self.eat(m)
            elif self.take(r"\b(?:performans\w*(?:\s+(?:sorun|problem)\w*)?|yavas\w*|kasan\w*|slow)(?:\s+(?:olan|yasayan|calisan)\w*)?"):
                r.sort, r.desc, self.sup = "cpu_usage", True, True
        n = self.find(r"\b(?:ilk|top|first)\s+(iki|uc|dort|bes|on|yirmi|two|three)\b")
        if n:
            r.limit = _WORDNUM[n.group(1)]
            self.eat(n)
        n = self.find(r"\b(?:ilk|top|first|son|last)\s+(\d{1,3})\b(?!\s*(?:gun|ay\b|hafta|yil|saat|sene|gb|tb|%))")
        if n:
            r.limit = int(n.group(1))
            self.eat(n)
        elif self.sup or r.sort or self.force == "changes":
            n = self.find(r"\b(\d{1,3})\s+(?:tane\s+|adet\s+)?(?=" + STEM_VM + "|" + NOUN["host"] + "|" + NOUN["cluster"] + "|" + NOUN["datastore"] + "|snapshot)")
            if n:
                r.limit = int(n.group(1))
                self.eat(n, 1)

    def numbers(self):
        r = self.r
        U = r"(?:\s*(gb|gib|gigabyte|gig|tb|terabyte|tib|mb|g(?=\b)|t(?=\b)))?"
        # "26.212 hangi clusterda": part of an address (OS versions are already taken, sizes have a unit)
        m = self.find(r"(?<![\w.%])\.?(?P<v>\d{1,3}\.\d{2,3})(?![\w.]*\d)(?!\s*(?:gb|tb|mb|%|v?cpu|gun|saat|ay\b|yil))(?:'?(?:nin|nun|in|un|de|da|deki|daki|li|lu)\b)?")
        if m and all(int(x) < 256 for x in m.group("v").split(".")) and not any(f["field"] == "ip" for f in r.filters) and not re.search(r"(?:en az|en fazla|over|under|above|below|than|[<>]=?|surum\w*|versiyon\w*|version|puan\w*|skor\w*|cvss)\s*$", self.s[:m.start()]):
            r.add("ip", "is", m.group("v"))
            self.eat(m)
        ab = r"(?:'?(?:tan|ten|dan|den|in|un|nin|nun|lik|luk|si|i|u)\b)?"
        GT = r"(?:ustu\w*|uzeri\w*|fazla\w*|buyuk\w*|yuksek\w*|cok\b|asan\w*|asmis\w*|gecen\w*|gecmis\w*|yukari\w*)"
        LT = r"(?:alti\w*|az(?:\b|i\b)|kucuk\w*|dusuk\w*|asagi\w*)"
        m = self.find(r"(?P<b>\bbetween\s+)?(?P<p>%?)\s*(?<![\w.\-])(?P<v1>\d+(?:[.,]\d+)?)\s*(?P<q>%?)" + U.replace("(gb", "(?P<u1>gb") + ab + r"\s*(?:ile|ila|-|–|ve|and|to)\s*%?\s*(?P<v2>\d+(?:[.,]\d+)?)(?:\s*%)?" + U.replace("(gb", "(?P<u2>gb") + ab + r"(?P<z>(?:\s+[a-z']+){0,2}?\s+aras\w*)?")
        if m and (m.group("b") or m.group("z")):
            unit, pct = m.group("u1") or m.group("u2"), m.group("p") or m.group("q")
            a, b = m.start(), m.start("z") if m.group("z") else m.end()
            self.s = self.s[:a] + "\x01" * (b - a) + self.s[b:]
            self.take(r"\baras(?:i|inda)\w*")
            field = self.number_field(m, unit, pct, (a, b)) or ("ram" if unit else "")
            for op, v, u in (("gte", m.group("v1"), m.group("u1") or m.group("u2")), ("lte", m.group("v2"), m.group("u2") or m.group("u1"))):
                if field:
                    r.add(field, op, f"{float(v.replace(',', '.')) * (1024 if (u or '').startswith('t') else 1):g}")
        rx = (r"(?P<pre>\b(?:en az|minimum|min|asgari|at least|en fazla|en cok|maksimum|max|azami|at most|more than|greater than|bigger than|over|above|exceeding|less than|fewer than|smaller than|under|below)\s+|[<>]=?\s*)?"
              r"(?<![\w.\-:])(?P<p>%|yuzde\s+)?\s*(?P<v>\d+(?:[.,]\d+)?)(?P<q>\s*(?:%|percent|yuzde))?" + U.replace("(gb", "(?P<u>gb", 1) + r"(?P<plus>\+)?" + ab + r"(?P<post>\s*(?:ve\s+)?(?:daha\s+)?(?:" + GT + "|" + LT + r")|\s+(?:or more|and (?:above|more|over)|or less|and below))?(?![\w.]*\d)")
        for _ in range(6):
            m = self.find(rx)
            if not m:
                break
            pre, post, op = (m.group("pre") or "").strip(), (m.group("post") or "").strip(), "is"
            incl = bool(re.match(r"ve\b|or more|and (?:above|more|over)|or less|and below", post)) or bool(m.group("plus"))
            if pre:
                op = {">": "gt", ">=": "gte", "<": "lt", "<=": "lte"}.get(pre) or ("gte" if re.match(r"en az|min|asgari|at least", pre) else "lte" if re.match(r"en fazla|en cok|ma[kx]|azami|at most", pre) else "gt" if re.match(r"more|greater|bigger|over|above|exceed", pre) else "lt")
            elif m.group("plus"):
                op = "gte"
            elif post:
                up = re.search(GT + r"|or more|above|more|over", post)
                op = ("gte" if incl else "gt") if up else ("lte" if incl else "lt")
            pct = m.group("p") or m.group("q")
            unit = m.group("u")
            field = self.number_field(m, unit, pct)
            if not field:
                if not (unit or pct or op != "is"):
                    self.s = self.s[:m.start("v")] + "\x02" * (m.end("v") - m.start("v")) + self.s[m.end("v"):]     # a loose number stays unread
                    continue
                field = "ram" if unit else "vm_count"
            self.eat(m)
            v = float(m.group("v").replace(",", ".")) * (1024 if unit and unit.startswith("t") else 1 / 1024 if unit == "mb" else 1)
            r.add(field, "gte" if op == "is" and pct else op, f"{v:g}")
            self.take(r"^\x01*\s*(?:olan)\b")

    def number_field(self, m, unit, pct, at=None):
        """Which quantity does this number belong to?"""
        a, b = at or m.span()
        best = self.metric(a, b, 34, ("vm_count", "open_cves", "score") if unit or pct else ())
        if best:
            k, use = self.eat_metric(best)
            tail = re.match(r"[\s\x01]*(?:" + USE + r")", self.s[b:]) if not use else None
            if tail:
                self.s = self.s[:b] + re.sub(r"[^\x01\s]", "\x01", tail.group()) + self.s[b + tail.end():]
            if k in ("cpu", "ram", "disk") and (pct or ((use or tail) and not unit)):
                return k + "_usage"
            if k == "cpu" and unit:
                return "ram"
            return k
        near = re.search(r"\b(?:" + USE + r")", self.s)
        if pct:
            if near:
                self.eat(near)
            t = self.head(peek=True)
            return "disk_usage" if t in ("datastores", "vms") else "ram_usage"
        if unit:
            t = self.head(peek=True)
            return "disk" if t in ("datastores", "backups", "snapshots") or unit.startswith("t") else "ram"
        return ""

    def field_values(self):
        """"sahibi ali olan", "test ortamı", "vlan 120", "sahibi olmayan"."""
        r = self.r
        self.take(r"\b(?:snap ?shot)\w*\s+(?:hic\s+)?(?:olmayan|bulunmayan|yok)\w*|\bwithout (?:a |any )?snapshots?") and r.add("snapshot", "empty")
        if self.take(r"\b(?:snap ?shot)\w*\s+(?:olan|bulunan|alinan|var)\w*|\b(?:with|having) (?:a |any )?snapshots?"):
            self.force = self.force or "snapshots"
        if self.take(r"\b(?:yede[kg]|backup)\w*\s+(?:olan|bulunan|alinan)\w*|\bwith (?:a )?backups?"):
            self.force = self.force or "backups"
        for word, field in (("sahipsiz", "owner"), ("etiketsiz", "tag"), ("ipsiz", "ip"), ("notsuz", "notes"), ("agentsiz", "agent")):
            if self.take(r"\b" + word + r"\w*"):
                r.add(field, "is" if field == "agent" else "empty", "none" if field == "agent" else "")
        order = ("agent", "owner", "tag", "ip", "mac", "dns", "notes", "env", "folder", "pool", "os", "cluster", "host", "platform", "datastore", "vlan", "network", "brand", "model", "location", "serial")
        for g in order:
            n = r"(?:" + NOUN[g] + r")(?:'?[a-z]{0,10})?"
            m = self.find(r"\b" + n + r"(?:\s+(?:adres|bilgi)\w*)?\s+(?:" + NEG + r")") or self.find(r"\b(?:without|no|missing|lacking)\s+(?:an?\s+|any\s+)?(?:" + NOUN[g] + r")\w*(?:\s+address\w*)?")
            if m:
                self.eat(m)
                r.add(g, *(("is", "none") if g == "agent" else ("empty", "")))
                continue
            if g == "agent":
                if self.take(r"\b" + n + r"\s+(?:" + POS + r")"):
                    r.add("agent", "is", "running")
                continue
            m = self.find(r"\b" + n + r"\s+(?:" + POS + r")(?!\s*\w*\s*(?:mi|mu)\b)") if g in ("owner", "tag", "ip", "notes", "dns", "folder", "pool") else None
            if m and not re.search(r"\bvar\b\s*$", m.group()):
                self.eat(m)
                r.add(g, "filled")
                continue
            one = "(?P<w>" + W + "(?:" + LISTWORD + W + r"){0,3}?)"
            m = self.find(r"\b(?:" + NOUN[g] + r")(?:s?[iu]|n[iu]n|lar[iu])?(?:\s+(?:adres|no|numara|id)\w*)?\s*[:=]?\s*(?P<nt>)" + one + r"\s+(?P<o>olan|olmayan|icinde|bulunan)\w*") if g not in ("agent",) else None
            m = m or (self.find(r"\bvlan(?:\s*id)?\s*[:=]?\s*(?P<w>\d{1,4})\b(?P<o>)" + r"(?:'?(?:de|da|deki|daki|te|teki|taki|li|lu|e|a|nin|in))?") if g == "vlan" else None)
            m = m or (self.find(r"\bowned by\s+" + one + r"\b(?P<o>)") if g == "owner" else self.find(r"\b(?:tagged|with tag|with the tag)\s+(?:as\s+)?" + one + r"\b(?P<o>)") if g == "tag" else None)
            if m and not any(known_word(x) for x in self.words(m.group("w")).split(",")) and not re.fullmatch(NEG, m.group("w")):
                self.value(g, "not" if m.group("o").startswith("olma") else "is", self.raw(m, "w"))
                self.eat(m)
                continue
            # "test ortamındaki", "DB klasöründeki", "critical etiketli", "PG-10 ağındaki"
            m = self.find(r"\b" + one + r"\s+(?:" + NOUN[g] + r")(?P<c>'?[a-z]{0,12})(?P<neg>\s+(?:disinda|haric|olmayan)\w*)?(?=\W|$)")
            if m and not any(known_word(x) or x in self.used_words() for x in self.words(m.group("w")).split(",")):
                c = m.group("c").strip("'")
                plural = re.fullmatch(r"l[ae]r[iu]?", c) or (self.en and c == "s")
                if g in ("cluster", "host", "datastore", "platform", "network", "vlan") and plural:
                    self.keep_name(m)
                    continue
                self.value(g, "not" if m.group("neg") else "is", self.raw(m, "w"))
                head = not re.search(r"(?:d[ae]|t[ae]|d[ae]ki|t[ae]ki|d[ae]n|li|lu|n[iu]n|s[iu]n|in|un|n[ae])$", c) and g in ("cluster", "host", "datastore", "platform", "network", "vlan")
                self.eat(m, "w")
                if not (head and not self.find(r"\b(?:" + STEM_VM + r")")):
                    self.s = re.sub(r"(\x01\s+)((?:" + NOUN[g] + r")'?[a-z]{0,12}(?:\s+(?:disinda|haric|olmayan)\w*)?)", lambda x: x.group(1) + "\x01" * len(x.group(2)), self.s, count=1)
                continue
            if self.en:
                m = self.find(r"\b(?:in|on|from)\s+(?:the\s+)?(?:" + NOUN[g] + r")\w*\s+(?P<w>" + W + r")\b")
                if m and not known_word(m.group("w")):
                    self.value(g, "is", self.raw(m, "w"))
                    self.eat(m)
        m = self.find(r"\b(?P<w>(?:rack|kabin|dolap|kabinet)\s*[a-z]?\d+[a-z]?)\b(?:'?\s?(?:te|ta|de|da)(?:ki)?\b)?")
        if m:
            r.add("location", "is", re.sub(r"\D+(?=\d+$)", "", self.raw(m, "w")) if not self.en else self.raw(m, "w"))
            self.force = self.force or "physical"
            self.eat(m)
        # "ali'nin makineleri", "ali'ye ait", "belongs to ali"
        m = self.find(r"\b(?P<w>" + W + r")'?(?:y?[ae]|n[ae])\s+ait\b(?:\s+olan)?") or self.find(r"\b(?P<w>" + W + r")'n?[iu]n\s+(?:(?:sahip oldug|sorumlu oldug)\w*\s+)?(?=(?:[\w\x01]+\s+){0,3}(?:" + STEM_VM + r"))") or self.find(r"\bbelong(?:s|ing)? to\s+(?P<w>" + W + r")")
        if m and not known_word(m.group("w")) and not re.match(r"\d", m.group("w")):
            r.add("owner", "is", re.sub(r"(?<=\w{3})y$|['’].*$", "", self.raw(m, "w")))
            self.eat(m)

    def used_words(self):
        return ("adli", "isimli", "olan", "bu", "su", "hangi", "which", "kac")

    def keep_name(self, m):
        """"prod cluster'ları": the word narrows the listed clusters by name."""
        self.r.add("name", "is", self.words(self.raw(m, "w")))
        self.eat(m, "w")

    def value(self, g, op, text):
        v = self.words(text)
        if g == "env":
            v = ",".join(ENV.get(fold(p), p) for p in v.split(","))
        if g == "vlan":
            v = re.sub(r"(?i)^vlan", "", v)
        if g == "vlan" and re.fullmatch(r"\d+(?:,\d+)*", v):
            v = ",".join("=" + p for p in v.split(","))
        self.r.add(g, op, v)

    def states(self):
        r = self.r
        host = self.head(peek=True) in ("hosts", "physical")
        plat = "platforms" in (self.force, self.head(peek=True))
        if self.take(r"\b(?:askida|askiya alin\w*|duraklatil\w*|suspended|paused)\w*(?:\s+olan\w*)?"):
            r.add("status", "is", "suspended")
        if self.take(r"\b(?:bakim(?:da|daki|a alin\w*)|maintenance(?: mode)?)\w*(?:\s+olan\w*)?"):
            r.add("status", "is", "maintenance")
        if plat and self.take(r"\b(?:senkron\w*\s+)?(?:hata\w*|basarisiz\w*|sorunlu\w*|fail\w*|error\w*)(?:\s+(?:ver|al|ol)\w*)?"):
            r.add("status", "is", "error")
        if self.take(r"\b(?:hic\s+)?(?:kapanma(?:mis|yan)|kapatilma(?:mis|yan)|yeniden baslatilma(?:mis|yan)|(?:reboot|restart)\w* (?:edil|ol)me\w*|not (?:been )?(?:rebooted|restarted))\w*"):
            if self.during or self.older or self.span:
                r.add("uptime", "gte", self.during or self.older or self.span)
            else:
                r.sort, r.desc = "uptime", True
            self.during = self.older = None
            self.span = 0
            self.take(r"\b(?:acik|calisan)\w*")
        if self.take(r"\b(?:dolmak uzere|dolmus|dolmaya yakin|tika basa|kritik doluluk\w*|yer(?:i)? kalmayan|nearly full|almost full|running out of space)\w*(?:\s+olan\w*)?"):
            r.add("disk_usage", "gte", 85)
        off = r"\b(?:(?:kapali|calismayan|calismiyor|kapatilmis|durmus|stopped|powered[ -]?off|turned off|erisilemeyen|erisilemiyor|cevrimdisi|offline|off\b|down|unreachable|ulasilamayan|cokmus|cokuk)\w*)(?:\s+(?:olan|durumda\w*|durumdaki|vaziyette)\w*)?"
        on = r"\b(?:calisan|calisir|calisiyor|cevrimici|online|running|powered[ -]?on|ayakta|up\b|aktif)\w*(?:\s+(?:olan|durumda\w*|durumdaki)\w*)?|\bacik\b(?!\s*(?:sayi|bul|cve))(?:\s+(?:olan|kalan|durumda\w*|tutulan)\w*)?"
        a, b = self.find(off), self.find(on)
        self.take(r"\bile calisan\w*")
        if plat or self.find(r"\b(?:acik|kapali|calisiyor|calisan) (?:mi|mu)\b"):
            self.take(off), self.take(on)
            if not plat and not self.ents and not host:
                r.group = r.group or "status"
            return
        both = a and b
        if a:
            self.eat(a)
        if b:
            self.eat(b)
        if both:
            r.group = r.group or "status"
        elif a:
            r.add("status", "is", "offline" if host else "stopped")
        elif b and not (self.during or self.older) or b and re.search("calis", b.group()) and not self.older:
            r.add("status", "is", "online" if host else "running")
        if (self.during or self.older) and (a or b or self.find(r"\b(?:yeniden baslatil\w*|reboot\w*|restart\w*)")):
            self.take(r"\b(?:yeniden baslatil\w*|reboot\w*|restart\w*|been)(?:\s+olmayan)?")
            if b or not a:
                r.add("uptime", "gte" if self.during else "gt", self.during or self.older)
                self.during = self.older = None
        if self.younger and b:
            r.add("uptime", "lt", self.younger)
            self.younger = None

    def kinds(self):
        r = self.r
        if self.find(r"\b(?:lxc|konteyner|container|kapsayici)"):
            while self.take(r"\b(?:lxc|konteyner|container|kapsayici)\w*"):
                pass
            r.add("kind", "is", "lxc")
        for t, rx in (("vcenter", r"vmware|vsphere|vcenter|esx ortam"), ("proxmox", r"proxmox|pve")):
            m = self.find(r"\b(?:" + rx + r")(?P<c>'?[a-z]{0,9})(?P<neg>\s+(?:olmayan|haric|disinda)\w*)?\b")
            if m:
                rest = self.s[:m.start()] + self.s[m.end():]
                other = re.search(r"\b(?:" + "|".join(x for t2, x in HEADS if t2 != "platforms") + ")", rest) or r.filters or r.sort or r.group
                if other or not re.fullmatch(r"'?(?:l[ae]r\w*|s)?", m.group("c")):
                    self.eat(m)
                    old = next((f for f in r.filters if f["field"] == "type"), None)
                    if old:
                        old["value"] += "," + t
                    else:
                        r.add("type", "not" if m.group("neg") else "is", t)
                elif self.force == "":
                    self.eat(m)
                    self.force = "platforms"
                    r.add("type", "is", t)
        if self.take(r"\b(?:paylasimli|ortak kullanilan|shared)\w*"):
            r.add("shared", "is", "yes")
        elif self.take(r"\b(?:lokal|yerel|local)\b\w*") and self.head(peek=True) == "datastores":
            r.add("shared", "is", "no")

    def head(self, peek=False):
        """The noun that is asked for: last one without a case suffix in Turkish, first one in English."""
        found = []
        s = self.f if peek else self.s
        taken = [False] * len(s)
        for target, rx in HEADS:
            for m in re.finditer(r"\b(?:" + rx + r")(?P<c>'?[a-z]{0,14})", s):
                if any(taken[m.start():m.end()]):
                    continue
                for i in range(m.start(), m.end()):
                    taken[i] = True
                c = m.group("c").strip("'")
                loc = re.search(r"(?:[dt][ae](?:ki(?:ler|lerin)?)?|[dt][ae]n)$", c) is not None
                gen = re.search(r"(?:l[ae]r[iu]n|n[iu]n|[iu]n)$", c) is not None
                dat = re.search(r"(?:l[ae]r[ae]|y[ae])$", c) is not None or (c in ("a", "e"))
                q = re.search(r"\b(?:hangi|which)\s*$", s[:m.start()]) is not None
                found.append((m.start(), target, "q" if q else "loc" if loc else "gen" if gen else "dat" if dat else "nom", m))
        found.sort(key=lambda x: x[0])
        self.nouns = found
        if self.force and not peek:
            return self.force
        asked = [x for x in found if x[2] == "q"]
        nom = [x for x in found if x[2] == "nom"]
        named = any(e[1] == "name" for e in (self.ents or self.all_ents))
        if asked and not named and not (nom and nom[0][0] < asked[0][0] and nom[0][1] in ("vms", "backups", "snapshots")):
            return asked[0][1]
        pick = nom or [x for x in found if x[2] == "gen"] or [x for x in found if x[2] != "q"]
        if not pick:
            return ""
        return (pick[0] if self.en else pick[-1])[1]

    # ---- all together ----
    def go(self):
        r, self.adj, self.sev = self.r, None, ""
        self.name_patterns()
        self.entities()
        self.howto()
        if self.force == "help":
            r.target, r.explicit = "help", True
            return r
        m = self.find(r"\bile ayni (?P<k>host|node|cluster|datastore|vlan|ag|network|pool|klasor|sahi[bp])\w*(?:\s+(?:olan|bulunan|calisan|duran))?|\b(?:on|in) the same (?P<k2>host|cluster|datastore|vlan|network|pool|folder)\s+(?:as|with)?")
        if m and any(e[1] == "name" for e in self.ents):
            k = m.group("k") or m.group("k2")
            r.same = {"node": "host", "ag": "network", "klasor": "folder", "sahip": "owner", "sahib": "owner"}.get(k, k)
            self.eat(m)
        if any(e[1] == "host" for e in self.ents) and self.take(r"\b(?:bakima al\w*|bakima gir\w*|kapat\w*|cikar\w*)(?:rsa|rsak|rse|rsek|sak|sek|sam)\w*|\bmaintenance\b"):
            self.force = "hosts"
            self.take(r"\b(?:makine|sunucu|vm)\w*")
            self.take(r"\bsig\w*|\byet(?:er|is)\w*|\bfits?\b")
        r.follow = bool(self.take(r"\b(?:bunlar|onlar|sunlar|aralar|icler|bu (?:makine|sunucu|liste|host)l[ae]r)\w*|\b(?:of )?(?:them|those|these)\b(?: ones)?")) or bool(re.match(r"\s*(?:peki|ya |ve |and |what about)", self.f))
        self.take(r"^\s*(?:what about|and )")
        self.codes()
        self.subjects()
        self.times()
        self.operating_systems()
        self.security()
        self.history_verbs()
        self.grouping()
        self.calc()
        self.order()
        self.field_values()
        self.numbers()
        self.states()
        self.kinds()
        if self.sev:
            r.add("severity", "is", self.sev)
        self.finish()
        return r

    def calc(self):
        m = self.find(r"\b(?P<w>toplam\w*|ortalama\w*|average|avg|mean|total|sum of)\b")
        if not m or self.force not in ("", "backups", "snapshots"):
            return
        best = self.metric(m.start(), m.end(), 22, ("vm_count", "open_cves", "score"))
        if not best:
            return
        mean = bool(re.match(r"ort|av|mean", m.group("w")))
        k, use = self.eat_metric(best)
        self.eat(m)
        if k in ("cpu", "ram", "disk") and (use or self.take(r"\b(?:" + USE + r")")) and (mean or k != "disk"):
            k, mean = k + "_usage", True
        if self.r.group:
            self.r.sort, self.r.desc = k, True
        else:
            self.r.calc = ("avg" if mean else "sum", k)

    def finish(self):
        r = self.r
        target = self.head()
        countable = r.group and not self.force
        forms = {"cluster": "clusters", "host": "hosts", "datastore": "datastores", "platform": "platforms", "network": "networks", "vlan": "networks"}
        usage = self.find(r"\b(?:" + METRIC["ram_free"] + "|" + METRIC["disk_free"] + ")") or (self.find(r"\b(?:ram|cpu|disk|bellek)") and self.find(r"\b(?:" + USE + r")"))
        if countable:
            if r.group == "severity":
                target = "vulnerabilities"
            elif r.group in ("brand", "location") or (r.group == "model" and target != "hosts"):
                target = target if target in ("physical", "hosts", "platforms") else "physical"
            elif r.group in ("user", "change"):
                target = "changes"
            elif not target or target == forms.get(r.group):
                if usage and r.group in ("cluster", "host", "datastore"):       # "her host'un RAM kullanımı"
                    target, r.group = forms[r.group], ""
                else:
                    target = "vms"
        # "makinelerin sahipleri", "ali'nin kaç makinesi var"
        if any(f["field"] == "change" for f in r.filters):
            target = "changes"
        if target == "backups" and any(n[2] == "q" and n[1] == "datastores" for n in self.nouns):
            r.group = "storage"
        if target == "vms" and self.adj and self.adj[0] in ("eski", "yeni") and any(n[1] == "backups" for n in self.nouns):
            target = "backups"
        if not target and not r.filters:
            t = "datastores" if self.find(r"\b(?:" + METRIC["disk_free"] + ")") or (r.calc and r.calc[1].startswith("disk")) else "hosts" if self.find(r"\b(?:" + METRIC["ram_free"] + ")") or r.calc else ""
            if t:
                target = t
                r.calc = r.calc or ("sum", "disk_free" if t == "datastores" else "ram_free")
                if t == "datastores":
                    r.calc = (r.calc[0], r.calc[1])
            elif not (r.sort or r.group or self.ents) and re.search(r"\bdurum|\bstatus\b|sorun", self.f):
                target = "summary"
        only = {f["field"] for f in r.filters}
        r.explicit = bool(target)
        if not target:
            target = "vulnerabilities" if "severity" in only else "physical" if only & {"serial", "brand"} else ""
            kinds = [e[1] for e in self.ents]
            if not target and kinds and not only and not (r.sort or r.group):
                target = {"cluster": "clusters", "host": "hosts", "datastore": "datastores", "platform": "platforms", "network": "networks", "device": "physical"}.get(kinds[0], "vms") if "name" not in kinds else "vms"
        if target == "vulnerabilities" and (only & {"os", "status", "owner", "cluster", "vuln", "cve", "name", "env", "tag"} or any(e[1] in ("name",) for e in self.ents)) and any(n[1] == "vms" for n in self.nouns):
            target = "vms"
        if target == "vulnerabilities" and "cve" in only and re.search(r"\bhangi\b|makine|sunucu|\bvm|machine|server|which", self.f):
            target = "vms"
        if target == "hosts" and r.calc and re.search(r"dagitil|atanmis|verilmis|tahsis|allocated|assigned|makinelerin|sunucularin", self.f):
            target = "vms"
        if any(e[1] == "name" for e in self.ents) and target in ("hosts", "clusters", "datastores", "networks", "platforms") and not any(e[1] == "host" for e in self.ents):
            target = "vms"
        if target in ("vms", "") and "severity" in only:
            r.filters = [f for f in r.filters if f["field"] != "vuln"]
        one = [e for e in self.ents if e[1] == "name"]
        if one:
            # a question about a machine asks for its properties, it does not filter by them
            r.filters = [f for f in r.filters if f["field"] not in ("status", "vuln", "kev", "support", "agent", "age", "uptime")] if target != "changes" else r.filters
            if target in ("backups", "snapshots", "missing_backup") and re.search(r"\bvar m|\byok m|ne zaman|\bson\b|alin|olmayan|\bhas\b|\blast\b|when", self.f):
                target = "vms"
            if target == "vms":
                r.sort, r.group, self.adj = "", "", None
        if target in ("clusters", "hosts") and self.force and r.sort == "ram_free":
            r.filters = [{**f, "field": "ram_free", "op": "gte"} if f["field"] == "ram" else f for f in r.filters]
        if target in ("clusters", "hosts", "datastores") and not r.sort and not self.ents and self.find(r"\byer\b|\bbos\b|\bfree\b|" + METRIC["disk_free"] + "|" + METRIC["ram_free"]):
            r.sort, r.desc = "disk_free" if target == "datastores" else "ram_free", True
            if re.search(r"ne kadar|how much|\bkac\b|toplam", self.f) and not re.search(r"hangi|which", self.f):
                r.calc = r.calc or ("sum", r.sort)
        if target in ("clusters", "hosts", "datastores") and not (r.sort or r.group or r.filters or self.ents or self.adj):   # "host'ların RAM kullanımı": fullest first
            m = self.find(r"\b(?:" + USE + ")")
            if m:
                r.sort, r.desc = "disk_usage" if target == "datastores" else "cpu_usage" if self.find(r"\b(?:cpu|islemci)") else "ram_usage", True
        if target in ("vms", "") and any(f["field"] == "vm_count" and f["op"] == "is" for f in r.filters):       # "5 makine göster"
            r.limit = r.limit or int(float(next(f["value"] for f in r.filters if f["field"] == "vm_count"))) or 1
            r.filters = [f for f in r.filters if f["field"] != "vm_count"]
            target, r.explicit = "vms", True
        # superlative without a quantity
        if self.adj:
            adj, less = self.adj
            t = target or "vms"
            if adj in ("eski", "yeni", "son", "oldest", "newest", "latest"):
                r.sort, r.desc = ("date", True) if t in ("changes", "audit") else ("age", adj in ("eski", "oldest"))
            elif adj in ("dolu", "fullest", "yogun", "busiest"):
                r.sort, r.desc = {"datastores": "disk_usage", "vms": "disk_usage" if adj == "dolu" else "cpu_usage"}.get(t, "ram_usage"), True
            elif adj in ("bos", "emptiest", "musait", "rahat"):
                r.sort, r.desc = {"datastores": "disk_free", "vms": "ram_usage"}.get(t, "ram_free"), t != "vms"
            elif adj in ("uzun", "kisa", "longest"):
                r.sort, r.desc = "uptime", adj != "kisa"
                self.take(r"\b(?:sure|acik|calis|ayakta)\w*")
            elif adj in ("riskli", "guvensiz", "tehlikeli", "acikli", "savunmasiz"):
                r.sort, r.desc = "open_cves", True
            elif adj in ("kalabalik",) or (t in ("clusters", "hosts", "networks", "platforms") and adj in ("buyuk", "largest", "biggest", "kucuk", "smallest")):
                r.sort, r.desc = "vm_count", not less
            elif adj in ("cok", "fazla", "most", "az", "least", "fewest") and t == "vms" and self.find(r"\b(?:" + NOUN["owner"] + ")"):
                r.group = "owner"
            elif t in ("datastores", "snapshots", "backups"):
                r.sort, r.desc = "disk", not less
            else:
                r.sort, r.desc = "ram", not less
        if r.sort == "vm_count" and target in ("", "vms"):
            r.group, r.sort = ("owner" if self.find(r"\b(?:" + NOUN["owner"] + r"|kim\b|kimin)") else r.group or "cluster"), ""
        if r.sort == "vm_count" and r.group:
            r.sort = ""
        if target == "datastores":
            r.sort = {"ram_usage": "disk_usage", "ram_free": "disk_free"}.get(r.sort, r.sort)
            swap = {"ram": "disk", "ram_free": "disk_free", "ram_usage": "disk_usage"}
            r.filters = [{**f, "field": swap.get(f["field"], f["field"])} for f in r.filters]
        if target in ("hosts", "clusters", "physical"):
            r.filters = [{**f, "value": {"running": "online", "stopped": "offline"}.get(f["value"], f["value"])} if f["field"] == "status" else f for f in r.filters]
        # time words, by subject
        if target in ("changes", "audit", "backups", "missing_backup"):
            r.days = self.span or self.during or self.older or self.younger or (3650 if target == "changes" and (self.ents and not self.sup or r.limit or re.search(r"en son|simdiye|hic\b|ever", self.f)) else 0)
        elif target == "snapshots":
            r.days = self.older or self.during or 0
            if self.span or self.younger:
                r.add("age", "lte", self.span or self.younger)
        elif target == "capacity" or target == "summary":
            pass
        else:
            off = any(f["field"] == "status" and f["value"] in ("stopped", "offline") for f in r.filters)
            if off and (self.during or self.older) and target == "vms":
                r.notes.append(("Makinenin ne kadar süredir kapalı olduğu tutulmuyor; kapalı olanların hepsi listelendi.", "How long a machine has been off is not recorded; all stopped ones are listed."))
                self.during = self.older = None
            up = re.search(r"\b(?:acik|calis|kapanma|uptime|reboot|yeniden basla|up for|ayakta)", self.f)
            for n, op in ((self.older, "gt"), (self.younger, "lt"), (self.during, "gte"), (self.span, "lte")):
                if n:
                    r.add("uptime" if up else "age", op, n)
        if target == "missing_backup":
            r.filters = [f for f in r.filters if f["field"] not in ("age", "storage")]
        if target == "physical" and not any(f["field"] == "kind" for f in r.filters):
            k = next((k for k, rx in (("switch", r"switch"), ("storage", r"storage|depolama"), ("backup", r"yedekleme|backup"), ("server", r"fiziksel (?:sunucu|makine)|physical server")) if re.search(rx, self.f)), "")
            if k:
                r.add("kind", "is", k)
        r.target, r.ents = target, self.ents
        self.leftovers(target)

    def leftovers(self, target):
        r = self.r
        # "dns sunucuları", "backup sunucuları": a word right before "server" says which ones, even if it is also a term here
        m = self.find(r"\b(?P<w>dns|dhcp|backup|yedek|yedekleme|storage|depolama|network|ag|kernel|model|raporlama|rapor|report|log|user|kullanici|uygulama|sistem|disk|not(?:lar)?|konum|birim|ekip|teams?|yedekli|online|listener|tag|license|lisans|sync|senkron|kapasite|platform|node|agent)\s+(?=(?:" + STEM_VM + r"))")
        if m and target == "vms" and not re.search(r"\b(?:ayni|hangi|her)\s*$", self.s[:m.start()]):
            r.unread.append(self.raw(m, "w"))
            self.eat(m, "w")
        # words that ask for a property ("ip'si", "nerede", "sahibi kim") are shown as columns / profile lines
        props = r"\b(?:" + "|".join(NOUN[k] for k in ("ip", "mac", "dns", "owner", "tag", "env", "os", "kernel", "notes", "folder", "pool", "agent", "serial", "brand", "model", "location", "support", "cluster", "host", "datastore", "vlan", "network", "platform", "severity", "user")) + "|" \
            + "|".join(METRIC.values()) + r"|nerede\w*|ne zaman|destek\w*|adres\w*|numara\w*|surum\w*|versiyon\w*|version\w*|kapasite(?!p)|uptime|kac gun\w*|yas(?:i|lari)?|dolu(?:su|luk\w*)?|bos(?:u|luk\w*|ta)?|tarih(?:i|leri)?|when|sure\w*|dustu\w*|duserse|dusse|coker\w*|kapanirsa|gider\w*|kaybed\w*|fails?|goes down|olur|etkilen\w*|" \
            + USE + r"|gecmis(?:i|leri)?|son\b|marka(?:si|lari)?|donanim\w*|hardware|switch\w*|dagitil\w*|atanmis\w*|verilmis\w*|tahsis\w*|allocated|assigned|yedekleme|disk\w*|karsilastir\w*|compare|fark\w*|iyi|yuk(?:u|leri|un)?\b|oran\w*|boyut\w*|senkron\w*|sync\w*|baglanti\w*)" + ENDING
        s = self.s
        for _t, rx in HEADS:
            s = re.sub(r"\b(?:" + rx + r")" + ENDING + r"(?=\W|$)", lambda m: "\x01" * len(m.group()), s)
        s = re.sub(props + r"(?=\W|$)", lambda m: "\x01" * len(m.group()), s)
        for m in re.finditer(r"[\w\x02][\w\x02.\-/]*(?:'[a-z]+)?", s.replace("\x01", " ")):
            w = m.group().rstrip(".-/")
            raw = self.q[m.start():m.start() + len(w)]
            base = w.split("'")[0]
            if "\x02" not in w and (STOP.match(w) or STOP.match(base) or (len(w) < 2 and not w.isdigit())):
                continue
            r.unread.append(raw)


def read(question: str, ents=(), exists=None) -> Read:
    """Understand the question; a misspelt common word is corrected once.
    `exists`: is this word used in the inventory? Then it is no typo ("exchange" is not "changed")."""
    r = _Reader(question, list(ents)).go()
    if r.unread:
        q, fixed = question, []
        for w in r.unread:
            fw = fold(w).split("'")[0]
            if len(fw) < 5 or re.search(r"[\d\-_.]", fw):
                continue
            near = [v for v in difflib.get_close_matches(fw, VOCAB, n=3, cutoff=0.8) if v[0] == fw[0] and v[-1] == fw[-1] or len(fw) > 8 and v[:2] == fw[:2]]
            if near and near[0] != fw and not known_word(fw) and not (exists and exists(w)):
                q = q.replace(w, near[0], 1)
                fixed.append((w, near[0]))
        if fixed:
            again = _Reader(q, list(ents)).go()
            if len(again.unread) < len(r.unread):
                again.fixed = fixed
                return again
    return r
