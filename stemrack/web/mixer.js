// Six tracks, or four. The header of a track is its fader and its meter; the waveform grows and shrinks with the volume.
import { h, surface, alpha, STEMS, tracks, LABEL, COLOR, DIM, toGain, toTravel, decibel } from './ui.js';

const meterX = v => Math.max(0, Math.min(1, (20 * Math.log10(v + 1e-6) + 54) / 54));

/** Header that is dragged left and right to set a volume. onset(gain) is called while dragging. */
export function fader({ name, color, gain, onset, buttons, disabled, note }) {
  const fill = h('div.fill'), knob = h('div.knob'), level = h('div.level'), peak = h('div.peak'), num = h('span', {}, note || '');
  const el = h('div.strip', { style: { '--c': color }, role: 'slider', tabindex: disabled ? null : '0', 'aria-label': `${name} volume`, 'aria-valuemin': '0', 'aria-valuemax': '100', title: disabled ? null : 'Drag sideways for volume, double-click for 0 dB' },
    fill, knob, h('div.zero'), level, peak, h('div.label', {}, h('b', {}, name), num), buttons);
  let g = gain, top = 0, hold = 0;
  const show = () => {
    const p = toTravel(g);
    fill.style.width = knob.style.left = `${p * 100}%`;
    if (!note) num.textContent = decibel(g);
    el.setAttribute('aria-valuenow', String(Math.round(p * 100)));
    el.setAttribute('aria-valuetext', decibel(g));
  };
  const put = p => { g = toGain(Math.max(0, Math.min(1, p))); if (Math.abs(p - 0.75) < 0.012) g = 1; show(); onset(g); };
  if (!disabled) {
    el.addEventListener('pointerdown', e => {
      if (e.button || e.target.closest('button')) return;
      el.setPointerCapture(e.pointerId);
      const box = el.getBoundingClientRect(), from = toTravel(g), x0 = e.clientX;
      let moved = false;
      const move = q => { if (moved || Math.abs(q.clientX - x0) > 2) { moved = true; put(from + (q.clientX - x0) / box.width); } };
      const up = q => { el.removeEventListener('pointermove', move); if (!moved && q.type === 'pointerup') put((q.clientX - box.left) / box.width); };
      el.addEventListener('pointermove', move);
      el.addEventListener('pointerup', up, { once: true });
      el.addEventListener('pointercancel', up, { once: true });
    });
    el.addEventListener('dblclick', e => { if (!e.target.closest('button')) put(0.75); });
    el.addEventListener('keydown', e => {
      const d = { ArrowRight: 0.02, ArrowUp: 0.02, ArrowLeft: -0.02, ArrowDown: -0.02 }[e.key];
      if (d) { e.preventDefault(); e.stopPropagation(); put(toTravel(g) + d); }
    });
  }
  show();
  return {
    el,
    set(v) { g = v; show(); },
    meter(m) {                                          // [rms, peak] or null
      const p = m ? meterX(m[1]) : 0;
      top = Math.max(p, top - 0.012);
      if (p >= hold) hold = p; else hold = Math.max(top, hold - 0.004);
      level.style.transform = `scaleX(${top.toFixed(4)})`;
      peak.style.transform = `translateX(${(hold * el.clientWidth - 2).toFixed(1)}px)`;
      peak.style.opacity = hold > 0.02 ? 1 : 0;
    },
  };
}

export function msButtons(app, song, i) {
  const key = tracks(song).indexOf(i) + 1;
  const m = h('button', { title: `Mute (Shift+${key})`, 'aria-label': `Mute ${LABEL[STEMS[i]]}`, onclick: () => app.mute(i) }, 'M');
  const s = h('button', { title: `Solo (${key})`, 'aria-label': `Solo ${LABEL[STEMS[i]]}`, onclick: () => app.solo(i) }, 'S');
  return { el: h('div.ms', {}, m, s), show(x) { m.classList.toggle('on', x.mute); s.classList.toggle('on', x.solo); m.setAttribute('aria-pressed', x.mute); s.setAttribute('aria-pressed', x.solo); } };
}

export class Mixer {
  constructor(page) {
    this.page = page;
    const { app, song } = page;
    const shown = tracks(song);
    this.rows = STEMS.map((s, i) => {
      const live = song.info.live?.[s] !== false;
      const ms = live ? msButtons(app, song, i) : null;
      const strip = fader({ name: LABEL[s], color: COLOR[s], gain: app.player.mix[i].gain, disabled: !live, note: live ? '' : 'Not in this song', buttons: ms?.el, onset: g => { app.player.set(i, { gain: g }); this.draw(i); app.keepMix(); } });
      const canvas = h('canvas');
      return { el: h(`div.lane${live ? '' : '.absent'}`, { hidden: !shown.includes(i) }, strip.el, h('div.pane', {}, canvas)), strip, canvas, ms, live };
    });
    const lanes = h('div.lanes.six', { style: { '--rows': shown.length } }, ...this.rows.map(r => r.el));
    page.timeline(lanes);
    this.el = h('div.deck', {}, lanes, page.scroll.el);
    this.sync();
  }

  sync() {
    const { player } = this.page.app;
    this.rows.forEach((r, i) => {
      r.ms?.show(player.mix[i]);
      r.strip.set(player.mix[i].gain);
      r.el.classList.toggle('off', !player.audible(i));
      this.draw(i);
    });
  }

  redraw() { this.rows.forEach((_, i) => this.draw(i)); }

  draw(i) {
    const r = this.rows[i], c = surface(r.canvas), p = this.page;
    if (!c) return;
    const W = r.canvas.clientWidth, H = r.canvas.clientHeight;
    p.bars(c, W, H);
    if (!p.peaks) return;
    const n = p.bins, pk = p.peaks.subarray(2 * i * n, (2 * i + 1) * n), rm = p.peaks.subarray((2 * i + 1) * n, (2 * i + 2) * n);
    const { player } = p.app, on = player.audible(i), g = player.mix[i].gain, col = on ? COLOR[STEMS[i]] : DIM;
    const v = p.view, per = v.span * 100 / W, mid = H / 2, high = mid - 3, k = p.scale;
    const tall = q => Math.min(1, ((q / 255) ** 2 * g * k)) ** 0.7 * high;
    const outer = new Path2D(), inner = new Path2D(), step = per < 1 ? 1 / per : 1;
    for (let x = 0; x < W; x += step) {
      const a = Math.floor(v.start * 100 + x * per), b = Math.max(a + 1, Math.floor(v.start * 100 + (x + step) * per));
      if (a >= n) break;
      let top = 0, sum = 0;
      for (let q = a; q < b && q < n; q++) { if (pk[q] > top) top = pk[q]; sum += rm[q] * rm[q]; }
      const y = tall(top), z = tall(Math.sqrt(sum / (b - a)));
      if (y > 0.3) outer.rect(x, mid - y, step > 3 ? step - 0.7 : step, 2 * y);
      if (z > 0.3) inner.rect(x, mid - z, step > 3 ? step - 0.7 : step, 2 * z);
    }
    c.fillStyle = alpha(col, on ? 0.45 : 0.25);
    c.fill(outer);
    c.fillStyle = alpha(col, on ? 1 : 0.4);
    c.fill(inner);
    c.fillStyle = alpha(col, 0.5);
    c.fillRect(0, mid - 0.5, W, 1);
  }

  frame(m) { this.rows.forEach((r, i) => r.live && r.strip.meter(m && m.stems[i])); }
}
