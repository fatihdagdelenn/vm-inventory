/**
 * topology.js - infrastructure map.
 *
 * Every cluster is a zone read from top to bottom like a rack drawing:
 *   networks (VLANs)  -> hosts with their VMs ->  shared datastores
 * Hosts hang on two shared lines (network above, storage below) instead of
 * being wired to each other; the exact links appear for what is selected.
 *
 * All coordinates are computed here (no DOM measuring), so links, minimap and
 * "fly to" work from the same numbers. Pan / zoom is one CSS transform.
 */
const Topo = {
  M: null,                    // raw answer of /api/topology
  X: null,                    // indexes over M
  L: null,                    // layout: zones, pos
  view: { x: 0, y: 0, z: 1 },
  sel: null,                  // selected key: h1 v2 d3 n<id> c<zone> | 'issues'
  hist: [],
  opt: { color: 'power', names: false },
  plat: 0,
  only: null,                 // legend class shown alone
  more: new Set(),            // zones whose network / storage rail is expanded
  touched: false,             // user moved the view: keep it on refresh

  el(id) { return document.getElementById(id); },

  /* ---------------- colour modes ---------------- */
  modes() {
    const lv = (f, off) => v => (f(v) == null ? 'na' : f(v) >= 90 ? 'l4' : f(v) >= 75 ? 'l3' : f(v) >= 50 ? 'l2' : 'l1');
    const lvL = { l1: '< ' + this.pc(50), l2: this.pc('50–75'), l3: this.pc('75–90'), l4: '≥ ' + this.pc(90), na: t('tp.noData', 'veri yok') };
    return {
      power: { label: t('tp.mPower', 'Durum'), of: v => ({ running: 'ok', stopped: 'off', suspended: 'warn' }[v.s] || 'na'),
        leg: { ok: t('tp.running', 'Çalışıyor'), off: t('tp.stopped', 'Kapalı'), warn: t('tp.suspended', 'Askıda'), na: t('tp.unknown', 'Bilinmiyor') } },
      cpu: { label: t('tp.mCpu', 'CPU kullanımı'), of: lv(v => v.cu), leg: lvL },
      ram: { label: t('tp.mRam', 'RAM kullanımı'), of: lv(v => v.ru), leg: lvL },
      agent: { label: 'Agent / Tools', of: v => v.s !== 'running' ? 'na' : ({ running: 'ok', stopped: 'warn' }[v.a] || 'bad'),
        leg: { ok: t('tp.agOn', 'Çalışıyor'), warn: t('tp.agOff', 'Kurulu, kapalı'), bad: t('tp.agNone', 'Yok'), na: t('tp.agVmOff', 'VM çalışmıyor') } },
      support: { label: t('tp.mSupport', 'İşletim sistemi desteği'),
        of: v => ({ supported: 'ok', soon: 'warn', extended: 'l2', eol: 'bad' }[v.sp] || 'na'),
        leg: { ok: t('tp.spOk', 'Destekli'), warn: t('tp.spSoon', 'Yakında bitiyor'), l2: t('tp.spExt', 'Uzatılmış'), bad: t('tp.spEol', 'Bitti'), na: t('tp.unknown', 'Bilinmiyor') } },
      vuln: { label: t('tp.mVuln', 'Zafiyet'), of: v => v.vk ? 'bad' : v.vo ? 'warn' : v.vs === 'evaluated' ? 'ok' : 'na',
        leg: { bad: t('tp.vuKev', 'İstismar edilen'), warn: t('tp.vuFix', 'Düzeltmesi var'), ok: t('tp.vuNone', 'Düzeltilecek yok'), na: t('tp.vuNa', 'Değerlendirilemedi') } },
    };
  },
  pc(n) { return t('tp.pct', '%{n}').replace('{n}', n); },
  short(name) { return /^\d+(\.\d+){3}$/.test(name) ? name : name.split('.')[0]; },
  lvl(p) { return p == null ? 'na' : p >= 90 ? 'l4' : p >= 75 ? 'l3' : 'l1'; },
  netName(n) { return n.vlan ? 'VLAN ' + n.vlan : n.names[0]; },
  n(x) { return Number(x).toLocaleString(I18N.lang === 'en' ? 'en-US' : 'tr-TR'); },
  gb(mb) { return App.fmtRam(Math.round((mb || 0) / 1024) * 1024); },

  /* ---------------- data ---------------- */
  index(M) {
    const X = { h: new Map(), v: new Map(), d: new Map(), n: new Map(), p: new Map(), z: new Map(), hv: new Map(), hd: new Map(), dv: new Map(), nv: new Map() };
    const push = (m, k, x) => { const a = m.get(k); if (a) a.push(x); else m.set(k, [x]); };
    M.platforms.forEach(p => X.p.set(p.id, p));
    M.datastores.forEach(d => { X.d.set(d.id, d); d.hosts.forEach(h => push(X.hd, h, d)); });
    M.networks.forEach(n => X.n.set(n.id, n));
    const coll = new Intl.Collator('tr', { numeric: true, sensitivity: 'base' });
    M.hosts.sort((a, b) => coll.compare(a.name, b.name)).forEach(h => {
      h.z = h.p + ':' + h.c;
      X.h.set(h.id, h); X.hv.set(h.id, []);
      if (!X.z.has(h.z)) X.z.set(h.z, { id: h.z, p: h.p, name: h.c, hosts: [], vms: 0 });
      X.z.get(h.z).hosts.push(h);
    });
    M.vms.forEach(v => {
      X.v.set(v.id, v); X.hv.get(v.h).push(v); X.z.get(X.h.get(v.h).z).vms++;
      v.ds.forEach(d => push(X.dv, d, v)); v.nt.forEach(n => push(X.nv, n, v));
    });
    X.z.forEach(z => {
      const ids = new Set(z.hosts.map(h => h.id)), nets = new Map();
      z.ds = M.datastores.filter(d => d.hosts.some(h => ids.has(h)) && (d.shared || d.hosts.length > 1));
      z.hosts.forEach(h => X.hv.get(h.id).forEach(v => v.nt.forEach(n => nets.set(n, (nets.get(n) || 0) + 1))));
      z.nets = [...nets].sort((a, b) => b[1] - a[1]).map(([id, c]) => ({ n: X.n.get(id), c }));
      z.ds.sort((a, b) => (X.dv.get(b.id) || []).length - (X.dv.get(a.id) || []).length || coll.compare(a.name, b.name));
      const on = z.hosts.filter(h => h.status === 'online' && h.ram_mb), sum = f => on.reduce((s, h) => s + (f(h) || 0), 0);
      z.ram = sum(h => h.ram_mb) ? Math.round(100 * sum(h => h.ram_used) / sum(h => h.ram_mb)) : null;
      const wc = on.filter(h => h.cpu != null), cores = wc.reduce((s, h) => s + (h.cores || 1), 0);
      z.cpu = cores ? Math.round(wc.reduce((s, h) => s + h.cpu * (h.cores || 1), 0) / cores) : null;
      // does the memory in use still fit when the biggest host is gone?
      z.spare = z.name && on.length > 1 ? sum(h => h.ram_mb) - Math.max(...on.map(h => h.ram_mb)) - sum(h => h.ram_used) : null;
    });
    return X;
  },

  issues() {
    const out = [], X = this.X, add = (sev, k, name, text) => out.push({ sev, k, name, text });
    this.M.platforms.forEach(p => { if (p.sync === 'error') add(2, null, p.name, t('tp.iSync', 'Son senkron başarısız, harita eski olabilir')); });
    this.M.hosts.forEach(h => {
      if (h.status === 'offline') add(2, 'h' + h.id, this.short(h.name), t('tp.iOff', 'Host erişilemiyor'));
      else if (h.status === 'maintenance') add(0, 'h' + h.id, this.short(h.name), t('tp.iMaint', 'Bakım modunda'));
      else {
        if (h.cpu >= 90) add(1, 'h' + h.id, this.short(h.name), 'CPU ' + this.pc(h.cpu));
        if (h.ram >= 90) add(1, 'h' + h.id, this.short(h.name), 'RAM ' + this.pc(h.ram));
      }
    });
    this.M.datastores.forEach(d => {
      if (d.status === 'inactive') add(2, 'd' + d.id, d.name, t('tp.iDsOff', 'Datastore erişilemiyor'));
      else if (d.pct >= 90) add(1, 'd' + d.id, d.name, t('tp.iDs', 'Dolu:') + ' ' + this.pc(d.pct));
    });
    X.z.forEach(z => { if (z.spare != null && z.spare < 0) add(1, 'c' + z.id, z.name, t('tp.iN1', 'En büyük host düşerse RAM yetmez')); });
    return out.sort((a, b) => b.sev - a.sev);
  },

  /* ---------------- layout ---------------- */
  G: { pad: 22, head: 58, gutter: 20, chipW: 146, chipH: 30, dsH: 46, gap: 10, hGap: 16, hHead: 82 },

  hostSize(h) {
    const k = this.X.hv.get(h.id).length, nm = this.opt.names;
    const w = nm ? 356 : 252, per = nm ? 3 : 14, pitch = nm ? 25 : 16;
    return { w, h: this.G.hHead + Math.max(1, Math.ceil(k / per)) * pitch + 8, per, pitch };
  },

  /**
   * One cluster. Wiring is orthogonal and never crosses a card: network lines
   * run in the lane above a host row and down the left edge, storage lines in
   * the lane below a row and down the right edge. `route` keeps the lanes so
   * that a selected link follows the very same wires.
   */
  zoneLayout(z, cols) {
    const G = this.G, sizes = z.hosts.map(h => this.hostSize(h)), hw = sizes[0].w;
    const inner = Math.max(cols * hw + (cols - 1) * G.hGap, 2 * G.chipW + G.gap), x0 = G.pad + G.gutter;
    const out = { w: inner + 2 * x0, items: [], z, lines: { net: [], sto: [] }, xl: G.pad + 4 }, xr = out.xr = out.w - G.pad - 4;
    let y = G.head;
    const rail = (list, h, kind) => {
      const per = Math.max(1, Math.floor((inner + G.gap) / (G.chipW + G.gap))), max = per * 2;
      const cut = list.length > max && !this.more.has(z.id), cells = (cut ? list.slice(0, max - 1) : list).map(o => ({ kind, o }));
      if (cut) cells.push({ kind: 'more', o: { n: list.length - cells.length } });
      const used = Math.min(per, cells.length), w = Math.min((inner - (used - 1) * G.gap) / used, 230), last = Math.ceil(cells.length / per) - 1;
      cells.forEach((c, k) => {
        const r = Math.floor(k / per), cy = y + r * (h + G.gap);
        // lane this chip hangs on: the shared line, or the gap beside its rail row
        const lane = kind === 'net' ? (r === last ? cy + h + 12 : cy + h + G.gap / 2) : (r ? cy - G.gap / 2 : cy - 12);
        out.items.push({ ...c, x: x0 + (k % per) * (w + G.gap), y: cy, w, h, lane, rail: kind });
      });
      y += (last + 1) * (h + G.gap) - G.gap;
    };
    const net = z.nets.length > 0, sto = z.ds.length > 0, rows = Math.ceil(z.hosts.length / cols);
    if (net) { rail(z.nets, G.chipH, 'net'); y += 12; }
    for (let r = 0; r < rows; r++) {
      const rh = Math.max(...sizes.slice(r * cols, (r + 1) * cols).map(q => q.h)), yt = y + 16, ys = yt + rh + 16;
      z.hosts.slice(r * cols, (r + 1) * cols).forEach((h, i) => out.items.push({
        kind: 'host', o: h, x: x0 + i * (hw + G.hGap), y: yt, w: hw, h: rh, s: sizes[r * cols + i], up: y, down: ys,
        net: net && this.X.hv.get(h.id).some(v => v.nt.length), sto: sto && (this.X.hd.get(h.id) || []).some(d => z.ds.includes(d)) }));
      y = ys + (r < rows - 1 ? 8 : 0);
    }
    if (sto) { y += 12; rail(z.ds, G.dsH, 'ds'); }
    // wires: drops from cards and chips, one horizontal per lane, one trunk
    const wire = (parts, side, dst) => {
      if (!parts.length) return;
      const lanes = new Map();
      parts.forEach(([x, from, lane]) => { dst.push('M' + x + ' ' + from + 'V' + lane); const a = lanes.get(lane); if (a) a.push(x); else lanes.set(lane, [x]); });
      const many = lanes.size > 1;
      lanes.forEach((xs, lane) => { const a = many ? [...xs, side] : xs; dst.push('M' + Math.min(...a) + ' ' + lane + 'H' + Math.max(...a)); });
      if (many) dst.push('M' + side + ' ' + Math.min(...lanes.keys()) + 'V' + Math.max(...lanes.keys()));
    };
    const mid = c => c.x + c.w / 2, hosts = out.items.filter(c => c.kind === 'host'), chips = k => out.items.filter(c => c.rail === k);
    wire([...chips('net').map(c => [mid(c), c.y + c.h, c.lane]), ...hosts.filter(c => c.net).map(c => [mid(c), c.y, c.up])], out.xl, out.lines.net);
    wire([...hosts.filter(c => c.sto).map(c => [mid(c), c.y + c.h, c.down]), ...chips('ds').map(c => [mid(c), c.y, c.lane])], xr, out.lines.sto);
    out.h = y + G.pad;
    return out;
  },

  /** Wire between a chip and a host of the same zone, along the drawn lanes. */
  route(kind, chip, host) {
    const cx = chip.x + chip.w / 2, hx = host.x + host.w / 2, z = chip.zone;
    const [x1, y1, l1, x2, y2, l2, side] = kind === 'net' ? [cx, chip.y + chip.h, chip.lane, hx, host.y, host.up, z.X + z.xl]
      : [hx, host.y + host.h, host.down, cx, chip.y, chip.lane, z.X + z.xr];
    return 'M' + x1 + ' ' + y1 + 'V' + l1 + (l1 === l2 ? '' : 'H' + side + 'V' + l2) + 'H' + x2 + 'V' + y2;
  },

  zoneBest(z) {
    let best = null, score = 1e9;
    for (let c = 1; c <= Math.min(z.hosts.length, 10); c++) {
      const l = this.zoneLayout(z, c), n = z.hosts.length, holes = (c - n % c) % c;
      const s = Math.abs(Math.log(l.w / l.h / 1.7)) + 2.2 * holes / (n + holes);      // prefer full rows
      if (s < score) { score = s; best = l; }
    }
    return best;
  },

  /** Shelf packing: boxes left to right, new shelf when the width is used up. */
  shelf(boxes, W, gap) {
    let x = 0, y = 0, sh = 0, w = 0;
    boxes.forEach(b => {
      if (x && x + b.w > W) { x = 0; y += sh + gap; sh = 0; }
      b.x = x; b.y = y; x += b.w + gap; sh = Math.max(sh, b.h); w = Math.max(w, x - gap);
    });
    return { w, h: y + sh };
  },

  layout() {
    const R = this.stageRect(), PH = 52, PP = 20, plats = [];
    this.M.platforms.forEach(p => {
      if (this.plat && p.id !== this.plat) return;
      const zs = [...this.X.z.values()].filter(z => z.p === p.id)
        .sort((a, b) => (!a.name) - (!b.name) || b.hosts.length - a.hosts.length || b.vms - a.vms || a.name.localeCompare(b.name));
      if (zs.length) plats.push({ p, zs: zs.map(z => this.zoneBest(z)) });
    });
    const all = plats.flatMap(b => b.zs), widest = Math.max(...all.map(z => z.w), 1), total = all.reduce((s, z) => s + z.w + 28, 0);
    let best = null;
    for (let i = 0; i <= 14; i++) for (const k of [1, 1.6, 2.2, 3.2]) {
      const W = widest + (total - widest) * i / 14, blocks = plats.map(b => {
        const s = this.shelf(b.zs, W, 28);
        return { b, w: s.w + 2 * PP, h: s.h + PH + PP, at: b.zs.map(z => [z.x, z.y]) };
      });
      const s = this.shelf(blocks, W * k, 36), zoom = Math.min(R.width / s.w, R.height / s.h);
      if (!best || zoom > best.zoom * 1.01) best = { zoom, blocks, ...s };
    }
    const L = { w: best ? best.w : 1, h: best ? best.h : 1, plats: [], zones: [], pos: new Map(), net: [], sto: [] };
    const put = (k, r) => { const a = L.pos.get(k); if (a) a.push(r); else L.pos.set(k, [r]); };
    (best ? best.blocks : []).forEach(bl => {
      L.plats.push({ p: bl.b.p, x: bl.x, y: bl.y, w: bl.w, h: bl.h });
      bl.b.zs.forEach((z, i) => {
        const X = bl.x + PP + bl.at[i][0], Y = bl.y + PH + bl.at[i][1];
        L.zones.push({ ...z, X, Y });
        put('c' + z.z.id, { x: X, y: Y, w: z.w, h: z.h, z: z.z.id });
        z.items.forEach(it => {
          const r = { x: X + it.x, y: Y + it.y, w: it.w, h: it.h, z: z.z.id, lane: Y + it.lane, up: Y + it.up, down: Y + it.down, zone: L.zones[L.zones.length - 1] };
          if (it.kind === 'host') {
            put('h' + it.o.id, r);
            this.X.hv.get(it.o.id).forEach((v, j) => {
              const c = j % it.s.per, rr = Math.floor(j / it.s.per), nm = this.opt.names;
              put('v' + v.id, { x: r.x + 14 + c * (nm ? 110 : it.s.pitch), y: r.y + this.G.hHead + rr * it.s.pitch, w: nm ? 106 : 12, h: nm ? 21 : 12, z: z.z.id });
            });
          } else if (it.kind === 'ds') put('d' + it.o.id, r);
          else if (it.kind === 'net') put('n' + it.o.n.id, r);
        });
        const T = 'translate(' + X + ' ' + Y + ')';
        L.net.push('<path transform="' + T + '" d="' + z.lines.net.join('') + '"/>');
        L.sto.push('<path transform="' + T + '" d="' + z.lines.sto.join('') + '"/>');
      });
    });
    return L;
  },

  /* ---------------- drawing ---------------- */
  box(r, X, Y) { return 'left:' + (r.x - (X || 0)) + 'px;top:' + (r.y - (Y || 0)) + 'px;width:' + r.w + 'px;height:' + r.h + 'px'; },

  meter(label, p) {
    return '<span class="tp-m"><em>' + label + '</em><b class="tp-track"><i class="' + this.lvl(p) + '" style="width:' + (p || 0) + '%"></i></b><u>' +
      (p == null ? '—' : this.pc(p)) + '</u></span>';
  },

  draw() {
    const E = App.esc, L = this.L = this.layout(), X = this.X, h = [];
    const svg = (cls, inner) => '<svg class="' + cls + '" width="' + L.w + '" height="' + L.h + '">' + inner + '</svg>';
    L.plats.forEach(b => {
      const st = b.p.sync === 'error' ? 'bad' : b.p.sync === 'running' ? 'run' : 'ok';
      h.push('<section class="tp-plat" style="' + this.box(b) + '"><header><i class="bi ' + (b.p.type === 'proxmox' ? 'bi-boxes' : 'bi-cloud') + '"></i><b>' + E(b.p.name) +
        '</b><span class="tp-sync ' + st + '" title="' + E(t('tp.lastSync', 'Son senkron')) + '">' + E(App.fmtDate(b.p.last_sync)) + '</span></header></section>');
    });
    L.zones.forEach(z => {
      const c = z.z, spare = c.spare == null ? '' : '<span class="tp-n1 ' + (c.spare < 0 ? 'bad' : 'ok') + '" title="' + E(c.spare < 0
        ? t('tp.n1No', 'En büyük host düşerse kullanılan RAM kalan host\'lara sığmaz') : t('tp.n1Yes', 'En büyük host düşse de kullanılan RAM kalan host\'lara sığar')) +
        '"><i class="bi ' + (c.spare < 0 ? 'bi-shield-exclamation' : 'bi-shield-check') + '"></i> N+1</span>';
      h.push('<div class="tp-zone" data-k="c' + E(c.id) + '" style="' + this.box({ x: z.X, y: z.Y, w: z.w, h: z.h }) + '"><header><b title="' + E(this.zoneName(c)) + '">' + E(this.zoneName(c)) + '</b>' +
        '<span class="tp-zs">' + c.hosts.length + ' host · ' + this.n(c.vms) + ' VM' + '</span>' + spare + '</header></div>');
    });
    h.push(svg('tp-lines', '<g class="tp-net">' + L.net.join('') + '</g><g class="tp-sto">' + L.sto.join('') + '</g>'));
    L.zones.forEach(z => z.items.forEach(it => {
      const st = this.box({ x: z.X + it.x, y: z.Y + it.y, w: it.w, h: it.h });
      if (it.kind === 'net') {
        h.push('<div class="tp-chip tp-cn" data-k="n' + E(it.o.n.id) + '" style="' + st + '"><i class="bi bi-ethernet"></i><b>' + E(this.netName(it.o.n)) + '</b><span>' + it.o.c + '</span></div>');
      } else if (it.kind === 'more') {
        h.push('<button class="tp-chip tp-more" data-more="' + E(z.z.id) + '" style="' + st + '">+' + it.o.n + '</button>');
      } else if (it.kind === 'ds') {
        const d = it.o, k = (X.dv.get(d.id) || []).length;
        h.push('<div class="tp-chip tp-cd' + (d.status === 'inactive' ? ' tp-down' : '') + '" data-k="d' + d.id + '" style="' + st + '"><div><i class="bi bi-database"></i><b>' + E(d.name) + '</b><span>' + k + '</span></div>' +
          this.meter('', d.pct) + '</div>');
      } else {
        const o = it.o, vs = X.hv.get(o.id), sub = [o.ip, o.hw].filter(Boolean).join(' · ');
        h.push('<div class="tp-host st-' + E(o.status) + '" data-k="h' + o.id + '" style="' + st + '"><header><i class="tp-led"></i><b>' + E(this.short(o.name)) + '</b><span>' + vs.length + ' VM</span></header>' +
          '<p>' + E(sub || '\u00a0') + '</p><div class="tp-ms">' + this.meter('CPU', o.cpu) + this.meter('RAM', o.ram) + '</div></div>');
      }
    }));
    this.X.v.forEach(v => {
      const p = L.pos.get('v' + v.id); if (!p) return;
      h.push('<div class="tp-vm" data-k="v' + v.id + '" style="' + this.box(p[0]) + '">' + (this.opt.names ? '<span>' + E(v.n) + '</span>' : '') + '</div>');
    });
    h.push(svg('tp-links', ''));
    const w = this.el('tpWorld');
    w.style.width = L.w + 'px'; w.style.height = L.h + 'px';
    w.innerHTML = h.join('');
    this.nodes = new Map();
    w.querySelectorAll('[data-k]').forEach(n => { const a = this.nodes.get(n.dataset.k); if (a) a.push(n); else this.nodes.set(n.dataset.k, [n]); });
    w.classList.toggle('names', this.opt.names);
    this.paint();
    this.drawMiniBase();
  },

  zoneName(c) { return c.name || t('tp.noCluster', 'Cluster\'sız host\'lar'); },

  /** VM colours + legend; no re-layout. */
  paint() {
    const m = this.modes()[this.opt.color], cnt = {};
    this.X.v.forEach(v => {
      const nd = this.nodes.get('v' + v.id); if (!nd) return;
      const c = m.of(v); cnt[c] = (cnt[c] || 0) + 1;
      nd[0].className = 'tp-vm q-' + c + (this.only && this.only !== c ? ' q-hide' : '');
    });
    this.el('tpLegend').innerHTML = Object.keys(m.leg).filter(k => cnt[k]).map(k =>
      '<button data-q="' + k + '" class="' + (this.only === k ? 'active' : '') + '"><i class="tp-dot q-' + k + '"></i>' + App.esc(m.leg[k]) + ' <b>' + this.n(cnt[k]) + '</b></button>').join('') +
      '<span class="tp-lk"><i class="tp-ln net"></i>' + t('tp.lNet', 'Ağ') + '</span><span class="tp-lk"><i class="tp-ln sto"></i>' + t('tp.lSto', 'Depolama') + '</span>';
    this.mark();
  },

  /* ---------------- selection ---------------- */
  /** Everything that belongs to a key + the links to draw. */
  related(k) {
    const X = this.X, id = k.slice(1), on = new Set([k]), links = [];
    const add = (...ks) => ks.forEach(q => on.add(q));
    if (k[0] === 'v') {
      const v = X.v.get(+id); add('h' + v.h);
      v.nt.forEach(n => { add('n' + n); links.push(['net', 'n' + n, 'h' + v.h]); });
      v.ds.forEach(d => { add('d' + d); links.push(['sto', 'd' + d, 'h' + v.h]); });
    } else if (k[0] === 'h') {
      const nets = new Set();
      X.hv.get(+id).forEach(v => { add('v' + v.id); v.nt.forEach(n => nets.add(n)); });
      nets.forEach(n => { add('n' + n); links.push(['net', 'n' + n, k]); });
      (X.hd.get(+id) || []).forEach(d => { add('d' + d.id); links.push(['sto', 'd' + d.id, k]); });
    } else if (k[0] === 'd') {
      X.d.get(+id).hosts.forEach(h => { add('h' + h); links.push(['sto', k, 'h' + h]); });
      (X.dv.get(+id) || []).forEach(v => add('v' + v.id));
    } else if (k[0] === 'n') {
      const hs = new Set();
      (X.nv.get(id) || []).forEach(v => { add('v' + v.id); hs.add(v.h); });
      hs.forEach(h => { add('h' + h); links.push(['net', k, 'h' + h]); });
    } else if (k[0] === 'c') return { on: null, links };
    return { on, links };
  },

  exists(k) {
    if (!k || k === 'issues') return !!k;
    const id = k.slice(1), m = { h: 'h', v: 'v', d: 'd' }[k[0]];
    return m ? this.X[m].has(+id) : k[0] === 'n' ? this.X.n.has(id) : this.X.z.has(id);
  },

  select(k, o = {}) {
    if (k && !this.exists(k)) k = null;
    if (k && k !== 'issues' && this.plat && !this.L.pos.has(k)) {       // on a filtered-out platform
      this.plat = 0; this.el('tpPlat').value = '0'; this.draw(); this.fit(false);
    }
    // a chip folded behind "+N": open that rail first
    if (k && (k[0] === 'n' || k[0] === 'd') && k !== 'issues' && !this.L.pos.has(k)) {
      this.X.z.forEach(z => { if (z.ds.some(d => 'd' + d.id === k) || z.nets.some(n => 'n' + n.n.id === k)) this.more.add(z.id); });
      this.draw();
    }
    if (!o.back && this.sel && k && this.sel !== k) this.hist.push(this.sel);
    if (!k) this.hist = [];
    this.sel = k;
    this.mark(); this.panel();
    try { history.replaceState(null, '', location.pathname + (k && k !== 'issues' ? '#' + encodeURIComponent(k) : '')); } catch (e) { /* ok */ }
    if (k && o.fly) this.flyTo(k);
  },

  mark() {
    const w = this.el('tpWorld'), svg = w.querySelector('.tp-links'), k = this.sel && this.sel !== 'issues' ? this.sel : null;
    w.querySelectorAll('.on,.sel').forEach(n => n.classList.remove('on', 'sel'));
    const R = k ? this.related(k) : { on: null, links: [] };
    w.classList.toggle('has-sel', !!R.on);
    if (R.on) R.on.forEach(q => (this.nodes.get(q) || []).forEach(n => n.classList.add('on')));
    if (k) (this.nodes.get(k) || []).forEach(n => n.classList.add('sel'));
    // [kind, chip, host]; the same chip can sit in several zones - take the host's own
    const wires = R.links.map(([kind, a, b]) => {
      const host = (this.L.pos.get(b) || [])[0], chip = host && (this.L.pos.get(a) || []).find(q => q.z === host.z);
      return chip ? [kind, this.route(kind, chip, host)] : null;
    }).filter(Boolean);
    const calm = wires.length > 24 || matchMedia('(prefers-reduced-motion: reduce)').matches;
    svg.innerHTML = wires.map(([kind, d]) => '<path class="' + kind + '" d="' + d + '"/>').join('') +
      (calm ? '' : wires.map(([kind, d]) => '<circle class="' + kind + '" r="4.5"><animateMotion dur="2.4s" repeatCount="indefinite" path="' + d + '"/></circle>').join(''));
  },

  /* ---------------- side panel ---------------- */
  row(l, v) { return v ? '<div class="tp-r"><span>' + l + '</span><b>' + v + '</b></div>' : ''; },
  link(k, icon, name, right) {
    return '<button class="tp-i" data-go="' + App.esc(k) + '">' + (icon ? '<i class="' + icon + '"></i>' : '') + '<span>' + App.esc(name) + '</span><em>' + (right || '') + '</em></button>';
  },
  list(title, items, open) {
    if (!items.length) return '';
    const cut = 12, rest = items.length - cut;
    return '<div class="tp-l' + (open ? ' open' : '') + '"><h6>' + title + ' <span>' + this.n(items.length) + '</span></h6>' + items.join('') +
      (rest > 0 ? '<button class="tp-all">' + t('tp.showAll', 'Tümünü göster') + ' (+' + this.n(rest) + ')</button>' : '') + '</div>';
  },
  vmItems(vs) {
    const m = this.modes()[this.opt.color];
    const val = this.opt.color === 'cpu' ? v => v.cu : v => v.ru, cpu = this.opt.color === 'cpu';
    return vs.slice().sort((a, b) => (val(b) ?? -1) - (val(a) ?? -1)).map(v =>
      this.link('v' + v.id, 'tp-dot q-' + m.of(v), v.n, val(v) == null ? '' : (cpu ? 'CPU ' : 'RAM ') + this.pc(val(v))));
  },

  panel() {
    const P = this.el('tpPanel'), k = this.sel, E = App.esc, X = this.X;
    P.classList.toggle('open', !!k);
    if (!k) return;
    let icon, title, sub = '', body = '';
    const id = k.slice(1), dsI = ds => ds.map(d => this.link('d' + d.id, 'bi bi-database', d.name, this.pc(d.pct ?? '—'))),
      hI = hs => hs.map(h => this.link('h' + h.id, 'bi bi-hdd-rack', this.short(h.name), 'RAM ' + (h.ram == null ? '—' : this.pc(h.ram)))),
      nI = (ns, f) => ns.map(n => this.link('n' + n.id, 'bi bi-ethernet', this.netName(n), f ? f(n) : ''));
    if (k === 'issues') {
      const is = this.issues();
      icon = 'bi-activity'; title = t('tp.issues', 'Dikkat isteyenler'); sub = '';
      body = is.length ? is.map(i => '<button class="tp-is s' + i.sev + '"' + (i.k ? ' data-go="' + E(i.k) + '"' : ' disabled') + '><b>' + E(i.name) + '</b><span>' + E(i.text) + '</span></button>').join('')
        : '<div class="tp-okay"><i class="bi bi-check-circle"></i> ' + t('tp.noIssue', 'Dikkat isteyen bir şey yok') + '</div>';
    } else if (k[0] === 'h') {
      const h = X.h.get(+id), z = X.z.get(h.z), vs = X.hv.get(h.id), run = vs.filter(v => v.s === 'running').length, nets = [...new Set(vs.flatMap(v => v.nt))].map(n => X.n.get(n));
      icon = 'bi-hdd-rack'; title = this.short(h.name); sub = this.zoneName(z);
      const others = z.hosts.filter(o => o !== h && o.status === 'online' && o.ram_mb), free = others.reduce((s, o) => s + o.ram_mb - (o.ram_used || 0), 0);
      let fall = '';
      if (run) fall = '<div class="tp-if"><h6><i class="bi bi-lightning-charge"></i> ' + t('tp.ifDown', 'Bu host düşerse') + '</h6><p>' + t('tp.ifVms', '{n} çalışan VM etkilenir.').replace('{n}', '<b>' + run + '</b>') + ' ' +
        (z.name && others.length && h.ram_used ? t('tp.ifRam', 'Gereken RAM {a}, diğer host\'larda boş {b}:').replace('{a}', '<b>' + this.gb(h.ram_used) + '</b>').replace('{b}', '<b>' + this.gb(free) + '</b>') + ' ' +
          (free >= h.ram_used ? '<span class="tp-good">' + t('tp.fits', 'sığar') + '</span>' : '<span class="tp-badt">' + t('tp.noFit', 'sığmaz') + '</span>')
          : t('tp.ifAlone', 'Yükü alacak başka host yok.')) + '</p></div>';
      body = '<div class="tp-ms tp-big">' + this.meter('CPU', h.cpu) + this.meter('RAM', h.ram) + '</div>' +
        this.row(t('tp.status', 'Durum'), '<span class="tp-stt st-' + E(h.status) + '"><i class="tp-led"></i> ' + E({ online: t('tp.online', 'Çevrimiçi'), offline: t('tp.offline', 'Erişilemiyor'), maintenance: t('tp.maint', 'Bakımda') }[h.status] || h.status) + '</span>') +
        this.row('IP', E(h.ip)) + this.row(t('tp.hw', 'Donanım'), E(h.hw)) + this.row(t('tp.capacity', 'Kapasite'), [h.cores ? h.cores + ' ' + t('tp.cores', 'çekirdek') : '', h.ram_mb ? this.gb(h.ram_mb) : ''].filter(Boolean).join(' · ')) +
        this.row(t('tp.version', 'Sürüm'), E(h.os)) + this.row(t('tp.nics', 'Fiziksel kartlar'), h.nics.map(n => E(n.name + (n.speed ? ' ' + n.speed : ''))).join('<br>')) + fall +
        '<div class="tp-acts">' + (/^https?:/.test(h.url) ? '<a class="btn btn-sm btn-outline-primary" target="_blank" rel="noopener" href="' + E(h.url) + '"><i class="bi bi-box-arrow-up-right"></i> ' + t('tp.openUi', 'Yönetim arayüzü') + '</a>' : '') + '</div>' +
        this.list(t('tp.vms', 'Sanal makineler'), this.vmItems(vs)) + this.list(t('tp.nets', 'Ağlar'), nI(nets, n => vs.filter(v => v.nt.includes(n.id)).length + ' VM')) + this.list('Datastore', dsI(X.hd.get(h.id) || []));
    } else if (k[0] === 'v') {
      const v = X.v.get(+id), h = X.h.get(v.h);
      icon = 'bi-pc-display'; title = v.n; sub = this.short(h.name) + (h.c ? ' · ' + h.c : '');
      body = (v.s === 'running' ? '<div class="tp-ms tp-big">' + this.meter('CPU', v.cu) + this.meter('RAM', v.ru) + '</div>' : '') +
        this.row(t('tp.status', 'Durum'), E(this.modes().power.leg[this.modes().power.of(v)])) + this.row('IP', E(v.ip)) + this.row(t('tp.os', 'İşletim sistemi'), E(v.os)) +
        this.row(t('tp.capacity', 'Kapasite'), [v.c ? v.c + ' vCPU' : '', v.r ? App.fmtRam(v.r) : ''].filter(Boolean).join(' · ')) +
        '<div class="tp-acts"><button class="btn btn-sm btn-outline-primary" data-vm="' + v.id + '"><i class="bi bi-card-list"></i> ' + t('tp.detail', 'VM detayı') + '</button></div>' +
        this.list('Host', hI([h])) + this.list(t('tp.nets', 'Ağlar'), nI(v.nt.map(n => X.n.get(n)))) + this.list('Datastore', dsI(v.ds.map(d => X.d.get(d))));
    } else if (k[0] === 'd') {
      const d = X.d.get(+id), vs = X.dv.get(d.id) || [];
      icon = 'bi-database'; title = d.name; sub = [d.type, d.shared ? t('tp.shared', 'Paylaşımlı') : t('tp.local', 'Yerel')].filter(Boolean).join(' · ');
      body = '<div class="tp-ms tp-big">' + this.meter(t('tp.full2', 'Doluluk'), d.pct) + '</div>' + this.row(t('tp.capacity', 'Kapasite'), App.fmtGb(d.cap)) + this.row(t('tp.free', 'Boş'), d.cap ? App.fmtGb(d.cap - (d.used || 0)) : '') +
        (vs.length ? '<div class="tp-if"><h6><i class="bi bi-lightning-charge"></i> ' + t('tp.ifDs', 'Bu depolama düşerse') + '</h6><p>' + t('tp.ifDsT', '{h} host üzerindeki {n} VM\'in diski erişilemez olur.')
          .replace('{h}', '<b>' + new Set(vs.map(v => v.h)).size + '</b>').replace('{n}', '<b>' + vs.length + '</b>') + '</p></div>' : '') +
        this.list(t('tp.mounted', 'Bağlı host\'lar'), hI(d.hosts.map(h => X.h.get(h)))) + this.list(t('tp.vms', 'Sanal makineler'), this.vmItems(vs));
    } else if (k[0] === 'n') {
      const n = X.n.get(id), vs = X.nv.get(id) || [], hs = [...new Set(vs.map(v => v.h))].map(h => X.h.get(h));
      icon = 'bi-ethernet'; title = this.netName(n); sub = n.vlan ? n.names.join(', ') : '';
      body = this.row('Platform', E((X.p.get(n.p) || {}).name)) + this.list(t('tp.hostsUsing', 'Bu ağı kullanan host\'lar'), hI(hs)) + this.list(t('tp.vms', 'Sanal makineler'), this.vmItems(vs));
    } else {
      const z = X.z.get(id), vs = z.hosts.flatMap(h => X.hv.get(h.id));
      icon = 'bi-collection'; title = this.zoneName(z); sub = (X.p.get(z.p) || {}).name;
      body = '<div class="tp-ms tp-big">' + this.meter('CPU', z.cpu) + this.meter('RAM', z.ram) + '</div>' + this.row('Host', z.hosts.length) + this.row('VM', this.n(z.vms)) +
        (z.spare != null ? '<div class="tp-if"><h6><i class="bi bi-shield"></i> N+1</h6><p>' + (z.spare >= 0 ? t('tp.n1Ok', 'En büyük host düşse de kullanılan RAM sığar, {a} boş kalır.') : t('tp.n1Bad', 'En büyük host düşerse {a} RAM eksik kalır.')).replace('{a}', '<b>' + this.gb(Math.abs(z.spare)) + '</b>') + '</p></div>' : '') +
        this.list('Host', hI(z.hosts)) + this.list('Datastore', dsI(z.ds)) + this.list(t('tp.nets', 'Ağlar'), nI(z.nets.map(q => q.n), n => (X.nv.get(n.id) || []).filter(v => X.h.get(v.h).z === z.id).length + ' VM')) + this.list(t('tp.vms', 'Sanal makineler'), this.vmItems(vs));
    }
    P.innerHTML = '<header>' + (this.hist.length ? '<button class="tp-b" id="tpBack" title="' + t('tp.back', 'Geri') + '"><i class="bi bi-arrow-left"></i></button>' : '') + '<i class="bi ' + icon + ' tp-pi"></i><div><h5 title="' + E(title) + '">' + E(title) + '</h5>' +
      (sub ? '<small>' + E(sub) + '</small>' : '') + '</div><button class="tp-b" id="tpClose" title="' + t('tp.close', 'Kapat') + ' (Esc)"><i class="bi bi-x-lg"></i></button></header><div class="tp-pb">' + body + '</div>';
  },

  /* ---------------- view ---------------- */
  stageRect() { const r = this.el('tpStage').getBoundingClientRect(); return { width: Math.max(300, r.width), height: Math.max(240, r.height), left: r.left, top: r.top }; },
  free() { const r = this.stageRect(), p = this.el('tpPanel').classList.contains('open') && r.width > 760 ? 352 : 0; return { w: r.width - p, h: r.height }; },

  apply(smooth) {
    const v = this.view, w = this.el('tpWorld'), s = this.el('tpStage');
    w.classList.toggle('fly', !!smooth);
    w.style.transform = 'translate(' + v.x + 'px,' + v.y + 'px) scale(' + v.z + ')';
    w.style.setProperty('--inv', Math.min(2.6, Math.max(1, .8 / v.z)));
    w.classList.toggle('far', v.z < .42);
    const g = 26 * (v.z < .5 ? v.z * 2 : v.z);
    s.style.backgroundSize = g + 'px ' + g + 'px'; s.style.backgroundPosition = v.x + 'px ' + v.y + 'px';
    this.drawMini();
  },
  fit(smooth) { this.touched = false; this.frame({ x: 0, y: 0, w: this.L.w, h: this.L.h }, 1.15, smooth, 18, 58); },
  frame(r, maxZ, smooth, pad = 50, bottom = 50) {
    const f = this.free(), z = Math.max(.05, Math.min(maxZ, (f.w - 2 * pad) / r.w, (f.h - pad - bottom) / r.h));
    this.view = { z, x: (f.w - r.w * z) / 2 - r.x * z, y: pad + (f.h - pad - bottom - r.h * z) / 2 - r.y * z };
    this.apply(smooth);
  },
  flyTo(k) {
    const ps = this.L.pos.get(k); if (!ps) return;
    this.touched = true;
    // show the object with its cluster around it, close enough to read
    const p = ps[0], z = (this.L.pos.get('c' + p.z) || [p])[0], f = this.free();
    if (k[0] === 'c' || Math.min(f.w / z.w, f.h / z.h) > .75) return this.frame(z, 1.3, true, 30, 60);
    const s = Math.max(.85, Math.min(1.2, this.view.z));
    this.view = { z: s, x: f.w / 2 - (p.x + p.w / 2) * s, y: f.h / 2 - (p.y + Math.min(p.h, 200) / 2) * s };
    this.apply(true);
  },
  zoom(k, cx, cy, smooth) {
    const v = this.view, f = this.free(), x = cx ?? f.w / 2, y = cy ?? f.h / 2, z = Math.min(3, Math.max(.05, v.z * k));
    this.view = { z, x: x - (x - v.x) * z / v.z, y: y - (y - v.y) * z / v.z };
    this.touched = true; this.apply(smooth);
  },

  /* ---------------- minimap ---------------- */
  drawMiniBase() {
    const c = this.el('tpMini'), L = this.L, s = Math.min(c.width / L.w, c.height / L.h), b = this._mini = document.createElement('canvas');
    b.width = c.width; b.height = c.height; this._ms = s; this._mx = (c.width - L.w * s) / 2; this._my = (c.height - L.h * s) / 2;
    const g = b.getContext('2d'), cs = getComputedStyle(document.documentElement), light = document.documentElement.classList.contains('theme-light');
    g.translate(this._mx, this._my); g.scale(s, s);
    L.zones.forEach(z => {
      g.fillStyle = light ? '#dfe7f2' : '#22314d'; g.fillRect(z.X, z.Y, z.w, z.h);
      g.fillStyle = cs.getPropertyValue('--accent') || '#2f81f7'; g.globalAlpha = .5;
      z.items.forEach(i => { if (i.kind === 'host') g.fillRect(z.X + i.x, z.Y + i.y, i.w, i.h); });
      g.globalAlpha = 1;
    });
  },
  drawMini() {
    const c = this.el('tpMini'), v = this.view, L = this.L, r = this.stageRect();
    if (!this._mini) return;
    const inside = v.x >= -4 && v.y >= -4 && v.x + L.w * v.z <= r.width + 4 && v.y + L.h * v.z <= r.height + 4;
    c.classList.toggle('d-none', inside);
    if (inside) return;
    const g = c.getContext('2d'); g.clearRect(0, 0, c.width, c.height); g.drawImage(this._mini, 0, 0);
    g.strokeStyle = '#e8a13c'; g.lineWidth = 2;
    const x = this._mx - v.x / v.z * this._ms, y = this._my - v.y / v.z * this._ms, w = r.width / v.z * this._ms, h = r.height / v.z * this._ms;
    const x1 = Math.max(1, x), y1 = Math.max(1, y);
    g.strokeRect(x1, y1, Math.min(c.width - 1, x + w) - x1, Math.min(c.height - 1, y + h) - y1);
  },

  /* ---------------- search ---------------- */
  find(q) {
    const s = q.toLocaleLowerCase('tr'), hit = x => (x || '').toLocaleLowerCase('tr').includes(s), out = [];
    const add = (k, icon, name, sub) => { if (out.length < 14) out.push({ k, icon, name, sub }); };
    this.X.z.forEach(z => { if (hit(z.name)) add('c' + z.id, 'bi-collection', z.name, z.hosts.length + ' host'); });
    this.M.hosts.forEach(h => { if (hit(h.name) || hit(h.ip)) add('h' + h.id, 'bi-hdd-rack', h.name, h.ip); });
    this.M.networks.forEach(n => { if (hit(this.netName(n)) || n.names.some(hit)) add('n' + n.id, 'bi-ethernet', this.netName(n), n.names.join(', ')); });
    this.M.datastores.forEach(d => { if (hit(d.name)) add('d' + d.id, 'bi-database', d.name, d.hosts.length === 1 ? this.short(this.X.h.get(d.hosts[0]).name) : d.type); });
    this.M.vms.forEach(v => { if (hit(v.n) || hit(v.ip)) add('v' + v.id, 'bi-pc-display', v.n, v.ip); });
    return out;
  },
  suggest(q) {
    const b = this.el('tpSug');
    this.sug = q ? this.find(q) : []; this.si = 0;
    b.classList.toggle('d-none', !q);
    b.innerHTML = this.sug.map((s, i) => '<button data-s="' + i + '" class="' + (i ? '' : 'active') + '"><i class="bi ' + s.icon + '"></i><span>' + App.esc(s.name) + '</span><em>' + App.esc(s.sub || '') + '</em></button>').join('') ||
      '<div class="tp-none">' + t('tp.noMatch', 'Eşleşme yok') + '</div>';
  },
  take(i) { const s = this.sug[i]; if (!s) return; this.suggest(''); this.el('tpQ').blur(); this.select(s.k, { fly: true }); },

  /* ---------------- tooltip ---------------- */
  tip(k, ev) {
    const b = this.el('tpTip'), E = App.esc;
    if (k && k[0] === 'v') {
      const v = this.X.v.get(+k.slice(1));
      b.innerHTML = '<b>' + E(v.n) + '</b><span>' + E([v.ip, v.os].filter(Boolean).join(' · ')) + '</span><span>' +
        [this.modes().power.leg[this.modes().power.of(v)], v.cu == null ? '' : 'CPU ' + this.pc(v.cu), v.ru == null ? '' : 'RAM ' + this.pc(v.ru)].filter(Boolean).map(E).join(' · ') + '</span>';
    } else if (k && k[0] === 'd') {
      const d = this.X.d.get(+k.slice(1));
      b.innerHTML = '<b>' + E(d.name) + '</b><span>' + E(d.type) + ' · ' + App.fmtGb(d.used) + ' / ' + App.fmtGb(d.cap) + '</span><span>' + d.hosts.length + ' host · ' + (this.X.dv.get(d.id) || []).length + ' VM</span>';
    } else if (k && k[0] === 'n' && this.X.n.get(k.slice(1)).vlan) {
      const n = this.X.n.get(k.slice(1));
      b.innerHTML = '<b>' + E(this.netName(n)) + '</b>' + (n.names.length ? '<span>' + E(n.names.join(', ')) + '</span>' : '');
    } else { b.classList.add('d-none'); return; }
    b.classList.remove('d-none');
    const r = this.stageRect(), x = ev.clientX - r.left, y = ev.clientY - r.top;
    b.style.left = Math.min(x + 14, r.width - b.offsetWidth - 8) + 'px';
    b.style.top = (y + 18 + b.offsetHeight > r.height ? y - b.offsetHeight - 10 : y + 18) + 'px';
  },

  /* ---------------- loading / live refresh ---------------- */
  async load(first) {
    let M;
    try { M = await App.api('/api/topology'); }
    catch (e) { if (first) this.state('bi-exclamation-triangle', t('tp.dataFail', 'Topoloji verisi alınamadı.')); return; }
    const old = this.X, oldPos = this.L && this.L.pos;
    this.M = M; this.X = this.index(M);
    if (!M.hosts.length) { this.state('bi-diagram-3', t('tp.empty', 'Gösterilecek host yok. Platform ekleyip senkronize edin ya da gizlenen cluster\'ları açın.')); return; }
    this.el('tpState').classList.add('d-none');
    const sel = this.el('tpPlat'), used = M.platforms.filter(p => M.hosts.some(h => h.p === p.id));
    if (this.plat && !used.some(p => p.id === this.plat)) this.plat = 0;
    sel.innerHTML = '<option value="0">' + t('tp.allPlat', 'Tüm platformlar') + '</option>' + used.map(p => '<option value="' + p.id + '">' + App.esc(p.name) + '</option>').join('');
    sel.value = String(this.plat); sel.classList.toggle('d-none', used.length < 2);
    this.draw();
    if (this.sel && !this.exists(this.sel)) this.sel = null;
    if (this.sel) { this.mark(); this.panel(); } else this.panel();
    this.issueButton();
    if (!first && old) {                                  // VMs that changed host slide to the new place
      const moved = M.vms.filter(v => old.v.has(v.id) && old.v.get(v.id).h !== v.h && old.h.has(old.v.get(v.id).h));
      moved.forEach(v => {
        const a = oldPos.get('v' + v.id), b = this.L.pos.get('v' + v.id), nd = this.nodes.get('v' + v.id);
        if (a && b && nd) nd[0].animate([{ transform: 'translate(' + (a[0].x - b[0].x) + 'px,' + (a[0].y - b[0].y) + 'px) scale(1.8)', zIndex: 9 }, { transform: 'none', zIndex: 9 }], { duration: 1600, easing: 'cubic-bezier(.3,.7,.2,1)' });
      });
      if (moved.length) App.toast(t('tp.moved', '{n} VM başka host\'a taşındı').replace('{n}', moved.length) + ': ' + moved.slice(0, 3).map(v => v.n).join(', ') + (moved.length > 3 ? '…' : ''), 'info');
    }
    if (first || !this.touched) this.fit(false); else this.apply(false);
  },
  state(icon, text) { const s = this.el('tpState'); s.classList.remove('d-none'); s.innerHTML = '<i class="bi ' + icon + '"></i><p>' + App.esc(text) + '</p>'; },
  issueButton() {
    const is = this.issues(), k = is.filter(i => i.sev).length, b = this.el('tpIssues');
    b.innerHTML = '<i class="bi ' + (k ? 'bi-exclamation-triangle' : 'bi-check-circle') + '"></i> ' + (k ? k + ' ' + t('tp.nIssues', 'uyarı') : t('tp.allOk', 'Sorun yok'));
    b.classList.toggle('tp-hot', k > 0);
  },
  live() {
    const b = this.el('tpLive');
    if (!window.EventSource) return;
    const es = new EventSource('/api/topology/stream');
    es.onopen = () => b.classList.add('on');
    es.onerror = () => b.classList.remove('on');
    es.addEventListener('sync', () => { clearTimeout(this._r); this._r = setTimeout(() => this.load(false), 1200); });
  },
  save() { try { localStorage.setItem('vmi-topo', JSON.stringify(this.opt)); } catch (e) { /* ok */ } },

  /* ---------------- events ---------------- */
  bind() {
    const S = this.el('tpStage'), W = this.el('tpWorld'), P = this.el('tpPanel'), pts = new Map();
    let drag = null, pinch = 0;
    const own = e => e.target.closest('.tp-panel,.tp-dock');
    const at = e => { const r = this.stageRect(); return [e.clientX - r.left, e.clientY - r.top]; };
    S.addEventListener('wheel', e => {
      if (own(e)) return;
      e.preventDefault();
      const d = e.deltaMode === 1 ? e.deltaY * 30 : e.deltaY;
      this.zoom(Math.exp(-Math.max(-120, Math.min(120, d)) * (e.ctrlKey ? .01 : .0022)), ...at(e));
    }, { passive: false });
    S.addEventListener('pointerdown', e => {
      if (own(e) || e.button > 1) return;
      pts.set(e.pointerId, at(e));
      drag = { x: e.clientX, y: e.clientY, vx: this.view.x, vy: this.view.y, moved: false, t: e.target };
      pinch = 0;
    });
    window.addEventListener('pointermove', e => {
      if (pts.has(e.pointerId)) {
        pts.set(e.pointerId, at(e));
        if (pts.size === 2) {
          const [a, b] = [...pts.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]);
          if (pinch) this.zoom(d / pinch, (a[0] + b[0]) / 2, (a[1] + b[1]) / 2);
          pinch = d; if (drag) drag.moved = true;
          return;
        }
        const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
        if (!drag.moved && Math.hypot(dx, dy) < 5) return;
        if (!drag.moved) { drag.moved = true; S.classList.add('grab'); this.tip(null); }
        if (!pinch) { this.view.x = drag.vx + dx; this.view.y = drag.vy + dy; this.touched = true; this.apply(false); }
      } else if (e.pointerType === 'mouse') {
        const n = e.target.closest && e.target.closest('.tp-world [data-k]');
        this.tip(n && n.dataset.k, e);
      }
    });
    const up = e => {
      if (!pts.delete(e.pointerId)) return;
      S.classList.remove('grab');
      if (pts.size) { drag = null; const [p] = [...pts.values()], r = this.stageRect(); drag = { x: p[0] + r.left, y: p[1] + r.top, vx: this.view.x, vy: this.view.y, moved: true }; pinch = 0; return; }
      if (e.type === 'pointerup' && drag && !drag.moved) {
        const m = drag.t.closest('[data-more]'), n = drag.t.closest('[data-k]');
        if (m) { this.more.add(m.dataset.more); this.draw(); this.apply(false); }
        else if (n) this.select(n.dataset.k === this.sel ? null : n.dataset.k);
        else this.select(null);
      }
      drag = null;
    };
    window.addEventListener('pointerup', up); window.addEventListener('pointercancel', up);
    S.addEventListener('mouseleave', () => this.tip(null));
    W.addEventListener('dblclick', e => { const n = e.target.closest('[data-k]'); if (n) this.select(n.dataset.k, { fly: true }); });

    P.addEventListener('click', e => {
      const go = e.target.closest('[data-go]'), vm = e.target.closest('[data-vm]');
      if (e.target.closest('#tpClose')) this.select(null);
      else if (e.target.closest('#tpBack')) this.select(this.hist.pop(), { back: true, fly: true });
      else if (e.target.closest('.tp-all')) e.target.closest('.tp-l').classList.add('open');
      else if (vm) App.vmDetail(+vm.dataset.vm);
      else if (go) this.select(go.dataset.go, { fly: true });
    });
    this.el('tpLegend').addEventListener('click', e => {
      const b = e.target.closest('[data-q]'); if (!b) return;
      this.only = this.only === b.dataset.q ? null : b.dataset.q; this.paint();
    });
    this.el('tpColor').addEventListener('change', e => { this.opt.color = e.target.value; this.only = null; this.save(); this.paint(); this.panel(); });
    this.el('tpPlat').addEventListener('change', e => { this.plat = +e.target.value; this.select(null); this.draw(); this.fit(false); });
    const names = on => { if (this.opt.names === on) return; this.opt.names = on; this.save(); this.toggles(); this.draw(); if (this.sel && this.sel !== 'issues') this.flyTo(this.sel); else this.fit(false); };
    this.el('tpTiles').addEventListener('click', () => names(false));
    this.el('tpNames').addEventListener('click', () => names(true));
    this.el('tpIssues').addEventListener('click', () => this.select(this.sel === 'issues' ? null : 'issues'));
    this.el('tpIn').addEventListener('click', () => this.zoom(1.35, null, null, true));
    this.el('tpOut').addEventListener('click', () => this.zoom(1 / 1.35, null, null, true));
    this.el('tpFit').addEventListener('click', () => this.fit(true));
    this.el('tpFull').addEventListener('click', () => {
      if (document.fullscreenElement) document.exitFullscreen(); else document.documentElement.requestFullscreen().catch(() => {});
    });
    document.addEventListener('fullscreenchange', () => document.body.classList.toggle('tp-fs', !!document.fullscreenElement));
    const mini = this.el('tpMini'), jump = e => {
      const r = mini.getBoundingClientRect(), k = mini.width / r.width, f = this.free();
      this.view.x = f.w / 2 - ((e.clientX - r.left) * k - this._mx) / this._ms * this.view.z;
      this.view.y = f.h / 2 - ((e.clientY - r.top) * k - this._my) / this._ms * this.view.z;
      this.touched = true; this.apply(false);
    };
    mini.addEventListener('pointerdown', e => { mini.setPointerCapture(e.pointerId); jump(e); });
    mini.addEventListener('pointermove', e => { if (e.buttons) jump(e); });

    const q = this.el('tpQ'), sg = this.el('tpSug');
    q.addEventListener('input', () => this.suggest(q.value.trim()));
    q.addEventListener('focus', () => { if (q.value.trim()) this.suggest(q.value.trim()); });
    q.addEventListener('keydown', e => {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault(); const k = (this.sug || []).length; if (!k) return;
        this.si = (this.si + (e.key === 'ArrowDown' ? 1 : k - 1)) % k;
        sg.querySelectorAll('button').forEach((b, i) => { b.classList.toggle('active', i === this.si); if (i === this.si) b.scrollIntoView({ block: 'nearest' }); });
      } else if (e.key === 'Enter') { e.preventDefault(); this.take(this.si || 0); }
      else if (e.key === 'Escape') { this.suggest(''); q.blur(); }
      e.stopPropagation();
    });
    sg.addEventListener('mousedown', e => { const b = e.target.closest('[data-s]'); if (b) { e.preventDefault(); this.take(+b.dataset.s); } });
    q.addEventListener('blur', () => setTimeout(() => sg.classList.add('d-none'), 120));

    document.addEventListener('keydown', e => {
      if (e.ctrlKey || e.metaKey || e.altKey || /^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName) || document.querySelector('.offcanvas.show,.modal.show')) return;
      if (e.key === 'Escape') this.select(null);
      else if (e.key === '/') { e.preventDefault(); q.focus(); }
      else if (e.key === '+' || e.key === '=') this.zoom(1.35, null, null, true);
      else if (e.key === '-') this.zoom(1 / 1.35, null, null, true);
      else if (e.key === '0') this.fit(true);
    });
    new ResizeObserver(App.debounce(() => { if (this.L) { if (this.touched) this.apply(false); else { this.draw(); this.fit(false); } } }, 150)).observe(S);
  },
  toggles() { this.el('tpTiles').classList.toggle('active', !this.opt.names); this.el('tpNames').classList.toggle('active', this.opt.names); },

  async init() {
    try { Object.assign(this.opt, JSON.parse(localStorage.getItem('vmi-topo') || '{}')); } catch (e) { /* ok */ }
    const modes = this.modes();
    if (!modes[this.opt.color]) this.opt.color = 'power';
    this.el('tpColor').innerHTML = Object.keys(modes).map(k => '<option value="' + k + '">' + App.esc(modes[k].label) + '</option>').join('');
    this.el('tpColor').value = this.opt.color;
    this.toggles(); this.bind();
    let k = null;
    try { k = decodeURIComponent(location.hash.slice(1)) || null; } catch (e) { /* ok */ }
    await this.load(true);
    if (k && this.X && this.L && this.exists(k)) this.select(k, { fly: true });
    this.live();
  },
};
document.addEventListener('DOMContentLoaded', () => Topo.init());
