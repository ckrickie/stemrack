// One song: what it is, its parts on a timeline, and below that the mixer or the MIDI.
import { h, api, toast, clock, tempo, surface, alpha, View, Beats, STEMS, tracks, QUALITY, COLOR, INK, FOG, DIM, EDGE } from './ui.js';
import { Mixer } from './mixer.js';
import { Midi } from './midi.js';
import { ScrollBar } from './scroll.js';

/** The chords a part goes round in: one turn when they repeat, otherwise all of them. */
function turn(chords, part) {
  const names = chords.filter(q => q.name && Math.min(q.end, part.end) - Math.max(q.start, part.start) > 0.5).map(q => q.name);
  const plain = n => n.replace(/(maj7|m7|7|sus4)$/, x => (x === 'm7' ? 'm' : ''));
  for (let p = 1; p <= 8 && 2 * p <= names.length; p++) {
    let same = 0;
    for (let i = p; i < names.length; i++) same += plain(names[i]) === plain(names[i - p]);
    if (same >= 0.6 * (names.length - p)) return names.slice(0, p);
  }
  return names;
}

export class SongPage {
  constructor(app, song, peaks) {
    this.app = app;
    this.song = song;
    this.peaks = peaks;
    this.bins = peaks.length / 12;
    let top = 1;
    for (let i = 0; i < 6; i++) for (let q = 2 * i * this.bins; q < (2 * i + 1) * this.bins; q++) if (peaks[q] > top) top = peaks[q];
    this.scale = 1 / (top / 255) ** 2;
    this.view = new View();
    this.view.total = song.info.seconds;
    this.beats = new Beats(song.info);
    this.lines = [];
    this.shades = [];
    this.touched = 0;
    this.build();
    this.scroll = new ScrollBar(this);
    this.view.listeners.add(() => this.layout());
    new ResizeObserver(() => this.resize()).observe(this.partsBox);
    this.tab(this.tabs[app.lastTab] ? app.lastTab : 'mixer');
  }

  // ---------------------------------------------------------------- building
  build() {
    const { song, app } = this, { info } = song;
    this.box = {};
    const lcd = (cls, label) => { const b = h('b'); this.box[cls] = b; return h(`div.${cls}`, {}, h('span', {}, label), b); };
    this.half = h('button', { title: 'Count half as fast', onclick: () => this.setTempo(0.5) }, '\u00f72');
    this.twice = h('button', { title: 'Count twice as fast', onclick: () => this.setTempo(2) }, '\u00d72');
    const bpm = h('div.bpm', {}, h('div', {}, h('span', {}, 'BPM'), this.box.bpm = h('b')), info.grid && h('div.twice', {}, this.twice, this.half));
    this.sub = h('p');
    this.title = h('h1', { title: 'Double-click to rename', ondblclick: () => this.rename() });
    this.tabBar = h('div.tabs', { role: 'tablist' });
    this.buildTabs();
    this.partsBox = h('div.parts');
    this.ruler = h('canvas');
    this.rulerBox = h('div.ruler', { title: 'Click to jump, drag to loop' }, this.ruler);
    this.how = h('span');
    this.time = h('div.time', {}, h('div.corner', {}, h('div.how', {}, this.how, h('button', { title: 'Split this song into other tracks', onclick: () => app.splitAgain() }, 'Split again')), h('span', {}, 'Bars'), h('span', {}, 'Chords')),
      h('div', { style: { position: 'relative', 'min-width': 0 } }, this.partsBox, this.rulerBox));
    this.timeline(this.time, true);
    this.body = h('div', { style: { 'min-height': 0, display: 'grid' } });
    this.el = h('div.song', {},
      h('div.head', {}, song.cover && h('div.art', { style: { 'background-image': `url(/api/songs/${song.id}/cover)` } }), h('div.name', {}, this.title, this.sub),
        h('div.lcd', {}, lcd('part', 'Now playing'), bpm, lcd('key', 'Key'), lcd('chord', 'Chord')),
        this.tabBar, h('button.main', { onclick: () => app.exportDialog() }, 'Export')),
      this.time, this.body);
    this.facts();
    this.buildParts();
  }

  facts() {
    const { song } = this, { info } = song, g = info.grid;
    this.title.textContent = song.title;
    this.sub.textContent = [song.artist, clock(info.seconds), g ? `${tempo(g.bpm)} BPM${g.steady ? '' : ', changes'}` : 'no steady beat', g && `${g.meter}/4`, info.key.key, `${info.lufs} LUFS`.replace('-', '\u2212')].filter(Boolean).join(',  ');
    this.how.textContent = QUALITY[song.quality] || '';
    this.half.classList.toggle('on', song.tempo_factor === 0.5);
    this.twice.classList.toggle('on', song.tempo_factor === 2);
  }

  buildParts() {
    const { info } = this.song;
    const main = info.grid?.bpm;
    this.loops = info.parts.map(p => turn(info.chords, p));
    this.parts = info.parts.map((p, i) => {
      const moved = i > 0 && info.parts[i - 1].key !== p.key, sped = p.bpm != null && Math.abs(p.bpm - main) > 0.5;
      const line = h('span', {}, h(moved ? 'em' : 'span', {}, p.key), p.bpm != null && [', ', h(sped ? 'em' : 'span', {}, `${tempo(p.bpm)} BPM`)], p.bars ? `, ${p.bars} bars` : '');
      const title = `${p.name}, ${clock(p.start)} to ${clock(p.end)}\n${p.key} (Camelot ${p.camelot}), next best guess ${p.second}\n${p.bpm != null ? tempo(p.bpm) + ' BPM, ' : ''}${p.bars || '?'} bars\nClick to jump, Shift+click to loop, double-click to rename`;
      return h('div.sec', { title, onclick: e => (e.shiftKey ? this.loopPart(i) : this.app.seek(p.start)), ondblclick: () => this.renamePart(i) },
        h('b', {}, p.name), line,
        h('i', {}, ...tracks(this.song).map(k => h('u', { style: { background: COLOR[STEMS[k]], height: `${Math.max(0, Math.min(1, (p.levels[STEMS[k]] + 34) / 34)) * 100}%` } }))));
    });
    this.partsBox.replaceChildren(...this.parts);
  }

  /** Playhead, loop shading, wheel and click behaviour for anything that shows the song from left to right. */
  timeline(el, isRuler) {
    const line = h('div.head-line'), a = h('div.shade'), b = h('div.shade');
    const wrap = h('div', { style: { position: 'absolute', top: 0, bottom: 0, right: 0, left: 'var(--rail)', overflow: 'hidden', 'pointer-events': 'none', 'z-index': 4 } }, a, b, line);
    el.style.position = 'relative';
    el.append(wrap);
    this.lines.push(line);
    this.shades.push([a, b]);
    const inside = e => { const r = this.partsBox.getBoundingClientRect(); const x = e.clientX - r.left; return x >= 0 && !e.target.closest('.strip, .corner') ? x : null; };
    el.addEventListener('wheel', e => {
      const x = inside(e);
      if (x == null) return;
      e.preventDefault();
      this.touched = performance.now();
      if (e.ctrlKey || (!e.shiftKey && Math.abs(e.deltaY) > Math.abs(e.deltaX) && !e.altKey)) this.view.zoom(Math.exp(-e.deltaY * 0.0022), x);
      else this.view.scroll(e.deltaX || e.deltaY);
    }, { passive: false });
    el.addEventListener('pointerdown', e => {
      const x = inside(e);
      if (x == null || e.button || e.target.closest('.sec')) return;
      const t0 = this.view.t(x);
      let drag = false;
      const move = q => {
        const y = inside({ clientX: q.clientX, target: el });
        if (y == null || (!drag && Math.abs(y - x) < 5)) return;
        drag = true;
        const [lo, hi] = [t0, this.view.t(y)].sort((p, q2) => p - q2), n = this.snap(lo, hi);
        this.app.setLoop(n);
      };
      const up = () => { removeEventListener('pointermove', move); if (!drag) this.app.seek(t0); };
      addEventListener('pointermove', move);
      addEventListener('pointerup', up, { once: true });
    });
    if (isRuler) this.partsBox.addEventListener('pointerdown', e => e.stopPropagation());
  }

  /** Whole bars that cover a dragged range. */
  snap(lo, hi) {
    if (!this.beats.real) return [lo, Math.max(hi, lo + 0.5)];
    const a = this.beats.bar(this.beats.beat(lo)), b = this.beats.bar(this.beats.beat(hi));
    return [Math.max(0, this.beats.time(a.from)), Math.min(this.song.info.seconds, this.beats.time(b.to))];
  }

  // ---------------------------------------------------------------- drawing
  resize() {
    const w = this.partsBox.clientWidth;
    if (!w) return;
    const whole = this.view.span >= this.view.total - 0.01 || this.view.width <= 1;
    this.view.width = w;
    if (whole) this.view.fit(); else this.view.set(this.view.start, this.view.span);
    this.pane?.resize?.();
  }

  layout() {
    const { view, song: { info } } = this;
    info.parts.forEach((p, i) => {                       // only the visible stretch, so the name never scrolls away
      const a = Math.max(0, view.x(p.start)), b = Math.min(view.width, view.x(p.end)), e = this.parts[i];
      e.style.display = b - a < 1 ? 'none' : '';
      e.style.left = `${a}px`;
      e.style.width = `${b - a}px`;
    });
    this.scroll.draw();
    this.drawRuler();
    this.pane?.redraw();
    this.drawLoop();
    this.moveHead(this.app.player.time());
  }

  drawLoop() {
    const l = this.app.player.loop, { view } = this, sr = 44100;
    for (const [a, b] of this.shades) {
      a.style.display = b.style.display = l ? '' : 'none';
      if (!l) continue;
      a.style.left = '0'; a.style.width = `${Math.max(0, view.x(l[0] / sr))}px`;
      b.style.left = `${Math.min(view.width, view.x(l[1] / sr))}px`; b.style.right = '0';
    }
    this.song.info.parts.forEach((p, i) => this.parts[i].classList.toggle('loop', !!l && Math.abs(l[0] / sr - p.start) < 0.02 && Math.abs(l[1] / sr - p.end) < 0.02));
  }

  /** Bar numbers above, chords below. */
  drawRuler() {
    const c = surface(this.ruler);
    if (!c) return;
    const { view, beats } = this, W = this.ruler.clientWidth;
    c.font = '500 14px Extra';
    c.textBaseline = 'middle';
    if (beats.real) {
      const px = this.barWidth(), every = [1, 2, 4, 8, 16, 32].find(k => k * px > 34) || 64;
      beats.downs.forEach((d, i) => {
        const x = view.x(beats.b[d]);
        if (x < -40 || x > W || i % every) return;
        c.fillStyle = DIM;
        c.fillRect(Math.round(x), 0, 1, 7);
        c.fillStyle = FOG;
        c.fillText(String(i + 1), x + 5, 10);
      });
    }
    c.font = '500 15px Semi';
    const { chords, parts } = this.song.info, seen = chords.filter(q => q.name && view.x(q.end) > 0 && view.x(q.start) < W), wide = q => c.measureText(q.name).width + 9;
    if (seen.filter(q => view.x(q.end) - view.x(q.start) > wide(q)).length < 0.75 * seen.length) {      // too far out for single chords: what every part plays
      parts.forEach((p, i) => {
        const x = Math.max(0, view.x(p.start)), y = view.x(p.end) - 10;
        if (y < x || x > W) return;
        let text = '';
        for (const n of this.loops[i]) { const more = text ? `${text}  ${n}` : n; if (x + 8 + c.measureText(more).width > y) break; text = more; }
        c.fillStyle = FOG;
        c.fillText(text, x + 8, 31);
      });
      return;
    }
    let free = -1;
    for (const q of seen) {
      const x = view.x(q.start), w = wide(q);
      if (view.x(q.end) - x < w - 5 || x < free) continue;
      c.fillStyle = EDGE;
      c.fillRect(Math.round(x), 22, 1, 18);
      c.fillStyle = INK;
      c.fillText(q.name, Math.max(2, x + 5), 31);
      free = x + w;
    }
  }

  barWidth() { return this.view.pps * (this.song.info.seconds / Math.max(1, this.beats.downs.length)); }

  /** Faint bar lines behind a lane, stronger ones where a part begins. */
  bars(c, W, H) {
    const { view, beats } = this;
    if (beats.real) {
      const px = this.barWidth(), every = [1, 2, 4, 8, 16].find(k => k * px > 13) || 32;
      c.fillStyle = '#ffffff0b';
      beats.downs.forEach((d, i) => { const x = view.x(beats.b[d]); if (i % every === 0 && x >= 0 && x <= W) c.fillRect(Math.round(x), 0, 1, H); });
    }
    c.fillStyle = '#ffffff26';
    for (const p of this.song.info.parts) { const x = view.x(p.start); if (x > 1 && x <= W) c.fillRect(Math.round(x) - 1, 0, 1, H); }
  }

  moveHead(t) { const x = this.view.x(t); for (const l of this.lines) l.style.transform = `translateX(${x.toFixed(2)}px)`; this.scroll.head(t); }

  frame(t, meters, playing) {
    const { view } = this;
    if (playing && view.span < view.total - 0.01 && performance.now() - this.touched > 2500) {
      const x = view.x(t);
      if (x > view.width * 0.94 || x < 0) view.set(t - view.span * 0.06, view.span);
    }
    this.moveHead(t);
    const { info } = this.song, i = Math.max(0, info.parts.findIndex(p => t < p.end)), p = info.parts[i];
    if (this.nowPart !== i) {
      this.parts[this.nowPart]?.classList.remove('now');
      this.parts[i]?.classList.add('now');
      this.nowPart = i;
      this.box.part.textContent = p.name;
      this.box.bpm.textContent = p.bpm == null ? '?' : tempo(p.bpm);
      this.box.key.replaceChildren(p.key, h('small', {}, p.camelot));
    }
    const ch = info.chords.find(q => t < q.end)?.name || '\u2013';
    if (ch !== this.nowChord) this.box.chord.textContent = this.nowChord = ch;
    this.pane?.frame(meters, t, playing);
  }

  // ---------------------------------------------------------------- actions
  /** Mixer, MIDI, and one tab for every add-on that is installed. The plus leads to those that are not. */
  buildTabs(then) {
    const { addons } = this.app.state, on = this.tabs && Object.keys(this.tabs).find(k => this.tabs[k].classList.contains('on'));
    const make = (name, label) => h('button', { role: 'tab', onclick: () => this.tab(name) }, label);
    this.tabs = { mixer: make('mixer', 'Mixer'), midi: make('midi', 'MIDI') };
    for (const a of addons) if (a.installed) this.tabs[a.id] = make(a.id, a.tab);
    this.tabBar.replaceChildren(...Object.values(this.tabs), addons.some(a => !a.installed) ? h('button.more', { title: `Add-ons: ${addons.filter(a => !a.installed).map(a => a.name).join(', ')}`, 'aria-label': 'Add-ons', onclick: () => this.app.addonsDialog() }, '+') : '');
    if (then && this.tabs[then]) this.tab(then); else if (on) this.tabs[on]?.classList.add('on');
  }

  async tab(name) {
    let Pane = { mixer: Mixer, midi: Midi }[name];
    if (!Pane) try { Pane = (await import(`/addons/${name}/web/${name}.js`)).default; } catch (e) { toast(`This add-on did not start. ${e.message}`); return; }
    this.app.lastTab = name;
    for (const [k, b] of Object.entries(this.tabs)) { b.classList.toggle('on', k === name); b.setAttribute('aria-selected', k === name); }
    this.lines.length = this.shades.length = 1;           // keep the ruler's own
    this.pane?.close?.();
    this.pane = new Pane(this);
    this.body.replaceChildren(this.pane.el);
    requestAnimationFrame(() => { this.pane.resize?.(); this.layout(); });
    this.app.drawTransport();
  }

  zoomBy(k) { const x = this.view.x(this.app.player.time()); this.touched = performance.now(); this.view.zoom(k, x > 0 && x < this.view.width ? x : this.view.width / 2); }

  loopPart(i) { const p = this.song.info.parts[i], on = this.parts[i].classList.contains('loop'); this.app.setLoop(on ? null : [p.start, p.end]); if (!on) this.app.seek(p.start); }

  async change(body) {
    try {
      const s = await api('PATCH', `/songs/${this.song.id}`, body);
      this.song = Object.assign(this.song, s);
      this.beats = new Beats(s.info);
      this.nowPart = this.nowChord = null;
      this.facts();
      this.buildParts();
      this.pane.changed?.();
      this.layout();
    } catch (e) { toast(e.message); }
  }

  setTempo(f) { this.change({ tempo_factor: this.song.tempo_factor === f ? 1 : f }); }

  edit(el, text, save) {
    const i = h('input', { type: 'text', value: text, style: { width: '100%', padding: '1px 5px', font: 'inherit' } });
    let over = false;
    const end = ok => { if (over) return; over = true; el.textContent = text; if (ok && i.value.trim() && i.value.trim() !== text) save(i.value.trim()); };
    i.addEventListener('keydown', e => { e.stopPropagation(); if (e.key === 'Enter') end(true); if (e.key === 'Escape') end(false); });
    i.addEventListener('blur', () => end(true));
    for (const k of ['click', 'dblclick', 'pointerdown']) i.addEventListener(k, e => e.stopPropagation());
    el.replaceChildren(i);
    i.focus();
    i.select();
  }

  rename() { this.edit(this.title, this.song.title, v => this.change({ title: v })); }
  renamePart(i) { this.edit(this.parts[i].querySelector('b'), this.song.info.parts[i].name, v => this.change({ part: { index: i, name: v } })); }
}
export { alpha };
