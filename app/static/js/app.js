/**
 * app.js — Tüm sayfalarda kullanılan ortak yardımcılar.
 *  - App.api()   : CSRF header'ı otomatik ekleyen fetch sarmalayıcı
 *  - App.toast() : Bootstrap toast bildirimi
 *  - App.syncAll : "Tümünü Yenile" butonu (toplu veri yenileme)
 *  - Biçimlendirme yardımcıları (RAM, disk, tarih, durum rozeti)
 */
const App = {

  /** Oturumdaki rol: admin | operator | viewer (base.html .role-badge[data-role]).
   *  Rozet METNİ çevrilir (TR/EN) — yetki kontrolünde asla metne bakmayın. */
  role() { return document.querySelector('.role-badge')?.dataset.role || 'viewer'; },

  /** Çerezden değer oku (CSRF token için). */
  getCookie(name) {
    const m = document.cookie.match('(^|;)\\s*' + name + '\\s*=\\s*([^;]+)');
    return m ? decodeURIComponent(m.pop()) : '';
  },

  /* ---- Sunucu tarafı kullanıcı ayarları (düzenler hesabı takip etsin) ---- */
  /** Kullanıcının sunucuda saklanan ayarını oku (yoksa null). */
  async userGet(key) {
    try {
      const r = await App.api('/api/user-settings/' + encodeURIComponent(key));
      return (r && r.value) ? r.value : null;
    } catch (e) { return null; }
  },
  /** Ayarı sunucuya yaz (anahtar başına 800 ms debounce; hatalar sessiz). */
  _usTimers: {},
  userSet(key, value) {
    clearTimeout(App._usTimers[key]);
    App._usTimers[key] = setTimeout(() => {
      App.api('/api/user-settings/' + encodeURIComponent(key),
              { method: 'PUT', body: JSON.stringify({ value: value }) })
         .catch(() => {});
    }, 800);
  },

  /**
   * API çağrısı sarmalayıcı.
   * GET dışındaki isteklerde X-CSRF-Token header'ı otomatik eklenir.
   * Hata durumunda sunucudan gelen "detail" mesajı toast olarak gösterilir.
   */
  async api(url, options = {}) {
    options.headers = Object.assign({'Content-Type': 'application/json'}, options.headers);
    const method = (options.method || 'GET').toUpperCase();
    if (method !== 'GET') {
      options.headers['X-CSRF-Token'] = App.getCookie('csrf_token');
    }
    if (options.body && typeof options.body !== 'string') {
      options.body = JSON.stringify(options.body);
    }
    const res = await fetch(url, options);
    if (res.status === 401) {            // oturum süresi doldu → girişe yönlendir
      location.href = '/login';
      throw new Error('Oturum süresi doldu');
    }
    if (!res.ok) {
      let msg = 'İstek başarısız (' + res.status + ')';
      try { msg = (await res.json()).detail || msg; } catch (e) { /* gövde yoksa */ }
      App.toast(msg, 'danger');
      throw new Error(msg);
    }
    return res.json();
  },

  /** Bootstrap toast bildirimi göster. type: success | danger | info | warning */
  toast(message, type = 'success') {
    const wrap = document.getElementById('toasts');
    const el = document.createElement('div');
    el.className = 'toast align-items-center text-bg-' + type + ' border-0';
    el.innerHTML = '<div class="d-flex"><div class="toast-body">' + App.esc(message) +
      '</div><button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast"></button></div>';
    wrap.appendChild(el);
    const t = new bootstrap.Toast(el, {delay: 4000});
    t.show();
    el.addEventListener('hidden.bs.toast', () => el.remove());
  },

  /** "Tümünü Yenile": tüm platformlar için arka plan senkronizasyonu tetikler. */
  async syncAll(btn) {
    btn.disabled = true;
    const original = btn.innerHTML;
    btn.innerHTML = '<span class="spinner-border spinner-border-sm"></span> Başlatılıyor…';
    try {
      const r = await App.api('/api/platforms/sync-all', {method: 'POST'});
      App.toast(r.message || 'Senkronizasyon başlatıldı', 'info');
    } catch (e) { /* hata zaten gösterildi */ }
    btn.disabled = false;
    btn.innerHTML = original;
  },

  /* ---------- Biçimlendirme yardımcıları ---------- */

  /** HTML kaçış — XSS koruması için tüm kullanıcı/API verisi bununla yazdırılır. */
  esc(s) {
    return String(s ?? '').replace(/[&<>"']/g,
      c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  },

  /** MB cinsinden RAM'i okunaklı yaz (örn: 16 GB). */
  fmtRam(mb) {
    if (!mb) return '—';
    return mb >= 1024 ? (mb / 1024).toFixed(mb % 1024 ? 1 : 0) + ' GB' : mb + ' MB';
  },

  /** GB cinsinden diski okunaklı yaz. */
  fmtGb(gb) {
    if (gb == null || gb === 0) return '—';
    return gb >= 1024 ? (gb / 1024).toFixed(1) + ' TB' : Math.round(gb) + ' GB';
  },

  /** ISO tarihi yerel TR biçiminde göster (UTC -> APP_TZ). */
  fmtDate(iso) {
    if (!iso) return '—';
    const d = new Date(iso);
    if (isNaN(d)) return '—';
    return d.toLocaleString('tr-TR', {day: '2-digit', month: '2-digit', year: 'numeric',
                                      hour: '2-digit', minute: '2-digit',
                                      timeZone: window.APP_TZ || 'Europe/Istanbul'});
  },

  /** Açılış zamanından (ISO) canlı çalışma süresi: "12 gün 4 sa" / "3 sa 20 dk".
   *  Açılış bilgisi yoksa veya gelecekteyse "—". Senkronizasyondan bağımsız
   *  olarak her sayfa açılışında güncel hesaplanır (now - boot). */
  fmtUptime(iso) {
    if (!iso) return '—';
    const boot = new Date(iso);
    if (isNaN(boot)) return '—';
    let s = Math.floor((Date.now() - boot.getTime()) / 1000);
    if (s < 0) return '—';
    const d = Math.floor(s / 86400); s -= d * 86400;
    const h = Math.floor(s / 3600);  s -= h * 3600;
    const m = Math.floor(s / 60);
    if (d > 0) return d + ' ' + t('unit.dayShort','gün') + ' ' + h + ' ' + t('unit.hr','sa');
    if (h > 0) return h + ' ' + t('unit.hr','sa') + ' ' + m + ' ' + t('unit.min','dk');
    return m + ' ' + t('unit.min','dk');
  },

  /** Güç/erişim durumu için renkli rozet üret. */
  /* ---------- OS lifecycle (phase 158) ---------- */
  SUPPORT: {
    supported: ['sp.supported', 'Destekli', 'sp-ok'],
    soon:      ['sp.soon', 'Yakında', 'sp-soon'],
    extended:  ['sp.extended', 'Uzatılmış', 'sp-ext'],
    eol:       ['sp.eol', 'EOL', 'sp-eol'],
    unknown:   ['sp.unknown', 'Bilinmiyor', 'sp-unk'],
  },

  /** Plain day: 2027-05-31 -> 31.05.2027 (TR) / 2027-05-31 (EN). */
  fmtDay(iso) {
    if (!iso) return '';
    return (window.I18N && I18N.lang === 'en') ? iso : iso.split('-').reverse().join('.');
  },

  /** One sentence: why this status, until when, how sure. */
  supportText(v) {
    const d = App.fmtDay(v.support_until);
    const R = {
      standard: [t('sp.r.standard', 'Standart destek {d} tarihine kadar')],
      no_end_date: [t('sp.r.noEnd', 'Destek sürüyor; bitiş tarihi henüz açıklanmadı')],
      extended_subscription: [t('sp.r.extSub', 'Uzatılmış destek (abonelik) {d} tarihine kadar')],
      extended_available: [t('sp.r.extAvail', 'Standart destek {d} tarihinde bitti; ücretli uzatılmış destek var (sahipseniz Yönetim → İşletim Sistemi Desteği\'nden istisna ekleyin)')],
      ended: [t('sp.r.ended', 'Destek {d} tarihinde bitti')],
      all_releases_eol: [t('sp.r.allEol', 'Sürüm tam belli değil, ama olası tüm sürümlerin desteği bitti (en son {d})')],
      no_data: [t('sp.r.noData', 'Bu sürüm için yaşam döngüsü verisi yok')],
      never_powered: [t('sp.r.never', 'VM hiç açık görülmedi; işletim sistemi bilgisi yok')],
      no_agent: [t('sp.r.noAgent', 'Agent / Tools çalışmıyor; sürüm tespit edilemedi')],
      tools_old: [t('sp.r.toolsOld', 'VMware Tools ayrıntılı OS bilgisi göndermiyor (11.2\'den eski)')],
      version_unknown: [t('sp.r.verUnknown', 'İşletim sistemi sürümü tespit edilemedi')],
      rolling_kernel: [t('sp.r.rolling', 'Rolling release, sabit bitiş tarihi yok; güncel tutuldukça desteklenir. Çalışan çekirdeğin upstream desteği {d} tarihine kadar')],
      rolling_kernel_eol: [t('sp.r.rollingEol', 'Rolling release, sabit bitiş tarihi yok; ama çalışan çekirdeğin upstream desteği {d} tarihinde bitti, yani sistem uzun süredir güncellenmemiş')],
      rolling_no_kernel: [t('sp.r.rollingNoKernel', 'Rolling release, sabit bitiş tarihi yok; çekirdek sürümü bilinmediği için güncelliği ölçülemiyor')],
    }[v.support_reason] || [''];
    const parts = [];
    if (v.support_os) parts.push(v.support_os);
    if (R[0]) parts.push(R[0].replace('{d}', d || '?'));
    if (v.support_confidence === 'estimated') {
      const r = v.support_reason || '';
      parts.push(r.startsWith('rolling') ? t('sp.estKernel', 'tahmini: çalışan çekirdekten')
        : r === 'all_releases_eol' ? t('sp.estAll', 'tahmini: ürünün olası tüm sürümlerinden')
        : t('sp.estimated', 'tahmini: VM ayarındaki / platformun önerdiği addan'));
    }
    return parts.join(' · ');
  },

  supportBadge(v) {
    const m = App.SUPPORT[v.support_status] || App.SUPPORT.unknown;
    const est = v.support_confidence === 'estimated' && v.support_status !== 'unknown';
    return '<span class="badge sp-badge ' + m[2] + '" title="' + App.esc(App.supportText(v)) + '">' +
      (est ? '≈ ' : '') + t(m[0], m[1]) + '</span>';
  },

  /* ---------- kernel vulnerabilities (phase 160) ---------- */
  SEV: {
    critical: ['vu.sev.critical', 'Kritik', 'vu-crit'],
    high:     ['vu.sev.high', 'Yüksek', 'vu-high'],
    medium:   ['vu.sev.medium', 'Orta', 'vu-med'],
    low:      ['vu.sev.low', 'Düşük', 'vu-low'],
    negligible: ['vu.sev.negligible', 'Önemsiz', 'vu-low'],
    unknown:  ['vu.sev.unknown', 'Bilinmiyor', 'vu-unk'],
  },

  sevBadge(sev) {
    const m = App.SEV[sev] || App.SEV.unknown;
    return '<span class="badge sp-badge ' + m[2] + '">' + t(m[0], m[1]) + '</span>';
  },

  kevBadge(due) {
    return '<span class="badge sp-badge vu-kev" title="' +
      App.esc(t('vu.kevTitle', 'CISA KEV: aktif olarak istismar edildiği biliniyor') +
              (due ? ' · ' + t('vu.kevDue', 'son tarih') + ' ' + App.fmtDay(due) : '')) + '">KEV</span>';
  },

  /** VM table cell: the most urgent open CVE by name (click -> that CVE) and
   *  how many more there are (click -> this VM's CVE list). */
  vulnCell(v) {
    const st = v.vuln_status;
    if (st !== 'evaluated') {
      const why = v.vuln_reason || (st === 'skipped'
        ? t('vu.skipped', 'Değerlendirilmedi') : t('vu.notYet', 'Henüz değerlendirilmedi'));
      // three different looks, so an empty cell is never read as "safe"
      if (st === 'unknown') return '<span class="badge sp-badge vu-unverified" title="' + App.esc(why) + '">' +
        '<i class="bi bi-question-circle"></i> ' + t('vu.unverified', 'Doğrulanamadı') + '</span>';
      if (st === 'skipped') return '<span class="vu-skip" title="' + App.esc(why) + '">' +
        t('vu.skippedShort', 'kapsam dışı') + '</span>';
      return '<span class="text-muted" title="' + App.esc(why) + '">—</span>';
    }
    const total = v.vuln_total || 0, open = v.vuln_open || 0, kev = v.vuln_kev || 0;
    const nf = n => Number(n || 0).toLocaleString(window.I18N && I18N.lang === 'en' ? 'en' : 'tr');
    if (!total) return '<span class="badge sp-badge vu-clean" title="' + App.esc([v.vuln_reason,
        t('vu.cleanTip', 'Yüklü zafiyet verisine göre bu sürümde bilinen açık yok.')].filter(Boolean).join('\n')) + '">' +
      '<i class="bi bi-shield-check"></i> ' + t('vu.clean', 'Açık yok') + '</span>';
    const other = total - open;
    const sevs = [v.vuln_crit ? nf(v.vuln_crit) + ' ' + t('vu.sev.critical', 'Kritik').toLowerCase() : '',
                  v.vuln_high ? nf(v.vuln_high) + ' ' + t('vu.sev.high', 'Yüksek').toLowerCase() : ''].filter(Boolean);
    const tip = [v.vuln_reason,
      t('vu.tipOpen', '{n} düzeltmesi yayımlanmış açık CVE').replace('{n}', nf(open)) +
        (sevs.length ? ' (' + sevs.join(', ') + ')' : ''),
      other ? t('vu.tipOther', '{n} düzeltmesiz / belirsiz').replace('{n}', nf(other)) : '',
      kev ? t('vu.tipKev', '{n} tanesi CISA KEV (aktif istismar)').replace('{n}', nf(kev)) : '',
      t('vu.tipTotal', 'Toplam eşleşen: {n} CVE').replace('{n}', nf(total)),
      t('vu.tipClick2', 'CVE adı: o CVE · "+N": düzeltmesi yayımlanmış diğer CVE\'ler · gri sayı: düzeltmesizler')]
      .filter(Boolean).join('\n');
    const cls = kev ? 'vu-kev' : ({critical: 'vu-crit', high: 'vu-high', medium: 'vu-med'}[v.vuln_top_sev] || 'vu-low');
    const top = v.vuln_top
      ? '<a class="badge sp-badge vu-top ' + cls + '" href="/vulns?q=' + encodeURIComponent(v.vuln_top) + '">' +
        (kev ? '<i class="bi bi-exclamation-octagon-fill"></i> ' : '') + App.esc(v.vuln_top) + '</a>'
      : '';
    // Visible = what needs doing (phase 172): extra KEV CVEs, then the other
    // CVEs that HAVE a fix; the full total (thousands on an old kernel, mostly
    // without a fix) only in the tooltip. The top CVE is the fixable one
    // whenever one exists (ranking puts KEV, then "fix available" first).
    const href = '/vulns?vm=' + v.id;
    const kevMore = kev > 1 ? ' <a class="vu-kevmore" href="' + href + '&kev=1">+' + nf(kev - 1) + ' KEV</a>' : '';
    const fixOthers = open > 0 ? open - 1 : 0;
    const more = fixOthers > 0
      ? ' <a class="vu-more" href="' + href + '&fix=fixable">+' + nf(fixOthers) + '</a>'
      : (total > 1 ? ' <a class="vu-more vu-more-nofix" href="' + href + '&fix=nofix">+' + nf(total - 1) + '</a>' : '');
    return '<span class="vu-cell" title="' + App.esc(tip) + '">' + top + kevMore + more + '</span>';
  },

  /** VM detail: findings list. */
  vulnSection(v) {
    const st = v.vuln_status;
    const win = /^NT /.test(v.kernel || '') || /windows/i.test(v.guest_os || '');
    const head = '<h6 class="mb-2 mt-1"><i class="bi bi-shield-exclamation"></i> ' +
      (win ? t('vu.titleWin', 'Windows Zafiyetleri') : t('vu.title', 'Çekirdek Zafiyetleri'));
    if (st !== 'evaluated') {
      return head + '</h6><div class="small text-muted mb-3">' +
        (st === 'unknown' ? '<span class="badge sp-badge vu-unverified me-1"><i class="bi bi-question-circle"></i> ' +
          t('vu.unverified', 'Doğrulanamadı') + '</span> ' : '') +
        App.esc(v.vuln_reason || t('vu.notYet', 'Henüz değerlendirilmedi')) + '</div>';
    }
    const list = v.vulns || [];
    if (!list.length) {
      return head + '</h6><div class="small mb-3"><span class="badge sp-badge vu-clean"><i class="bi bi-shield-check"></i> ' +
        (win ? t('vu.noneWin', 'Bilinen açık zafiyet yok') : t('vu.none', 'Bilinen açık çekirdek zafiyeti yok')) + '</span> <span class="text-muted">· ' +
        App.esc(v.vuln_reason || '') + '</span></div>';
    }
    const show = list;
    const total = v.vuln_total || list.length;
    return head + ' (' + total.toLocaleString() + ')</h6><div class="small text-muted mb-2">' + App.esc(v.vuln_reason || '') +
      (total > list.length ? ' · <a href="/vulns?vm=' + v.id + '">' + t('vu.seeAllN', 'tüm liste') + '</a>' : '') + '</div>' +
      '<div class="mb-3 small vu-findings">' + show.map(f =>
        '<div class="border-bottom py-1">' +
        '<div class="d-flex align-items-center gap-2 flex-wrap">' +
        '<a class="fw-semibold" href="/vulns?q=' + encodeURIComponent(f.cve) + '">' + App.esc(f.cve) + '</a>' +
        App.sevBadge(f.severity) + (f.kev ? App.kevBadge(f.kev_due) : '') +
        (f.status === 'uncertain' ? '<span class="badge sp-badge sp-unk">' + t('vu.uncertain', 'Belirsiz') + '</span>'
          : !f.fix_available ? '<span class="badge sp-badge sp-soon">' + t('vu.nofix', 'Düzeltme yok') + '</span>' : '') +
        '<span class="ms-auto text-muted text-nowrap">' + (f.fixed ? t('vu.fixedIn', 'düzeltme') + ' ' +
          (/^KB\d/.test(f.package || '') ? '<b>' + App.esc(f.package) + '</b> · ' : '') + App.esc(f.fixed) : '') + '</span></div>' +
        (f.summary ? '<div class="text-muted vu-sum">' + App.esc(f.summary) + '</div>' : '') +
        '<div class="vu-reason text-muted">' + App.esc(f.reason || '') + '</div></div>').join('') +
      (total > show.length ? '<div class="text-muted pt-1">' + t('vu.mostUrgent', 'En acil {n} gösteriliyor').replace('{n}', show.length) +
        ' · +' + (total - show.length).toLocaleString() + ' ' + t('vu.more', 'daha') + ' · <a href="/vulns?vm=' + v.id + '">' +
        t('vu.seeAll', 'tümü') + '</a></div>' : '') + '</div>';
  },

  stateBadge(state) {
    const map = {
      running:   [t('st.running','Çalışıyor'),  'state-running'],
      stopped:   [t('st.stopped','Kapalı'),     'state-stopped'],
      suspended: [t('st.suspended','Askıda'),   'state-suspended'],
      online:    ['Online',     'state-online'],
      offline:   ['Offline',    'state-offline'],
      maintenance: [t('st.maintenance','Bakımda'),  'state-suspended'],
      unknown:   [t('st.unknown','Bilinmiyor'), 'state-stopped'],
    };
    const [label, cls] = map[state] || [state || '—', 'state-stopped'];
    return '<span class="state-badge ' + cls + '">' + App.esc(label) + '</span>';
  },

  /** Kullanım yüzdesine göre renklenen ilerleme çubuğu. */
  usageBar(pct) {
    pct = Math.min(100, Math.round(pct || 0));
    const cls = pct >= 90 ? 'crit' : pct >= 75 ? 'warn' : '';
    return '<div class="usage-bar ' + cls + '" title="%' + pct + '">' +
           '<div class="usage-fill" style="width:' + pct + '%"></div>' +
           '<span>%' + pct + '</span></div>';
  },

  /** Basit debounce — arama kutularında gereksiz istekleri önler. */
  debounce(fn, ms = 300) {
    let t;
    return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); };
  },

  /* ---------- Ortak VM detay paneli (offcanvas) ----------
   * Hem Sanal Makineler hem Host'lar sayfası aynı paneli kullanır; panel
   * markup'ı base.html'dedir. opts.onSaved: manuel bilgiler kaydedildikten
   * sonra çağrılır (örn. listeyi tazelemek için). */
  _vmDetailId: null,
  _vmDetailOnSaved: null,

  /** VM IP listesi (HTML): platformun bildirdiği IP'ler; yoksa elle girilen
   *  IP, "elle" rozetiyle — doğrulanmamış bilgi olduğu görünür kalsın. */
  /** Link that opens a device web console in a new tab. The URL comes from
   *  the server (core/weblinks.py: http/https only); anything else renders
   *  as plain text. */
  extLink(text, url, cls = '') {
    if (!text) return '—';
    if (!url || !/^https?:\/\//i.test(url)) return App.esc(text);
    return '<a class="ext-link ' + cls + '" href="' + App.esc(url) + '" target="_blank" rel="noopener noreferrer" ' +
      'title="' + App.esc(t('ui.openWeb', 'Web arayüzünü aç') + ': ' + url) + '">' + App.esc(text) +
      '<i class="bi bi-box-arrow-up-right"></i></a>';
  },

  /** Text of the link that opens a VM in its platform's UI. */
  vmUiLabel(v) {
    return v.platform_type === 'proxmox' ? t('vm.openPve', "Proxmox'ta aç") : t('vm.openVc', "vSphere'de aç");
  },

  /** IP list of a VM. `max` > 0 shows only the first `max` addresses and a
   *  muted "+N" whose tooltip lists all of them (one-line table cells). */
  ipHtml(v, sep = '<br>', max = 0) {
    const plat = v.ip_addresses || '';
    const src = plat || v.ip_manual || '';
    const all = src.split(',').map(s => s.trim()).filter(Boolean);
    let list = all.slice(0, max > 0 ? max : all.length).map(App.esc).join(sep);
    if (!list) return '—';
    if (max > 0 && all.length > max) {
      list += ' <span class="cell-more" title="' + App.esc(all.join('\n')) + '">+' + (all.length - max) + '</span>';
    }
    if (plat) return list;
    return list + ' <span class="badge bg-warning-subtle text-warning-emphasis border ip-manual-badge" title="' +
      App.esc(t('vm.ipManualTip', 'Elle girildi — agent bildirmiyor')) + '">' +
      t('vm.ipManualBadge', 'elle') + '</span>';
  },

  async vmDetail(id, opts = {}) {
    let v;
    try { v = await App.api('/api/vms/' + id); } catch (e) { return; }
    App._vmDetailId = id;
    App._vmDetailOnSaved = opts.onSaved || null;
    document.getElementById('vmDetailTitle').textContent = v.name;

    const row = (label, value) =>
      '<div class="detail-row"><span class="detail-label">' + label + '</span>' +
      '<span class="detail-value">' + (value || '—') + '</span></div>';
    const diskList = (v.disks || []);
    const diskTotal = diskList.reduce((s, d) => s + (d.size_gb || 0), 0);
    const disks = diskList.length
      ? '<div class="disk-list">' + diskList.map(d =>
          '<div class="disk-item">' +
          '<i class="bi bi-hdd"></i> <span class="disk-label">' +
          App.esc(d.label || d.name || 'disk') + '</span>' +
          '<span class="disk-size">' + App.fmtGb(d.size_gb) + '</span></div>').join('') +
        (diskList.length > 1
          ? '<div class="disk-item disk-total"><span class="disk-label">' +
            t('vm.diskTotal', 'Toplam') + ' (' + diskList.length + ' ' +
            t('vm.diskCount', 'disk') + ')</span><span class="disk-size">' +
            App.fmtGb(diskTotal) + '</span></div>'
          : '') +
        '</div>'
      : '—';

    const canEdit = App.role() !== 'viewer';

    const agentMap = {running: [t('vd.agentRunning', 'Çalışıyor'), 'text-bg-success'],
                      stopped: [t('vd.agentStopped', 'Kurulu, durmuş'), 'text-bg-warning text-dark'],
                      none: [t('vd.agentNone', 'Kurulu değil'), 'text-bg-secondary']};
    const ab = agentMap[v.agent_state] || ['—', 'text-bg-light text-dark border'];
    const agentBadge = '<span class="badge ' + ab[1] + '">' + ab[0] + '</span>';

    const snapAge = a => {
      if (a == null) return '';
      let c = 'text-bg-light text-dark border';
      if (a >= 30) c = 'text-bg-danger'; else if (a >= 14) c = 'text-bg-warning text-dark';
      else if (a >= 7) c = 'text-bg-info text-dark';
      return ' <span class="badge ' + c + '">' + a + ' ' + t('unit.day', 'gün') + '</span>';
    };
    const snapHtml = (v.snapshots && v.snapshots.length)
      ? '<h6 class="mb-2 mt-1"><i class="bi bi-camera"></i> ' + t('vd.snapshots', 'Snapshot\'lar') + ' (' + v.snapshots.length + ')</h6>' +
        '<div class="mb-3 small">' + v.snapshots.map(s =>
          '<div class="d-flex justify-content-between align-items-center border-bottom py-1 gap-2">' +
          '<span>' + App.esc(s.name) +
            (s.is_current ? ' <span class="badge text-bg-success">' + t('vd.current', 'aktif') + '</span>' : '') +
            (s.parent ? ' <small class="text-muted">← ' + App.esc(s.parent) + '</small>' : '') + '</span>' +
          '<span class="text-muted text-nowrap">' + (s.created_at ? App.fmtDate(s.created_at) : '') +
            snapAge(s.age_days) + '</span></div>').join('') + '</div>'
      : '';

    document.getElementById('vmDetailBody').innerHTML =
      '<div class="d-flex align-items-center gap-2 mb-3">' + App.stateBadge(v.power_state) +
      '<span class="badge text-bg-light border">' + App.esc(v.platform) + '</span>' +
      (/^https?:\/\//i.test(v.ui_url || '')
        ? '<a class="btn btn-sm btn-outline-primary ms-auto text-nowrap" id="vmdOpenUi" href="' + App.esc(v.ui_url) +
          '" target="_blank" rel="noopener noreferrer"><i class="bi bi-box-arrow-up-right"></i> ' +
          App.esc(App.vmUiLabel(v)) + '</a>' : '') + '</div>' +
      '<div class="detail-grid">' +
      row('VM ID', App.esc(v.vmid)) +
      row(t('vm.ipAddresses', 'IP Adresleri'), App.ipHtml(v)) +
      row(t('vd.mac', 'MAC Adresleri'), App.esc(v.mac_addresses).split(',').join('<br>')) +
      row(t('vm.dns','DNS Sunucuları'), App.esc(v.dns_servers).split(',').join('<br>')) +
      row(t('vm.os', 'İşletim Sistemi'), App.esc(v.guest_os)) +
      row(t('vm.support', 'Destek'), App.supportBadge(v) +
          '<div class="small text-muted mt-1">' + App.esc(App.supportText(v)) + '</div>') +
      row(t('vd.kernelArch', 'Çekirdek / Mimari'),
          [App.esc(v.kernel), App.esc(v.arch)].filter(Boolean).join(' · ') || '—') +
      row('CPU', (v.cpu_count || '—') +
          (v.cpu_usage_pct != null ? ' <small class="text-muted">(' + t('vd.now', 'anlık') + ' %' +
           Math.round(v.cpu_usage_pct) + ')</small>' : '')) +
      row('RAM', App.fmtRam(v.ram_mb) +
          (v.ram_usage_mb ? ' <small class="text-muted">(' + t('vd.now', 'anlık') + ' ' +
           App.fmtRam(v.ram_usage_mb) + ')</small>' : '')) +
      row(t('vd.disks', 'Diskler'), disks +
          (v.disk_used_gb ? '<div class="disk-used-note"><i class="bi bi-info-circle"></i> ' +
           t('vm.diskUsedTotal', 'Gerçek kullanım (VM geneli)') + ': ' +
           App.fmtGb(v.disk_used_gb) + '</div>' : '')) +
      row('Host', App.esc(v.host)) +
      row('Cluster', v.cluster_url ? App.extLink(v.cluster, v.cluster_url) : App.esc(v.cluster)) +
      row('Pool', App.esc(v.pool)) +
      row(t('vm.folder', 'Klasör'), App.esc(v.folder)) +
      row('Datastore', App.esc(v.datastore)) +
      row('VLAN', App.esc(v.vlans)) +
      row(t('vd.networks', 'Ağlar'), App.esc(v.networks)) +
      row(t('vd.created', 'Oluşturulma'), App.fmtDate(v.created_date)) +
      row(t('vd.lastBoot', 'Son Açılış'), App.fmtDate(v.last_boot)) +
      row(t('vd.uptime', 'Çalışma Süresi'), App.fmtUptime(v.last_boot)) +
      row('Tools / Agent', agentBadge) +
      row(t('vd.platformNote', 'Platform Notu'), App.esc(v.guest_notes).split('\n').join('<br>')) +
      row('Tags', v.platform_tags
        ? v.platform_tags.split(',').map(tg => tg.trim()).filter(Boolean).map(tg =>
            '<span class="badge bg-info-subtle text-info-emphasis border me-1">' + App.esc(tg) + '</span>').join('')
        : '—') +
      row(t('vd.updated', 'Son Güncelleme'), App.fmtDate(v.updated_at)) +
      '</div>' + App.vulnSection(v) + snapHtml + '<hr>' +
      '<h6 class="mb-3"><i class="bi bi-pencil-square"></i> ' + t('vd.manual', 'Manuel Bilgiler') + '</h6>' +
      '<div class="mb-2"><label class="form-label small">' + t('vd.owner', 'Sahip') + '</label>' +
      '<input id="vmdOwner" class="form-control form-control-sm" value="' + App.esc(v.owner) + '"' + (canEdit ? '' : ' disabled') + '></div>' +
      '<div class="mb-2"><label class="form-label small">' + t('vm.ipManual', 'Elle IP') + '</label>' +
      '<input id="vmdIpManual" class="form-control form-control-sm" placeholder="10.0.0.5, 10.0.0.6" value="' +
      App.esc(v.ip_manual) + '"' + (canEdit && !v.ip_addresses ? '' : ' disabled') + '>' +
      '<div class="form-text">' + (v.ip_addresses
        ? t('vm.ipManualLocked', 'Platform bu VM için IP bildiriyor; elle IP gerekmez.')
        : t('vm.ipManualHint', 'Agent IP bildirmeyen VM\'ler için. Agent kurulup IP bildirdiğinde bu değer onun yerine geçer ve temizlenir.')) +
      '</div></div>' +
      '<div class="mb-2"><label class="form-label small">' + t('vm.env', 'Ortam') + '</label>' +
      '<select id="vmdEnv" class="form-select form-select-sm"' + (canEdit ? '' : ' disabled') + '>' +
      ['production', 'test', 'development'].map(e =>
        '<option value="' + e + '"' + (v.environment === e ? ' selected' : '') + '>' +
        e.charAt(0).toUpperCase() + e.slice(1) + '</option>').join('') + '</select></div>' +
      '<div class="mb-2"><label class="form-label small">' + t('vd.tagsHint', 'Etiketler (virgülle ayırın)') + '</label>' +
      '<input id="vmdTags" class="form-control form-control-sm" value="' +
      App.esc(v.tags.map(tg => tg.name).join(', ')) + '"' + (canEdit ? '' : ' disabled') + '></div>' +
      '<div class="mb-3"><label class="form-label small">' + t('vd.notes', 'Notlar') + '</label>' +
      '<textarea id="vmdNotes" class="form-control form-control-sm" rows="3"' + (canEdit ? '' : ' disabled') + '>' +
      App.esc(v.notes) + '</textarea></div>' +
      (canEdit ? '<button class="btn btn-primary btn-sm" onclick="App.saveVmMeta()">' +
                 '<i class="bi bi-check-lg"></i> ' + t('action.save', 'Kaydet') + '</button>' : '');

    bootstrap.Offcanvas.getOrCreateInstance(document.getElementById('vmDetail')).show();
  },

  /** Manuel alanları kaydet (PATCH — operator+). Kaydedince onSaved tetiklenir. */
  async saveVmMeta() {
    const payload = {
      owner: document.getElementById('vmdOwner').value,
      environment: document.getElementById('vmdEnv').value,
      notes: document.getElementById('vmdNotes').value,
      tags: document.getElementById('vmdTags').value.split(',').map(s => s.trim()).filter(Boolean),
    };
    const ipEl = document.getElementById('vmdIpManual');
    if (ipEl && !ipEl.disabled) payload.ip_manual = ipEl.value;   // locked when the platform has IPs
    try {
      await App.api('/api/vms/' + App._vmDetailId, {method: 'PATCH', body: payload});
      App.toast(t('vd.saved', 'VM bilgileri güncellendi'));
      const cb = App._vmDetailOnSaved;
      if (typeof cb === 'function') cb();
      App.vmDetail(App._vmDetailId, {onSaved: cb});   // show the normalized values
    } catch (e) { /* hata gösterildi */ }
  },

  /* ===== Ortak drill-down modalları (Host'lar + Datastore'lar) ===== */
  /** VM dizisini ortak VM-listesi modalında göster; satır → VM detayı. */
  showVmList(title, vms) {
    document.getElementById('hostVmsTitle').textContent = title;
    const body = document.getElementById('hostVmsBody');
    const modal = bootstrap.Modal.getOrCreateInstance(document.getElementById('hostVmsModal'));
    modal.show();
    if (!vms || !vms.length) {
      body.innerHTML = '<tr><td colspan="5" class="text-center text-muted p-3">VM bulunmuyor.</td></tr>';
      return;
    }
    body.innerHTML = vms.map(v => {
      const ramPct = v.ram_mb ? Math.round(100 * (v.ram_usage_mb || 0) / v.ram_mb) : null;
      const cpu = (v.cpu_count != null ? v.cpu_count + ' vCPU' : '—') +
                  (v.cpu_usage_pct != null ? ' <span class="text-muted">%' + Math.round(v.cpu_usage_pct) + '</span>' : '');
      const ram = App.fmtRam(v.ram_mb) +
                  (ramPct != null ? ' <span class="text-muted">%' + ramPct + '</span>' : '');
      return '<tr class="vm-row" style="cursor:pointer" onclick="App.openVmFromModal(' + v.id + ')">' +
        '<td><strong>' + App.esc(v.name) + '</strong>' +
          (v.vmid ? ' <small class="text-muted">#' + App.esc(v.vmid) + '</small>' : '') + '</td>' +
        '<td class="small text-nowrap">' + App.esc((v.ip_addresses || '—').split(',')[0] || '—') + '</td>' +
        '<td>' + App.stateBadge(v.power_state) + '</td>' +
        '<td class="small text-nowrap">' + cpu + '</td>' +
        '<td class="small text-nowrap">' + ram + '</td></tr>';
    }).join('');
  },

  /** Modaldaki VM satırı → modalı kapat, ortak offcanvas'ta VM detayı. */
  openVmFromModal(vmId) {
    bootstrap.Modal.getOrCreateInstance(document.getElementById('hostVmsModal')).hide();
    App.vmDetail(vmId);
  },

  /** Bir host'un VM'lerini çekip ortak VM-listesi modalında göster. */
  async hostVms(hostId) {
    App.showVmList('Yükleniyor…', null);
    let h;
    try { h = await App.api('/api/hosts/' + hostId); } catch (e) { return; }
    App.showVmList(h.name + ' — ' + (h.vms || []).length + ' VM', h.vms || []);
  },

  /** Host dizisini liste modalında göster; tıklayınca o host'un VM'leri. */
  showHostList(title, hosts) {
    document.getElementById('hostListTitle').textContent = title;
    const body = document.getElementById('hostListBody');
    bootstrap.Modal.getOrCreateInstance(document.getElementById('hostListModal')).show();
    if (!hosts || !hosts.length) {
      body.innerHTML = '<div class="text-muted small p-2">Host bulunamadı.</div>';
      return;
    }
    body.innerHTML = hosts.map(h => h.id == null
      ? '<div class="list-group-item d-flex justify-content-between align-items-center text-muted">' +
        '<span><i class="bi bi-server"></i> ' + App.esc(h.name) + '</span></div>'
      : '<button type="button" class="list-group-item list-group-item-action d-flex justify-content-between align-items-center" ' +
      'onclick="App.openHostFromList(' + h.id + ')">' +
      '<span><i class="bi bi-server"></i> ' + App.esc(h.name) + '</span>' +
      '<i class="bi bi-chevron-right text-muted"></i></button>').join('');
  },

  /** Host listesinden host → liste modalını kapat, host'un VM'leri modalı. */
  openHostFromList(hostId) {
    bootstrap.Modal.getOrCreateInstance(document.getElementById('hostListModal')).hide();
    App.hostVms(hostId);
  },
};

/* ===== Global tema (tüm sayfalar): koyu/açık geçiş + kalıcı tercih ===== */
App.toggleTheme = function () {
  const next = localStorage.getItem('vmi-dash-theme') === 'light' ? 'dark' : 'light';
  try { localStorage.setItem('vmi-dash-theme', next); } catch (e) {}
  location.reload();
};
(function () {
  const btn = document.getElementById('btnThemeGlobal');
  if (!btn) return;
  const light = localStorage.getItem('vmi-dash-theme') === 'light';
  const i = btn.querySelector('i');
  if (i) i.className = light ? 'bi bi-sun' : 'bi bi-moon-stars';
  btn.title = light ? 'Koyu temaya geç' : 'Açık temaya geç';
  btn.addEventListener('click', App.toggleTheme);
})();
