"""Assistant (phase 185): short how-to answers about the application itself.

Taken from the user guide (README). The model never writes these: a topic is
picked by the words of the question. (words, page, Turkish, English)
"""
import re

TOPICS = [
    (r"nasıl.*bağlan|bağlan.*nasıl|konsol.*nasıl|how.*(connect|console)", "/vms", "Bir makineye bağlanmak",
     ["Buraya “web-01'e bağlan” ya da “10.0.0.5 sunucusuna bağlan” yazın: makine vSphere ya da Proxmox'ta seçili olarak yeni sekmede açılır.", "Konsol için “web-01 konsolunu aç” yazın.", "Host ve fiziksel sunucuda iLO / iDRAC, cluster'da yönetim arayüzü açılır.", "Proxmox konsolu için aynı tarayıcıda o Proxmox'a giriş yapılmış olmalı."],
     "Connecting to a machine", ["Write “connect to web-01” or “connect to 10.0.0.5” here: the machine opens in a new tab, selected in vSphere or Proxmox.", "For the console write “open the console of web-01”.", "For a host or physical server iLO / iDRAC opens, for a cluster its management UI.", "For a Proxmox console be signed in to that Proxmox in the same browser."]),
    (r"vcenter.*(ekle|bağla|add|connect)|(ekle|bağla|add|connect).*vcenter", "/platforms", "vCenter eklemek",
     ["vCenter'da salt-okunur bir servis hesabı açın ve Global Permissions'ta Read-only rolü verin (Propagate to children işaretli).",
      "Platformlar → Platform Ekle: tip VMware vCenter, adres https:// ve port olmadan, port 443.", "Bağlantıyı Test Et → Kaydet, sonra Senkronize Et."],
     "Adding a vCenter", ["Create a read-only service account in vCenter with the Read-only role in Global Permissions (Propagate to children on).",
      "Platforms → add a platform: type VMware vCenter, address without https:// and port, port 443.", "Test the connection, save, then sync."]),
    (r"proxmox.*(ekle|bağla|token|add|connect)|(ekle|bağla|add|connect).*proxmox", "/platforms", "Proxmox eklemek",
     ["Proxmox'ta PVEAuditor rolüyle bir kullanıcı ve --privsep 0 ile API token üretin; privsep açık kalırsa VM'ler görünmez.",
      "Platformlar → Platform Ekle: tip Proxmox VE, port 8006, kimlik doğrulama API Token.", "\"Kim yaptı\" bilgisi ve yedekler için token rolüne Sys.Syslog ve Datastore.Audit de gerekir."],
     "Adding a Proxmox", ["Create a user with the PVEAuditor role and an API token with --privsep 0; with privilege separation the VMs stay invisible.",
      "Platforms → add a platform: type Proxmox VE, port 8006, authentication API token.", "For \"who did it\" and backups the role also needs Sys.Syslog and Datastore.Audit."]),
    (r"platform.*(ekle|add)|(ekle|add).*platform", "/platforms", "Platform eklemek", ["Platformlar → Platform Ekle. Bağlantıyı Test Et ile deneyip kaydedin.", "Platform yönetimi yönetici yetkisi ister."],
     "Adding a platform", ["Platforms → add a platform. Test the connection, then save.", "Managing platforms needs the admin role."]),
    (r"kim(ler)?\b.*[ae]bilir|who can|kullanıcı.*(ekle|oluştur|aç|sil|yetki)|yetki.*(ver|değiş)|(add|create|delete).*user|parola|şifre|password|rol(ü|ler|leri)?\b|roles?\b", "/settings", "Kullanıcılar ve roller",
     ["Yönetim → Kullanıcılar: kullanıcı ekleme, parola ve rol değiştirme (yönetici).", "Görüntüleyici her ekranı görür. Operatör ayrıca not, sahip, etiket, elle IP ve fiziksel cihazları düzenler, senkron başlatır. Admin her şeyi yönetir."],
     "Users and roles", ["Administration → Users: add users, change passwords and roles (admin).", "Viewers see every page. Operators also edit notes, owner, tags, manual IP and physical devices, and start syncs. Admins manage everything."]),
    (r"sso|keycloak|openid|oidc|tek oturum|single sign|azure ad|entra", "/settings#tabSso", "Tek oturum açma", ["Yönetim → Tek Oturum Açma: OpenID Connect sağlayıcısının adresi, istemci kimliği ve grup → rol eşlemesi.",
      "Sayfadaki Redirect URI, sağlayıcıdaki izinli adreslerle birebir aynı olmalı."], "Single sign-on", ["Administration → Single Sign-On: provider address, client id and group to role mapping.", "The redirect URI shown there must match the provider's allowed list exactly."]),
    (r"bildirim|uyarı.*(kur|gönder|gelsin)|telegram|matrix|slack|teams|mattermost|notif|alert", "/settings#tabNotify", "Bildirimler", ["Yönetim → Bildirimler: Kanal Ekle (e-posta, Telegram, Matrix, Slack/Mattermost, Teams, webhook).",
      "Önerilenleri ekle hazır kuralları kurar; Önizle o an neyin geleceğini gösterir."], "Notifications", ["Administration → Notifications: add a channel (e-mail, Telegram, Matrix, Slack/Mattermost, Teams, webhook).", "Add recommended creates ready-made rules; Preview shows what would be sent now."]),
    (r"zamanlanmış|her gün.*rapor|otomatik rapor|schedul.*report|report.*schedul", "/reports", "Zamanlanmış rapor", ["Raporlar sayfasında kapsamı, biçimi ve saati seçip zamanlayın (operatör ve üstü).", "Dosyalar sunucuda data/reports klasörüne yazılır, aynı sayfadan indirilir."],
     "Scheduled reports", ["On the Reports page pick scope, format and time (operator and above).", "Files are written to data/reports on the server and can be downloaded from the same page."]),
    (r"rapor|excel|csv|pdf|dışa aktar|indir(ebil|ir|mek)|export|report", "/reports", "Rapor ve dışa aktarma", ["Raporlar: VM, host, datastore, fiziksel cihaz ya da tüm envanter; Excel, CSV veya PDF.", "Buradaki her listeyi de cevabın altındaki Excel düğmesiyle indirebilirsiniz."],
     "Reports and exports", ["Reports: VMs, hosts, datastores, physical devices or everything; Excel, CSV or PDF.", "Every list here can also be downloaded with the Excel button under the answer."]),
    (r"cluster.*(gizle|göster|görün|ad ver|takma)|gizle|(hide|show|rename).*cluster", "/vms", "Cluster gizlemek ya da ad vermek", ["Üst çubuktaki Cluster'lar düğmesi: gizleme, gösterme, cluster'sız host'lara ad verme (operatör ve üstü).", "Gizlenen cluster sayımlardan ve listelerden herkes için düşer."],
     "Hiding or naming clusters", ["The Clusters button in the top bar hides or shows clusters and names hosts without one (operator and above).", "A hidden cluster is left out of counts and lists for everybody."]),
    (r"senkron.*(aralık|süre|sıklık|kaç dak|ayar)|kaç dakikada|sync.*(interval|often|setting)|geç geliyor", "/settings", "Senkron aralığı", ["Yönetim → Senkronizasyon: tam senkron ve kullanım verisi için aralık (1-1440 dakika).", "Tümünü Yenile ya da platform kartındaki Senkronize Et hemen başlatır."],
     "Sync interval", ["Administration → Synchronization: interval of the full sync and of usage data (1-1440 minutes).", "Refresh all, or Sync now on a platform card, starts one at once."]),
    (r"senkron(ize)?.*(et|başlat|nasıl)|yenile|sync now|(start|run).*sync|refresh", "/platforms", "Senkronizasyon başlatmak", ["Üst çubukta Tümünü Yenile, ya da Platformlar'da kartın üzerindeki Senkronize Et.", "Hata varsa karttaki Loglar düğmesi tam mesajı gösterir."],
     "Starting a sync", ["Refresh all in the top bar, or Sync now on a card under Platforms.", "If it fails, Logs on the card shows the full message."]),
    (r"agent|vmware tools|guest.*(kur|install)|ip(si|ler|leri)?\b.*(boş|gelmiyor|yok|görünmüyor|missing|empty)", "/vms?q=ip:yok", "Boş IP ve agent", ["IP ve gerçek işletim sistemi adı VMware Tools ya da QEMU Guest Agent'tan gelir; kurulu ve çalışır olmalı.",
      "Proxmox'ta VM Options → QEMU Guest Agent açık olmalı ve VM yeniden başlatılmalı.", "Agent kurulamıyorsa VM detayındaki Elle IP alanına yazın."],
     "Empty IPs and the agent", ["IP and the real OS name come from VMware Tools or the QEMU guest agent, which must be installed and running.", "On Proxmox enable QEMU Guest Agent under VM Options and restart the VM.", "If no agent is possible, type the address into Manual IP in the VM details."]),
    (r"kim yaptı.*boş|kullanıcı.*(boş|görünmüyor)|(who|user).*(empty|missing)", "/history", "Değişiklikte kullanıcı boş", ["Proxmox'ta RAM/CPU/ağ değişikliğini kimin yaptığı cluster log'dan okunur; token rolüne Sys.Syslog ekleyin.", "Eski kayıtlar sonradan dolmaz."],
     "Empty user in the history", ["On Proxmox the user of a RAM/CPU/network change is read from the cluster log; add Sys.Syslog to the token's role.", "Older records are not filled in later."]),
    (r"yede[kğ].*(boş|gelmiyor|görünmüyor)|backup.*(empty|missing|not shown)", "/backups", "Yedekler görünmüyor", ["Yedekler yalnız Proxmox / PBS'ten okunur; vCenter'ın yedek API'si yoktur.", "Proxmox token'ında Datastore.Audit yetkisi gerekir. Yedekler sayfası eksik olan izni yazar."],
     "Backups are not shown", ["Backups are read from Proxmox / PBS only; vCenter has no backup API.", "The Proxmox token needs Datastore.Audit. The Backups page names the missing permission."]),
    (r"doğrulanamadı|not verified|cve.*(yükle|indir|güncelle)|zafiyet.*(veri|indir|yükle|güncelle)|vulnerab.*(data|update|import)|internet(siz|i yok)", "/settings", "Zafiyet verisi", ["Yönetim → Zafiyet Verisi: indirme, kaynak testi ve internetsiz sunucu için veri paketi yükleme.",
      "\"Doğrulanamadı\" nedenleri aynı sekmede yapılacaklarla birlikte listelenir."], "Vulnerability data", ["Administration → Vulnerability Data: download, source test, and package upload for offline servers.", "The reasons for \"Not verified\" are listed there with what to do."]),
    (r"destek.*(istisna|uzat)|uzatılmış destek|extended support|esm|ltsc", "/settings", "Uzatılmış destek tanımlamak", ["Yönetim → İşletim Sistemi Desteği → istisnalar: tek VM, etiket ya da tüm ortam için."], "Extended support", ["Administration → OS lifecycle → exceptions: for one VM, a tag or everything."]),
    (r"sütun|kolon|column", "/vms", "Sütunlar", ["Sanal Makineler → Kolonlar: görünür sütunlar ve satır yüksekliği. Sırayı başlığı sürükleyerek değiştirin."], "Columns", ["Virtual Machines → Columns: visible columns and row height. Drag a header to reorder."]),
    (r"(nasıl|how).*(ara|search|filtre|filter)|arama söz|kayıtlı arama|saved search|search syntax", "/vms", "Arama", ["Sanal Makineler'de alan:değer yazın: os:windows ram:>=16 cluster:prod -status:stopped", "Arama kutusunun yanındaki yardım bütün alanları örnekleriyle gösterir."],
     "Searching", ["On Virtual Machines type field:value, e.g. os:windows ram:>=16 cluster:prod -status:stopped", "The help next to the search box lists every field with examples."]),
    (r"(sahip|sahib|owner|not|etiket|tag).*(ekle|yaz|gir|değiştir|düzenle|ata|set|edit|add)", "/vms", "Sahip, not, etiket yazmak", ["Sanal Makineler'de makineye tıklayın, detay panelinde düzenleyin (operatör ve üstü).", "Bu bilgiler senkrondan etkilenmez."],
     "Owner, notes, tags", ["Click the machine on Virtual Machines and edit it in the details panel (operator and above).", "A sync never overwrites these."]),
    (r"fiziksel.*(ekle|klon)|cihaz.*(ekle|klon)|(add|clone).*(device|physical)", "/physical", "Fiziksel cihaz eklemek", ["Fiziksel Envanter: sunucu, depolama, SAN switch ya da yedekleme cihazı ekleyin; benzerini klonlayabilirsiniz.", "Platform host'ları oraya kendiliğinden gelir."],
     "Adding a physical device", ["Physical Inventory: add a server, storage, SAN switch or backup device, or clone a similar one.", "Platform hosts appear there by themselves."]),
    (r"dashboard|gösterge|widget|kiosk", "/", "Dashboard düzeni", ["Dashboard'u Düzenle ile kartları sürükleyin; Sıfırla varsayılana döner. Yerleşim hesabınıza kaydedilir."], "Dashboard layout", ["Use Edit Dashboard to drag cards; Reset returns to the default. The layout is saved to your account."]),
    (r"topoloji|harita|topology|map", "/topology", "Topoloji", ["Topoloji: ağlar, host'lar, VM'ler ve depolama tek haritada. Bir öğeye tıklayınca bağlantıları ve düşerse ne etkileneceği görünür."], "Topology", ["Topology: networks, hosts, VMs and storage on one map. Click anything to see its links and what fails with it."]),
    (r"(ram|cpu|disk|kaynak).*(artır|değiştir|yükselt|ekle|azalt)|(increase|change|resize).*(ram|cpu|disk)|(makine|vm).*(aç|kapat|başlat|durdur|sil)(mak|abilir|arım|)\b", "/vms", "Makinede değişiklik yapmak",
     ["Envanter salt-okunurdur, makineleri değiştirmez.", "Sanal Makineler'de adın yanındaki bağlantı simgesi makineyi vSphere ya da Proxmox arayüzünde açar; değişikliği orada yapın."],
     "Changing a machine", ["The inventory is read-only and never changes machines.", "On Virtual Machines the link icon next to the name opens the machine in vSphere or Proxmox; change it there."]),
    (r"asistan|assistant|yapay zeka|model|llm|\bai\b", "/settings#tabAssistant", "Asistan", ["Sorunuzu aramaya çevirir; sayılar ve listeler envanterden gelir. Modele envanter verisi gitmez.", "Model Yönetim → Asistan'da tanımlanır."],
     "Assistant", ["It turns your question into a search; numbers and lists come from the inventory. No inventory data is sent to the model.", "The model is set under Administration → Assistant."]),
]


def find(question: str):
    """Best topic or None; the first match wins (specific topics come first)."""
    q = question.lower().replace("i̇", "i")
    for words, url, tr, steps_tr, en, steps_en in TOPICS:
        if re.search(words, q):
            return {"url": url, "tr": (tr, steps_tr), "en": (en, steps_en)}
    return None
