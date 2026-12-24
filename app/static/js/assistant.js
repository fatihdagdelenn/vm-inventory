/**
 * Assistant panel (phase 181), on every page when it is switched on.
 * A question becomes a job on the server; the panel polls until the answer is
 * ready, because a local model on CPU can take a while. The conversation lives
 * in sessionStorage only.
 */
const Ask = {
  log: [],                      // {q, a | err, sec}
  job: null,
  _oc: null,

  EX() {
    return [t('as.ex1', '16 GB üstü çalışan windows makineler'), t('as.ex2', 'desteği biten işletim sistemleri cluster\'a göre'),
            t('as.ex3', 'en çok RAM kullanan host\'lar'), t('as.ex4', 'geçen hafta kim makine sildi'), t('as.ex5', '30 günden eski snapshot\'lar')];
  },

  init() {
    try { Ask.log = JSON.parse(sessionStorage.getItem('vmi-ask') || '[]'); } catch (e) { Ask.log = []; }
    const el = document.getElementById('askPanel'), q = document.getElementById('askQ');
    if (!q) return;
    let open = () => q.focus();                 // the full page (/assistant) has no panel
    if (el) {
      Ask._oc = new bootstrap.Offcanvas(el, { scroll: true, backdrop: false });
      el.addEventListener('shown.bs.offcanvas', () => { q.focus(); Ask.bottom(); });
      open = () => Ask._oc.toggle();
      document.getElementById('btnAsk').addEventListener('click', open);
    }
    document.getElementById('askForm').addEventListener('submit', e => { e.preventDefault(); Ask.send(); });
    document.getElementById('askQ').addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); Ask.send(); } e.stopPropagation(); });
    document.getElementById('askClear').addEventListener('click', () => { Ask.stop(); Ask.log = []; Ask.save(); Ask.render(); });
    document.getElementById('askBody').addEventListener('click', e => {
      const ex = e.target.closest('[data-ex]'), vm = e.target.closest('[data-vm]');
      if (ex) { document.getElementById('askQ').value = ex.dataset.ex; Ask.send(); }
      else if (vm) App.vmDetail(+vm.dataset.vm);
      else if (e.target.closest('#askStop')) Ask.stop();
    });
    document.addEventListener('keydown', e => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); open(); }
    });
    Ask.render();
    if (!el) open();
  },

  save() { try { sessionStorage.setItem('vmi-ask', JSON.stringify(Ask.log.slice(-15))); } catch (e) { /* private mode */ } },
  bottom() { const b = document.getElementById('askBody'); b.scrollTop = b.scrollHeight; },

  async send() {
    const inp = document.getElementById('askQ'), q = inp.value.trim();
    if (!q || Ask.job) return;
    const hist = Ask.log.filter(x => x.a && x.a.plan && !x.a.help).slice(-2).map(x => ({ q: x.q, plan: x.a.plan }));
    const item = { q: q };
    inp.value = '';
    Ask.log.push(item); Ask.job = { id: null, t: Date.now() }; Ask.render();
    const mine = Ask.job;
    try {
      const r = await App.api('/api/assistant/ask', { method: 'POST', body: { q: q, history: hist, lang: I18N.lang } });
      mine.id = r.id;
      const j = await Ask.wait(r.id, () => Ask.job !== mine, s => { const c = document.getElementById('askSec'); if (c) c.textContent = Math.round(s) + ' ' + t('as.sec', 'sn'); });
      if (!j) return;
      if (j.state === 'done') { item.a = j.result; item.sec = j.seconds; } else item.err = j.error;
    } catch (e) { item.err = e.message || t('as.fail', 'Cevap alınamadı'); }
    if (Ask.job === mine) { Ask.job = null; Ask.save(); Ask.render(); }
  },

  /** Poll a job. `gone` ends it, `tick` gets the elapsed seconds and the job. */
  async wait(id, gone, tick) {
    let misses = 0;
    for (;;) {
      await new Promise(ok => setTimeout(ok, 900));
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
    Ask.job = null;
    if (j.id) App.api('/api/assistant/jobs/' + j.id + '/stop', { method: 'POST' }).catch(() => {});
    const last = Ask.log[Ask.log.length - 1];
    if (last && !last.a) last.err = t('as.stopped', 'Durduruldu');
    Ask.save(); Ask.render();
  },

  answer(x) {
    const E = App.esc, a = x.a;
    if (x.err) return '<div class="as-a as-err"><i class="bi bi-exclamation-circle"></i> ' + E(x.err) + '</div>';
    if (!a) return '<div class="as-a as-wait"><span class="as-dots"><i></i><i></i><i></i></span> <span id="askSec"></span><button type="button" class="btn btn-link btn-sm" id="askStop">' + t('as.stop', 'Durdur') + '</button></div>';
    const max = Math.max(1, ...(a.groups || []).map(g => g.rest ? 0 : g.count));
    return '<div class="as-a"><p>' + E(a.text) + '</p>' +
      ((a.facts || []).length ? '<div class="as-facts">' + a.facts.map(f => '<span>' + E(f[0]) + ' <b>' + E(f[1]) + '</b></span>').join('') + '</div>' : '') +
      (a.groups ? '<div class="as-groups">' + a.groups.map(g => '<div><span title="' + E(g.key) + '">' + E(g.key) + '</span><b class="as-bar"><i style="width:' + (g.rest ? 0 : Math.max(2, 100 * g.count / max)) + '%"></i></b><em>' + g.count + '</em></div>').join('') + '</div>' : '') +
      (a.rows || []).map(r => {
        const inner = '<span class="as-t">' + (r.state ? '<i class="as-led s-' + E(r.state) + '"></i>' : '') + E(r.title) + '</span><span class="as-v">' + E(r.value || '') + '</span><small>' + E([r.sub, r.time ? App.fmtDate(r.time) : ''].filter(Boolean).join(' · ')) + '</small>';
        return r.vm ? '<button type="button" class="as-row" data-vm="' + r.vm + '">' + inner + '</button>' : /^\//.test(r.url || '') ? '<a class="as-row" href="' + E(r.url) + '">' + inner + '</a>' : '<div class="as-row">' + inner + '</div>';
      }).join('') +
      (a.notes || []).map(n => '<div class="as-note"><i class="bi bi-info-circle"></i> ' + E(n) + '</div>').join('') +
      (a.help ? '' : '<div class="as-foot">' + (/^\//.test(a.url || '') && a.total ? '<a href="' + E(a.url) + '">' + (a.rows && a.total > a.rows.length ? t('as.openAll', 'Tümünü aç') + ' (' + a.total + ')' : t('as.open', 'Sayfada aç')) + '</a>' : '') +
        (a.query ? '<code title="' + E(t('as.queryT', 'Modelin sorudan çıkardığı arama')) + '">' + E(a.query) + '</code>' : '') + '<span>' + E(String(x.sec)) + ' ' + t('as.sec', 'sn') + '</span></div>') + '</div>';
  },

  render() {
    document.getElementById('askBody').innerHTML = Ask.log.length ? Ask.log.map(x => '<div class="as-q">' + App.esc(x.q) + '</div>' + Ask.answer(x)).join('')
      : '<div class="as-empty"><p>' + t('as.intro', 'Envanteri kendi cümlenizle sorun. Örneğin:') + '</p>' + Ask.EX().map(q => '<button type="button" data-ex="' + App.esc(q) + '">' + App.esc(q) + '</button>').join('') +
        '<small>' + t('as.how', 'Model yalnız soruyu aramaya çevirir; sayılar ve listeler envanterden gelir.') + '</small></div>';
    document.getElementById('askQ').disabled = false;
    document.getElementById('askSend').disabled = !!Ask.job;
    document.getElementById('askClear').classList.toggle('d-none', !Ask.log.length);
    Ask.bottom();
  },
};
document.addEventListener('DOMContentLoaded', Ask.init);
