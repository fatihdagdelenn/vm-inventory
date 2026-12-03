/* Physical inventory — manual CRUD for servers, storage, SAN switches, backup
   appliances. Single form; CPU/RAM/OS fields show only for servers. */
const Physical = {
  items: [],
  filterType: '',
  filterLoc: '',
  filterRole: '',
  q: '',
  sortKey: 'name',
  sortDir: 1,   // 1 asc, -1 desc

  TYPES: {
    server:     { i: 'server',     c: 'ph-badge ph-badge-blue',  k: 'ph.t.server' },
    storage:    { i: 'hdd-stack',  c: 'ph-badge ph-badge-cyan',  k: 'ph.t.storage' },
    san_switch: { i: 'diagram-3',  c: 'ph-badge ph-badge-amber', k: 'ph.t.san_switch' },
    backup:     { i: 'archive',    c: 'ph-badge ph-badge-gray',  k: 'ph.t.backup' },
  },
  STATUS: {
    active:  { c: 'ph-badge ph-badge-green', k: 'ph.s.active' },
    passive: { c: 'ph-badge ph-badge-gray',  k: 'ph.s.passive' },
    faulty:  { c: 'ph-badge ph-badge-red',   k: 'ph.s.faulty' },
    spare:   { c: 'ph-badge ph-badge-cyan',  k: 'ph.s.spare' },
    retired: { c: 'ph-badge ph-badge-gray',  k: 'ph.s.retired' },
  },
  ROLES: {
    hypervisor: { c: 'ph-badge ph-badge-blue',  k: 'ph.r.hypervisor' },
    windows:    { c: 'ph-badge ph-badge-cyan',  k: 'ph.r.windows' },
    linux:      { c: 'ph-badge ph-badge-amber', k: 'ph.r.linux' },
    other:      { c: 'ph-badge ph-badge-gray',  k: 'ph.r.other' },
  },

  typeLabel(t2) { const m = Physical.TYPES[t2]; return m ? window.t(m.k, t2) : t2; },
  statusLabel(s) { const m = Physical.STATUS[s]; return m ? window.t(m.k, s) : s; },
  roleLabel(r) { const m = Physical.ROLES[r]; return m ? window.t(m.k, r) : (r || ''); },

  async load() {
    let data;
    const qs = new URLSearchParams();
    if (Physical.q) qs.set('q', Physical.q);
    if (Physical.filterType) qs.set('device_type', Physical.filterType);
    if (Physical.filterLoc) qs.set('location', Physical.filterLoc);
    if (Physical.filterRole) qs.set('role', Physical.filterRole);
    try { data = await App.api('/api/physical?' + qs.toString()); } catch (e) { return; }
    Physical.items = data.items || [];
    Physical.fillLocations(data.locations || []);
    Physical.renderStats(data.counts || {}, data.total || 0);
    Physical.renderTable();
  },

  fillLocations(locs) {
    // Filter dropdown (preserve current selection) + form datalist
    const sel = document.getElementById('phLocFilter');
    if (sel) {
      const cur = Physical.filterLoc;
      sel.innerHTML = '<option value="">' + window.t('ph.allLocations', 'Tüm lokasyonlar') + '</option>' +
        locs.map(l => '<option value="' + App.esc(l) + '"' + (l === cur ? ' selected' : '') + '>' + App.esc(l) + '</option>').join('');
    }
    const dl = document.getElementById('phLocList');
    if (dl) dl.innerHTML = locs.map(l => '<option value="' + App.esc(l) + '">').join('');
  },

  renderStats(counts, total) {
    const el = document.getElementById('phStats');
    const card = (icon, val, labelKey, labelTr) =>
      '<div class="net-stat card panel"><i class="bi bi-' + icon + '"></i>' +
      '<div><div class="net-stat-val">' + val + '</div>' +
      '<div class="net-stat-label" data-i18n="' + labelKey + '">' + labelTr + '</div></div></div>';
    el.innerHTML =
      card('hdd-network', total, 'ph.total', 'Toplam Cihaz') +
      card('server', counts.server || 0, 'ph.t.server', 'Fiziksel Sunucu') +
      card('hdd-stack', counts.storage || 0, 'ph.t.storage', 'Storage') +
      card('diagram-3', counts.san_switch || 0, 'ph.t.san_switch', 'SAN Switch') +
      card('archive', counts.backup || 0, 'ph.t.backup', 'Yedekleme');
    if (window.I18N) window.I18N.apply(el);
  },

  sortVal(d, key) {
    if (key === 'ram_gb') return d.ram_gb || 0;
    if (key === 'cpu') return (d.cpu || '').toLowerCase();
    if (key === 'device_type') return Physical.typeLabel(d.device_type);
    if (key === 'status') return Physical.statusLabel(d.status);
    if (key === 'role') return Physical.roleLabel(d.role);
    const v = d[key];
    return v == null ? '' : v;
  },

  sortItems() {
    const k = Physical.sortKey, dir = Physical.sortDir;
    Physical.items.sort((a, b) => {
      let va = Physical.sortVal(a, k), vb = Physical.sortVal(b, k);
      if (typeof va === 'number' && typeof vb === 'number') return (va - vb) * dir;
      va = String(va).toLocaleLowerCase('tr'); vb = String(vb).toLocaleLowerCase('tr');
      return va < vb ? -dir : va > vb ? dir : 0;
    });
  },

  renderTable() {
    const body = document.getElementById('phBody');
    if (!Physical.items.length) {
      const hasFilter = Physical.filterType || Physical.filterLoc ||
                        Physical.filterRole || Physical.q;
      const msg = hasFilter
        ? '<div class="text-muted mb-2">' +
            window.t('ph.emptyFiltered', 'Bu filtreyle eşleşen cihaz yok. Aradığınız cihaz başka bir tipte eklenmiş olabilir.') +
          '</div><button class="btn btn-sm btn-outline-secondary" onclick="Physical.clearFilters()">' +
            '<i class="bi bi-x-circle"></i> ' + window.t('ph.clearFilters', 'Filtreleri temizle') + '</button>'
        : window.t('ph.empty', 'Kayıt yok. "Cihaz Ekle" ile başlayın.');
      body.innerHTML = '<tr><td colspan="11" class="text-center text-muted p-4">' + msg + '</td></tr>';
      Physical.markSort();
      return;
    }
    Physical.sortItems();
    const canEdit = document.querySelector('[onclick^="Physical.openForm"]') !== null;
    body.innerHTML = Physical.items.map(d => {
      const tm = Physical.TYPES[d.device_type] || {};
      const sm = Physical.STATUS[d.status] || {};
      const isHost = d.source === 'platform';
      // Name cell: platform hosts get a "🔗 auto" badge
      const nameCell = App.esc(d.name) +
        (isHost ? ' <span class="ph-badge ph-badge-auto" title="' +
          window.t('ph.fromPlatform', 'Sanallaştırma platformundan otomatik') + '">' +
          '<i class="bi bi-link-45deg"></i> ' + window.t('ph.auto', 'otomatik') + '</span>' : '');
      // Role cell (servers only)
      const roleCell = d.role
        ? '<span class="badge ' + (Physical.ROLES[d.role] || {}).c + '">' + App.esc(Physical.roleLabel(d.role)) + '</span>'
        : '—';
      // Actions: manual -> edit/delete; host -> "complete extras"
      let actions = '';
      const cloneTip = window.t('ph.cloneTip', 'Klonla — bu cihazın bilgileriyle yeni cihaz');
      if (canEdit && isHost) {
        actions = '<button class="btn btn-sm btn-link p-0 me-2" title="' +
          window.t('ph.completeExtras', 'Ek bilgileri tamamla') +
          '" onclick=\'Physical.openHost(' + d.host_id + ')\'><i class="bi bi-pencil-square"></i></button>' +
          '<button class="btn btn-sm btn-link p-0 ph-clone-btn" title="' + cloneTip +
            '" onclick="Physical.cloneHost(' + d.host_id + ')"><i class="bi bi-copy"></i></button>';
      } else if (canEdit) {
        actions = '<button class="btn btn-sm btn-link p-0 me-2" title="' + window.t('action.edit', 'Düzenle') +
            '" onclick=\'Physical.openForm(' + d.id + ')\'><i class="bi bi-pencil"></i></button>' +
          '<button class="btn btn-sm btn-link p-0 me-2 ph-clone-btn" title="' + cloneTip +
            '" onclick="Physical.clone(' + d.id + ')"><i class="bi bi-copy"></i></button>' +
          '<button class="btn btn-sm btn-link p-0 text-danger" title="' + window.t('action.delete', 'Sil') +
            '" onclick="Physical.remove(' + d.id + ')"><i class="bi bi-trash"></i></button>';
      }
      return '<tr' + (isHost ? ' class="ph-host-row"' : '') + '>' +
        '<td><span class="badge ' + (tm.c || 'text-bg-secondary') + '"><i class="bi bi-' + (tm.i || 'box') + '"></i> ' + App.esc(Physical.typeLabel(d.device_type)) + '</span></td>' +
        '<td class="fw-semibold">' + nameCell + '</td>' +
        '<td>' + roleCell + '</td>' +
        '<td>' + App.esc(d.location || '—') + '</td>' +
        '<td><span class="badge ' + (sm.c || 'text-bg-secondary') + '">' + App.esc(Physical.statusLabel(d.status)) + '</span></td>' +
        '<td class="text-nowrap">' + Physical.mgmtCell(d) + '</td>' +
        '<td class="text-nowrap">' + App.extLink(d.ilo_ip, d.ilo_url) + '</td>' +
        '<td>' + App.esc(d.brand || '—') + '</td>' +
        '<td>' + App.esc(d.model || '—') + '</td>' +
        '<td class="small text-muted">' + App.esc(d.cpu || '—') + '</td>' +
        '<td class="small text-muted text-nowrap">' + (d.ram_gb ? d.ram_gb + ' GB' : '—') + '</td>' +
        '<td class="text-end text-nowrap">' + actions + '</td>' +
        '</tr>';
    }).join('');
    Physical.markSort();
  },

  /** Mgmt IP opens the device web UI (web_url > hypervisor UI > https://ip).
   *  A device with only a web address shows that address's host. */
  mgmtCell(d) {
    if (d.mgmt_ip) return App.extLink(d.mgmt_ip, d.ui_url);
    if (d.ui_url) {
      let host = d.ui_url;
      try { host = new URL(d.ui_url).host; } catch (e) { /* keep full */ }
      return App.extLink(host, d.ui_url, 'ext-link-web');
    }
    return '—';
  },

  markSort() {
    document.querySelectorAll('#phTable th.ph-sort').forEach(th => {
      const on = th.dataset.sort === Physical.sortKey;
      th.classList.toggle('sorted', on);
      let ic = th.querySelector('.sort-ic');
      if (!ic) { ic = document.createElement('i'); ic.className = 'sort-ic bi'; th.appendChild(document.createTextNode(' ')); th.appendChild(ic); }
      ic.className = 'sort-ic bi ' + (on ? (Physical.sortDir === 1 ? 'bi-caret-up-fill' : 'bi-caret-down-fill') : 'bi-arrow-down-up');
    });
  },

  clearFilters() {
    Physical.filterType = ''; Physical.filterLoc = '';
    Physical.filterRole = ''; Physical.q = '';
    const s = document.getElementById('phSearch'); if (s) s.value = '';
    const lf = document.getElementById('phLocFilter'); if (lf) lf.value = '';
    const rf = document.getElementById('phRoleFilter'); if (rf) rf.value = '';
    document.querySelectorAll('#phTypeFilter [data-type]').forEach(x =>
      x.classList.toggle('active', x.dataset.type === ''));
    Physical.load();
  },

  toggleServerFields() {
    const sel = document.querySelector('input[name="phType"]:checked');
    const type = sel ? sel.value : '';
    document.getElementById('phServerFields').style.display = type === 'server' ? '' : 'none';
  },

  /** `src` (clone, phase 176): a device or platform-host row whose fields
   *  pre-fill a NEW device. Identity fields (serial, management / iLO IP, web
   *  address) are left empty - they belong to the source device. */
  openForm(id, src = null) {
    const d = id ? Physical.items.find(x => x.id === id) : null;
    const f = d || src;
    document.getElementById('phId').value = d ? d.id : '';
    document.getElementById('phModalTitle').textContent =
      d ? window.t('ph.edit', 'Cihaz Düzenle')
        : src ? window.t('ph.cloneTitle', 'Cihazı Klonla') : window.t('ph.add', 'Cihaz Ekle');
    // Editing / cloning: preselect the type. Adding: NO preselection, so the
    // user must consciously choose (prevents accidental "server" default).
    document.querySelectorAll('input[name="phType"]').forEach(r => { r.checked = false; });
    if (f) document.getElementById('pt_' + f.device_type).checked = true;
    document.getElementById('phTypeErr').style.display = 'none';
    const set = (k, v) => { document.getElementById('f_' + k).value = v == null ? '' : v; };
    const ident = src ? () => '' : k => f && f[k];
    set('name', src ? src.name + ' ' + window.t('ph.copySuffix', '(kopya)') : (f && f.name));
    set('location', f && f.location);
    set('mgmt_ip', ident('mgmt_ip')); set('ilo_ip', ident('ilo_ip')); set('web_url', ident('web_url'));
    set('brand', f && f.brand); set('model', f && f.model);
    set('serial_no', ident('serial_no')); set('cpu', f && f.cpu);
    set('ram_gb', f && f.ram_gb); set('os', f && f.os); set('notes', f && f.notes);
    document.getElementById('f_status').value = (f && f.status) || 'active';
    document.getElementById('f_role').value = (f && f.role) || '';
    Physical.cloneFrom = src ? src.name : '';
    const note = document.getElementById('phCloneNote');
    note.classList.toggle('d-none', !src);
    note.innerHTML = src
      ? '<i class="bi bi-copy"></i> ' + window.t('ph.cloneNote',
          '<b>{ad}</b> bilgileriyle yeni cihaz. Seri no, yönetim / iLO IP ve web adresi kaynağa ait olduğu için boş bırakıldı.')
          .replace('{ad}', App.esc(src.name))
      : '';
    Physical.toggleServerFields();
    const modal = document.getElementById('phModal');
    if (src) modal.addEventListener('shown.bs.modal', () => {
      const n = document.getElementById('f_name'); n.focus(); n.select();
    }, { once: true });
    bootstrap.Modal.getOrCreateInstance(modal).show();
  },

  clone(id) {
    const d = Physical.items.find(x => x.id === id && x.source !== 'platform');
    if (d) Physical.openForm(null, d);
  },

  /** A platform host becomes a manual physical server: hardware, CPU / RAM,
   *  OS, role and location are copied. */
  cloneHost(hostId) {
    const h = Physical.items.find(x => x.source === 'platform' && x.host_id === hostId);
    if (h) Physical.openForm(null, Object.assign({}, h, { device_type: 'server', status: 'active' }));
  },

  async save() {
    const val = f => document.getElementById('f_' + f).value.trim();
    const typeEl = document.querySelector('input[name="phType"]:checked');
    // Type is mandatory — no silent default. Highlight if missing.
    if (!typeEl) {
      document.getElementById('phTypeErr').style.display = '';
      document.getElementById('phFormType').scrollIntoView({ block: 'center', behavior: 'smooth' });
      return;
    }
    document.getElementById('phTypeErr').style.display = 'none';
    const payload = {
      device_type: typeEl.value,
      name: val('name'), location: val('location'), status: document.getElementById('f_status').value,
      role: document.getElementById('f_role').value,
      mgmt_ip: val('mgmt_ip'), ilo_ip: val('ilo_ip'), web_url: val('web_url'), brand: val('brand'),
      model: val('model'), serial_no: val('serial_no'), cpu: val('cpu'),
      ram_gb: val('ram_gb'), os: val('os'), notes: val('notes'),
    };
    if (!payload.name) { App.toast(window.t('ph.nameRequired', 'Ad zorunludur'), 'danger'); return; }
    const id = document.getElementById('phId').value;
    if (!id && Physical.cloneFrom) payload.cloned_from = Physical.cloneFrom;
    try {
      await App.api(id ? '/api/physical/' + id : '/api/physical',
                    { method: id ? 'PUT' : 'POST', body: payload });
    } catch (e) { return; }
    bootstrap.Modal.getInstance(document.getElementById('phModal')).hide();
    // Confirmation names the type, so a wrong choice is caught immediately.
    const tl = Physical.typeLabel(payload.device_type);
    App.toast(id ? window.t('ph.saved', 'Kaydedildi')
                 : payload.cloned_from
                   ? window.t('ph.clonedAs', '{ad}, {kaynak} klonlanarak eklendi')
                       .replace('{ad}', payload.name).replace('{kaynak}', payload.cloned_from)
                   : window.t('ph.addedAs', '{ad}, {tip} olarak eklendi')
                       .replace('{ad}', payload.name).replace('{tip}', tl),
              'success');
    Physical.cloneFrom = '';
    Physical.load();
  },

  // Open the supplement modal for a read-only platform host
  openHost(hostId) {
    const d = Physical.items.find(x => x.source === 'platform' && x.host_id === hostId);
    if (!d) return;
    document.getElementById('fh_host_id').value = hostId;
    document.getElementById('phHostName').textContent = d.name;
    document.getElementById('fh_role').value = d.role || 'hypervisor';
    document.getElementById('fh_location').value = d.location || '';
    document.getElementById('fh_ilo_ip').value = d.ilo_ip || '';
    // Web UI override: blank = hypervisor default, shown as the placeholder
    const wu = document.getElementById('fh_web_url');
    wu.value = d.web_url || '';
    wu.placeholder = (!d.web_url && d.ui_url) ? d.ui_url : 'https://…';
    document.getElementById('fh_serial_no').value = d.serial_no || '';
    // Brand/model overrides: prefill only when the user has already overridden;
    // otherwise leave blank and show the auto-detected value as a hint.
    document.getElementById('fh_brand').value = d.hw_overridden ? (d.brand || '') : '';
    document.getElementById('fh_model').value = d.hw_overridden ? (d.model || '') : '';
    const hint = document.getElementById('fh_hwAuto');
    hint.innerHTML = d.hw_auto
      ? '<span class="text-muted">' + window.t('ph.autoDetected', 'Otomatik algılanan') +
        ': <code>' + App.esc(d.hw_auto) + '</code>' +
        (d.hw_overridden ? ' — ' + window.t('ph.overridden', 'elle değiştirildi') : '') + '</span>'
      : '';
    document.getElementById('fh_notes').value = d.notes || '';
    bootstrap.Modal.getOrCreateInstance(document.getElementById('phHostModal')).show();
  },

  async saveHost() {
    const hostId = document.getElementById('fh_host_id').value;
    const val = f => document.getElementById('fh_' + f).value.trim();
    const payload = {
      role: document.getElementById('fh_role').value,
      location: val('location'), ilo_ip: val('ilo_ip'), web_url: val('web_url'),
      serial_no: val('serial_no'), brand: val('brand'), model: val('model'),
      notes: val('notes'),
    };
    try {
      await App.api('/api/physical/host/' + hostId, { method: 'PUT', body: payload });
    } catch (e) { return; }
    bootstrap.Modal.getInstance(document.getElementById('phHostModal')).hide();
    App.toast(window.t('ph.saved', 'Kaydedildi'), 'success');
    Physical.load();
  },

  async remove(id) {
    const d = Physical.items.find(x => x.id === id);
    if (!confirm(window.t('ph.confirmDelete', 'Bu cihazı silmek istediğinize emin misiniz?') +
                 '\n\n' + (d ? d.name : ''))) return;
    try { await App.api('/api/physical/' + id, { method: 'DELETE' }); } catch (e) { return; }
    App.toast(window.t('ph.deleted', 'Silindi'), 'success');
    Physical.load();
  },

  async showHistory() {
    let data;
    try { data = await App.api('/api/physical/history'); } catch (e) { return; }
    const body = document.getElementById('phHistBody');
    const AL = { created: window.t('ct.created', 'Eklendi'),
                 updated: window.t('ct.updated', 'Güncellendi'),
                 deleted: window.t('ct.deleted', 'Silindi') };
    const AC = { created: 'text-bg-success', updated: 'text-bg-info', deleted: 'text-bg-danger' };
    body.innerHTML = (data.items || []).length ? data.items.map(h => {
      let ch = '—';
      if (h.changes) {
        ch = Object.entries(h.changes).slice(0, 6).map(([f, ov]) => f === 'cloned_from'
          ? '<i class="bi bi-copy"></i> ' + window.t('ph.clonedFrom', 'Klonlandığı cihaz') + ': <b>' + App.esc(String(ov[1] ?? '')) + '</b>'
          : '<code>' + App.esc(f) + '</code>: ' + App.esc(String(ov[0] ?? '∅')) +
            ' → ' + App.esc(String(ov[1] ?? '∅'))).join('<br>');
      }
      return '<tr><td class="small text-nowrap">' + App.esc((h.changed_at || '').replace('T', ' ').slice(0, 16)) + '</td>' +
        '<td><span class="badge ' + (AC[h.action] || 'text-bg-secondary') + '">' + (AL[h.action] || h.action) + '</span></td>' +
        '<td>' + App.esc(h.device_name || '—') + '</td>' +
        '<td>' + App.esc(h.actor || '—') + '</td>' +
        '<td class="small">' + ch + '</td></tr>';
    }).join('') : '<tr><td colspan="5" class="text-center text-muted p-4">' +
      window.t('ph.noHistory', 'Geçmiş kaydı yok.') + '</td></tr>';
    bootstrap.Modal.getOrCreateInstance(document.getElementById('phHistModal')).show();
  },

  export(fmt) {
    const qs = new URLSearchParams({ fmt });
    if (Physical.q) qs.set('q', Physical.q);
    if (Physical.filterType) qs.set('device_type', Physical.filterType);
    if (Physical.filterLoc) qs.set('location', Physical.filterLoc);
    if (Physical.filterRole) qs.set('role', Physical.filterRole);
    location = '/api/physical/export?' + qs.toString();
  },

  init() {
    document.getElementById('phSearch').addEventListener('input', e => {
      Physical.q = e.target.value.trim();
      clearTimeout(Physical._t);
      Physical._t = setTimeout(() => Physical.load(), 250);
    });
    document.querySelectorAll('#phTypeFilter [data-type]').forEach(b =>
      b.addEventListener('click', () => {
        document.querySelectorAll('#phTypeFilter [data-type]').forEach(x => x.classList.remove('active'));
        b.classList.add('active');
        Physical.filterType = b.dataset.type;
        Physical.load();
      }));
    const loc = document.getElementById('phLocFilter');
    if (loc) loc.addEventListener('change', e => {
      Physical.filterLoc = e.target.value; Physical.load();
    });
    const rf = document.getElementById('phRoleFilter');
    if (rf) rf.addEventListener('change', e => {
      Physical.filterRole = e.target.value; Physical.load();
    });
    // Sortable columns: click toggles asc/desc; re-render locally (no refetch)
    document.querySelectorAll('#phTable th.ph-sort').forEach(th =>
      th.addEventListener('click', () => {
        const k = th.dataset.sort;
        if (Physical.sortKey === k) Physical.sortDir *= -1;
        else { Physical.sortKey = k; Physical.sortDir = 1; }
        Physical.renderTable();
      }));
    document.querySelectorAll('input[name="phType"]').forEach(r =>
      r.addEventListener('change', Physical.toggleServerFields));
    Physical.load();
  },
};
document.addEventListener('DOMContentLoaded', Physical.init);
