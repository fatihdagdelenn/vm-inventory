/**
 * Assistant (phase 185). One conversation, two places: the full page
 * (/assistant) and the side panel on every other page (Ctrl+K).
 *
 * A typed question goes to the model as a background job; everything else -
 * removing a condition, sorting, opening a bar, "show more", saved chats -
 * edits the plan and asks the database directly (/api/assistant/run).
 * A saved chat holds questions and plans only, so opening it shows fresh data.
 */
const Ask = {
  chats: [], chat: null,        // chat: {id, title, t, turns: [{q, typed, plan, a, err, sec}]}
  job: null, page: false, _oc: null,

  $(id) { return document.getElementById(id); },
  tr() { return I18N.lang !== 'en'; },

  /* ---------------- start ---------------- */
  async init() {
    const q = Ask.$('askQ');
    if (!q) return;
    Ask.page = !!Ask.$('askPage');
    Ask.restore();
    Ask.bind();
    if (Ask.page) { Ask.render(); q.focus(); await Ask.loadChats(); Ask.warm(); }
    else {
      const el = Ask.$('askPanel');
      Ask._oc = new bootstrap.Offcanvas(el, { scroll: true, backdrop: false });
      el.addEventListener('show.bs.offcanvas', () => { if (!Ask._drawn) { Ask._drawn = true; Ask.render(); Ask.loadChats(); Ask.warm(); } });
      el.addEventListener('shown.bs.offcanvas', () => { q.focus(); Ask.toEnd(); });
      Ask.$('btnAsk').addEventListener('click', () => Ask._oc.toggle());
    }
  },
  warm() { App.api('/api/assistant/warm', { method: 'POST' }).catch(() => {}); },
  fresh() { return { id: Date.now().toString(36) + Math.random().toString(36).slice(2, 6), title: '', t: Date.now(), turns: [] }; },

  /* the open conversation follows the tab from page to page, answers included */
  restore() { try { Ask.chat = JSON.parse(sessionStorage.getItem('vmi-ask2')); } catch (e) { /* ok */ } if (!Ask.chat || !Array.isArray(Ask.chat.turns)) Ask.chat = Ask.fresh(); },
  keep() {
    try { sessionStorage.setItem('vmi-ask2', JSON.stringify(Ask.chat)); }
    catch (e) { try { sessionStorage.setItem('vmi-ask2', JSON.stringify(Object.assign({}, Ask.chat, { turns: Ask.chat.turns.map(x => ({ q: x.q, typed: x.typed, plan: x.plan })) }))); } catch (e2) { /* full */ } }
  },
  async loadChats() {
    let v = null; try { v = JSON.parse(await App.userGet('ask-chats') || '[]'); } catch (e) { v = []; }
    Ask.chats = Array.isArray(v) ? v : []; Ask._loaded = true; Ask.drawChats();
  },
  store() {
    Ask.keep();
    if (!Ask._loaded) return;
    const c = Ask.chat, slim = { id: c.id, title: c.title, t: Date.now(), turns: c.turns.filter(x => x.plan).slice(-25).map(x => ({ q: x.q, typed: x.typed, plan: x.plan })) };
    Ask.chats = Ask.chats.filter(x => x.id !== c.id);
    if (slim.turns.length) Ask.chats.unshift(slim);
    Ask.chats = Ask.chats.slice(0, 40);
    Ask.putChats(); Ask.drawChats();
  },
  putChats() { App.api('/api/user-settings/ask-chats', { method: 'PUT', body: { value: JSON.stringify(Ask.chats) } }).catch(() => {}); },
  drawChats() {
    const box = Ask.$('askChats'); if (!box) return;
    const day = d => { const n = Math.floor((new Date().setHours(0, 0, 0, 0) - new Date(d).setHours(0, 0, 0, 0)) / 864e5); return n <= 0 ? t('as.today', 'Bugün') : n < 7 ? t('as.week', 'Son 7 gün') : t('as.older', 'Daha eski'); };
    let last = '';
    box.innerHTML = Ask.chats.map(c => {
      const g = day(c.t), h = g !== last ? '<h6>' + g + '</h6>' : ''; last = g;
      return h + '<div class="as-chat' + (c.id === Ask.chat.id ? ' active' : '') + '"><button type="button" data-chat="' + App.esc(c.id) + '" title="' + App.esc(c.title) + '">' + App.esc(c.title) + '</button><button type="button" class="as-del" data-del="' + App.esc(c.id) + '" title="' + t('as.del', 'Sil') + '"><i class="bi bi-trash"></i></button></div>';
    }).join('');
  },
  async openChat(id) {
    const c = Ask.chats.find(x => x.id === id); if (!c) return;
    Ask.stop(); Ask.chat = JSON.parse(JSON.stringify(c)); Ask.render(); Ask.drawChats();
    Ask.$('askPage') && Ask.$('askPage').classList.remove('side');
    const mine = Ask.chat;
    for (const x of mine.turns) {
      if (Ask.chat !== mine) return;
      try { x.a = await Ask.run(x.plan, x.q); x.plan = x.a.plan; } catch (e) { x.err = e.message; }
      Ask.redraw(x);
    }
    Ask.keep(); Ask.toEnd();
  },
  newChat() { Ask.stop(); Ask.chat = Ask.fresh(); Ask.keep(); Ask.render(); Ask.drawChats(); Ask.$('askQ').focus(); },

  /* ---------------- asking ---------------- */
  run(plan, q) { return App.api('/api/assistant/run', { method: 'POST', body: { plan: plan, q: q || '', lang: I18N.lang } }); },
  add(x) { if (!Ask.chat.title) Ask.chat.title = x.q.slice(0, 80); Ask.chat.turns.push(x); if (Ask.chat.turns.length === 1) Ask.render(); else Ask.append(x); return x; },

  async send(text) {
    const inp = Ask.$('askQ'), q = (text || inp.value).trim();
    if (!q || Ask.job) return;
    inp.value = ''; Ask.grow(); Ask.names([]);
    const hist = Ask.chat.turns.filter(x => x.a && x.plan && !x.a.help && !x.a.steps).slice(-2).map(x => ({ q: x.q, typed: !!x.typed, plan: x.plan }));
    const mine = Ask.job = { id: null }, x = Ask.add({ q: q, typed: true, wait: true });
    Ask.busy();
    try {
      const r0 = await App.api('/api/assistant/ask', { method: 'POST', body: { q: q, history: hist, lang: I18N.lang } });
      mine.id = r0.id;
      const j = r0.result ? { state: 'done', result: r0.result } : await Ask.wait(mine.id, () => Ask.job !== mine, s => { const c = Ask.node(x) && Ask.node(x).querySelector('.as-sec'); if (c) c.textContent = Math.round(s) + ' ' + t('as.sec', 'sn'); });
      if (!j) return;
      if (j.state === 'done') { x.a = j.result; x.plan = j.result.plan; x.sec = j.seconds; Ask.launch(x); } else x.err = j.error;
    } catch (e) { x.err = e.message || t('as.fail', 'Cevap alınamadı'); }
    if (Ask.job !== mine) return;
    delete x.wait; Ask.job = null; Ask.busy(); Ask.redraw(x); Ask.store(); Ask.toTurn(x);
  },
  /** "bağlan": the page opens in a new tab, once, only right after the question. The browser may refuse; the button stays. */
  launch(x) {
    const u = x.a.open; delete x.a.open;
    if (!u || !/^https?:\/\//i.test(u)) return;
    const w = window.open('', '_blank');
    if (w) { w.opener = null; w.location.replace(u); } else x.a.notes.push(t('as.blocked', 'Tarayıcı yeni sekmeyi engelledi: düğmeye basın ya da bu site için açılır pencerelere izin verin.'));
  },
  links(ls) {
    return '<div class="as-links">' + ls.map(r => '<div><span class="as-lk"><b>' + (r.state ? '<i class="as-led s-' + App.esc(r.state) + '"></i>' : '') + App.esc(r.name) + '</b><small>' + App.esc(r.sub) + '</small></span><span class="as-lb">' +
      r.items.filter(i => /^https?:\/\//i.test(i.u)).map((i, n) => '<a class="btn btn-sm ' + (n ? 'btn-outline-secondary' : 'btn-primary') + '" href="' + App.esc(i.u) + '" target="_blank" rel="noopener noreferrer" title="' + App.esc(i.u) + '">' + App.esc(i.l) + ' <i class="bi bi-box-arrow-up-right"></i></a>').join('') + '</span></div>').join('') + '</div>';
  },
  /** A new turn that needs no model (bar, suggestion, row). */
  async go(plan, label) {
    if (Ask.job) return;
    const x = Ask.add({ q: label, typed: false, wait: true });
    try { x.a = await Ask.run(plan, label); x.plan = x.a.plan; } catch (e) { x.err = e.message; }
    delete x.wait; Ask.redraw(x); Ask.store(); Ask.toTurn(x);
  },
  /** Change the answer in place (condition, order, more rows). */
  async edit(x, change) {
    const p = JSON.parse(JSON.stringify(x.plan)); change(p);
    const nd = Ask.node(x); nd.classList.add('as-load');
    try { x.a = await Ask.run(p, x.q); x.plan = x.a.plan; x.sec = null; Ask.store(); } catch (e) { /* toast shown */ }
    Ask.redraw(x);
  },
  async wait(id, gone, tick) {
    let misses = 0;
    for (;;) {
      await new Promise(ok => setTimeout(ok, 700));
      if (gone()) return null;
      let j;
      try {
        const res = await fetch('/api/assistant/jobs/' + id);
        if (res.status === 404) return { state: 'error', error: t('as.lost', 'Uygulama yeniden başlamış, soruyu tekrar sorun.') };
        if (!res.ok) throw new Error('HTTP ' + res.status);
        j = await res.json(); misses = 0;
      } catch (e) { if (++misses > 5) return { state: 'error', error: t('as.fail', 'Cevap alınamadı') }; continue; }
      if (j.state !== 'running') return j;
      tick(j.seconds, j);
    }
  },
  stop() {
    const j = Ask.job; if (!j) return;
    Ask.job = null; Ask.busy();
    if (j.id) App.api('/api/assistant/jobs/' + j.id + '/stop', { method: 'POST' }).catch(() => {});
    const x = Ask.chat.turns[Ask.chat.turns.length - 1];
    if (x && x.wait) { delete x.wait; x.err = t('as.stopped', 'Durduruldu'); Ask.redraw(x); }
    Ask.keep();
  },
  busy() { const b = Ask.$('askSend'); b.innerHTML = '<i class="bi ' + (Ask.job ? 'bi-stop-fill' : 'bi-arrow-up') + '"></i>'; b.title = Ask.job ? t('as.stop', 'Durdur') : t('as.btn', 'Sor'); },

  /* ---------------- values ---------------- */
  num(v) { return Number(v).toLocaleString(Ask.tr() ? 'tr-TR' : 'en-US', { maximumFractionDigits: 1 }); },
  STATE() {
    return { running: ['ok', t('as.sRun', 'Çalışıyor')], stopped: ['off', t('as.sOff', 'Kapalı')], suspended: ['warn', t('as.sSus', 'Askıda')], online: ['ok', t('as.sOn', 'Çevrimiçi')], offline: ['bad', t('as.sDown', 'Erişilemiyor')],
      maintenance: ['warn', t('as.sMaint', 'Bakımda')], eol: ['bad', t('as.sEol', 'Bitti')], soon: ['warn', t('as.sSoon', 'Yakında bitiyor')], supported: ['ok', t('as.sSup', 'Destekli')], extended: ['ok', t('as.sExt', 'Uzatılmış')], unknown: ['off', t('as.sUnk', 'Bilinmiyor')],
      none: ['off', t('as.sNone', 'Yok')], success: ['ok', t('as.sSucc', 'Başarılı')], error: ['bad', t('as.sErr', 'Hatalı')], degraded: ['warn', t('as.sDeg', 'Eksik host')], critical: ['bad', t('as.sCrit', 'Kritik')], high: ['bad', t('as.sHigh', 'Yüksek')], medium: ['warn', t('as.sMed', 'Orta')], low: ['off', t('as.sLow', 'Düşük')], active: ['ok', t('as.sAct', 'Aktif')] };
  },
  val(v, kind) {
    const E = App.esc;
    if (v === null || v === undefined || v === '') return '<span class="as-nil">—</span>';
    if (kind === 'gb') return v >= 1024 ? Ask.num(v / 1024) + ' TB' : Ask.num(v) + ' GB';
    if (kind === 'pct') return '<span class="as-pct"><b><i class="' + (v >= 90 ? 'bad' : v >= 75 ? 'warn' : '') + '" style="width:' + Math.min(100, v) + '%"></i></b>' + (Ask.tr() ? '%' + Math.round(v) : Math.round(v) + '%') + '</span>';
    if (kind === 'days') return Ask.num(v) + ' ' + t('as.day', 'gün');
    if (kind === 'date') return E(String(v).length > 10 ? App.fmtDate(v) : String(v).split('-').reverse().join('.'));
    if (kind === 'yesno') return v === 'yes' ? t('as.yes', 'Evet') : t('as.no', 'Hayır');
    if (kind === 'state') { const s = Ask.STATE()[v]; return s ? '<span class="as-st ' + s[0] + '">' + E(s[1]) + '</span>' : E(v); }
    if (kind === 'num') return Ask.num(v);
    return E(v);
  },

  /* ---------------- drawing ---------------- */
  node(x) { return document.querySelector('#askBody [data-turn="' + Ask.chat.turns.indexOf(x) + '"]'); },
  toEnd() { const b = Ask.$('askBody'); b.scrollTop = b.scrollHeight; },
  toTurn(x) { const n = Ask.node(x), b = Ask.$('askBody'); if (n) b.scrollTo({ top: b.scrollTop + n.getBoundingClientRect().top - b.getBoundingClientRect().top - 14, behavior: 'smooth' }); },
  turnHtml(x, i) { return '<article class="as-turn" data-turn="' + i + '">' + Ask.turnIn(x) + '</article>'; },
  turnIn(x) {
    return '<div class="as-q"><span>' + App.esc(x.q) + '</span>' + (x.typed ? '<button type="button" data-do="again" title="' + t('as.editQ', 'Soruyu düzenle') + '"><i class="bi bi-pencil"></i></button>' : '') + '</div>' + Ask.answer(x);
  },
  append(x) { Ask.$('askBody').insertAdjacentHTML('beforeend', Ask.turnHtml(x, Ask.chat.turns.length - 1)); Ask.toEnd(); },
  redraw(x) { const n = Ask.node(x); if (n) { n.classList.remove('as-load'); n.innerHTML = Ask.turnIn(x); } },

  answer(x) {
    const E = App.esc, a = x.a;
    if (x.err) return '<div class="as-a as-err"><i class="bi bi-exclamation-circle"></i> ' + E(x.err) + '</div>';
    if (!a) return '<div class="as-a as-wait"><span class="as-dots"><i></i><i></i><i></i></span><span>' + (x.typed ? t('as.think', 'Soru anlaşılıyor') : t('as.look', 'Envantere bakılıyor')) + '</span><span class="as-sec"></span></div>';
    const chips = (a.chips || []).map((c, i) => '<span class="as-chip">' + E(c.label) + '<button type="button" data-do="chip" data-i="' + i + '" title="' + t('as.chipDel', 'Bu koşulu kaldır') + '">×</button></span>').join('');
    const foot = [
      a.table && a.total > a.table.rows.length && a.limit < 200 ? '<button type="button" data-do="more"><i class="bi bi-chevron-down"></i> ' + t('as.more', 'Daha fazla') + ' <em>' + a.table.rows.length + ' / ' + Ask.num(a.total) + '</em></button>' : '',
      a.url && /^\//.test(a.url) ? '<a href="' + E(a.url) + '"><i class="bi bi-box-arrow-up-right"></i> ' + (a.steps ? t('as.goPage', 'Sayfaya git') : t('as.open', 'Sayfada aç')) + '</a>' : '',
      a.table || a.groups ? '<button type="button" data-do="excel"><i class="bi bi-file-earmark-excel"></i> Excel</button>' : '',
      a.plan && !a.steps ? '<button type="button" data-do="copy" title="' + t('as.copyT', 'Soruyu ve anlaşılan aramayı kopyala (yanlış anladıysa bildirmek için)') + '"><i class="bi bi-clipboard"></i></button>' : '',
      x.sec ? '<span class="as-time">' + E(String(x.sec)) + ' ' + t('as.sec', 'sn') + '</span>' : ''].join('');
    return '<div class="as-a">' + (chips ? '<div class="as-chips"><span>' + t('as.got', 'Anladığım') + '</span>' + chips + '</div>' : '') +
      '<p class="as-say">' + E(a.text) + '</p>' +
      ((a.facts || []).length ? '<div class="as-facts">' + a.facts.map(f => '<div><b>' + E(f[1]) + '</b><span>' + E(f[0]) + '</span></div>').join('') + '</div>' : '') +
      (a.steps ? '<ol class="as-steps' + (a.help ? ' plain' : '') + '">' + a.steps.map(s => '<li>' + E(s) + '</li>').join('') + '</ol>' : '') +
      ((a.links || []).length ? Ask.links(a.links) : '') + (a.cards ? Ask.cards(a.cards) : '') + (a.warn ? Ask.warn(a.warn) : '') + (a.series ? Ask.chart(a.series) : '') +
      (a.profile ? '<dl class="as-prof">' + a.profile.map(i => '<div class="' + (i.hit ? 'hit' : '') + '"><dt>' + E(i.l) + '</dt><dd>' + Ask.val(i.v, i.t) + '</dd></div>').join('') + '</dl>' + (a.vm ? '<button type="button" class="btn btn-sm btn-outline-primary" data-vm="' + a.vm + '"><i class="bi bi-card-list"></i> ' + t('as.vmFull', 'VM detayı') + '</button>' : '') : '') +
      ((a.log || []).length ? '<div class="as-log"><h6>' + t('as.log', 'Son değişiklikler') + '</h6>' + a.log.map(l => '<div><span>' + E(l.text) + '</span><small>' + E([l.who, App.fmtDate(l.date)].filter(Boolean).join(' · ')) + '</small></div>').join('') + '</div>' : '') +
      (a.groups ? Ask.bars(a.groups) : '') + (a.table ? Ask.table(a) : '') +
      (a.notes || []).map(n => '<div class="as-note"><i class="bi bi-info-circle"></i> ' + E(n) + '</div>').join('') +
      (foot ? '<div class="as-foot">' + foot + '</div>' : '') +
      ((a.next || []).length ? '<div class="as-next">' + a.next.map((n, i) => '<button type="button" data-do="next" data-i="' + i + '">' + E(n.label) + '</button>').join('') + '</div>' : '') + '</div>';
  },
  cards(cs) { return '<div class="as-cards">' + cs.map((c, i) => '<' + (c.plan ? 'button type="button" data-do="card" data-i="' + i + '"' : 'div') + ' class="as-card ' + (c.tone || '') + '"><span>' + App.esc(c.l) + '</span><b>' + App.esc(c.v) + '</b><small>' + App.esc(c.s) + '</small></' + (c.plan ? 'button' : 'div') + '>').join('') + '</div>'; },
  warn(ws) { return ws.length ? '<div class="as-warn">' + ws.map((w, i) => '<button type="button" data-do="warn" data-i="' + i + '" class="s' + w.sev + '"><b>' + Ask.num(w.n) + '</b><span>' + App.esc(w.text) + '</span><i class="bi bi-chevron-right"></i></button>').join('') + '</div>' : ''; },
  bars(g) {
    const cut = 15, max = Math.max(...g.items.map(i => i.value), 0) || 1;
    return (g.measure ? '<div class="as-meas">' + App.esc(g.measure) + '</div>' : '') + '<div class="as-bars">' + g.items.map((i, n) => '<button type="button" data-do="bar" data-i="' + n + '"' + (n >= cut ? ' class="d-none"' : '') + ' title="' + App.esc(i.key) + '"><span>' + App.esc(i.key) + '</span><b><i style="width:' + Math.max(i.value ? 1.5 : 0, 100 * i.value / max) + '%"></i></b><em>' +
      (g.kind === 'pct' ? (Ask.tr() ? '%' + Math.round(i.value) : Math.round(i.value) + '%') : g.kind === 'gb' ? Ask.val(i.value, 'gb') : g.kind === 'days' ? Ask.val(i.value, 'days') : Ask.num(i.value)) + '</em></button>').join('') + '</div>' +
      (g.items.length > cut ? '<button type="button" class="as-link" data-do="allbars">' + t('as.allBars', 'Tümünü göster') + ' (' + g.items.length + ')</button>' : '');
  },
  NOSORT: ['ip', 'mac', 'dns'],
  table(a) {
    const T = a.table, p = a.plan, E = App.esc, nums = { num: 1, gb: 1, pct: 1, days: 1 }, can = k => Ask.SORT.has(k);
    return '<div class="as-tw"><table class="as-tb"><thead><tr>' + T.cols.map(c => '<th class="' + (nums[c.t] ? 'n' : '') + (can(c.k) ? ' can' : '') + '"' + (can(c.k) ? ' data-do="sort" data-k="' + c.k + '"' : '') + '>' + E(c.l) + (p.sort === c.k ? ' <i class="bi bi-caret-' + (p.desc ? 'down' : 'up') + '-fill"></i>' : '') + '</th>').join('') + '</tr></thead><tbody>' +
      T.rows.map((r, i) => '<tr' + (r.vm || r.ask || r.url ? ' data-do="row" data-i="' + i + '" tabindex="0"' : '') + '>' + T.cols.map((c, j) => '<td class="' + (nums[c.t] ? 'n' : '') + ' k-' + c.k + '">' + (c.t === 'name' ? '<b>' + (r.state ? '<i class="as-led s-' + E(r.state) + '"></i>' : '') + E(r.c[j] || '—') + '</b>' : c.k === 'ip' && r.c[j] ? E(String(r.c[j]).split(',')[0]) : Ask.val(r.c[j], c.t)) + '</td>').join('') + '</tr>').join('') + '</tbody></table></div>';
  },
  SORT: new Set(['name', 'date', 'open_cves', 'cpu', 'ram', 'disk', 'cpu_usage', 'ram_usage', 'disk_usage', 'ram_free', 'disk_free', 'uptime', 'age', 'vm_count', 'host_count', 'vcpu_ratio']),
  COLORS: ['#2f81f7', '#e0a030', '#2aa583'],
  chart(s) {
    const W = Ask.page ? 980 : 520, H = 150, L = 34, n = s.x.length, X = i => L + (W - L - 8) * i / Math.max(1, n - 1), Y = v => 8 + (H - 30) * (1 - Math.min(100, v) / 100);
    const path = ys => { let d = '', pen = false; ys.forEach((v, i) => { if (v == null) { pen = false; return; } d += (pen ? 'L' : 'M') + X(i).toFixed(1) + ' ' + Y(v).toFixed(1); pen = true; }); return d; };
    const pc = v => v == null ? '—' : (Ask.tr() ? '%' + Math.round(v) : Math.round(v) + '%'), dt = d => d.split('-').reverse().slice(0, 2).join('.');
    return '<figure class="as-fig" data-series="' + App.esc(JSON.stringify(s)) + '"><figcaption><span>' + App.esc(s.title) + '</span><span class="as-leg">' + s.lines.map((l, i) => '<span><i style="background:' + Ask.COLORS[i] + '"></i>' + App.esc(l.l) + ' <b>' + pc(l.y[n - 1]) + '</b></span>').join('') + '</span></figcaption><svg viewBox="0 0 ' + W + ' ' + H + '">' +
      [0, 50, 100].map(v => '<line x1="' + L + '" x2="' + (W - 8) + '" y1="' + Y(v) + '" y2="' + Y(v) + '"/><text x="' + (L - 6) + '" y="' + (Y(v) + 4) + '" text-anchor="end">' + v + '</text>').join('') +
      '<text x="' + L + '" y="' + (H - 4) + '">' + dt(s.x[0]) + '</text><text x="' + (W - 8) + '" y="' + (H - 4) + '" text-anchor="end">' + dt(s.x[n - 1]) + '</text>' +
      s.lines.map((l, i) => '<path d="' + path(l.y) + '" stroke="' + Ask.COLORS[i] + '"/>').join('') + '<line class="as-cur" x1="-9" x2="-9" y1="8" y2="' + (H - 22) + '"/></svg></figure>';
  },
  hover(e) {
    const f = e.target.closest && e.target.closest('.as-fig'); if (!f) return;
    const s = f._s || (f._s = JSON.parse(f.dataset.series)), svg = f.querySelector('svg'), r = svg.getBoundingClientRect(), n = s.x.length, W = svg.viewBox.baseVal.width;
    const i = Math.max(0, Math.min(n - 1, Math.round(((e.clientX - r.left) / r.width * W - 34) / (W - 42) * (n - 1)))), x = 34 + (W - 42) * i / Math.max(1, n - 1);
    const c = f.querySelector('.as-cur'); c.setAttribute('x1', x); c.setAttribute('x2', x);
    f.querySelector('figcaption > span').textContent = s.x[i].split('-').reverse().join('.');
    f.querySelectorAll('.as-leg b').forEach((b, k) => { const v = s.lines[k].y[i]; b.textContent = v == null ? '—' : Ask.tr() ? '%' + Math.round(v) : Math.round(v) + '%'; });
  },

  EX() {
    return [
      ['bi-pc-display', t('as.c1', 'Makineler'), [t('as.e11', '16 GB üstü çalışan windows makineler'), t('as.e12', 'en çok RAM kullanan 5 makine'), t('as.e13', 'sahibe göre toplam RAM')]],
      ['bi-server', t('as.c2', 'Kapasite'), [t('as.e21', 'yeni makineyi hangi cluster\'a koyayım'), t('as.e22', 'depolama ne zaman dolar'), t('as.e23', 'boşta duran makineler')]],
      ['bi-shield-exclamation', t('as.c3', 'Güvenlik'), [t('as.e31', 'desteği biten işletim sistemleri cluster\'a göre'), t('as.e32', 'kritik CVE\'ler'), t('as.e33', 'aktif istismar edilen açığı olan makineler')]],
      ['bi-clock-history', t('as.c4', 'Kim, ne zaman'), [t('as.e41', 'bu hafta kim makine sildi'), t('as.e42', 'yedeği alınmayan makineler'), t('as.e43', '30 günden eski snapshot\'lar')]]];
  },
  async render() {
    const b = Ask.$('askBody'), ts = Ask.chat.turns;
    b.classList.toggle('as-home', !ts.length);
    if (ts.length) { b.innerHTML = ts.map(Ask.turnHtml).join(''); Ask.toEnd(); return; }
    b.innerHTML = '<div class="as-hello"><h2>' + t('as.hello', 'Envantere sorun') + '</h2><p>' + t('as.intro', 'Kendi cümlenizle yazın. Sayılar ve listeler doğrudan envanterden gelir.') + '</p></div><div id="askSum"></div><div class="as-ex">' +
      Ask.EX().map(c => '<section><h6><i class="bi ' + c[0] + '"></i> ' + App.esc(c[1]) + '</h6>' + c[2].map(q => '<button type="button" data-ex="' + App.esc(q) + '">' + App.esc(q) + '</button>').join('') + '</section>').join('') + '</div>';
    if (!Ask.page) return;
    try { const a = Ask.sum = await Ask.run({ target: 'summary' }); const s = Ask.$('askSum'); if (s) s.innerHTML = Ask.cards(a.cards) + Ask.warn(a.warn.slice(0, 4)); } catch (e) { /* the examples are enough */ }
  },

  /* ---------------- events ---------------- */
  grow() { const q = Ask.$('askQ'); q.style.height = 'auto'; q.style.height = Math.min(150, q.scrollHeight) + 'px'; },
  names(items) {
    const b = Ask.$('askNames'); Ask._n = items; Ask._ni = 0; b.classList.toggle('d-none', !items.length);
    const K = { name: t('as.kVm', 'makine'), host: 'host', cluster: 'cluster', datastore: 'datastore', platform: 'platform', device: t('as.kDev', 'fiziksel cihaz'), pool: 'pool', network: t('as.kNet', 'ağ'), tag: t('as.kTag', 'etiket'), owner: t('as.kOwn', 'sahip') };
    b.innerHTML = items.map((n, i) => '<button type="button" data-n="' + i + '" class="' + (i ? '' : 'active') + '"><span>' + App.esc(n.name) + '</span><em>' + App.esc(K[n.kind] || n.kind) + '</em></button>').join('') + (items.length ? '<small>' + t('as.tabKey', 'Tab ile tamamla') + '</small>' : '');
  },
  take(i) { const q = Ask.$('askQ'), n = Ask._n && Ask._n[i]; if (!n) return; const p = q.selectionStart, head = q.value.slice(0, p).replace(/[^\s]*$/, ''); q.value = head + n.name + ' ' + q.value.slice(p).replace(/^\s+/, ''); q.selectionStart = q.selectionEnd = head.length + n.name.length + 1; Ask.names([]); q.focus(); },
  async copy(x) {
    const s = t('as.cq', 'Soru') + ': ' + x.q + '\n' + t('as.cp', 'Anlaşılan') + ': ' + JSON.stringify(x.plan) + '\n' + t('as.ca', 'Cevap') + ': ' + x.a.text;
    try { await navigator.clipboard.writeText(s); } catch (e) { const a = document.createElement('textarea'); a.value = s; document.body.appendChild(a); a.select(); document.execCommand('copy'); a.remove(); }
    App.toast(t('as.copied', 'Kopyalandı'));
  },
  async excel(x, btn) {
    btn.disabled = true;
    try {
      const r = await fetch('/api/assistant/excel', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': App.getCookie('csrf_token') }, body: JSON.stringify({ plan: x.plan, lang: I18N.lang }) });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || 'HTTP ' + r.status);
      const u = URL.createObjectURL(await r.blob()), l = document.createElement('a');
      l.href = u; l.download = x.plan.target + '-' + new Date().toISOString().slice(0, 10) + '.xlsx'; document.body.appendChild(l); l.click(); l.remove(); setTimeout(() => URL.revokeObjectURL(u), 5000);
    } catch (e) { App.toast(e.message, 'danger'); }
    btn.disabled = false;
  },
  act(b, x) {
    const i = +b.dataset.i, a = x && x.a, what = b.dataset.do;
    if (what === 'card' || what === 'warn') { const s = a || Ask.sum, o = (what === 'card' ? s.cards : s.warn)[i]; return Ask.go(o.plan, what === 'card' ? o.l : o.n + ' ' + o.text); }
    if (what === 'again') { const q = Ask.$('askQ'); q.value = x.q; Ask.grow(); q.focus(); return; }
    if (what === 'chip') { const c = a.chips[i]; return Ask.edit(x, p => { delete p.limit; if (c.t === 'f') p.filters.splice(c.i, 1); else if (c.t === 'd') p.days = 0; else if (c.t === 'g') p.group_by = ''; else { p.sort = ''; p.desc = false; } }); }
    if (what === 'more') return Ask.edit(x, p => { p.limit = a.limit < 50 ? 50 : 200; });
    if (what === 'sort') { const k = b.dataset.k; return Ask.edit(x, p => { p.desc = p.sort === k ? !p.desc : k !== 'name'; p.sort = k; }); }
    if (what === 'next') return Ask.go(a.next[i].plan, a.next[i].label);
    if (what === 'bar') { const g = a.groups.items[i], p = JSON.parse(JSON.stringify(x.plan)); p.filters = p.filters.filter(f => f.field !== g.f.field).concat([g.f]); p.group_by = ''; delete p.limit; return Ask.go(p, g.key); }
    if (what === 'allbars') { b.previousElementSibling.querySelectorAll('.d-none').forEach(n => n.classList.remove('d-none')); b.remove(); return; }
    if (what === 'row') { const r = a.table.rows[i]; if (r.vm) App.vmDetail(r.vm); else if (r.ask) Ask.go(r.ask, String(r.c[0])); else location.href = r.url; return; }
    if (what === 'excel') return Ask.excel(x, b);
    if (what === 'copy') return Ask.copy(x);
  },
  bind() {
    const q = Ask.$('askQ'), body = Ask.$('askBody');
    Ask.$('askForm').addEventListener('submit', e => { e.preventDefault(); if (Ask.job) Ask.stop(); else Ask.send(); });
    let timer = null;
    q.addEventListener('input', () => {
      Ask.grow(); clearTimeout(timer);
      const w = (q.value.slice(0, q.selectionStart).match(/[^\s'’"]+$/) || [''])[0];
      if (w.length < 3) return Ask.names([]);
      timer = setTimeout(async () => { try { const r = await fetch('/api/assistant/names?q=' + encodeURIComponent(w)); const d = await r.json(); if (q.value.slice(0, q.selectionStart).endsWith(w)) Ask.names(d.items.filter(n => n.name.toLowerCase() !== w.toLowerCase()).slice(0, 6)); } catch (e) { /* ok */ } }, 180);
    });
    q.addEventListener('keydown', e => {
      const open = Ask._n && Ask._n.length;
      if (open && e.key === 'Tab') { e.preventDefault(); Ask.take(Ask._ni); }
      else if (open && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) { e.preventDefault(); Ask._ni = (Ask._ni + (e.key === 'ArrowDown' ? 1 : open - 1)) % open; Ask.$('askNames').querySelectorAll('button').forEach((b, i) => b.classList.toggle('active', i === Ask._ni)); }
      else if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); if (!Ask.job) Ask.send(); }
      else if (e.key === 'Escape' && open) { e.preventDefault(); Ask.names([]); }
      e.stopPropagation();
    });
    q.addEventListener('blur', () => setTimeout(() => Ask.names([]), 150));
    Ask.$('askNames').addEventListener('mousedown', e => { const b = e.target.closest('[data-n]'); if (b) { e.preventDefault(); Ask.take(+b.dataset.n); } });
    body.addEventListener('click', e => {
      const ex = e.target.closest('[data-ex]'), vm = e.target.closest('[data-vm]'), b = e.target.closest('[data-do]');
      if (ex) return Ask.send(ex.dataset.ex);
      if (vm) return App.vmDetail(+vm.dataset.vm);
      if (!b || String(window.getSelection()).length > 2 && b.dataset.do === 'row') return;
      const n = b.closest('[data-turn]'); Ask.act(b, n ? Ask.chat.turns[+n.dataset.turn] : null);
    });
    body.addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.matches('tr[data-do]')) e.target.click(); });
    body.addEventListener('mousemove', Ask.hover);
    const nw = Ask.$('askNew'); if (nw) nw.addEventListener('click', Ask.newChat);
    const ch = Ask.$('askChats'); if (ch) ch.addEventListener('click', e => {
      const d = e.target.closest('[data-del]'), c = e.target.closest('[data-chat]');
      if (d) { Ask.chats = Ask.chats.filter(x => x.id !== d.dataset.del); Ask.putChats(); if (d.dataset.del === Ask.chat.id) Ask.newChat(); else Ask.drawChats(); }
      else if (c) Ask.openChat(c.dataset.chat);
    });
    const sb = Ask.$('askSideBtn'); if (sb) sb.addEventListener('click', () => Ask.$('askPage').classList.toggle('side'));
    document.addEventListener('keydown', e => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); if (Ask._oc) Ask._oc.toggle(); else q.focus(); } });
  },
};
document.addEventListener('DOMContentLoaded', Ask.init);
