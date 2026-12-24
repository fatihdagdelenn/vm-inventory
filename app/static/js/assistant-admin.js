/** Administration -> Assistant (phase 181): model address, test, model check. */
const AskAdmin = {
  PRE: {                          // address presets; only a starting point for the form
    docker: ['http://llm:8080/v1', 'yerel-model'], ollama: ['http://' + location.hostname + ':11434/v1', ''],
    openai: ['https://api.openai.com/v1', ''], gemini: ['https://generativelanguage.googleapis.com/v1beta/openai', ''],
    anthropic: ['https://api.anthropic.com/v1', ''], custom: ['', ''],
  },
  el(id) { return document.getElementById(id); },

  async load() {
    let c;
    try { c = await App.api('/api/assistant/settings'); } catch (e) { return; }
    AskAdmin.fill(c);
  },
  fill(c) {
    const g = AskAdmin.el;
    AskAdmin.saved = c;
    g('asOn').checked = c.enabled; g('asUrl').value = c.url; g('asModel').value = c.model; g('asTimeout').value = c.timeout;
    g('asProxy').value = c.proxy; g('asTls').checked = c.verify_tls; g('asKey').value = '';
    g('asKey').placeholder = c.has_key ? t('as.keySaved', '•••••• kayıtlı, değiştirmek için yazın') : t('as.keyNone', 'yerel modellerde genelde boş');
    g('asKeyDel').classList.toggle('d-none', !c.has_key);
    const p = Object.keys(AskAdmin.PRE).find(k => AskAdmin.PRE[k][0] && AskAdmin.PRE[k][0] === c.url);
    g('asPre').value = p || (c.url ? 'custom' : 'docker');
    if (!c.url) AskAdmin.preset();
    AskAdmin.where();
    g('asGo').classList.toggle('d-none', !c.enabled);
  },
  preset() {
    const p = AskAdmin.PRE[AskAdmin.el('asPre').value];
    AskAdmin.el('asUrl').value = p[0]; AskAdmin.el('asModel').value = p[1]; AskAdmin.el('asList').innerHTML = '';
    AskAdmin.where();
  },
  /** Say plainly whether questions leave the network. */
  where() {
    let h = ''; try { h = new URL(AskAdmin.el('asUrl').value).hostname; } catch (e) { /* being typed */ }
    let was = ''; try { was = new URL((AskAdmin.saved || {}).url).hostname; } catch (e) { /* none saved */ }
    const inside = !h || (h === was && AskAdmin.saved.inside) || h === location.hostname || !h.includes('.') || /^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|127\.)/.test(h) || /\.(lan|local|internal|intranet)$/.test(h);
    AskAdmin.el('asOut').classList.toggle('d-none', inside);
  },
  form() {
    const g = AskAdmin.el, f = { enabled: g('asOn').checked, url: g('asUrl').value, model: g('asModel').value, timeout: g('asTimeout').value, proxy: g('asProxy').value, verify_tls: g('asTls').checked };
    if (g('asKey').value) f.key = g('asKey').value;
    return f;
  },
  async models() {
    const b = AskAdmin.el('asModels'); b.disabled = true;
    try {
      const r = await App.api('/api/assistant/models', { method: 'POST', body: AskAdmin.form() });
      AskAdmin.el('asList').innerHTML = r.models.map(m => '<button type="button" data-m="' + App.esc(m) + '">' + App.esc(m) + '</button>').join('') || '<span class="text-muted small">' + t('as.noModels', 'Sunucu model listelemedi, adı elle yazın.') + '</span>';
      if (r.models.length === 1) AskAdmin.el('asModel').value = r.models[0];
    } catch (e) { /* toast shown */ }
    b.disabled = false;
  },
  async save(test, extra) {
    try { AskAdmin.fill(await App.api('/api/assistant/settings', { method: 'PUT', body: Object.assign(AskAdmin.form(), extra || {}) })); }
    catch (e) { return; }
    if (test) AskAdmin.check(true); else App.toast(t('as.saved', 'Kaydedildi'), 'success');
  },
  async check(quick) {
    const box = AskAdmin.el('asResult'), bs = [AskAdmin.el('asTest'), AskAdmin.el('asFull')];
    bs.forEach(b => { b.disabled = true; });
    const show = (rows, total, sec, done) => {
      box.innerHTML = '<div class="as-chk-h">' + (done ? done : '<span class="spinner-border spinner-border-sm"></span> ' + rows.length + ' / ' + total + ' · ' + Math.round(sec) + ' ' + t('as.sec', 'sn')) + '</div>' +
        rows.map(r => '<div class="as-chk"><i class="bi ' + (r.ok ? 'bi-check-circle-fill ok' : 'bi-x-circle-fill bad') + '"></i><span>' + App.esc(r.q) + (r.ok ? '' : '<small>' + App.esc(r.error || AskAdmin.brief(r.plan)) + '</small>') + '</span><em>' + (r.seconds == null ? '' : r.seconds + ' ' + t('as.sec', 'sn')) + '</em></div>').join('');
    };
    try {
      show([], quick ? 1 : 24, 0);
      const r = await App.api('/api/assistant/check', { method: 'POST', body: { quick: quick } });
      const j = await Ask_wait(r.id, (s, job) => { const p = job.progress; if (p) show(p.rows, p.total, s); });
      if (j.state !== 'done') box.innerHTML = '<div class="as-err"><i class="bi bi-exclamation-circle"></i> ' + App.esc(j.error) + '</div>';
      else {
        const rows = j.result.rows, tps = rows.map(x => x.tps).filter(Boolean), avg = rows.reduce((s, x) => s + (x.seconds || 0), 0) / rows.length;
        show(rows, j.result.total, j.seconds, quick
          ? (rows[0].ok ? t('as.okQuick', 'Bağlantı çalışıyor, model soruyu doğru anladı.') : t('as.badQuick', 'Bağlantı çalışıyor ama model bu soruyu yanlış anladı. "Modeli sına" ile tamamına bakın.'))
          : t('as.score', '{t} sorudan {n} tanesi doğru, soru başına ortalama {s} sn').replace('{t}', j.result.total).replace('{n}', j.result.ok).replace('{s}', avg.toFixed(1)) + (tps.length ? ' (' + (tps.reduce((a, b) => a + b, 0) / tps.length).toFixed(1) + ' token/' + t('as.sec', 'sn') + ')' : ''));
      }
    } catch (e) { box.innerHTML = ''; }
    bs.forEach(b => { b.disabled = false; });
  },
  brief(p) { return p.target + ': ' + (p.filters.map(f => [f.field, f.op, f.value].filter(Boolean).join(' ')).join(', ') || '-') + (p.group_by ? ' / ' + p.group_by : '') + (p.sort ? ' / ' + p.sort : '') + (p.days ? ' / ' + p.days : ''); },
  init() {
    const g = AskAdmin.el;
    document.querySelector('a[href="#tabAssistant"]').addEventListener('shown.bs.tab', AskAdmin.load);
    g('asPre').addEventListener('change', AskAdmin.preset); g('asUrl').addEventListener('input', AskAdmin.where);
    g('asList').addEventListener('click', e => { const b = e.target.closest('[data-m]'); if (b) g('asModel').value = b.dataset.m; });
    g('asModels').addEventListener('click', AskAdmin.models); g('asSave').addEventListener('click', () => AskAdmin.save(false));
    g('asTest').addEventListener('click', () => AskAdmin.save(true)); g('asFull').addEventListener('click', () => AskAdmin.check(false));
    g('asOn').addEventListener('change', async () => {       // the switch works at once; reload brings the menu entry
      try { await App.api('/api/assistant/settings', { method: 'PUT', body: AskAdmin.form() }); location.hash = 'tabAssistant'; location.reload(); }
      catch (e) { g('asOn').checked = !g('asOn').checked; }
    });
    g('asKeyDel').addEventListener('click', () => AskAdmin.save(false, { clear_key: true }));
    if (location.hash === '#tabAssistant') {       // may already be open (settings.js follows the hash)
      const link = document.querySelector('a[href="#tabAssistant"]');
      if (link.classList.contains('active')) AskAdmin.load(); else new bootstrap.Tab(link).show();
    }
  },
};
/** Poll a job (the question panel may be switched off, so it is not reused). */
async function Ask_wait(id, tick) {
  for (let miss = 0; miss < 6;) {
    await new Promise(ok => setTimeout(ok, 900));
    try {
      const r = await fetch('/api/assistant/jobs/' + id);
      if (r.status === 404) break;
      const j = await r.json(); miss = 0;
      if (j.state !== 'running') return j;
      tick(j.seconds, j);
    } catch (e) { miss++; }
  }
  return { state: 'error', error: t('as.fail', 'Cevap alınamadı') };
}
document.addEventListener('DOMContentLoaded', AskAdmin.init);
