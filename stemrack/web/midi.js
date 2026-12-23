// The MIDI page, laid out like a beat-making program: playlist with pattern clips on top, channel rack and piano roll below.
import { h, api, toast, wait, surface, alpha, STEMS, tracks, LABEL, COLOR, INK, FOG, DIM, WELL, EDGE } from './ui.js';
import { msButtons } from './mixer.js';

const GRID = { off: 'Off', '1/8': '1/8', '1/16': '1/16', '1/16t': '1/16 triplet', '1/32': '1/32' };
const NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
const BLACK = new Set([1, 3, 6, 8, 10]);
const SCALE = { major: [0, 2, 4, 5, 7, 9, 11], minor: [0, 2, 3, 5, 7, 8, 10] };
const ROOT = { C: 0, 'C#': 1, D: 2, Eb: 3, E: 4, F: 5, 'F#': 6, G: 7, Ab: 8, 'G#': 8, A: 9, Bb: 10, B: 11 };
/** FL Studio calls MIDI note 60 C5. */
const noteName = p => NAMES[p % 12] + Math.floor(p / 12);
const KEYS = 64, VEL = 50, TOP = 22;

export class Midi {
  constructor(page) {
    this.page = page;
    this.app = page.app;
    this.el = h('div', { style: { 'min-height': 0, display: 'grid' } });
    if (page.song.has_midi) this.load(); else this.ask();
  }

  // ---------------------------------------------------------------- before there is any MIDI
  job() { return this.app.state.jobs.find(j => j.song === this.page.song.id && j.action === 'midi' && (j.state === 'running' || j.state === 'waiting')); }

  ask() {
    this.data = null;
    this.bar = h('b', { style: { width: '0' } });
    this.txt = h('p', {}, '');
    this.go = h('button.main', { onclick: () => this.convert() }, 'Convert to MIDI');
    this.meterBox = h('div.bar', { hidden: true }, this.bar);
    this.el.replaceChildren(h('div.deck.top', {}, this.page.scroll.el, h('div.convert', {}, h('h2', {}, 'Turn the stems into notes'), h('p', {}, 'Vocals and bass become one melody line each, guitar, piano and the rest become chords, drums become hits on kick, snare and hats. Lines and drums come out well. Dense chords and distorted sounds are a sketch to clean up in your DAW.'), this.go, this.meterBox, this.txt)));
    this.progress();
  }

  async convert() {
    try { await api('POST', `/songs/${this.page.song.id}/midi`, { engine: '' }); await this.app.poll(); this.progress(); } catch (e) { toast(e.message); }
  }

  progress() {
    if (this.data || !this.go) return;
    const j = this.job();
    this.go.hidden = !!j;
    this.meterBox.hidden = !j;
    this.txt.textContent = j ? [j.state === 'waiting' ? 'Waiting for another song' : j.stage, wait(j.left)].filter(Boolean).join(', ') : '';
    this.bar.style.width = `${(j?.p || 0) * 100}%`;
  }

  // ---------------------------------------------------------------- with MIDI
  async load() {
    const { song } = this.page;
    let d;
    try { d = await api('GET', `/songs/${song.id}/midi?quantize=${encodeURIComponent(this.app.state.settings.quantize)}`); } catch (e) { toast(e.message); this.ask(); return; }
    this.data = d;
    const { beats } = this.page;
    const notes = {};
    for (const t of d.tracks) {
      notes[t.stem] = t.notes.map(([b, n, p, v]) => { const a = beats.time(b); return [a, beats.time(b + n) - a, p, v]; });
      const ps = t.notes.map(n => n[2]);
      t.low = Math.min(...ps, 127);
      t.high = Math.max(...ps, 0);
    }
    this.app.player.setNotes(notes);
    this.app.drawTransport();
    if (!this.rows) this.build();
    this.pick(this.sel && d.tracks[this.sel.i]?.notes.length ? this.sel.i : d.tracks.findIndex(t => t.stem !== 'drums' && t.notes.length));
    this.resize();
    this.redraw();
  }

  build() {
    const { page, app } = this, shown = tracks(page.song);
    this.rows = this.data.tracks.map((t, i) => {
      const ms = t.notes.length ? msButtons(app, page.song, i) : null, canvas = h('canvas');
      const strip = h('div.strip', { style: { '--c': COLOR[t.stem] }, onclick: e => !e.target.closest('button') && this.pick(i) }, h('div.fill'), h('div.label', {}, h('b', {}, t.name)), ms?.el);
      return { el: h('div.lane', { hidden: !shown.includes(i), onpointerdown: () => this.pick(i) }, strip, h('div.pane', {}, canvas)), canvas, ms };
    });
    const lanes = h('div.lanes.six', { style: { '--rows': shown.length } }, ...this.rows.map(r => r.el));
    page.timeline(lanes);
    this.rack = h('canvas', { style: { cursor: 'pointer' } });
    this.rackBox = h('div.rackbox', {}, this.rack);
    this.rackTitle = h('h2');
    this.roll = h('canvas');
    this.rollBox = h('div.rollbox', { title: 'Wheel scrolls, Shift+wheel moves in time, Ctrl+wheel zooms, click jumps' }, this.roll);
    this.rollTitle = h('h2');
    this.ghost = true;
    const step = h('select', { onchange: async e => { try { app.state.settings = await api('PUT', '/settings', { quantize: e.target.value }); await this.load(); } catch (err) { toast(err.message); } } },
      ...Object.entries(GRID).map(([k, v]) => h('option', { value: k, selected: k === app.state.settings.quantize }, v)));
    this.el.replaceChildren(h('div.midi', {}, lanes, page.scroll.el, h('div.desk', {},
      h('section', {}, h('div.title', {}, this.rackTitle, h('button', { title: 'Write the notes again', onclick: () => this.again() }, 'Convert again')), this.rackBox),
      h('section', {}, h('div.title', {}, this.rollTitle, h('label', { class: 'check' }, h('input', { type: 'checkbox', checked: true, onchange: e => { this.ghost = e.target.checked; this.drawRoll(); } }), 'Other tracks'), h('label', {}, 'Snap to', step)), this.rollBox))));
    this.rack.addEventListener('click', e => {
      const r = this.rackRows[Math.floor((e.offsetY - 6) / this.rackH)];
      if (!r) return;
      if (e.offsetX < 30) app.mute(r.i); else this.pick(r.i);
    });
    this.rollBox.addEventListener('wheel', e => {
      e.preventDefault();
      this.touched = performance.now();
      if (e.ctrlKey) {
        const at = this.from + (e.offsetX - KEYS) / this.ppb;
        this.ppb = Math.max(8, Math.min(240, this.ppb * Math.exp(-e.deltaY * 0.0022)));
        this.from = at - (e.offsetX - KEYS) / this.ppb;
      } else if (e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) this.from += (e.deltaX || e.deltaY) / this.ppb;
      else this.top -= e.deltaY / this.rh * 0.6;
      this.clampRoll();
      this.drawRoll();
    }, { passive: false });
    this.rollBox.addEventListener('pointerdown', e => { if (e.offsetX > KEYS) app.seek(Math.max(0, page.beats.time(this.from + (e.offsetX - KEYS) / this.ppb))); });
    new ResizeObserver(() => { this.resize(); this.redraw(); }).observe(this.rollBox);
    this.sync();
  }

  async again() { try { await api('POST', `/songs/${this.page.song.id}/midi`, { engine: '' }); this.page.song.has_midi = false; this.rows = null; this.ask(); await this.app.poll(); this.progress(); } catch (e) { toast(e.message); } }

  pick(i) {
    if (i < 0 || !this.data) return;
    const t = this.data.tracks[i];
    if (!t.notes.length) return;
    const other = this.sel?.i !== i;
    this.sel = { i, t };
    this.rows.forEach((r, k) => r.el.classList.toggle('sel', k === i));
    this.rollTitle.replaceChildren(t.name, h('span', {}, `${t.notes.length} notes`));
    this.lanes = t.stem === 'drums' ? t.lanes : null;
    if (other || this.top == null) this.center();
    this.drawRoll();
    this.rackAt = null;
  }

  /** Start the roll at the bar that plays now and bring its notes into view. */
  center() {
    this.rh = this.lanes ? 24 : 13;
    if (this.ppb == null) this.ppb = Math.max(12, (this.rollBox.clientWidth - KEYS) / 16) || 40;
    if (this.from == null) this.from = this.page.beats.bar(this.page.beats.beat(this.app.player.time())).from;
    this.top = null;
    this.reveal();
    this.clampRoll();
  }

  /** Scroll up or down when most notes on screen lie outside the visible pitches. */
  reveal() {
    if (this.lanes) return;
    const { t } = this.sel, rows = this.gridH() / this.rh, to = this.from + (this.rollBox.clientWidth - KEYS) / this.ppb;
    let ps = t.notes.filter(n => n[0] >= this.from - 0.5 && n[0] < to).map(n => n[2]);
    if (!ps.length) { if (this.top != null) return; const i = Math.max(0, t.notes.findIndex(n => n[0] >= this.from)); ps = t.notes.slice(i, i + 24).map(n => n[2]); }
    ps.sort((a, b) => a - b);
    if (this.top != null && ps.filter(p => p <= this.top - 0.5 && p > this.top - rows + 1).length >= ps.length * 0.85) return;
    const lo = ps[Math.floor(ps.length * 0.05)], hi = ps[Math.min(ps.length - 1, Math.floor(ps.length * 0.95))];
    this.top = hi - lo < rows - 2 ? (hi + lo) / 2 + rows / 2 : ps[ps.length >> 1] + rows / 2;
  }

  gridH() { return Math.max(40, this.rollBox.clientHeight - TOP - VEL); }

  clampRoll() {
    const rows = this.gridH() / this.rh;
    this.top = this.lanes ? 0 : Math.max(rows - 1 + 12, Math.min(119, this.top));
    const end = this.page.beats.beat(this.page.song.info.seconds), first = Math.min(0, this.page.beats.bar(0).from);
    this.from = Math.max(first, Math.min(end - 2, this.from));
  }

  sync() { this.rows?.forEach((r, i) => { r.ms?.show(this.app.player.mix[i]); r.el.classList.toggle('off', !this.app.player.audible(i)); }); this.rackAt = null; if (this.data) this.redraw(); }

  changed() { if (this.data) this.load(); }

  resize() {
    if (!this.data) return;
    const w = this.rollBox.clientWidth - KEYS;
    if (w > 60 && this.wide !== w) { this.ppb = this.wide ? this.ppb * w / this.wide : Math.max(12, w / 16); this.wide = w; }
    if (this.sel) this.clampRoll();
    this.rackAt = null;
  }

  redraw() { if (this.data && this.rows) { this.rows.forEach((_, i) => this.drawClips(i)); this.drawRoll(); this.rackAt = null; } }

  // ---------------------------------------------------------------- playlist
  drawClips(i) {
    const { page } = this, r = this.rows[i], t = this.data.tracks[i], c = surface(r.canvas);
    if (!c) return;
    const W = r.canvas.clientWidth, H = r.canvas.clientHeight, { view, beats } = page, on = this.app.player.audible(i), col = on ? COLOR[t.stem] : DIM;
    page.bars(c, W, H);
    const head = H > 38 ? 13 : 0, lo = t.low, span = Math.max(7, t.high - t.low), lanes = t.lanes && new Map(t.lanes.map((l, k) => [l.pitch, 1 - (k + 0.5) / t.lanes.length]));
    c.font = '560 12px Semi';
    c.textBaseline = 'middle';
    let k = 0;
    for (const q of t.clips) {
      const a = view.x(beats.time(q.beat)), b = view.x(beats.time(q.beat + q.beats));
      while (k < t.notes.length && t.notes[k][0] < q.beat - 1e-6) k++;
      if (b < 0 || a > W) continue;
      const w = Math.max(1, b - a - 1);
      c.fillStyle = alpha(col, 0.2);
      c.fillRect(a, 3, w, H - 6);
      if (head) {
        c.fillStyle = alpha(col, 0.55);
        c.fillRect(a, 3, w, head);
        const left = Math.max(a, 0), room = a + w - left, text = room > 58 ? q.name : room > 15 ? String(q.pattern) : '';      // stays readable while its clip slides out
        if (text) { c.fillStyle = INK; c.fillText(text, left + 4, 3 + head / 2 + 0.5); }
      }
      const y0 = 5 + head, hh = H - y0 - 6;
      c.fillStyle = on ? alpha(col, 1) : alpha(col, 0.6);
      for (let j = k; j < t.notes.length && t.notes[j][0] < q.beat + q.beats - 1e-6; j++) {
        const n = t.notes[j], x = view.x(beats.time(n[0])), y = lanes ? lanes.get(n[2]) ?? 0.5 : (n[2] - lo) / span;
        c.fillRect(x, y0 + (1 - y) * hh - 0.5, lanes ? Math.max(1, Math.min(2.5, view.pps * 0.05)) : Math.max(1.2, view.x(beats.time(n[0] + n[1])) - x - 0.4), Math.max(1.6, Math.min(3, hh / 14)));
      }
    }
  }

  // ---------------------------------------------------------------- channel rack: the bar that plays right now
  drawRack(t) {
    const { page, data } = this, q = page.beats.beat(t + 0.025), bar = page.beats.bar(q), step = Math.floor((q - bar.from) * 4 + 1e-6);
    const at = `${bar.from}/${step}`;
    if (at === this.rackAt) return;
    this.rackAt = at;
    const rows = this.rackRows = [];
    data.tracks.forEach((tr, i) => {
      if (!tr.notes.length) return;
      if (tr.lanes) for (const l of tr.lanes) rows.push({ i, tr, name: l.name, pitch: l.pitch });
      else rows.push({ i, tr, name: tr.name });
    });
    const W = this.rackBox.clientWidth, rh = this.rackH = Math.max(21, Math.min(34, Math.floor((this.rackBox.clientHeight - 12) / rows.length)));
    if (!W) return;
    const H = rows.length * rh + 12;
    this.rack.style.height = `${H}px`;
    const c = surface(this.rack, W, H);
    this.rackTitle.replaceChildren('Channel rack', h('span', {}, bar.n ? `bar ${bar.n}` : 'upbeat'));
    const cells = Math.max(1, Math.round((bar.to - bar.from) * 4)), x0 = 138, cw = (W - x0 - 10) / cells;
    c.textBaseline = 'middle';
    rows.forEach((r, k) => {
      const y = 6 + k * rh, col = COLOR[r.tr.stem], on = this.app.player.audible(r.i), sel = this.sel?.i === r.i;
      c.fillStyle = on ? INK : EDGE;
      c.beginPath(); c.arc(17, y + rh / 2, 4, 0, 7); c.fill();
      c.fillStyle = sel ? alpha(col, 0.5) : '#3b474e';
      c.fillRect(32, y + 2, 98, rh - 4);
      c.fillStyle = col;
      c.fillRect(32, y + 2, 4, rh - 4);
      c.fillStyle = on ? INK : FOG;
      c.font = '580 14px Semi';
      c.fillText(r.name, 43, y + rh / 2 + 0.5);
      const list = r.tr.notes, inBar = [];
      let lo = 0, hi = list.length;
      while (lo < hi) { const m = (lo + hi) >> 1; if (list[m][0] < bar.from - 1e-3 - (r.pitch ? 0 : 8)) lo = m + 1; else hi = m; }
      for (let j = lo; j < list.length && list[j][0] < bar.to - 1e-3; j++) if (r.pitch ? list[j][2] === r.pitch && list[j][0] >= bar.from - 1e-3 : list[j][0] + list[j][1] > bar.from) inBar.push(list[j]);
      if (r.pitch) {
        const hit = new Map();
        for (const n of inBar) hit.set(Math.round((n[0] - bar.from) * 4) % cells, n[3]);
        for (let s = 0; s < cells; s++) {
          const v = hit.get(s), x = x0 + s * cw;
          c.fillStyle = v ? alpha(on ? col : DIM, 0.45 + 0.55 * Math.min(1, v / 115)) : (s >> 2) % 2 ? '#44515a' : '#37434a';
          c.fillRect(x + 1.5, y + 3, cw - 3, rh - 6);
          if (s === step) { c.fillStyle = v ? '#ffffffb0' : '#ffffff30'; c.fillRect(x + 1.5, y + 3, cw - 3, 3); }
        }
      } else {
        c.fillStyle = '#37434a';
        c.fillRect(x0 + 1.5, y + 3, cells * cw - 3, rh - 6);
        c.save();
        c.beginPath(); c.rect(x0 + 1.5, y + 3, cells * cw - 3, rh - 6); c.clip();
        const low = Math.min(...inBar.map(n => n[2]), 127), high = Math.max(...inBar.map(n => n[2]), 0), sp = Math.max(6, high - low), hh = rh - 12;
        c.fillStyle = on ? col : DIM;
        for (const n of inBar) c.fillRect(x0 + (n[0] - bar.from) * 4 * cw + 1, y + 6 + (1 - (n[2] - low + (sp - (high - low)) / 2) / sp) * (hh - 2), Math.max(2, n[1] * 4 * cw - 1.5), 2.6);
        c.fillStyle = '#ffffff50';
        c.fillRect(x0 + step * cw + 1, y + 3, 1.5, rh - 6);
        c.restore();
      }
    });
  }

  // ---------------------------------------------------------------- piano roll
  drawRoll() {
    if (!this.sel || !this.rollBox) return;
    const c = surface(this.roll), { page, sel: { t, i }, rh, ppb, from, top, lanes } = this;
    if (!c) return;
    const W = this.roll.clientWidth, H = this.roll.clientHeight, gh = this.gridH(), g0 = TOP, x = b => KEYS + (b - from) * ppb, { beats } = page, last = from + (W - KEYS) / ppb;
    const rowOf = lanes ? new Map(lanes.map((l, k) => [l.pitch, k])) : null, y = p => g0 + (lanes ? rowOf.get(p) ?? 0 : Math.round(top) - p) * rh, off = lanes ? 0 : 0;
    const part = page.song.info.parts.find(q => beats.time(from + 1) < q.end) || page.song.info.parts[0], [root, mode] = part.key.split(' '), inKey = new Set(SCALE[mode].map(s => (s + ROOT[root]) % 12));
    c.save();
    c.beginPath(); c.rect(0, g0, W, gh); c.clip();
    // rows
    if (lanes) lanes.forEach((_, k) => { c.fillStyle = k % 2 ? '#252f35' : '#2b363c'; c.fillRect(KEYS, g0 + k * rh, W, rh - 1); });
    else for (let p = Math.round(top); p > top - gh / rh - 1; p--) { c.fillStyle = inKey.has(((p % 12) + 12) % 12) ? '#2f3b42' : '#252e34'; c.fillRect(KEYS, y(p) + off, W, rh - 1); }
    // time lines
    const fine = ppb > 44 ? 4 : ppb > 22 ? 2 : 1;
    for (let b = Math.floor(from); b <= last; b++) for (let s = 0; s < fine; s++) { c.fillStyle = s ? '#ffffff09' : '#ffffff17'; c.fillRect(Math.round(x(b + s / fine)), g0, 1, gh); }
    c.fillStyle = '#00000070';
    for (const d of beats.downs) { const b = beats.beat(beats.b[d]); if (b >= from - 0.01 && b <= last) c.fillRect(Math.round(x(b)) - 1, g0, 2, gh); }
    // notes of the other tracks, then this one
    const draw = (tr, ghost) => {
      const list = tr.notes;
      let lo = 0, hi = list.length;
      while (lo < hi) { const m = (lo + hi) >> 1; if (list[m][0] < from - 16) lo = m + 1; else hi = m; }
      const col = ghost ? '#8fa0a9' : COLOR[tr.stem];
      c.font = '620 11px Semi';
      c.textBaseline = 'middle';
      for (let j = lo; j < list.length && list[j][0] < last; j++) {
        const [b, n, p, v] = list[j];
        if (b + n < from) continue;
        const a = x(b), w = lanes ? Math.max(7, Math.min(0.25 * ppb, 22) - 2) : Math.max(3, n * ppb - 1), yy = y(p);
        if (yy < g0 - rh || yy > g0 + gh) continue;
        if (ghost) { c.fillStyle = alpha(col, 0.16); c.fillRect(a, yy + 1, w, rh - 3); continue; }
        c.fillStyle = alpha(col, 0.5 + 0.5 * Math.min(1, v / 110));
        c.fillRect(a, yy + (lanes ? 4 : 0.5), w, lanes ? rh - 9 : rh - 2);
        c.fillStyle = '#ffffff55';
        c.fillRect(a, yy + (lanes ? 4 : 0.5), 2, lanes ? rh - 9 : rh - 2);
        if (!lanes && w > 25 && rh > 11) { c.fillStyle = '#12181bd0'; c.fillText(noteName(p), a + 5, yy + rh / 2 - 0.2); }
      }
    };
    if (this.ghost && !lanes) this.data.tracks.forEach((tr, k) => { if (k !== i && !tr.lanes) draw(tr, true); });
    draw(t, false);
    // keys
    c.fillStyle = EDGE;
    c.fillRect(0, g0, KEYS, gh);
    c.textBaseline = 'middle';
    if (lanes) lanes.forEach((l, k) => { c.fillStyle = '#3b474e'; c.fillRect(0, g0 + k * rh, KEYS - 2, rh - 1); c.fillStyle = INK; c.font = '560 12px Semi'; c.fillText(l.name, 6, g0 + k * rh + rh / 2, KEYS - 10); });
    else for (let p = Math.round(top); p > top - gh / rh - 1; p--) {
      const black = BLACK.has(p % 12);
      c.fillStyle = black ? '#1b2226' : '#d5dee2';
      c.fillRect(0, y(p), black ? KEYS * 0.6 : KEYS - 2, rh - (black ? 0.5 : 1));
      if (black) { c.fillStyle = '#d5dee2'; c.fillRect(KEYS * 0.6, y(p), KEYS * 0.4 - 2, rh / 2 - 0.5); c.fillRect(KEYS * 0.6, y(p) + rh / 2 + 0.5, KEYS * 0.4 - 2, rh / 2 - 0.5); }
      if (p % 12 === 0) { c.fillStyle = '#1b2226'; c.font = '640 11px Semi'; c.fillText(noteName(p), KEYS - 23, y(p) + rh / 2 - 0.2); }
    }
    c.restore();
    // bar numbers
    c.fillStyle = '#28323899';
    c.fillStyle = WELL;
    c.fillRect(0, 0, W, TOP);
    c.font = '500 14px Extra';
    c.textBaseline = 'middle';
    beats.downs.forEach((d, k) => { const a = x(d); if (a >= KEYS - 1 && a < W) { c.fillStyle = DIM; c.fillRect(Math.round(a), 6, 1, TOP - 6); c.fillStyle = FOG; c.fillText(String(k + 1), a + 5, TOP / 2 + 1); } });
    // velocities
    const v0 = H - VEL;
    c.fillStyle = '#222b30';
    c.fillRect(KEYS, v0, W - KEYS, VEL);
    c.fillStyle = WELL;
    c.fillRect(0, v0, KEYS, VEL);
    c.fillStyle = FOG;
    c.font = '450 12px Semi';
    c.fillText('Velocity', 7, v0 + VEL / 2);
    for (const [b, , , v] of t.notes) {
      if (b < from || b > last) continue;
      const hh = v / 127 * (VEL - 9), a = x(b);
      c.fillStyle = COLOR[t.stem];
      c.fillRect(a, H - hh, 2, hh);
      c.fillRect(a - 1.5, H - hh - 2, 5, 3);
    }
    this.drawnAt = null;
    this.drawHead(this.app.player.time());
  }

  drawHead(t) {
    const a = KEYS + (this.page.beats.beat(t) - this.from) * this.ppb;
    if (!this.headLine) { this.headLine = h('div.head-line'); this.rollBox.append(this.headLine); }
    this.headLine.style.transform = `translateX(${a.toFixed(2)}px)`;
    this.headLine.style.visibility = a < KEYS || a > this.rollBox.clientWidth ? 'hidden' : '';
  }

  frame(_, t, playing) {
    if (!this.data || !this.rows) return;
    this.drawRack(t);
    const b = this.page.beats.beat(t), wide = (this.rollBox.clientWidth - KEYS) / this.ppb;
    if (this.last !== t) {
      const jumped = this.last == null || Math.abs(t - this.last) > 0.6;
      if ((playing || jumped) && performance.now() - (this.touched || 0) > 2500 && (b < this.from || b > this.from + wide)) {
        this.from = this.page.beats.bar(b).from;
        this.reveal();
        this.clampRoll();
        this.drawRoll();
      }
      this.last = t;
      this.drawHead(t);
    }
  }
}
export { LABEL, STEMS };
