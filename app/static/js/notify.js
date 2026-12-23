/**
 * Administration -> Notifications (phase 179): channels, rules, open alerts
 * and the delivery log. Data comes from /api/notify in one call.
 */
const Notify = {
  data: null,
  view: 'alerts',

  ICONS: {email: 'bi-envelope', telegram: 'bi-telegram', matrix: 'bi-chat-square-text', slack: 'bi-slack',
          teams: 'bi-microsoft-teams', webhook: 'bi-braces'},
  typeName(k) {
    return {email: t('nt.t.email', 'E-posta'), telegram: 'Telegram', matrix: 'Matrix',
            slack: 'Slack / Mattermost', teams: 'Microsoft Teams', webhook: 'Webhook'}[k] || k;
  },
  /** [label, placeholder, hint] of a channel field. */
  field(type, name) {
    const F = {
      host: [t('nt.f.host', 'SMTP sunucusu'), 'mail.example.lan'],
      port: ['Port', '587'],
      security: [t('nt.f.security', 'Güvenlik'), ''],
      username: [t('nt.f.username', 'Kullanıcı adı'), t('nt.optional', 'isteğe bağlı')],
      password: [t('nt.f.password', 'Parola'), ''],
      sender: [t('nt.f.sender', 'Gönderen'), 'VM Envanter <envanter@example.lan>'],
      to: [t('nt.f.to', 'Alıcılar'), 'sistem@example.lan, nobet@example.lan', t('nt.h.to', 'Virgülle ayırın.')],
      bot_token: ['Bot token', '123456:ABC…', t('nt.h.bot', "Telegram'da @BotFather → /newbot. Botu gruba ekleyin.")],
      chat_id: ['Chat ID', '-1001234567890', t('nt.h.chat', 'Grupların kimliği eksiyle başlar. Botu ekledikten sonra gruba bir mesaj yazıp api.telegram.org/bot<token>/getUpdates çıktısından okuyabilirsiniz.')],
      topic_id: [t('nt.f.topic', 'Konu (topic) ID'), t('nt.optional', 'isteğe bağlı')],
      homeserver: [t('nt.f.homeserver', 'Homeserver adresi'), 'https://matrix.example.lan'],
      access_token: ['Access token', 'syt_…', t('nt.h.token', 'Bildirim için ayrı bir Matrix hesabı açın. Element: Ayarlar → Yardım ve Hakkında → Access Token.')],
      room_id: [t('nt.f.room', 'Oda'), '!abc123:example.lan', t('nt.h.room', 'Oda kimliği (!…) ya da takma adı (#…). Hesabı odaya davet edin; daveti uygulama kabul eder. Şifreli (E2EE) odada mesajlar şifresiz gider.')],
      url: [type === 'webhook' ? 'URL' : 'Webhook URL', 'https://…',
            type === 'teams' ? t('nt.h.teams', 'Teams kanalı → Workflows → "Webhook isteği alındığında bir kanala gönder" şablonunun verdiği adres.')
              : type === 'slack' ? t('nt.h.slack', 'Slack, Mattermost ya da Rocket.Chat gelen webhook adresi.')
              : t('nt.h.webhook', 'JSON olarak POST edilir (n8n, bilet sistemi, kendi servisiniz).')],
      secret: [t('nt.f.secret', 'İmza anahtarı'), t('nt.optional', 'isteğe bağlı'), t('nt.h.secret', 'X-VMI-Signature başlığında HMAC-SHA256 imzası gönderilir.')],
      bearer: ['Bearer token', t('nt.optional', 'isteğe bağlı')],
      proxy: ['Proxy', 'http://proxy.example.lan:3128', t('nt.h.proxy', 'Sunucu internete doğrudan çıkamıyorsa.')],
      verify_tls: [t('nt.f.verify', 'TLS sertifikasını doğrula'), ''],
    };
    return F[name] || [name, ''];
  },
  evName(key) {
    const e = (Notify.data.events || []).find(x => x.key === key);
    return e ? (I18N.lang === 'en' ? e.en : e.tr) : key;
  },
  sevDot(s) { return '<span class="nt-dot nt-' + App.esc(s || 'info') + '"></span>'; },

  async load() {
    try { Notify.data = await App.api('/api/notify'); } catch (e) { return; }
    Notify.renderHead(); Notify.renderChannels(); Notify.renderRules();
    Notify.loadLog();
  },

  /* ---------- header ---------- */
  renderHead() {
    const s = Notify.data.settings;
    document.getElementById('ntEnabled').checked = s.enabled;
    document.getElementById('ntLang').value = s.lang;
    const b = document.getElementById('ntBase');
    b.value = s.base_url || '';
    b.placeholder = location.origin;
    document.getElementById('ntBaseHint').classList.toggle('d-none', !!s.base_url);
    const m = document.getElementById('ntMuteBtn');
    const until = s.mute_until ? new Date(s.mute_until) : null;
    m.className = 'btn btn-sm dropdown-toggle ' + (until ? 'btn-warning' : 'btn-outline-secondary');
    m.innerHTML = '<i class="bi bi-bell-slash"></i> ' + (until
      ? t('nt.mutedUntil', 'Susturuldu: {t}').replace('{t}', App.fmtDate(s.mute_until))
      : t('nt.mute', 'Sustur (bakım)'));
    document.getElementById('ntMuteOff').classList.toggle('d-none', !until);
  },
  async saveSettings(body) {
    try { await App.api('/api/notify/settings', {method: 'PUT', body}); } catch (e) { Notify.load(); return; }
    App.toast(t('nt.saved', 'Kaydedildi'));
    Notify.load();
  },
  async mute(minutes) {
    try { await App.api('/api/notify/mute', {method: 'POST', body: {minutes}}); } catch (e) { return; }
    Notify.load();
  },

  /* ---------- channels ---------- */
  renderChannels() {
    const d = Notify.data, box = document.getElementById('ntChannels');
    if (!d.channels.length) {
      box.innerHTML = '<div class="nt-empty"><i class="bi bi-send"></i><div>' +
        t('nt.noChannel', 'Henüz kanal yok. Bildirimlerin gideceği yeri ekleyin.') + '</div></div>';
      return;
    }
    box.innerHTML = d.channels.map(c => {
      const c2 = c.config, where = {email: c2.to, telegram: c2.chat_id, matrix: c2.room_id, webhook: c2.url}[c.type] || '';
      const st = !c.enabled ? ['off', t('nt.off', 'Kapalı')]
        : c.last_error ? ['bad', t('nt.bad', 'Hata')]
        : c.last_ok_at ? ['ok', t('nt.ok', 'Çalışıyor')] : ['new', t('nt.untested', 'Denenmedi')];
      return '<div class="nt-row' + (c.enabled ? '' : ' nt-off') + '">' +
        '<i class="bi ' + Notify.ICONS[c.type] + ' nt-ic"></i>' +
        '<div class="nt-main"><div class="nt-name">' + App.esc(c.name) +
          ' <span class="nt-state nt-st-' + st[0] + '">' + st[1] + '</span></div>' +
          '<div class="nt-sub" title="' + App.esc(where) + '">' + App.esc(Notify.typeName(c.type)) + (where ? ' · ' + App.esc(where) : '') +
          (c.quiet_from ? ' · <i class="bi bi-moon"></i> ' + c.quiet_from + '–' + c.quiet_to : '') + '</div>' +
          (c.enabled && c.last_error ? '<div class="nt-err">' + App.esc(c.last_error) + '</div>' : '') + '</div>' +
        '<div class="nt-act">' +
          '<button class="btn btn-sm btn-outline-secondary" onclick="Notify.test(' + c.id + ', this)">' + t('nt.test', 'Test et') + '</button>' +
          '<button class="btn btn-sm btn-link" title="' + t('action.edit', 'Düzenle') + '" onclick="Notify.openChannel(' + c.id + ')"><i class="bi bi-pencil"></i></button>' +
          '<button class="btn btn-sm btn-link text-danger" title="' + t('action.delete', 'Sil') + '" onclick="Notify.delChannel(' + c.id + ')"><i class="bi bi-trash"></i></button>' +
        '</div></div>';
    }).join('');
  },
  async test(id, btn) {
    if (btn) btn.disabled = true;
    let r;
    try { r = await App.api('/api/notify/channels/' + id + '/test', {method: 'POST'}); }
    catch (e) { r = null; }
    if (btn) btn.disabled = false;
    if (r) App.toast(r.ok ? t('nt.testOk', 'Test mesajı gönderildi') : r.error, r.ok ? 'success' : 'danger');
    await Notify.load();
    return !!(r && r.ok);
  },
  openChannel(id, type) {
    const c = id ? Notify.data.channels.find(x => x.id === id) : null;
    Notify.ch = {id: c ? c.id : null, type: c ? c.type : (type || null)};
    document.getElementById('ntChTitle').textContent = c ? t('nt.editChannel', 'Kanalı Düzenle') : t('nt.addChannel', 'Kanal Ekle');
    document.getElementById('ntChTypes').innerHTML = c ? '' : Object.keys(Notify.data.types).map(k =>
      '<button type="button" class="nt-type' + (Notify.ch.type === k ? ' active' : '') + '" data-type="' + k + '">' +
      '<i class="bi ' + Notify.ICONS[k] + '"></i><span>' + App.esc(Notify.typeName(k)) + '</span></button>').join('');
    document.getElementById('ntChTypes').onclick = e => {
      const b = e.target.closest('.nt-type'); if (b) Notify.openChannel(null, b.dataset.type);
    };
    const form = document.getElementById('ntChForm');
    document.getElementById('ntChSave').classList.toggle('d-none', !Notify.ch.type);
    form.innerHTML = !Notify.ch.type ? '' : Notify.channelForm(Notify.ch.type, c);
    bootstrap.Modal.getOrCreateInstance(document.getElementById('ntChModal')).show();
  },
  channelForm(type, c) {
    const val = (n, d) => c && c.config[n] !== undefined ? c.config[n] : d;
    const inp = f => {
      const [label, ph, hint] = Notify.field(type, f.name), id = 'ntF_' + f.name;
      if (f.kind === 'bool') return '<div class="col-12"><div class="form-check form-switch">' +
        '<input class="form-check-input" type="checkbox" id="' + id + '"' + (val(f.name, f.default) ? ' checked' : '') + '>' +
        '<label class="form-check-label" for="' + id + '">' + label + '</label></div></div>';
      const lab = '<label class="form-label" for="' + id + '">' + label + (f.required ? ' <span class="nt-req">*</span>' : '') + '</label>';
      const wide = ['port', 'security', 'username', 'password', 'chat_id', 'topic_id'].includes(f.name) ? 'col-md-6' : 'col-12';
      let el;
      if (f.kind.startsWith('choice:')) {
        const names = {starttls: 'STARTTLS (587)', ssl: 'SSL / TLS (465)', none: t('nt.secNone', 'Yok (25)')};
        el = '<select class="form-select" id="' + id + '">' + f.kind.slice(7).split(',').map(o =>
          '<option value="' + o + '"' + (val(f.name, f.default) === o ? ' selected' : '') + '>' + (names[o] || o) + '</option>').join('') + '</select>';
      } else if (f.kind === 'secret') {
        const has = c && c.config['has_' + f.name];
        el = '<input type="password" autocomplete="new-password" class="form-control" id="' + id + '" placeholder="' +
          App.esc(has ? t('nt.secretSaved', '•••••• kayıtlı — değiştirmek için yazın') : ph) + '">';
      } else {
        el = '<input type="' + (f.kind === 'int' ? 'number' : 'text') + '" class="form-control" id="' + id + '" value="' +
          App.esc(String(val(f.name, f.default) ?? '')) + '" placeholder="' + App.esc(ph) + '">';
      }
      return '<div class="' + wide + '">' + lab + el + (hint ? '<div class="form-text">' + App.esc(hint) + '</div>' : '') + '</div>';
    };
    return '<div class="row g-3"><div class="col-12"><label class="form-label" for="ntF__name">' + t('nt.chName', 'Kanal adı') +
        ' <span class="nt-req">*</span></label><input class="form-control" id="ntF__name" maxlength="80" value="' +
        App.esc(c ? c.name : Notify.typeName(type)) + '"></div>' +
      Notify.data.types[type].map(inp).join('') +
      '<div class="col-12 nt-quiet"><label class="form-label">' + t('nt.quiet', 'Sessiz saatler') + '</label>' +
        '<div class="d-flex align-items-center gap-2"><input type="time" class="form-control" id="ntF__qf" value="' + (c ? c.quiet_from : '') + '">' +
        '<span>–</span><input type="time" class="form-control" id="ntF__qt" value="' + (c ? c.quiet_to : '') + '"></div>' +
        '<div class="form-text">' + t('nt.quietHint', 'Bu aralıkta yalnızca kritik bildirimler gider, diğerleri aralık bitince gönderilir. Boş: her zaman.') + '</div></div>' +
      '<div class="col-12"><div class="form-check form-switch"><input class="form-check-input" type="checkbox" id="ntF__on"' +
        (!c || c.enabled ? ' checked' : '') + '><label class="form-check-label" for="ntF__on">' + t('nt.active', 'Açık') + '</label></div></div></div>';
  },
  async saveChannel() {
    const g = n => document.getElementById('ntF_' + n), type = Notify.ch.type, config = {};
    Notify.data.types[type].forEach(f => { config[f.name] = f.kind === 'bool' ? g(f.name).checked : g(f.name).value.trim(); });
    const body = {type, name: g('_name').value.trim(), config, enabled: g('_on').checked, quiet_from: g('_qf').value, quiet_to: g('_qt').value};
    const btn = document.getElementById('ntChSave');
    btn.disabled = true;
    try {
      const c = await App.api('/api/notify/channels' + (Notify.ch.id ? '/' + Notify.ch.id : ''), {method: Notify.ch.id ? 'PUT' : 'POST', body});
      Notify.ch.id = c.id;                       // a second save edits instead of adding again
      await Notify.load();
      if (!c.enabled || await Notify.test(c.id)) bootstrap.Modal.getInstance(document.getElementById('ntChModal')).hide();
    } catch (e) { /* toast shown by App.api */ }
    btn.disabled = false;
  },
  async delChannel(id) {
    const c = Notify.data.channels.find(x => x.id === id);
    if (!confirm(t('nt.delChannel', '{ad} kanalı silinsin mi? Kurallardan da çıkarılır.').replace('{ad}', c.name))) return;
    try { await App.api('/api/notify/channels/' + id, {method: 'DELETE'}); } catch (e) { return; }
    Notify.load();
  },

  /* ---------- rules ---------- */
  paramText(r) {
    const p = r.params;
    return {datastore_full: '≥ ' + t('nt.pct', '%{n}').replace('{n}', p.pct), vm_disk_full: '≥ ' + t('nt.pct', '%{n}').replace('{n}', p.pct),
            snapshot_old: '≥ ' + p.days + ' ' + t('unit.day', 'gün'), backup_missing: '≥ ' + p.days + ' ' + t('unit.day', 'gün'),
            sync_failed: '≥ ' + p.minutes + ' ' + t('nt.min', 'dk'), login_failed: p.count + ' / ' + p.minutes + ' ' + t('nt.min', 'dk'),
            os_eol: p.soon ? t('nt.withSoon', 'yakında bitecekler dahil') : '',
            daily_summary: String(p.hour).padStart(2, '0') + ':00'}[r.event] || '';
  },
  renderRules() {
    const d = Notify.data, box = document.getElementById('ntRules');
    const missing = d.events.filter(e => e.recommended && !d.rules.some(r => r.event === e.key)).length;
    document.getElementById('ntRecBtn').classList.toggle('d-none', !d.channels.length || !missing);
    document.getElementById('ntRuleBtn').disabled = !d.channels.length;
    if (!d.rules.length) {
      box.innerHTML = '<div class="nt-empty"><i class="bi bi-sliders"></i><div>' + (d.channels.length
        ? t('nt.noRule', 'Henüz kural yok. Önerilen kurallarla başlayabilirsiniz.')
        : t('nt.noRule0', 'Önce bir kanal ekleyin, sonra neyin bildirileceğini seçin.')) + '</div></div>';
      return;
    }
    box.innerHTML = d.rules.map(r => {
      const chs = d.channels.filter(c => r.channels.includes(c.id));
      const bits = [r.name !== Notify.evName(r.event) ? Notify.evName(r.event) : '', Notify.paramText(r),
        r.clusters ? 'cluster: ' + r.clusters : '', r.exclude ? t('nt.except', 'hariç') + ': ' + r.exclude : '',
        !r.repeat_hours ? '' : r.repeat_hours % 24 ? t('nt.every', '{n} saatte bir hatırlatır').replace('{n}', r.repeat_hours)
          : t('nt.everyD', '{n} günde bir hatırlatır').replace('{n}', r.repeat_hours / 24)].filter(Boolean);
      return '<div class="nt-row' + (r.enabled ? '' : ' nt-off') + '">' +
        '<div class="form-check form-switch mb-0"><input class="form-check-input" type="checkbox" title="' + t('nt.active', 'Açık') + '"' +
          (r.enabled ? ' checked' : '') + ' onchange="Notify.toggleRule(' + r.id + ', this.checked)"></div>' +
        '<div class="nt-main"><div class="nt-name">' + App.esc(r.name) +
          (r.open ? ' <span class="nt-state nt-st-open">' + r.open + ' ' + t('nt.open', 'açık') + '</span>' : '') + '</div>' +
          '<div class="nt-sub">' + App.esc(bits.join(' · ')) + '</div></div>' +
        '<div class="nt-chs">' + (chs.length ? chs.map(c => '<i class="bi ' + Notify.ICONS[c.type] + (c.enabled ? '' : ' nt-off') + '" title="' + App.esc(c.name) + '"></i>').join('')
          : '<span class="nt-err">' + t('nt.noTarget', 'kanal yok') + '</span>') + '</div>' +
        '<div class="nt-act"><button class="btn btn-sm btn-link" title="' + t('action.edit', 'Düzenle') + '" onclick="Notify.openRule(' + r.id + ')"><i class="bi bi-pencil"></i></button>' +
          '<button class="btn btn-sm btn-link text-danger" title="' + t('action.delete', 'Sil') + '" onclick="Notify.delRule(' + r.id + ')"><i class="bi bi-trash"></i></button></div></div>';
    }).join('');
  },
  async recommended() {
    let r;
    try { r = await App.api('/api/notify/rules/recommended', {method: 'POST'}); } catch (e) { return; }
    App.toast(t('nt.recAdded', '{n} kural eklendi').replace('{n}', r.added));
    Notify.load();
  },
  async toggleRule(id, on) {
    const r = Notify.data.rules.find(x => x.id === id);
    try { await App.api('/api/notify/rules/' + id, {method: 'PUT', body: Object.assign({}, r, {enabled: on})}); } catch (e) { /* toast */ }
    Notify.load();
  },
  async delRule(id) {
    const r = Notify.data.rules.find(x => x.id === id);
    if (!confirm(t('nt.delRule', '{ad} kuralı silinsin mi?').replace('{ad}', r.name))) return;
    try { await App.api('/api/notify/rules/' + id, {method: 'DELETE'}); } catch (e) { return; }
    Notify.load();
  },
  openRule(id) {
    const d = Notify.data, r = id ? d.rules.find(x => x.id === id) : null;
    Notify.rl = {id: r ? r.id : null};
    document.getElementById('ntRlTitle').textContent = r ? t('nt.editRule', 'Kuralı Düzenle') : t('nt.addRule', 'Kural Ekle');
    const kinds = {state: t('nt.kState', 'Durum — başlayınca haber verir, bitince kapatır'),
                   history: t('nt.kHistory', 'Olay — her gerçekleştiğinde'), daily: t('nt.kDaily', 'Özet')};
    document.getElementById('ntREvent').innerHTML = Object.keys(kinds).map(k => '<optgroup label="' + kinds[k] + '">' +
      d.events.filter(e => e.kind === k).map(e => '<option value="' + e.key + '"' + (r && r.event === e.key ? ' selected' : '') + '>' +
        App.esc(Notify.evName(e.key)) + '</option>').join('') + '</optgroup>').join('');
    document.getElementById('ntRName').value = r ? r.name : '';
    document.getElementById('ntRClusters').value = r ? r.clusters : '';
    document.getElementById('ntRExclude').value = r ? r.exclude : '';
    document.getElementById('ntRResolved').checked = r ? r.send_resolved : true;
    document.getElementById('ntRChannels').innerHTML = d.channels.map(c => '<label class="nt-pick"><input type="checkbox" value="' + c.id + '"' +
      (!r || r.channels.includes(c.id) ? ' checked' : '') + '><span><i class="bi ' + Notify.ICONS[c.type] + '"></i> ' + App.esc(c.name) + '</span></label>').join('');
    Notify.ruleEvent(r);
    bootstrap.Modal.getOrCreateInstance(document.getElementById('ntRlModal')).show();
  },
  /** Fields that depend on the chosen event. */
  ruleEvent(r) {
    const e = Notify.data.events.find(x => x.key === document.getElementById('ntREvent').value);
    const label = {pct: t('nt.p.pct', 'Doluluk sınırı (%)'), days: t('nt.p.days', 'Kaç günden eski'), minutes: e.key === 'login_failed'
                     ? t('nt.p.window', 'Kaç dakika içinde') : t('nt.p.minutes', 'Kaç dakikadır başarısız'),
                   count: t('nt.p.count', 'Deneme sayısı'), hour: t('nt.p.hour', 'Saat (0-23)'), soon: t('nt.p.soon', 'Desteği yakında bitecekleri de bildir')};
    if (e.key === 'backup_missing') label.days = t('nt.p.bdays', 'Kaç gündür yedeği yok');
    document.getElementById('ntRParams').innerHTML = Object.entries(e.params).map(([n, p]) => {
      const v = r && r.params[n] !== undefined ? r.params[n] : p.default;
      return typeof p.default === 'boolean'
        ? '<div class="col-12"><div class="form-check form-switch"><input class="form-check-input" type="checkbox" data-p="' + n + '" id="ntP_' + n + '"' + (v ? ' checked' : '') + '><label class="form-check-label" for="ntP_' + n + '">' + label[n] + '</label></div></div>'
        : '<div class="col-md-6"><label class="form-label" for="ntP_' + n + '">' + label[n] + '</label><input type="number" class="form-control" data-p="' + n + '" id="ntP_' + n + '" min="' + p.min + '" max="' + p.max + '" value="' + v + '"></div>';
    }).join('');
    document.getElementById('ntRName').placeholder = Notify.evName(e.key);
    document.getElementById('ntRClWrap').classList.toggle('d-none', !e.clustered);
    document.getElementById('ntRStateOpts').classList.toggle('d-none', e.kind !== 'state');
    document.getElementById('ntRResWrap').classList.toggle('d-none', !e.resolves);
    const rep = document.getElementById('ntRRepeat'), want = r ? r.repeat_hours : e.repeat;
    const opts = [0, 1, 4, 12, 24, 72, 168]; if (!opts.includes(want)) opts.push(want);
    rep.innerHTML = opts.map(h => '<option value="' + h + '"' + (h === want ? ' selected' : '') + '>' + (h === 0 ? t('nt.once', 'Hatırlatma, bir kez bildir')
      : h % 24 === 0 ? t('nt.everyDay', '{n} günde bir').replace('{n}', h / 24) : t('nt.everyHour', '{n} saatte bir').replace('{n}', h)) + '</option>').join('');
    document.getElementById('ntPreview').innerHTML = '';
  },
  ruleBody() {
    const g = id => document.getElementById(id), params = {};
    document.querySelectorAll('#ntRParams [data-p]').forEach(i => { params[i.dataset.p] = i.type === 'checkbox' ? i.checked : i.value; });
    const old = Notify.rl.id ? Notify.data.rules.find(x => x.id === Notify.rl.id) : null;
    return {event: g('ntREvent').value, name: g('ntRName').value.trim() || Notify.evName(g('ntREvent').value), params,
            clusters: g('ntRClWrap').classList.contains('d-none') ? '' : g('ntRClusters').value.trim(), exclude: g('ntRExclude').value.trim(),
            repeat_hours: parseInt(g('ntRRepeat').value, 10), send_resolved: g('ntRResolved').checked, enabled: old ? old.enabled : true,
            channels: [...document.querySelectorAll('#ntRChannels input:checked')].map(i => parseInt(i.value, 10))};
  },
  async preview() {
    let r;
    try { r = await App.api('/api/notify/rules/preview', {method: 'POST', body: Notify.ruleBody()}); } catch (e) { return; }
    const head = r.kind === 'history' ? t('nt.pv24', 'Son 24 saatte {n} olay bildirilirdi') : r.kind === 'daily' ? t('nt.pvDaily', 'Bugünkü özet')
      : t('nt.pvNow', 'Şu an {n} kayıt bu kurala uyuyor');
    document.getElementById('ntPreview').innerHTML = '<div class="nt-pv"><b>' + head.replace('{n}', r.count) + '</b>' +
      r.lines.map(x => '<div>' + App.esc(x) + '</div>').join('') +
      (r.kind !== 'daily' && r.count > r.lines.length ? '<div class="text-muted">… +' + (r.count - r.lines.length) + '</div>' : '') +
      (r.kind === 'state' && r.count ? '<div class="text-muted mt-1">' + t('nt.pvNote', 'Kaydedince bunların tümü tek mesajda bildirilir.') + '</div>' : '') + '</div>';
  },
  async saveRule() {
    const body = Notify.ruleBody();
    if (!body.channels.length) { App.toast(t('nt.pickChannel', 'En az bir kanal seçin'), 'warning'); return; }
    try { await App.api('/api/notify/rules' + (Notify.rl.id ? '/' + Notify.rl.id : ''), {method: Notify.rl.id ? 'PUT' : 'POST', body}); } catch (e) { return; }
    bootstrap.Modal.getInstance(document.getElementById('ntRlModal')).hide();
    Notify.load();
  },

  /* ---------- open alerts / delivery log ---------- */
  show(view) { Notify.view = view; Notify.loadLog(); },
  async loadLog() {
    document.querySelectorAll('#ntViews [data-view]').forEach(b => b.classList.toggle('active', b.dataset.view === Notify.view));
    const box = document.getElementById('ntLog');
    let d;
    try { d = await App.api('/api/notify/' + Notify.view); } catch (e) { return; }
    const empty = txt => '<div class="nt-empty"><i class="bi bi-check2-circle"></i><div>' + txt + '</div></div>';
    if (Notify.view === 'alerts') {
      document.getElementById('ntOpenN').textContent = d.total || '';
      box.innerHTML = !d.items.length ? empty(t('nt.noAlert', 'Açık uyarı yok.')) :
        '<div class="table-responsive"><table class="table mb-0 nt-table"><tbody>' + d.items.map(a => '<tr><td>' + Notify.sevDot(a.severity) +
          '<a href="' + App.esc(a.path || '#') + '">' + App.esc(a.text) + '</a></td><td class="text-muted">' + App.esc(a.rule) +
          '</td><td class="text-muted text-nowrap text-end">' + App.fmtDate(a.first_seen) + '</td></tr>').join('') + '</tbody></table></div>';
      return;
    }
    const st = {sent: ['ok', t('nt.sSent', 'Gönderildi')], queued: ['new', t('nt.sQueued', 'Bekliyor')], failed: ['bad', t('nt.sFailed', 'Gönderilemedi')]};
    box.innerHTML = !d.items.length ? empty(t('nt.noMsg', 'Henüz bildirim gönderilmedi.')) :
      '<div class="table-responsive"><table class="table mb-0 nt-table"><tbody>' + d.items.map(m => '<tr><td>' + Notify.sevDot(m.severity) +
        '<span title="' + App.esc(m.lines.join('\n')) + '">' + App.esc(m.title) + '</span>' +
        (m.error ? '<div class="nt-err">' + App.esc(m.error) + (m.next_try ? ' · ' + t('nt.nextTry', 'yeniden denenecek') + ': ' + App.fmtDate(m.next_try) : '') + '</div>' : '') +
        '</td><td class="text-muted">' + App.esc(m.channel) + '</td><td class="text-nowrap"><span class="nt-state nt-st-' + st[m.status][0] + '">' + st[m.status][1] + '</span>' +
        (m.status === 'failed' ? ' <button class="btn btn-link btn-sm p-0" onclick="Notify.retry(' + m.id + ')">' + t('nt.retry', 'Yeniden dene') + '</button>' : '') +
        '</td><td class="text-muted text-nowrap text-end">' + App.fmtDate(m.sent_at || m.created_at) + '</td></tr>').join('') + '</tbody></table></div>';
  },
  async retry(id) {
    try { await App.api('/api/notify/messages/' + id + '/retry', {method: 'POST'}); } catch (e) { return; }
    App.toast(t('nt.requeued', 'Kuyruğa alındı, bir dakika içinde denenecek'));
    Notify.loadLog();
  },

  init() {
    const g = id => document.getElementById(id);
    g('ntEnabled').addEventListener('change', e => Notify.saveSettings({enabled: e.target.checked}));
    g('ntLang').addEventListener('change', e => Notify.saveSettings({lang: e.target.value}));
    g('ntBase').addEventListener('change', e => Notify.saveSettings({base_url: e.target.value.trim()}));
    g('ntBaseUse').addEventListener('click', () => Notify.saveSettings({base_url: location.origin}));
    g('ntREvent').addEventListener('change', () => Notify.ruleEvent(null));
    document.querySelector('a[href="#tabNotify"]').addEventListener('shown.bs.tab', () => Notify.load());
    // /settings#tabNotify (link inside a notification) opens the tab
    const link = location.hash && document.querySelector('.nav-tabs a[href="' + CSS.escape(location.hash).replace('\\#', '#') + '"]');
    if (link) bootstrap.Tab.getOrCreateInstance(link).show();
  },
};
document.addEventListener('DOMContentLoaded', () => Notify.init());
