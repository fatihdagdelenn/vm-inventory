<div align="center">

# 🖥️ VM Inventory — VM Envanter Yönetim Sistemi

**VMware vCenter ve Proxmox VE ortamlarınızı tek panelden izleyin**

[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110+-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](https://docs.docker.com/compose/)
[![Arayüz](https://img.shields.io/badge/Aray%C3%BCz-T%C3%BCrk%C3%A7e%20%7C%20English-blue)](#)
[![Lisans](https://img.shields.io/badge/Lisans-MIT-green)](LICENSE)

*500+ VM ve 20+ host ölçeğinde milisaniye hızında arama — tüm veriler lokal cache'den, canlı API çağrısı yok.*

[English](README.md) · **Türkçe**

<img src="docs/screenshots/dashboard.png" alt="Dashboard" width="900">

</div>

---

## 📑 İçindekiler

- [Ne İşe Yarar?](#-ne-i̇şe-yarar)
- [Ekran Görüntüleri](#-ekran-görüntüleri)
- [Özellikler](#-özellikler)
- [Mimari: Nasıl Çalışır?](#-mimari-nasıl-çalışır)
- [Gereksinimler](#-gereksinimler)
- [Kurulum (Adım Adım)](#-kurulum-adım-adım)
- [İlk Yapılandırma](#-i̇lk-yapılandırma)
- [Kullanım Kılavuzu](#-kullanım-kılavuzu)
- [Değişiklik Geçmişi: Kim, Neyi, Ne Zaman?](#-değişiklik-geçmişi-kim-neyi-ne-zaman)
- [İşletim Sistemi Desteği ve Zafiyetler](#-i̇şletim-sistemi-desteği-ve-zafiyetler)
- [Arama Söz Dizimi](#-arama-söz-dizimi)
- [Roller ve Yetkiler](#-roller-ve-yetkiler)
- [LDAP / Active Directory](#-ldap--active-directory-opsiyonel)
- [Tek oturum açma (Keycloak, Entra ID…)](#-tek-oturum-açma-openid-connect-opsiyonel)
- [Bildirimler (e-posta, Telegram, Matrix…)](#-bildirimler)
- [Asistan (yerel model ya da API)](#-asistan-opsiyonel)
- [Üretim Ortamı Notları](#-üretim-ortamı-notları)
- [Sorun Giderme](#-sorun-giderme)
- [Proje Yapısı](#-proje-yapısı)
- [SSS](#-sss)

---

## 🎯 Ne İşe Yarar?

Birden fazla **VMware vCenter** ve **Proxmox VE** ortamı işleten ekipler için merkezi envanter:

> *"10.10.10.15 IP'li makine hangi host'ta?"* — *"VLAN 100'de kaç Windows sunucu var?"* — *"Geçen hafta hangi VM'lerin RAM'i değişti?"* — *"Agent kurulu olmayan VM'ler hangileri?"* — *"Desteği bitmiş işletim sistemi çalıştıran sunucular hangileri?"* — *"Aktif istismar edilen bir CVE'ye açık VM'ler hangileri, hangi güncelleme kapatıyor?"*

Bu soruların hepsi tek arama kutusundan, saniyeden kısa sürede yanıtlanır. SSH erişimi veya misafir ajan dağıtımı **gerekmez** — yalnızca platformların resmî API'leri kullanılır.

## 📸 Ekran Görüntüleri

*Yerleşik demo envanterden (`tools/demo_data.py`) alınmıştır — tüm adlar ve adresler kurgudur. Görüntüler İngilizce arayüzdendir; arayüz Türkçe de kullanılabilir. En üstteki dashboard varsayılan yerleşimdir.*

| | |
|---|---|
| <img src="docs/screenshots/vm-list.png" alt="Sanal makineler" width="440"><br>**Sanal Makineler** — sayılı, çoklu seçimli filtre menüleri, anlık kullanım çubukları | <img src="docs/screenshots/vm-detail.png" alt="VM detayı" width="440"><br>**VM detayı** — tek VM'in tüm bilgileri; sahip / etiket / not / elle IP |
| <img src="docs/screenshots/hosts.png" alt="Host'lar" width="440"><br>**Host'lar** — host başına CPU / RAM / disk yükü, donanım modeli, uptime, VM sayısı | <img src="docs/screenshots/datastores.png" alt="Datastore'lar" width="440"><br>**Datastore'lar** — depo başına doluluk, paylaşımlı / yerel, bağlı host ve VM'ler |
| <img src="docs/screenshots/search-help.png" alt="Arama söz dizimi" width="440"><br>**Arama söz dizimi** — `alan:değer` sorguları; her örnek tıklanabilir | <img src="docs/screenshots/change-history.png" alt="Değişiklik geçmişi" width="440"><br>**Değişiklik geçmişi** — eski → yeni ve *kim yaptı*, platformun kendi kaydından |
| <img src="docs/screenshots/vulnerabilities.png" alt="Zafiyetler" width="440"><br>**Zafiyetler** — açık her CVE, önem derecesi, CISA KEV işareti ve etkilediği VM'ler | <img src="docs/screenshots/vuln-data.png" alt="Zafiyet verisi" width="440"><br>**Zafiyet verisi** — dağıtım başına kaynaklar, envanterden otomatik seçilir |
| <img src="docs/screenshots/topology.png" alt="Topoloji" width="440"><br>**Topoloji** — her cluster'ın ağları, host'ları, VM'leri ve depolaması tek haritada | <img src="docs/screenshots/topology-host.png" alt="Topoloji, host seçili" width="440"><br>**Bir host'un etkisi** — gerçek bağlantıları ve yükünü diğerlerinin alıp alamayacağı |

## ✨ Özellikler

| | |
|---|---|
| 🔍 **Google benzeri arama** | `ip:` `os:` `vlan:` `cluster:` `ram:>=16` `-tag:test` `ip:yok` … kriterler birleştirilebilir |
| 🎛️ **Gelişmiş filtre paneli** | Mevcut değerlerden (sayılarıyla) seçim, X'le kaldırılabilir filtre rozetleri, tıklanabilir tablo hücreleri |
| 🏷️ **Çoklu seçimli hızlı filtreler** | Tek satırda Cluster / Durum / Platform / OS / Eksikler / Kullanım menüleri; seçeneklerde VM sayısı, aynı menüdekiler VEYA, menüler arası VE, ⊘ veya Shift+tık hariç tutar; düğme seçimi özetler |
| 🔖 **Kayıtlı aramalar** | Sık kullanılan sorgu + sıralama hesaba kaydedilir, her cihazdan tek tıkla açılır |
| 📊 **Detaylı dashboard** | Kaynak toplamları, OS/ortam/cluster dağılımları, host CPU-RAM grafikleri, depolama, "dikkat gerektirenler" |
| 🔗 **Çoklu platform** | Sınırsız sayıda vCenter + Proxmox (QEMU VM **ve LXC konteyner**) aynı envanterde |
| 📄 **Raporlama** | Filtrelenmiş Excel / CSV / PDF; her gün otomatik üretilen zamanlanmış raporlar |
| 🕵️ **Değişiklik takibi + "kim yaptı"** | Her senkronizasyonda fark analizi: ne, ne zaman, neyden neye (eski→yeni) değişti **ve kim yaptı**. Kategorilere ayrılır (Donanım/Disk/Ağ/Güç/Göç/Yaşam Döngüsü); kaynak (platform/cluster/host/VM ID), işlem tipi ve kullanıcı gösterilir. "Kim" bilgisi platformun kendi görev/olay kaydından gelir (vCenter olayları, Proxmox görev + cluster log) |
| 🔀 **Canlı göç & yaşam döngüsü** | vMotion / Proxmox göç **hangi host'tan hangi host'a** + kullanıcı; VM oluşturma, **klonlama**, silme, şablona dönüştürme ayrı kategoride izlenir |
| 🖥️ **Konsol erişimi denetimi** *(opsiyonel)* | VM konsoluna (noVNC/SPICE/MKS) erişen kullanıcılar — Yönetim'den açılır (varsayılan kapalı), 30 dk pencereyle toplanır |
| 👁️ **Cluster göster/gizle** | Eski/test cluster'ları — standalone host'lardaki "(Cluster'sız)" VM'ler dahil — dashboard sayılarından tek anahtarla çıkarın; veri silinmez |
| ⚡ **Anlık kullanım oranları** | VM ve host CPU/RAM kullanımı + gerçek disk doluluğu (thin-provision farkındalıklı); hafif görevle ~3 dk'da bir ve her açılışta tazelenir |
| 🐧 **Tam OS sürümü** | VMware'de ayrıntılı misafir OS verisi (ör. *"Ubuntu 24.04.1 LTS"*) — vSphere 8.0 U2+ ve VMware Tools 11.2+ ile; Proxmox'ta QEMU Guest Agent ile |
| 🆔 **VM ID & çalışma süresi** | VM ID (Proxmox sayısal / VMware MoRef) ve host+VM **uptime** kolonları; host'larda CPU/RAM/Disk kullanım çubukları |
| 🖧 **Host detayı & sıralama** | Host tablosunda tüm kolonlar tıklanabilir sıralanır (metin/sayı/IP/durum); VM sayısına tıklayınca host'un VM listesi açılır, oradan VM detayı **aynı sayfada** görüntülenir |
| 🛡️ **İşletim sistemi yaşam döngüsü (EOL)** | Her VM'in OS sürümü [endoflife.date](https://endoflife.date) verisiyle eşleşir: **Destek** sütunu, `destek:eol` araması, dashboard kartı, export sütunları; uzatılmış destek abonelikleri VM, etiket veya ürün bazında girilir — [ayrıntılar](#-i̇şletim-sistemi-desteği-ve-zafiyetler) |
| 🐞 **Zafiyetler** | Linux çekirdekleri (Ubuntu, Debian, RHEL ailesi, Oracle Linux, SUSE, Photon) ve Windows (yapı + güncelleme numarası) OSV.dev, üreticilerin kendi verisi, Microsoft MSRC ve **CISA KEV** listesiyle eşleşir: **Açık CVE** sütunu, Zafiyetler sayfası, `cve:` / `kev:evet` araması, her bulguyu kapatan güncelleme veya KB; internetsiz sunucuda veri paketiyle çalışır — [ayrıntılar](#-i̇şletim-sistemi-desteği-ve-zafiyetler) |
| 🏢 **Fiziksel envanter** | Sanallaştırma dışı donanım (fiziksel sunucu, storage, SAN switch, yedekleme ünitesi) elle girilir; lokasyon / yönetim IP / iLO-BMC IP / marka / model / seri no / rol. Sanallaştırma host'ları buraya otomatik akar, elle eklenen alanlar senkronizasyonda korunur; benzer bir cihazı eklemek için cihaz ya da host **klonlanır** |
| 🔗 **Cluster arayüz bağlantıları** | Sanal Makineler sayfasında cluster adı, o cluster'ı kendi yönetim arayüzünde açar: vSphere Client'taki cluster sayfası ya da Proxmox arayüzü (`:8006`). Adres platformdan çıkarılır; operatör cluster başına kendi adresini girebilir. **VM adının** yanındaki simge o VM'i ağaçta seçili olarak açar: Proxmox'ta Donanım sekmesinde, vCenter'da Summary sayfasında |
| 💽 **Disk disk görünürlük** | Çok diskli VM'lerde her diskin boyutu ayrı listelenir; export'ta ayrı "Diskler" sayfası. *(Kullanım oranı platformlarda yalnız VM geneli verilir — disk başına değil; arayüzde böyle etiketlidir)* |
| ⏱️ **Göç-farkında uptime** | Proxmox'un uptime sayacı canlı göçte sıfırlanır (bugzilla #499). Gerçek misafir uptime'ı mümkünse QEMU ajanından okunur, değilse göç boyunca boot zamanı taşınır — gerçek yeniden başlatmada sıfırlanır |
| 🗂️ **Pool / klasör / etiket** | vCenter resource pool & klasör, Proxmox pool; platform etiketleri (vCenter REST tag / Proxmox tags) — hepsi aranır, filtrelenir ve gösterilir |
| 🧰 **Kolon seçici** | VM listesinde görünür kolonları tek menüden seçme (tercih tarayıcıda hatırlanır) |
| ✨ **Asistan** *(opsiyonel)* | Envanteri kendi cümlenizle, Türkçe ya da İngilizce sorun; *"web-01'e bağlan"* onu vSphere / Proxmox'ta açar, *"… konsolunu / ilosunu aç"* da olur. Çoğu soru modelsiz yanıtlanır; kalanı için modeli siz getirirsiniz: yerel (llama.cpp, Ollama, vLLM…) ya da bir API. Her sayı envanterden gelir |
| 🔔 **Bildirimler** | E-posta, Telegram, Matrix, Slack / Mattermost, Microsoft Teams, webhook: platform erişilemiyor, datastore doluyor, yedek yok, istismar edilen CVE, silinen VM, günlük özet… gruplanmış, hatırlatmalı, sessiz saatli, yeniden denemeli |
| 👥 **Rol bazlı yetki** | Admin / Operatör / Görüntüleyici + opsiyonel LDAP/AD girişi + OpenID Connect destekleyen herhangi bir sağlayıcıyla (Keycloak, Microsoft Entra ID, ADFS, Authentik…) **tek oturum açma**, roller sağlayıcı gruplarından |
| 🏷️ **Manuel zenginleştirme** | VM'lere not, sahip, ortam ve etiket atama; ayrıca platformdan gelen açıklama (vCenter annotation / Proxmox description) "Platform Notu" olarak gösterilir |
| 🔐 **Güvenlik** | Fernet ile şifreli kimlik bilgisi saklama, bcrypt, CSRF koruması, kayan oturum (son hareketten itibaren zaman aşımı), audit log |
| 🌐 **İki dilli arayüz** | Türkçe ve İngilizce (üst çubuktan geçiş); kod yorumları, loglar ve release notları İngilizce. CDN'siz, internetsiz çalışır |

## 🏗 Mimari: Nasıl Çalışır?

```
┌─────────────┐   zamanlanmış görevler     ┌──────────────────┐
│  vCenter(s) │◄──────(APScheduler)────────┤                  │
└─────────────┘     15 dk'da bir,          │     FastAPI      │
┌─────────────┐     pyVmomi/proxmoxer      │   + SQLAlchemy   │──► PostgreSQL
│ Proxmox(es) │◄───────────────────────────┤                  │    (lokal cache)
└─────────────┘                            └────────┬─────────┘
                                                    │  tüm aramalar lokal DB'den
                                             ┌──────▼─────────┐
                                             │  Bootstrap 5   │
                                             │  + Chart.js    │
                                             └────────────────┘
```

**Temel ilke:** Kullanıcı aramaları **asla** vCenter/Proxmox'a gitmez.

1. **Toplayıcı** — Arka plandaki zamanlayıcı her 15 dakikada (ayarlanabilir) tüm platformlara bağlanır. vCenter'da `ContainerView` ile tek seferde toplu okuma, Proxmox'ta tek `cluster/resources` çağrısı yapılır — host/VM başına ayrı istek atılmaz.
2. **Cache** — VM adı, IP, MAC, OS, CPU/RAM/disk, VLAN, cluster, güç durumu, Tools/Agent durumu… hepsi indeksli tablolara yazılır. Önceki kayıtla fark varsa **Değişiklik Geçmişi**'ne işlenir.
3. **Arayüz** — Aramalar, raporlar ve grafikler lokal veritabanından sunulur; 500+ VM'de dahi anlık yanıt verir. "Tümünü Yenile" butonu acil durumda anında senkronizasyon tetikler.

## 📋 Gereksinimler

| Bileşen | Gereksinim |
|---|---|
| Sunucu | Linux (Ubuntu 22.04+ önerilir), 2 vCPU / 2 GB RAM yeterli |
| Yazılım | Docker + Docker Compose **veya** Python 3.11+ |
| Ağ | Sunucudan vCenter'a `443/tcp`, Proxmox'a `8006/tcp` erişimi |
| vCenter | 6.7+ (8.x test edildi) — salt-okunur hesap yeterli |
| Proxmox | 7.x / 8.x / 9.x (9.2 test edildi) — API token; temel envanter için `PVEAuditor` yeterli. **"Kim yaptı" / yedek içeriği** için `Sys.Syslog` + `Datastore.Audit`, **Windows güncelleme numarası** için agent exec (aşağıda) |
| Misafirler | IP/OS detayı için: VMware Tools veya QEMU Guest Agent *(opsiyonel)* |

## 🚀 Kurulum (Adım Adım)

### Yöntem A — Docker Compose (önerilen)

**1. Projeyi indirin**

```bash
git clone https://github.com/fatihdagdelenn/vm-inventory.git
cd vm-inventory
```

**2. Ortam dosyasını oluşturun**

```bash
cp .env.example .env
```

**3. Güvenlik anahtarlarını üretin** ve `.env` içine yapıştırın:

```bash
# ENCRYPTION_KEY için (platform parolalarını şifreler):
python3 -c "import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"

# SECRET_KEY için (oturum çerezlerini imzalar):
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

`.env` dosyanız şöyle görünmeli:

```ini
SECRET_KEY=ürettiğiniz-secret-key
ENCRYPTION_KEY=ürettiğiniz-fernet-anahtarı
SYNC_INTERVAL_MINUTES=15
USAGE_SYNC_INTERVAL_MINUTES=3
SESSION_TIMEOUT_MINUTES=480
APP_TIMEZONE=Europe/Istanbul
```

> ⚠️ **ENCRYPTION_KEY'i yedekleyin!** Bu anahtar kaybedilirse kayıtlı platform parolaları/token'ları çözülemez ve yeniden girilmesi gerekir.

**4. (İsteğe bağlı) Portu değiştirin** — `docker-compose.yml` içinde:

```yaml
    ports:
      - "18443:8000"     # dış port : konteyner portu (sadece soldakini değiştirin)
```

**5. Başlatın**

```bash
docker compose up -d --build
```

İlk build 2-3 dakika sürer. Durumu izlemek için: `docker compose logs -f app`

**6. Giriş yapın** — Tarayıcıda `http://sunucu-adresi:18443` (veya seçtiğiniz port)

> 🔑 Varsayılan giriş: **admin / admin123**

### Yöntem B — Manuel Kurulum (Docker'sız)

```bash
# Python 3.11+ ve venv gerekir (sistem paketleriyle çakışmayı önler)
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt

cp .env.example .env          # anahtarları yukarıdaki gibi üretin
# Küçük kurulumlar için SQLite yeterli; .env içinde:
#   DATABASE_URL=sqlite:///./data/vminventory.db
mkdir -p data/reports

uvicorn app.main:app --host 0.0.0.0 --port 8000
```

PostgreSQL kullanacaksanız önce veritabanını hazırlayın:

```sql
CREATE USER vminv WITH PASSWORD 'guclu_parola';
CREATE DATABASE vminventory OWNER vminv;
```

ve `.env`'de: `DATABASE_URL=postgresql+psycopg2://vminv:guclu_parola@localhost:5432/vminventory`

Tablolar ilk açılışta otomatik oluşturulur, migration gerekmez.

### Sadece göz atmak mı istiyorsunuz?

Ekran görüntülerindeki kurgusal demo envanteri geçici bir SQLite dosyasına yükleyin:

```bash
DATABASE_URL=sqlite:///./data/demo.db SECRET_KEY=demo ENCRYPTION_KEY=demo python3 tools/demo_data.py
DATABASE_URL=sqlite:///./data/demo.db SECRET_KEY=demo ENCRYPTION_KEY=demo uvicorn app.main:app --port 8000
```

(Betik SQLite dışında bir veritabanına yazmayı reddeder; gerçek veritabanına dokunamaz.)

## ⚙️ İlk Yapılandırma

### Adım 1 — Admin parolasını değiştirin

**Yönetim → Kullanıcılar** sekmesinden `admin` kullanıcısını düzenleyip yeni parola verin.

### Adım 2 — vCenter ekleyin

Önce vCenter tarafında salt-okunur servis hesabı açın *(önerilen — kişisel hesap kullanmayın)*:

1. vSphere Client → **Administration → Users and Groups** → yeni kullanıcı: `svc-envanter@vsphere.local`
2. **Administration → Global Permissions** → bu kullanıcıya **Read-only** rolü verin, *"Propagate to children"* işaretli olsun

Sonra envanter arayüzünde **Platformlar → Platform Ekle**:

| Alan | Değer |
|---|---|
| Tip | VMware vCenter |
| API Adresi | `vcenter.sirket.local` veya IP — **https:// ve port olmadan** |
| Port | `443` |
| Kullanıcı / Parola | servis hesabı bilgileri |
| SSL doğrula | self-signed sertifikada **kapalı** |

**Bağlantıyı Test Et** → başarılıysa **Kaydet**.

### Adım 3 — Proxmox ekleyin

Proxmox node'unda (SSH veya web Shell) API token üretin:

```bash
pveum user add svc-envanter@pve --comment "Envanter servis hesabı"
pveum acl modify / --users svc-envanter@pve --roles PVEAuditor
pveum user token add svc-envanter@pve envanter --privsep 0
```

> ⚠️ Son komutun çıktısındaki **`value`** satırını hemen kaydedin — bir daha gösterilmez!


> ⚠️ `--privsep 0` zorunludur; verilmezse token VM'leri göremez (sadece node adları gelir).

**(Önerilen) "Kim yaptı" ve yedek içeriği için ek yetkiler.** `PVEAuditor` içinde `Sys.Audit`
ve `VM.Audit` vardır (görev kaydını ve VM'leri okur), ama **`Sys.Syslog` ve `Datastore.Audit`
yoktur** ve PVEAuditor yerleşik rol olduğundan düzenlenemez. Bunları ayrı küçük bir rolle ekleyin:

```bash
# Sys.Syslog = config (RAM/CPU/ağ) değişikliklerinin KULLANICISI cluster log'dan okunur.
# Datastore.Audit = yedek (backup) içeriği listelenir.
pveum role add EnvanterEk -privs "Sys.Syslog Datastore.Audit"
pveum acl modify / --users svc-envanter@pve --roles EnvanterEk
# Token ayrıcalık ayrımı (privsep) AÇIKSA aynı ACL'yi token'a da verin:
pveum acl modify / --tokens 'svc-envanter@pve!envanter' --roles EnvanterEk
```

> ℹ️ Bu ek yetki olmadan envanter çalışır; yalnızca Değişiklik Geçmişi'nde **config
> değişikliklerinin "Kullanıcı" sütunu boş ("—")** kalır ve yedek içerik dökümü gelmez.
> vCenter tarafında "kim yaptı" için ek bir şey gerekmez (**Read-only / System.View** yeterli).

**(Opsiyonel) Zafiyet eşleştirmesi için Windows güncelleme numarası.** QEMU agent Windows misafirin yapısını (`NT 10.0.17763`) bildirir ama Windows eşleştirmesinin ihtiyaç duyduğu güncelleme numarasını (UBR) bildirmez. Agent exec izni verilirse envanter bunu misafirde salt-okuma `cmd /c ver` komutuyla okur (her açılışta bir kez):

```bash
# PVE 9 (agent yetkileri 9.0'da bölündü):
pveum role modify EnvanterEk --privs "VM.GuestAgent.Unrestricted" --append 1
# PVE 8:
# pveum role modify EnvanterEk --privs "VM.Monitor" --append 1
```

> ⚠️ `VM.GuestAgent.Unrestricted` misafirlerde komut çalıştırmaya izin verir — Proxmox bunun için daha dar bir yetki sunmuyor. Envanter yalnızca `cmd /c ver` (Windows) ve çalışma süresi için yedek yol olarak `cat /proc/uptime` (Linux) çalıştırır. Kabul edilebilir değilse vermeyin; o Windows VM'ler gerekçesiyle **Doğrulanamadı** görünür.

Arayüzde **Platformlar → Platform Ekle**:

| Alan | Değer |
|---|---|
| Tip | Proxmox VE |
| API Adresi | herhangi bir node'un adresi (cluster verisi tek node'dan gelir) |
| Port | `8006` |
| Kimlik doğrulama | **API Token** |
| Token adı | `svc-envanter@pve!envanter` |
| Token değeri | kaydettiğiniz `value` |

### Adım 4 — İlk senkronizasyon

Platform kartındaki **"Senkronize Et"** butonuna basın. Arka planda çalışır, arayüz kilitlenmez; ortam büyüklüğüne göre 1-5 dakika sürer. Tamamlanınca Dashboard ve VM listesi dolar. Sonrası otomatiktir (15 dk'da bir).

### Adım 5 — (Önerilen) Misafir ajanlarını kontrol edin

Dashboard'daki **"Dikkat Gerektirenler"** kartından *"Agent/Tools kurulu olmayan"* listesine bakın. Bu VM'lerin IP'si ve gerçek OS adı alınamaz:

- **vCenter VM'leri** → VMware Tools / open-vm-tools kurun
- **Proxmox VM'leri** → `apt install qemu-guest-agent` + VM Options'ta *QEMU Guest Agent: Enabled* + VM'i yeniden başlatın

### Adım 6 — (Opsiyonel) Zafiyet verisi

**Yönetim → Zafiyet Verisi**: **Kaynakları test et** sunucunun hangi indirme adreslerine eriştiğini gösterir, **Şimdi indir (OSV + KEV)** envanterdeki dağıtımların verisini indirir. İnternetsiz sunucular veri paketi alır — bkz. [İşletim Sistemi Desteği ve Zafiyetler](#-i̇şletim-sistemi-desteği-ve-zafiyetler).

## 📖 Kullanım Kılavuzu

| Ekran | Ne yapılır? |
|---|---|
| **Dashboard** | Genel durum: sayılar, kaynak toplamları, grafikler (dilime tıklayınca filtreli liste açılır), son değişiklikler, platform sağlığı. Yerleşim sürükle-bırak ile değiştirilir ve hesaba kaydedilir; **Dashboard'u Düzenle → Sıfırla** hizalı varsayılan yerleşime döndürür. Cluster görünürlüğü üst çubuktaki **Cluster'lar** düğmesinden (veya cluster grafiğindeki **Yönet**'ten) yönetilir. **En Çok CPU / RAM / Disk Kullanan VM** kartlarında bar üzerine gelince VM'in IP'si ve bağlı olduğu host görünür; bara tıklayınca Sanal Makineler listesi çalışan VM'lerle, **aynı metriğe göre büyükten küçüğe sıralı** açılır ve tıklanan VM vurgulanır |
| **Sanal Makineler** | Arama + gelişmiş filtre + gruplama. CPU/RAM/disk kolonlarında anlık kullanım çubukları (sarı %75+, kırmızı %90+); ayrıca VM ID, Pool, Klasör, Tags ve Uptime kolonları. **Kolonlar** menüsünden görünür sütunları ve satır yüksekliğini (Sıkı / Rahat) seçebilirsiniz (tercih tarayıcıda saklanır). Sütun sırasını **başlığı sürükleyerek** (ya da Kolonlar menüsündeki satırı sürükleyerek) değiştirebilirsiniz; kenara yaklaşınca tablo kayar, uzaktaki sütunlar öne alınabilir; VM adı hep ilk sütundur. Her satır tek satırdır: fazla IP ve etiketler "+N" olarak katlanır (tam liste ipucunda ve detay panelinde). Satıra tıklayınca detay paneli; not/sahip/etiket buradan düzenlenir. Host/VLAN/pool/klasör hücreleri tıklanabilir filtredir; **cluster adı cluster'ın yönetim arayüzünü** yeni sekmede açar (hücrenin geri kalanı yine filtreler). Adres üst çubuktaki **Cluster'lar** penceresinde her cluster'ın yanındaki kalemle değiştirilir. **Ad** hücresinin sonundaki ↗ simgesi (ve detay panelindeki düğme) **VM'in kendisini** vSphere / Proxmox'ta açar; CPU, RAM ya da diski orada kendi hesabınızla değiştirirsiniz |
| **Host'lar** | ESXi/PVE node'ları tek tabloda: Host adı, Yönetim IP, OS/hipervizör sürümü, donanım marka/modeli, CPU modeli, çekirdek sayısı, CPU/RAM/Disk kullanım çubukları, cluster, VM sayısı, çalışma süresi (uptime) ve durum. **Tüm sütun başlıkları tıklanabilir** — metin (A-Z), sayısal, IP ve durum bazlı sıralama. **VM sayısına tıklayınca** o host'taki VM'leri (ad, IP, güç durumu, anlık CPU/RAM) listeleyen bir pencere açılır; listedeki bir VM'e tıklayınca **aynı sayfada** VM detay paneli açılır (Sanal Makineler ekranındaki panelle aynı). **Donanım marka/modeli** operatör ve üstü tarafından kalem simgesiyle elle düzeltilebilir — Proxmox tam modeli API ile bildirmez; elle girilen değer "elle" rozetiyle işaretlenir, Fiziksel Envanter'de ve export'larda da kullanılır |
| **Datastore'lar** | Depolama alanları: kapasite, doluluk, tip, bağlı host'lar, çözümlenmiş cluster'lar. Kart / tip / node / tablo görünümleri; **yerel diskleri gizle** filtresi (paylaşımlı kapasiteyi ayrı görmek için), çok-cluster'lı paylaşımlı depolarda **kapasite çakışma uyarısı**, kart üzerinde son yedek yaşı rozeti |
| **Snapshot'lar** | Tüm snapshot'lar tek listede: VM, ad, açıklama, yaş, boyut. Uzun süredir duran snapshot'ları bulmak için yaş sıralaması; gizli cluster'lar listeden düşer |
| **Yedekler** | Proxmox / PBS yedekleri: VM başına arşivler, depo, boyut, yaş. İzin veya yapılandırma eksikse **sebebini söyleyen tanılama notu** verir (sessiz boş liste yok). *vCenter'ın yedek API'si olmadığı için bu ekran yalnız Proxmox içindir* |
| **Ağlar** | Port group / bridge / SDN vnet ve host fiziksel kartları (NIC). Açılır-kapanır gruplama: Host'a göre, Cluster'a göre, VLAN'a göre veya Fiziksel Kartlar; ad/VLAN/vSwitch/subnet/MAC araması |
| **Topoloji** | Tüm altyapı tek haritada: her cluster'da üstte ağlar (VLAN), ortada host'lar ve kutucuk kutucuk VM'ler, altta paylaşımlı datastore'lar. Tıklanan öğenin gerçek bağlantıları ve düşerse neyin etkileneceği görünür; VM'ler durum, CPU, RAM, agent, işletim sistemi desteği ya da zafiyete göre renklenir; cluster başına N+1 RAM kontrolü; arama, mini harita, tam ekran; senkron bitince kendiliğinden yenilenir |
| **Fiziksel Envanter** | Sanallaştırma dışındaki donanım: fiziksel sunucu, storage, SAN switch, yedekleme ünitesi. Lokasyon, yönetim IP, iLO/BMC IP, marka, model, seri no, CPU, RAM, rol, durum. **Cihaz tipi zorunludur** ve alanlar tipe göre değişir (storage/SAN switch'te CPU/RAM sorulmaz). Sanallaştırma host'ları buraya **salt-okunur** olarak akar; onlara iLO/lokasyon/seri no/rol gibi alanları siz eklersiniz, senkronizasyon bu eklemeleri ezmez. Yanlış gelen marka/model elle düzeltilebilir. **Yönetim IP ve iLO adresleri tıklanabilir**: cihazın web arayüzü yeni sekmede açılır (Proxmox node'u `:8006`, ESXi host'u `/ui/` varsayılan); farklı port/yoldaki arayüzler için isteğe bağlı **Web arayüzü** alanı vardır. **Klonla** simgesi (⧉) formu bir cihazın ya da host'un bilgileriyle doldurur; seri no, yönetim / iLO IP ve web adresi kaynağa ait olduğu için boş kalır, geçmişte hangi cihazdan klonlandığı görünür |
| **Raporlar** | Anlık Excel/CSV/PDF (filtre destekler) + her gün belirli saatte çalışan zamanlanmış raporlar (`data/reports/` klasörüne yazılır). Kapsam seçilir: **VM / Host / Datastore / Fiziksel / Tüm Envanter**. VM export'unda tahsis **ve** kullanım kolonları (CPU/RAM/disk), Pool, Çalışma Süresi; çok diskli VM'ler için ayrı **"Diskler"** sayfası (disk başına bir satır) |
| **Geçmiş** | Envanter değişiklikleri: eklenen/silinen/klonlanan/göç eden VM'ler, alan bazında **eski→yeni** değerler, **kategori** (Donanım/Disk/Ağ/Güç/Göç/Yaşam Döngüsü), **kaynak** (platform/cluster/host/VM ID) ve **kim yaptı** (kullanıcı). Kategori ve varlık türüne göre filtrelenir. Ayrıntı için aşağıdaki "[Değişiklik Geçmişi: Kim, Neyi, Ne Zaman?](#-değişiklik-geçmişi-kim-neyi-ne-zaman)" bölümüne bakın |
| **Zafiyetler** | Açık bulgusu olan her CVE: önem / CVSS, son tarihli CISA KEV işareti, açıklama, etkilenen VM'ler (düzeltilebilir / düzeltmesiz / belirsiz). Önem, düzeltme durumu ve KEV filtreleri; Excel / CSV. `?vm=<id>` tek VM'in bulgularını listeler |
| **Platformlar** | Bağlantı yönetimi, manuel senkronizasyon, API hata logları |
| **Yönetim** *(admin)* | Kullanıcılar ve audit log; **Senkronizasyon** (tam ve kullanım senkron aralıkları 1–1440 dk, anında uygulanır; konsol erişimi takibi ve temizliği); **İşletim Sistemi Desteği** (yaşam döngüsü verisi, takip edilen ürünler, uzatılmış destek istisnaları); **Zafiyet Verisi** (indirme / yükleme, indirilecek dağıtımlar, kurum sertifikası, doğrulanamayan VM'ler ve nedenleri); **Tek Oturum Açma** (OpenID Connect sağlayıcısı, rol eşleme); **Bildirimler** (kanallar, kurallar, açık uyarılar, gönderim kaydı); **Asistan** (dil modelinin adresi, model sınaması) |

## 🕵️ Değişiklik Geçmişi: Kim, Neyi, Ne Zaman?

Her senkronizasyonda envanterin önceki haliyle farkı alınır ve **Geçmiş** ekranına işlenir.
Her satırda şunlar bulunur:

| Sütun | İçerik |
|---|---|
| **Tarih** | Değişikliğin tespit edildiği zaman |
| **Kaynak** | Platform (vCenter/Proxmox) · Cluster · Host/Node · VM ID |
| **Varlık** | VM veya host adı |
| **Kategori** | Donanım (vCPU/RAM) · Disk · Ağ · Güç · Göç · Yaşam Döngüsü · İşletim Sistemi · Konsol |
| **İşlem** | Eklendi / Güncellendi / Silindi / Göç / Erişim + ham platform işlemi (ör. `qmclone`, `VmReconfiguredEvent`) |
| **Alan / Değer** | Değişen alan ve **eski → yeni** (ör. RAM `8 GB → 16 GB`, Host `esx01 → esx02`) |
| **Kullanıcı** | İşlemi platformda yapan kişi |

İzlenen değişiklikler: **Donanım** (vCPU, RAM, OS tipi), **Disk & Depolama** (boyut, datastore),
**Ağ** (köprü/portgrup, VLAN, MAC, NIC), **Güç** (aç/kapa/askıya al/yeniden başlat),
**Yaşam Döngüsü** (oluşturma, klonlama, silme, şablon), **Göç** (canlı göç — kaynak→hedef host).

**"Kim yaptı" nereden gelir?** Uygulamanın kendi kullanıcısı değil — **platformun kendi
görev/olay kaydından**:
- **vCenter:** Olay Yöneticisi (`eventManager`) olayları — yeniden yapılandırma, göç, güç, oluşturma vb.
- **Proxmox:** node görev kayıtları (`/nodes/{node}/tasks`) + cluster log (`/cluster/log`).
  Config değişiklikleri (RAM/CPU/ağ) Proxmox'ta görev üretmediğinden kullanıcıları **yalnızca
  cluster log'dan** okunur → token rolünde **`Sys.Syslog`** gerekir (kurulum Adım 3'e bakın).

**Doğru kişi ataması:** Her alan değişimi yalnızca **uygun kategorideki** işlemle eşlenir
(ör. RAM değişimi yalnız "config" işlemiyle, güç değişimi yalnız "power" işlemiyle). Eşleşen
işlem yoksa kullanıcı boş bırakılır — **yanlış kişi yazılmaz**.

**Konsol erişimi** *(opsiyonel, varsayılan kapalı)* — Yönetim → Senkronizasyon'dan açılır.
VM konsoluna erişen kullanıcılar ayrı "Erişim" satırı olarak, 30 dk'lık pencerelerle toplanarak
yazılır. Mevcut konsol kayıtları aynı ekrandaki butonla toplu silinebilir.

> **Dürüst sınırlar:**
> - İşlemi yapanın **istemci IP / User-Agent** bilgisi vCenter olaylarında ve Proxmox görev/log
>   kayıtlarında **bulunmaz** → bu kolonlar altyapı değişikliklerinde çoğunlukla boştur.
>   (Uygulama-içi işlemler için IP/UA'lı ayrı **Audit Log** vardır — Yönetim ekranı.)
> - "Kim yaptı" düzeltmesinden **önce** kaydedilmiş eski satırlarda kullanıcı `—` kalır;
>   yalnızca yeni değişiklikler zenginleşir.
> - Yakalama gecikmesi = tam senkronizasyon aralığı kadardır (Yönetim → Senkronizasyon).

## 🛡️ İşletim Sistemi Desteği ve Zafiyetler

Her senkronizasyondan sonra envanter verisi üzerinde iki salt-okuma kontrolü çalışır: **misafir işletim sistemi hâlâ destekleniyor mu** ve **çalışan çekirdekte / Windows yapısında yayımlanmış zafiyet var mı**. Misafirlere hiçbir şey kurulmaz — platformların zaten bildirdiği sürüm bilgileri herkese açık veriyle karşılaştırılır. Bir zafiyet tarayıcısı değildir: misafirde kurulu uygulamalar (SQL Server, Exchange, nginx…) ve yapılandırma kontrol edilmez.

### İşletim sistemi desteği (EOL)

Her VM'in OS sürümü [endoflife.date](https://endoflife.date) verisiyle eşleşir (veri uygulamayla gelir; internetli sunucu haftada bir günceller). **Destek** sütunu *Destekli*, *Yakında bitiyor* (180 gün içinde, ayarlanabilir), *Uzatılmış*, *EOL* ya da *Bilinmiyor* gösterir; bitiş tarihi ve neden ipucundadır. Ücretli uzatılmış destek (Ubuntu Pro, RHEL ELS, Windows ESU…) **Yönetim → İşletim Sistemi Desteği → Uzatılmış destek istisnaları** bölümünden VM, etiket veya ürün bazında girilir. İnternetsiz sunucu: internetli herhangi bir makinede `python3 tools/refresh_lifecycle_seed.py lifecycle.json` çalıştırıp dosyayı aynı ekrandan yükleyin.

### Zafiyetler

Yalnızca işletim sistemi destekli, yakında bitecek ya da uzatılmış destekte olan VM'ler değerlendirilir; EOL sistemler *kapsam dışı*dır.

| İşletim sistemi | Veri | Envanterin ihtiyacı | Sonuç |
|---|---|---|---|
| Ubuntu | OSV.dev | çekirdek sürümü | kesin; aynı ABI'nin sonraki yüklemesi, Proxmox agent `uname -v` bildirmiyorsa *belirsiz* |
| Debian 13+ | OSV.dev | çekirdek sürümü (`6.12.107+deb13-amd64` sürümü taşır) | kesin |
| Debian 12 | OSV.dev + ABI tablosu | çekirdek sürümü (`6.1.0-40-amd64` = yalnızca ABI) | bilinen ABI'lerde kesin, diğerlerinde sınırlı / *belirsiz*; Proxmox agent `uname -v` ile kesin |
| RHEL, Rocky, AlmaLinux | OSV.dev (AlmaLinux verisi üçünü de kapsar) | çekirdek sürümü | kesin; CIQ LTS çekirdekleri değerlendirilmez (kendi geri taşımaları) |
| Oracle Linux | Oracle OVAL (linux.oracle.com) | çekirdek sürümü | kesin, UEK akışları ve RHCK ayrı ayrı |
| SUSE / openSUSE Leap | OSV.dev | çekirdek sürümü | kesin |
| Photon OS | Broadcom CVE verisi | çekirdek sürümü | kesin |
| Windows Server 2016–2025, Windows 10 / 11 | Microsoft MSRC, son 24 ay | yapı **+ güncelleme numarası** (`NT 10.0.17763.6775`) | kesin, yalnızca işletim sistemi; kurulacak KB'yi yazar |

Her CVE ayrıca **CISA KEV** (aktif istismar edilen) listesiyle karşılaştırılır. Çekirdek sürümü VMware Tools / open-vm-tools **11.2+** ya da Proxmox **QEMU guest agent**'tan gelir; Windows güncelleme numarası VMware Tools 11.2+'dan ya da Proxmox'ta exec izni verilmiş agent'tan ([Adım 3](#adım-3--proxmox-ekleyin)).

**Açık CVE sütunu**

| Hücre | Anlamı |
|---|---|
| <code>CVE-2024-1086</code> rozeti | En acil bulgu (⚠ işaretli kırmızı = CISA KEV). Tıklayınca o CVE |
| `+2 KEV` | Bu VM'deki diğer aktif istismar edilen CVE'ler |
| `+60` (mavi) | **Düzeltmesi yayımlanmış** diğer CVE'ler — tıklayınca liste. Toplam sayı (eski çekirdekte çoğu düzeltmesiz binlerce) ipucunda |
| `+4.000` (gri) | Yalnızca **düzeltmesi olmayan** CVE'ler kalmış |
| ✓ *Açık yok* | Kontrol edildi, eşleşme yok |
| ? *Doğrulanamadı* | Kontrol edilemedi — nedeni ipucunda |
| *kapsam dışı* | OS desteği bitmiş ya da bilinmiyor |

Birkaç aylık bir çekirdek kolayca binlerce CVE ile eşleşir: 2024'ten beri Linux çekirdeği neredeyse her hata düzeltmesine CVE veriyor. Bunlar binlerce ayrı iş değildir — **tek bir çekirdek güncellemesi ve yeniden başlatma, düzeltmesi olan bütün bulguları kapatır**. Önce KEV olanlardan başlayın (Zafiyetler sayfasında **Yalnızca KEV**).

**Yönetim → Zafiyet Verisi**

- **Şimdi indir (OSV + KEV)** / **Yalnız KEV** — internetli sunucu bunu her gün kendiliğinden de yapar ve **yalnızca değişenleri** indirir (OSV'nin değişiklik listesi, üretici dosyalarında `If-None-Match`; ilk seferde, 30 günde bir ya da büyük bir çekirdek güncellemesi gününde tam döküm). KEV günde iki kez denetlenir; başarısız indirmeler artan aralıklarla yeniden denenir.
- **Kaynakları test et** — sunucunun hangi indirme adreslerine eriştiği; SSL denetiminde sertifikayı kimin imzaladığı.
- **Durdur** — çalışan indirmeyi / yüklemeyi bir sonraki adımda keser. **Otomatik indir** — internetsiz sunucuda kapatın: zamanlanmış trafik ve iş olmaz.
- **İndirilecek dağıtımlar** — *Otomatik* envanterin ihtiyaç duyduğu kaynakları seçer; *Elle seç* ile işaretlenir.
- **Kurum sertifikası (SSL denetimi)** — kurumun kök sertifikası, yalnızca bu indirmeler için eklenir (doğrulama açık kalır).
- **Doğrulanamayan VM'ler - nedenleri** — kalan her neden, VM sayısı, örnekler ve yapılacaklar.

**İnternetsiz sunucular**

1. İnternetli sunucuda: **İndirilecek dağıtımlar → Elle seç**, internetsiz sunucunun dağıtımlarını (ve Windows'u) işaretleyin, **Kaydet**, **Şimdi indir**.
2. **Veri paketini indir** (gzip JSON, birkaç MB — çekirdek / Windows kayıtları, CVE açıklamaları, CISA KEV, Debian ABI tablosu). Sonraki seferlerde **Yalnızca değişenler** son paketten beri değişenleri içeren küçük bir paket verir; aradaki bir paket atlanmışsa internetsiz sunucu uyarır.
3. İnternetsiz sunucuda: **Dosya yükle**. Dosya 900 KB'lık parçalarla gider; 1 MB istek sınırı olan ters vekil sunucular sorun olmaz. Sonuç kutusu paketin içeriğini ve hâlâ verisi olmayan dağıtımları gösterir.

cisa.gov veya osv.dev kapalı ama GitHub açıksa KEV ve AlmaLinux verisi otomatik olarak GitHub'dan alınır. `.env` seçenekleri: `VULN_PROXY` (yalnızca bu indirmeler için vekil sunucu), `VULN_KEV_URLS` (kurum içi KEV aynası), `OUTBOUND_CA_BUNDLE` (yükleme yerine CA dosyası / klasörü).

> **Dürüst sınırlar:**
> - Kurulu ama açılmamış çekirdekler ve canlı yamalar dikkate alınmaz — *çalışan* çekirdek / yapı esas alınır.
> - VMware Tools'u 11.2'den eski (ya da işletim sisteminin kendi "unmanaged" paketi) olan VM'ler çekirdek bildirmez, *Doğrulanamadı* kalır.
> - Herkese açık verisi olmayanlar: Proxmox VE (`-pve`) çekirdekleri, CIQ LTS, Debian backports çekirdekleri, bulut / OEM çekirdekleri, Flatcar, cihazlar (appliance).
> - SUSE kayıt biçimi henüz gerçek bir indirmeyle doğrulanmadı; ilk indirmeden sonra "tanınmayan kayıtlar" notuna bakın.
> - Windows: yalnızca işletim sistemi, son 24 ay; bu pencereden önce yamalanmış VM'de gerçek sayının daha fazla olabileceği uyarısı çıkar.

## 🔍 Arama Söz Dizimi

| Sözdizimi | Örnek | Açıklama |
|---|---|---|
| serbest metin | `web01` | Ad, VM ID, IP (elle girilen dahil), MAC, OS, cluster, VLAN, ağ, pool, klasör, sahip, notlar, platform notu ve platform etiketlerinde arar (etiket ve host için `tag:` / `host:`) |
| `name:` / `vm:` | `name:web` | VM adı |
| `vmid:` / `id:` | `vmid:100` | VM ID (Proxmox sayısal / VMware MoRef) |
| `ip:` | `ip:10.10.10.` | IP'ye göre (kısmi eşleşir); elle girilen IP'leri de bulur |
| `manuelip:` | `manuelip:var` `-manuelip:var` | Elle IP girilmiş VM'ler (agent IP bildirmiyor) |
| `mac:` / `vlan:` / `network:` | `vlan:100` | MAC, VLAN (kısmi: `vlan:10` 100'ü de bulur), bağlı ağ/portgroup/köprü |
| `os:` | `os:linux` | OS adı; `linux`/`windows` tüm dağıtım ve sürümleri bulur |
| `destek:` / `support:` | `destek:eol` `destek:yakinda,bilinmiyor` | OS desteği: `eol`, `yakinda`, `uzatilmis`, `destekli`, `bilinmiyor` (EN: `soon`, `extended`, `supported`, `unknown`) |
| `cve:` | `cve:CVE-2024-1086` `cve:2026-` `cve:yok` | Bu CVE için açık bulgusu olan VM'ler (parça = içerir) |
| `kev:` | `kev:evet` | CISA KEV (aktif istismar edilen) bir CVE'den etkilenenler |
| `zafiyet:` / `vuln:` | `zafiyet:var` `zafiyet:belirsiz,duzeltmesiz` | Zafiyet durumu: `var`, `yok`, `belirsiz`, `duzeltmesiz`, `bilinmiyor`, `kapsamdisi` |
| `acikcve:` | `acikcve:>10` | Düzeltmesi yayımlanmış açık CVE sayısı |
| `kernel:` / `cekirdek:` | `kernel:5.14` `kernel:NT` | Çekirdek (kısmi): Linux / FreeBSD kernel sürümü, Windows NT sürümü (`NT 10.0.20348.2582`). VMware Tools 11.2+ veya QEMU agent gerekir; yoksa boş |
| `osfam:` | `osfam:windows,linux` `osfam:redhat` | OS ailesi (dashboard pastasıyla aynı): `windows` `linux` `ubuntu` `debian` `redhat` `suse` `otherlinux` `bsd` `vmware` `macos` `other` |
| `status:` | `status:running,stopped` | running / stopped / suspended (TR: `çalışan`, `kapalı`, `askıda`) |
| `tools:` / `agent:` | `tools:yok` `tools:pasif` | `running` = çalışıyor; `pasif` = kurulu ama çalışmıyor (VMware); `yok` = kurulu değil veya çalışmıyor |
| `host:` / `node:` | `host:esx01` | Bağlı ESXi host / Proxmox node |
| `cluster:` / `datastore:` | `cluster:"Ankara Prod"` `cluster:=Lab` | Boşluklu değerler tırnaklanır; `=` ile başlayan değer tam eşleşir (`cluster:=Lab`, Lab2'yi bulmaz); yalnız `=` boş değer demektir (`cluster:=` cluster'sız VM'ler, `cluster:=,=Lab` ikisi birden). Sorguda `cluster:` varsa gizli cluster'lar da aranır |
| `pool:` / `havuz:` | `pool:Prod` | Resource pool (vCenter) / pool (Proxmox) |
| `folder:` / `klasor:` | `folder:Web` | VM klasörü (vCenter); Proxmox'ta yok |
| `platform:` / `type:` / `location:` | `type:proxmox` | Platform adı / tipi (`vcenter`, `proxmox`) / lokasyonu |
| `env:` / `owner:` / `tag:` / `notes:` | `tag:kritik` | Manuel alanlar (ortam, sahip, etiket, not) |
| `aciklama:` / `desc:` | `aciklama:bakım` | Platform notu (vCenter annotation / Proxmox description) |
| `ptag:` / `petiket:` | `ptag:kritik` | Platform etiketleri (vCenter REST tag / Proxmox tags) |
| **Sayısal** | `ram:>=16` `cpu:>4` `disk:<100` | `> >= < <= =`; RAM/disk GB. İşaretsiz sayı tam eşitlik |
| **Anlık kullanım %** | `cpuuse:>=80` `ramuse:>90` `diskuse:>=85` | Son ölçüm; ölçümü olmayan (kapalı / agent'sız disk) VM eşleşmez |
| **Dışlama** | `-osfam:windows` | Önüne `-` (veya `!`) koyulan dışlanır |
| **VEYA** | `status:running,stopped` | Aynı alanda virgülle çoklu değer (sayısal ve `yok` değerlerinde değil) |
| **Boş / dolu** | `owner:yok` · `-owner:yok` | Alanı boş olanlar / dolu olanlar (`ip:yok`: ne platform ne elle IP var) |

Birleştirme örneği: `type:proxmox status:running osfam:linux ram:>=16 -tag:test`

Arama kutusundaki **?** butonu bu bilgileri arayüzde, **tıklanınca uygulanan örneklerle** gösterir. **Hızlı filtre menüleri** aynı sözdizimini üretir: aynı menüdeki seçimler tek token'da virgülle birleşir (VEYA), ⊘ / Shift+tık `-` ile hariç tutar. Kolonlar ve dışa aktarma tablonun başlığındadır. **Yer imi** simgesi aramayı (sıralamasıyla) hesaba kaydeder. `/` tuşu arama kutusuna odaklanır. Sorgu adres çubuğuna yansır — linki kopyalayıp paylaşabilirsiniz. Varsayılan dışı sıralama da linke girer (`&sort=…&order=desc`); sütun başlığı olmayan kullanım sıralamaları (`cpu_usage`, `ram_usage`, `disk_usage`) bir **Sıralama** rozetiyle görünür, X ile kaldırılır.

## 👥 Roller ve Yetkiler

| Rol | Yetkiler |
|---|---|
| **Görüntüleyici** | Tüm ekranları ve raporları görüntüleme |
| **Operatör** | + Not/sahip/etiket/elle IP düzenleme, cluster görünürlüğü / takma adı / arayüz adresi, fiziksel cihazlar, manuel senkronizasyon, zamanlanmış rapor |
| **Admin** | + Platform yönetimi, kullanıcı yönetimi, audit log, tek oturum açma, bildirimler, asistan |

## 🔗 LDAP / Active Directory (opsiyonel)

`.env` dosyasına:

```ini
LDAP_ENABLED=true
LDAP_SERVER=ldap://dc01.sirket.local
LDAP_USER_DN_TEMPLATE={username}@sirket.local
LDAP_DEFAULT_ROLE=viewer
```

LDAP kullanıcıları ilk girişte otomatik oluşturulur (varsayılan rol: viewer); rolleri Yönetim ekranından yükseltilir. Lokal `admin` hesabı LDAP'tan bağımsız çalışmaya devam eder.

## 🔐 Tek oturum açma (OpenID Connect, opsiyonel)

**Yönetim → Tek Oturum Açma.** OpenID Connect discovery belgesi yayınlayan her sağlayıcıyla çalışır: Keycloak, Microsoft Entra ID, ADFS, Authentik, Okta… `.env`'e bir şey eklenmez, ek paket gerekmez.

1. Sağlayıcıda bir istemci oluşturun (Keycloak: *Clients → Create client*, tip OpenID Connect, **Client authentication** açık, yalnızca **Standard flow**).
2. Ayar sayfasındaki **Redirect URI**'yi (`https://<envanter adresi>/auth/sso/callback`) istemcinin *Valid redirect URIs* alanına kopyalayın. Kullanıcıların envanteri açtığı adresle aynı olmalı — reverse proxy arkasındaysa dışarıdaki adres.
3. **Issuer URL** (Keycloak: `https://<sunucu>/realms/<realm>`), **Client ID** ve **Client secret**'ı girin, **Test et**'e basın (discovery belgesini ve imza anahtarlarını okur), açıp kaydedin.
4. *(Roller)* Grup üyeliğini bir claim'de gönderin (Keycloak: istemci scope'una *Group Membership* mapper'ı, claim adı `groups`, *Full group path* kapalı) ve Admin / Operatör / Görüntüleyici gruplarını yazın. Rol bundan sonra **her girişte** gruplara göre belirlenir (en yüksek eşleşen). "Eşleşmeyen" diğerlerine ne olacağını belirler: görüntüleyici olarak gir (varsayılan) ya da giriş verme. Keycloak realm / client rolleri de olur: claim'i `realm_access.roles` ya da `resource_access.<client>.roles` yapın.

Nasıl çalışır: PKCE'li authorization code akışı; `state` ve `nonce` kısa ömürlü imzalı bir çerezde; ID token'ın imzası (sağlayıcının JWKS'i), issuer, audience, süre ve nonce doğrulanır; ID token'da olmayan gruplar userinfo'dan okunur. Client secret platform parolaları gibi şifreli saklanır.

- Giriş sayfasında SSO düğmesi yerel formun üstünde çıkar (isteğe bağlı yerel form katlanır). **Yerel hesaplar çalışmaya devam eder**; SSO ayarı bozulsa da admin dışarıda kalmaz.
- SSO kullanıcıları ilk girişte, sağlayıcıdan gelen ad ve e-postayla oluşur (kullanıcı listesinde kaynak **SSO**). Yerel / LDAP hesabı olarak zaten var olan bir kullanıcı adı, *Aynı adlı yerel hesaba SSO ile girişe izin ver* açık değilse **reddedilir** — yoksa sağlayıcıdaki `admin` adlı biri yerel admin hesabını alabilirdi.
- *Çıkışta sağlayıcıdaki oturumu da kapat* tarayıcıyı sağlayıcının çıkış adresine gönderir; istemcinin *Valid post logout redirect URIs* alanına `https://<envanter adresi>/login` ekleyin.
- Sağlayıcının sertifikası şirket CA'sıyla imzalıysa o CA'yı **Zafiyet Verisi → Şirket sertifikası**'ndan yükleyin; SSO aynı güven listesini kullanır.
- Reddedilen girişte giriş sayfası kısa bir neden gösterir; ayrıntı (grup yok, audience yanlış, istek süresi doldu…) **Audit Log**'da `login_failed` olarak durur.

## 🔔 Bildirimler

**Yönetim → Bildirimler.** Kanal ekleyin (kaydederken test edilir), **Önerilenleri ekle**'ye basın, bitti.

| Kanal | Gerekenler |
|---|---|
| **E-posta** | SMTP sunucusu, port, güvenlik (STARTTLS / TLS / yok), gönderen, alıcılar; sunucu istiyorsa kullanıcı ve parola |
| **Telegram** | `@BotFather`'dan alınan token ve sohbet kimliği (botu gruba ekleyin; grup kimlikleri `-` ile başlar); konulu gruplarda konu kimliği |
| **Matrix** | Homeserver adresi, ayrı bir hesabın access token'ı, oda kimliği (`!…`) ya da takma adı (`#…`). Hesabı odaya davet edin; daveti uygulama kabul eder |
| **Slack / Mattermost / Rocket.Chat** | *Incoming webhook* adresi |
| **Microsoft Teams** | Webhook isteği gelince kanala yazan bir **Workflows** akışının adresi |
| **Webhook** | JSON POST kabul eden herhangi bir adres; isteğe bağlı bearer token ve imza anahtarı (`X-VMI-Signature`, HMAC-SHA256) |

- **Kural** = ne oldu + eşik + nereye. *Yalnızca şu cluster'lar* ve *Hariç tutulan adlar* (`test-*`) daraltır; **Önizle** şu an uyanları listeler. Envanterde gizlenen cluster'lar, kural adını vermedikçe atlanır.
- Süren bir durum bir kez, sonra hatırlatma aralığında bildirilir; istenirse bitince de haber verilir. Çok sayıda nesne tek mesajda toplanır.
- **Sessiz saatler** kritik dışındaki mesajları aralık bitene kadar bekletir. **Sustur** bakım sırasında mesajları durdurur.
- **Uygulama adresi** mesajlardaki linkler içindir: kullanıcıların açtığı adresi yazın.
- Gönderilemeyen mesaj yaklaşık 10 saat boyunca yeniden denenir; nedeni **Gönderim kaydı**'nda yazar.
- Kontroller dakikada bir, senkronize edilmiş veri üzerinde çalışır; sorun olduğu anda değil, sonraki senkrondan sonra bildirilir. İzleme (monitoring) sisteminin yerine geçmez.
- **Kapalı ağ:** e-posta ve iç ağdaki Matrix / Mattermost olduğu gibi çalışır; Telegram, Slack ve Teams internete çıkan bir **proxy** ister (kanalda alanı var). Sunucu sertifikası şirket CA'sıyla imzalıysa CA'yı **Zafiyet Verisi → Şirket sertifikası**'ndan yükleyin.

## ✨ Asistan (opsiyonel)

Envanteri kendi cümlenizle, Türkçe ya da İngilizce sorun. **Asistan** sayfası ve her sayfadaki **Sor** düğmesi (Ctrl+K), **Yönetim → Asistan** açılınca görünür.

<img src="docs/screenshots/assistant.png" alt="Asistan" width="900">

| Konu | Örnek |
|---|---|
| Makineler | *16 GB üstü çalışan windows makineler*, *adında web geçen sunucular*, *sahibe göre toplam RAM* |
| Tek bir şey | *web-01*, *10.0.0.5* ya da yalnız adresin sonu: *0.115 hangi clusterda* |
| Nerede, kimin | *web-01 hangi platformda*, *kafka hangi hostta*, *10.0.0.5 kimin* |
| Evet / hayır | *web-01 çalışıyor mu*, *web-01 proxmoxta mı* |
| Host, cluster, depolama | *en çok RAM kullanan hostlar*, *esx-02 düşerse ne olur*, *depolama ne zaman dolar* |
| Kim ne yaptı | *geçen hafta kim makine sildi*, *bu ay oluşturulan makineler* |
| Risk | *kritik zafiyetler*, *yedeği alınmayan makineler*, *desteği bitmiş sistemler* |
| Uygulamanın kendisi | *vCenter nasıl eklerim* |

Snapshot'lar, ağlar, fiziksel cihazlar, platformlar ve senkronlar, boşta duran makineler, genel özet ve audit log (admin) da aynı şekilde sorulur. Devam sorusu önceki cevabın üstüne kurulur: *bunlardan kapalı olanlar*.

### "… bağlan"

*10.0.0.5 sunucusuna bağlan* ya da *web-01'e bağlan* yazın, doğru sayfa yeni sekmede açılır:

| Söylediğiniz | Açılan |
|---|---|
| Sanal makine | Makine **vSphere ya da Proxmox'ta seçili** açılır (Proxmox'ta donanım sekmesiyle). Yanındaki düğme konsolu açar |
| *web-01 konsolunu aç* | vSphere web konsolu ya da Proxmox noVNC |
| *web-01 / esx-01 ayarlarını aç* | Makine ya da host, vSphere veya Proxmox'ta seçili |
| Hypervisor host ya da fiziksel sunucu | Fiziksel Envanter'de adresi varsa **iLO / iDRAC**, yoksa kendi web arayüzü |
| Cluster ya da platform | Yönetim arayüzü (**Cluster'lar** penceresinde girilen adres önceliklidir) |
| *web-01'in clusterına*, *web-01'in hostuna* | Makinenin bulunduğu cluster ya da host |
| *… ilosunu / arayüzünü aç* | Tam olarak o |

- vSphere, Proxmox ve iLO kendi girişini ister; asistan parola iletmez. Proxmox konsolu için aynı tarayıcıda o Proxmox'a önceden giriş yapmış olun.
- Birden fazla sonuç varsa ya da adı düzeltmek zorunda kaldıysa düğmeleri gösterir, kendiliğinden bir şey açmaz.
- Tarayıcı yeni sekmeyi engellerse düğmeye basın ya da bu site için açılır pencerelere izin verin.
- Sayfa açar; SSH ya da RDP oturumu açmaz.

### Cevapla çalışmak

- Anladığı koşullar etiket olarak görünür; birini kaldırınca cevap hemen değişir.
- Tabloyu sıralayın, bir çubuğa tıklayıp kayıtlarını açın, listeyi Excel olarak indirin ya da kendi sayfasında açın.
- Bir adın başını yazıp Tab ile tamamlayın.
- Sohbetler hesabınızda saklanır (son 40, yalnız soru ve koşullar) ve her zaman güncel veriyi gösterir.
- Kullanamadığı sözcüğü cevapta yazar. Envanterde olanı bilir, makinenin içinde hangi yazılımın çalıştığını bilmez: "exchange" bir adda, etikette, klasörde, sahipte ya da notta geçmelidir.
- Asistan yalnız okur, hiçbir şeyi değiştirmez.

### Model ne işe yarıyor

Soruyu önce uygulama okur ve çoğunu modele hiç sormadan, anında yanıtlar. Modele yalnız açıkta kalan sözcükler olduğunda sorulur ve model yalnız o sözcükler için filtre önerir; arama ve bütün sayılar envanterden gelir. Cevabın yanında bir süre varsa (*3,2 sn*) modele sorulmuştur.

Modele gidenler: yazdığınız soru, içindeki hangi sözcüklerin ad olduğu ve önceki iki turun soruları ile filtreleri; sizin yazmadığınız adların yerine takma ad konur. Listeler, adresler ve sonuçlar gitmez. Dış bir API'de sorular ağınızdan çıkar; ayar sayfası bunu yazar.

**OpenAI uyumlu her sunucu olur.** Adresi (genelde `/v1` ile biter), gerekiyorsa anahtarı ve model adını girin.

| Nerede | Adres |
|---|---|
| Docker'da yerel model, aşağıda | `http://llm:8080/v1`, model `yerel-model` |
| Aynı sunucuda Ollama | `http://SUNUCU-IP:11434/v1` (Ollama `0.0.0.0` dinlemeli: `OLLAMA_HOST`) |
| vLLM, LM Studio, başka makine | `http://10.0.0.5:8000/v1` |
| Kendi `/chat` yolu olan kurum içi LLM servisi | `https://llm.example.lan` ya da tam adres; model adını elle yazın |
| OpenAI / Gemini / Anthropic | sayfada hazır seçenek |

### Docker'da yerel model, yalnız CPU

Yalnız modeli bu sunucuda çalıştıracaksanız gerekir; API kullanıyorsanız atlayın. `docker-compose.llm.yml`, dışarı port açmayan bir `llm` servisi (llama.cpp) ekler. Bir GGUF dosyasını `models/model.gguf` olarak indirin, sonra dosyayı `.env`'de açın:

```bash
mkdir -p models
curl -fL -C - -o models/model.gguf \
  https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/main/Qwen3-4B-Instruct-2507-Q4_K_M.gguf
printf '\nCOMPOSE_FILE=docker-compose.yml:docker-compose.llm.yml\n' >> .env
docker compose up -d
docker compose logs -f llm        # "listening" = hazır
```

- Örnek Qwen3 4B'dir (dosya yaklaşık 2,5 GB, 4 GB RAM ayırın). Türkçe seçenek, TÜBİTAK Bilge 9B'nin topluluk tarafından hazırlanmış instruct sürümüdür (yaklaşık 5,6 GB, 8 GB RAM ayırın; lisansını okuyun): `https://huggingface.co/tekneenes/RaceOfTech-Bilge-9B-Instruct-v2.2-GGUF/resolve/main/RaceOfTech-Bilge-9B-Instruct-v2.2-Q4_K_M.gguf`
- Sonra **Yönetim → Asistan → Kaydet ve test et**, puan için **Modeli sına**.
- Yeniden başlatmadan sonraki ilk soru CPU'da daha uzun sürer: model önce yönergesini okur, sonrakiler bunu yeniden kullanır.
- Model değiştirmek: dosyayı değiştirin, `docker compose restart llm`.
- Yeni bir model biçimi daha yeni sunucu isteyebilir: `docker compose pull llm && docker compose up -d`.
- **Kapalı ağ:** GGUF dosyasını `models/` klasörüne kopyalayın, imajı `docker save` / `docker load` ile taşıyın.
- Kaldırmak: `docker compose rm -sf llm`, sonra `.env`'deki `COMPOSE_FILE` satırını silin.
- `docker-compose.override.yml` kullanıyorsanız o satırın sonuna `:docker-compose.override.yml` ekleyin; artık kendiliğinden okunmaz.

## 🏭 Üretim Ortamı Notları

**HTTPS** — Uygulamanın önüne reverse proxy koyun (nginx örneği):

```nginx
server {
    listen 443 ssl;
    server_name envanter.sirket.local;
    ssl_certificate     /etc/ssl/certs/envanter.crt;
    ssl_certificate_key /etc/ssl/private/envanter.key;
    location / {
        proxy_pass http://127.0.0.1:18443;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto https;
    }
}
```

**Yedekleme** — İki şey yeterli: PostgreSQL veritabanı (`docker compose exec db pg_dump -U vminv vminventory > yedek.sql`) ve `.env` dosyası (özellikle `ENCRYPTION_KEY`).

**Güncelleme** — Yeni sürümü açın, ardından `docker compose up -d --build`; tarayıcıda Ctrl+F5. Veriler volume'lerde korunur.

**İnternetsiz ortam** — arayüzün tüm JavaScript/CSS/fontları uygulamayla gelir (CDN yok), internet olmadan çalışır. İşletim sistemi yaşam döngüsü ve zafiyet verisi internetsiz sunucuya dosya olarak yüklenir — bkz. [İşletim Sistemi Desteği ve Zafiyetler](#-i̇şletim-sistemi-desteği-ve-zafiyetler).

**İmajı kapalı ağa taşımak** — internetsiz sunucu derleyemediğinde (ör. yeni bir pip bağımlılığından sonra) imajı internetli makinede derleyip dosya olarak taşıyın:

```bash
# internetli makine (imaj adları: `docker images`)
docker compose build
docker save vm-inventory-app:latest postgres:16-alpine | gzip > vminv-images.tar.gz
# internetsiz sunucu, proje klasöründe
gunzip -c vminv-images.tar.gz | docker load
docker compose up -d --no-build --pull never
```

Birimlere (veritabanı, yüklenen dosyalar) dokunulmaz — asla `docker compose down -v` çalıştırmayın. Diskteki kodu da aynı sürümde tutun; yoksa sonraki bir `--build` eski kodu derler. Docker'ın containerd imaj deposunda `docker compose images` "No such image" hatası verebilir; zararsızdır, `docker images` kullanın.

**Diğer** — `docker-compose.yml` içindeki PostgreSQL parolasını değiştirin; senkronizasyon aralığını ortamınıza göre ayarlayın (`SYNC_INTERVAL_MINUTES`); güvenlik duvarında yalnızca seçtiğiniz portu açın.

## 🔧 Sorun Giderme

| Belirti | Çözüm |
|---|---|
| `Name or service not known` | API adresini `https://` ve port **olmadan** yazın. Hostname konteynerden çözülemiyorsa IP kullanın veya compose'a `extra_hosts` ekleyin |
| `CERTIFICATE_VERIFY_FAILED` | Self-signed sertifika: platformda "SSL doğrula" anahtarını kapatın |
| Proxmox sadece host adları geliyor, VM yok | Token `--privsep 0` ile üretilmemiş. Çözüm: `pveum acl modify / --tokens 'kullanici@realm!tokenadi' --roles PVEAuditor` |
| `pveum user token list` çalışmıyor | Komuta yalnızca kullanıcıyı verin: `pveum user token list kullanici@realm` (`!tokenadi` kısmı yazılmaz) |
| Geçmiş'te **config değişiminde "Kullanıcı" boş ("—")** | Proxmox config (RAM/CPU/ağ) değişiklikleri görev üretmez; kullanıcı cluster log'dan gelir → token rolüne **`Sys.Syslog`** ekleyin (Kurulum Adım 3). Logda doğrulama: `docker compose logs --since 30m \| grep "Cluster log came back EMPTY"` — bu satır çıkıyorsa yetki eksiktir |
| Geçmiş'te **göç/klon kullanıcısı boş** | İlgili görev penceresinden düşmüş ya da çok eski olabilir. Logda teşhis: `docker compose logs \| grep -iE "actor not found"` |
| Geçmiş'te **istemci IP / User-Agent boş** | Beklenen davranış — vCenter/Proxmox altyapı kayıtları operatör IP/UA'sı tutmaz. IP/UA'lı denetim için uygulama-içi **Audit Log**'a (Yönetim) bakın |
| **Konsol erişimi satırları çok fazla** | Yönetim → Senkronizasyon'dan "Konsol erişimi takibi"ni kapatın (varsayılan kapalı) ve "Mevcut konsol geçmişini temizle"yi kullanın |
| **Değişiklikler geç/eksik geliyor** | Yakalama gecikmesi = tam senkron aralığı. Yönetim → Senkronizasyon'dan aralığı düşürün (3–5 dk önerilir); "Tümünü Yenile" anında tetikler |
| VM IP'leri boş | Misafirde QEMU Guest Agent / VMware Tools kurulu ve çalışır olmalı. `ip:yok` aramasıyla eksikleri listeleyin. Agent kurulamıyorsa (özel/kapalı OS) VM detayındaki **Elle IP** alanına yazın — listede "elle" rozetiyle görünür, aramada ve raporlarda yer alır; agent sonradan IP bildirirse onun yerine geçer |
| OS "Linux (2.6+ çekirdek)" görünüyor | O VM'de agent yok — Proxmox yalnızca kaba OS tipini bilir. Agent kurulunca tam ad gelir ("Ubuntu 22.04.3 LTS" gibi) |
| Platform kartında "Hata" | Karttaki **Loglar** butonu API hatasının tam mesajını gösterir |
| Cluster "(Cluster'sız)" / "—" görünüyor | Cluster'a bağlı olmayan (standalone ESXi host) VM'lerdir. Üst çubuktaki **Cluster'lar** → **(Cluster'sız)** → **Ad ver** ile bu host'lara cluster adı verin ya da grubu orada gizleyin; `cluster:=` aramasıyla listelenir |
| Kullanım çubukları boş | Veri açılıştan ~30 sn sonra ve her `USAGE_SYNC_INTERVAL_MINUTES` aralığında dolar. Kapalı VM'lerde çubuk çizilmez (anlık kullanım yoktur) |
| **Açık CVE "Doğrulanamadı" gösteriyor** | Nedeni hücrenin ipucunda; **Yönetim → Zafiyet Verisi → Doğrulanamayan VM'ler - nedenleri** bunları yapılacaklarla gruplar (eski VMware Tools, bir dağıtımın verisinin eksik olması, Windows güncelleme numarası için Proxmox agent exec izni…) |
| Zafiyet indirmelerinde her kaynakta **"Sertifika doğrulanamadı"** | Ağ SSL denetimi yapıyor: **Kurum sertifikası (SSL denetimi)** bölümüne kurumun kök sertifikasını yükleyin; **Kaynakları test et** denetlenen bağlantıyı imzalayan CA'yı gösterir |
| Veri paketi yüklemesi **HTTP 413** ile düşüyor | v1.9.0'dan beri düzeldi (yükleme 900 KB parçalarla). Eski sürümde ters vekil sunucunun gövde sınırını (`client_max_body_size`) yükseltin |
| Proxmox'ta Windows: loglarda **"update revision not readable … 403"** | Token'da agent exec izni yok: `VM.GuestAgent.Unrestricted` (PVE 9) / `VM.Monitor` (PVE 8), bkz. Adım 3. Başarısız denemeler bir saat sonra ya da uygulama yeniden başlatılınca tekrarlanır |
| Güncelleme sonrası arayüz eski görünüyor | Statik dosyalar otomatik sürümlenir; sorun sürerse bir kez Ctrl+F5 yapın |
| `ENCRYPTION_KEY` hatası | `.env`'de geçerli bir Fernet anahtarı olmalı (üretme komutu yukarıda) |
| SSO: sağlayıcı **invalid redirect_uri** diyor | **Yönetim → Tek Oturum Açma**'daki Redirect URI istemcinin *Valid redirect URIs* listesinde birebir (şema, host, port) olmalı |
| SSO: "erişim verilen bir grupta değil" | Grup claim'i listelenen bir grubu taşımıyor: claim adını ve mapper'ı (*Full group path*, *ID token / userinfo'ya ekle*) kontrol edin; nedeni Audit Log'da yazar |
| cryptography ImportError (host'ta) | Sistem paketi bozuk; anahtar üretiminde `base64+os.urandom` komutunu kullanın veya venv açın |

## 📂 Proje Yapısı

```
vm-inventory/
├── app/
│   ├── main.py              # FastAPI uygulaması, sayfa rotaları, başlangıç
│   ├── config.py            # Ortam değişkenleri (pydantic-settings)
│   ├── database.py          # SQLAlchemy engine/session + otomatik sütun / indeks ekleme
│   ├── models/              # ORM: envanter, fiziksel, yaşam döngüsü, zafiyet verisi, kullanıcılar, audit
│   ├── core/                # güvenlik, arama motoru, zamanlayıcı, OS tanıma, sürüm karşılaştırma, dış HTTP
│   ├── collectors/          # vmware_collector (pyVmomi), proxmox_collector (proxmoxer)
│   ├── services/            # sync (fark analizi, kim yaptı), yaşam döngüsü, zafiyetler, raporlar, ldap, sso (OpenID Connect), bildirimler, asistan
│   ├── api/                 # REST endpoint'leri (vms, hosts, clusters, platforms, physical, lifecycle, vulns…)
│   ├── resources/           # uygulamayla gelen veri: yaşam döngüsü seed'i, Debian çekirdek ABI tablosu
│   ├── templates/           # Jinja2 HTML şablonları
│   └── static/              # custom.css + sayfa başına JS + i18n.js (TR/EN) + vendor/ (CDN'siz)
├── tools/                   # demo_data.py (kurgusal envanter), screenshots.py, refresh_lifecycle_seed.py
├── docs/screenshots/        # README'deki görseller
├── tests/                   # regresyon testleri, betik olarak çalışır (PYTHONPATH=. python3 tests/<dosya>.py)
├── Dockerfile
├── docker-compose.yml       # app + PostgreSQL 16
├── requirements.txt
├── .env.example
└── CHANGELOG.md             # sürüm bazlı değişiklik günlüğü
```

## ❓ SSS

**Canlı ortama yük bindirir mi?** Hayır. 15 dakikada bir, toplu-okuma API çağrıları yapılır (vCenter'da tek ContainerView, Proxmox'ta tek cluster/resources). Kullanıcı trafiği platformlara hiç ulaşmaz.

**Verileri ne kadar güncel?** Envanter en fazla `SYNC_INTERVAL_MINUTES` kadar geride (varsayılan 15 dk); CPU/RAM/disk **kullanım oranları** ise ayrı hafif bir görevle `USAGE_SYNC_INTERVAL_MINUTES` aralığında (varsayılan 3 dk) tazelenir. "Tümünü Yenile" ile her şey anında güncellenir.

**Cluster gizleme nasıl çalışır?** Dashboard, Sanal Makineler, Snapshot'lar ve Topoloji sayfalarının üst çubuğundaki **Cluster'lar** düğmesi (gizli sayısını gösterir) görünürlük penceresini açar; arama, **Tümünü göster** ve **Yalnız bu** (yalnızca o cluster görünür kalır) seçenekleri vardır. Kapattığınız cluster sayılara/grafiklere girmez, VM listesinde, snapshot listesinde ve topolojide varsayılan görünmez. Ayar **herkes için** geçerlidir (operatör ve üstü değiştirir). Veri silinmez — Sanal Makineler sayfasındaki **Cluster** filtre menüsünden (gizliler işaretlidir) seçilen cluster, gelişmiş paneldeki "gizli cluster'ları dahil et" kutusu veya doğrudan `cluster:` araması yine erişir; anahtarı açınca her şey geri gelir.

**Cluster'sız host'lara ad verme:** vCenter'da bir cluster'a bağlı olmayan (standalone) ESXi host'ların VM'leri "(Cluster'sız)" altında toplanır. Görünürlük penceresinde bu satırdaki **Ad ver** ile host bazında (ya da platformdaki tümüne aynı) bir takma ad verin: ad host'a ve VM'lerine cluster adı olarak yazılır, arama/filtre/gizleme/grafik/gruplama/raporlarda normal bir cluster gibi davranır ("takma ad" etiketiyle görünür). Aynı adı birden çok host'a vererek birleştirebilirsiniz. Platform ileride o host için gerçek bir cluster bildirirse **gerçek ad kazanır**; host cluster'dan çıkarsa takma ad geri gelir. Gizli "(Cluster'sız)" grubuna verilen ad gizli başlar. Gerçek bir cluster'ın adı takma ad olarak kullanılamaz.

**Bir zafiyet tarayıcısı mı?** Hayır. Platformların zaten bildirdiği OS sürümü, çekirdek ve Windows yapısını yayımlanmış duyurularla (OSV.dev, üretici verileri, Microsoft MSRC, CISA KEV) karşılaştırır. Misafirlerde — Proxmox'ta izin verirseniz Windows güncelleme numarası için `cmd /c ver` dışında — hiçbir şey çalışmaz. Kurulu uygulamalar kapsanmaz.

**Kaç platform eklenebilir?** Sınır yok; her platform bağımsız senkronize edilir, hepsi aynı envanterde birleşir.

**VM'lere müdahale edebilir mi (başlat/durdur)?** Hayır — bu bilinçli bir tasarım kararı. Sistem salt-okunur çalışır; bu yüzden platform hesapları da salt-okunur (Read-only / PVEAuditor) olabilir.

**SQLite mi PostgreSQL mi?** Tek kullanıcılı küçük kurulumda SQLite yeterli; ekip kullanımı ve 500+ VM için PostgreSQL önerilir (Docker Compose varsayılanı).

**Linux VM'lerinin tam sürümü neden bazen gelmiyor?** Tam sürüm (ör. "Ubuntu 24.04.1 LTS") VMware'de **vSphere 8.0 U2+ ve misafirde VMware Tools / open-vm-tools 11.2+** gerektirir; Proxmox'ta ise **QEMU Guest Agent**. Bunlar yoksa katalog adı ("Ubuntu Linux (64-bit)") gösterilir — yanlış değil, yalnızca yama sürümü içermez.

**vCenter etiketleri (Tags) gelmiyor?** vSphere etiketleri pyVmomi/SOAP ile alınamaz; ayrı bir vCenter REST (vAPI tagging) oturumu kullanılır. Servis hesabının etiketleri okuma yetkisi olmalı. REST erişimi başarısız olursa etiketler boş kalır, senkronizasyonun geri kalanı etkilenmez (Platform → Loglar'da uyarı görünür). Proxmox etiketleri (VM `tags` alanı) için ek yetki gerekmez.

**"Kim değiştirdi" bilgisini nereden alıyor?** Uygulamanın kendi kullanıcısından değil —
platformun kendi kayıtlarından: vCenter olay yöneticisi, Proxmox görev kaydı + cluster log.
Proxmox'ta RAM/CPU/ağ gibi config değişiklikleri görev üretmediğinden kullanıcı yalnızca
cluster log'dan okunur; bunun için token rolünde **`Sys.Syslog`** gerekir (Kurulum Adım 3).
İşlemi yapanın **IP/User-Agent**'ı bu altyapı kayıtlarında bulunmaz; uygulama-içi işlemler
için IP/UA'lı ayrı **Audit Log** vardır. Ayrıntı: "[Değişiklik Geçmişi](#-değişiklik-geçmişi-kim-neyi-ne-zaman)" bölümü.

**Senkronizasyon sıklığını arayüzden değiştirebilir miyim?** Evet. **Yönetim → Senkronizasyon**
sekmesinden tam ve kullanım senkron aralıklarını (1–1440 dk) değiştirebilirsiniz; anında yeniden
zamanlanır, yeniden başlatma gerekmez. `.env`'deki `SYNC_INTERVAL_MINUTES` yalnızca ilk varsayılandır.

**Arayüz hangi dilleri destekliyor?** Türkçe ve İngilizce. Siz seçmedikçe tarayıcı dilini izler (Türkçe tarayıcı → Türkçe, diğerleri → İngilizce); üst çubuktaki veya giriş sayfasındaki dil düğmesi değiştirir, seçim tarayıcıda hatırlanır. Kod yorumları, loglar ve release notları İngilizcedir.

**LXC konteynerleri görünüyor mu?** Evet. Proxmox QEMU VM'lerinin yanı sıra LXC konteynerleri de toplanır; OS, IP (çalışırken `interfaces` ucundan), disk, ağ ve etiketleri envantere girer (konteynerlerde agent gerekmez).
