// The bar under the timeline, as in a video editor. Its grip is the stretch of the song on screen: drag it to move along the song,
// drag one of its round ends to zoom, click beside it to jump there, double-click it for the whole song.
import { h, surface, clock, DIM } from './ui.js';

const LEAST = 38;                                          // px, so that both ends stay easy to grab

export class ScrollBar {
  constructor(page) {
    this.page = page;
    this.view = page.view;
    this.left = h('i.end', { 'data-end': 'left' });
    this.right = h('i.end', { 'data-end': 'right' });
    this.grip = h('div.grip', { role: 'scrollbar', tabindex: '0', 'aria-label': 'Visible part of the song', 'aria-orientation': 'horizontal', 'aria-valuemin': '0', 'aria-valuemax': '100', title: 'Drag to scroll, drag the round ends to zoom, double-click for the whole song' }, this.left, this.right);
    this.map = h('canvas');
    this.now = h('div.now');
    this.track = h('div.track', {}, this.map, this.grip, this.now);
    this.range = h('span');
    this.el = h('div.scroll', {}, h('div.zoom', {}, h('button', { onclick: () => this.view.fit(), title: 'Show the whole song' }, 'Whole song'), this.range,
      h('button', { onclick: () => page.zoomBy(1 / 1.6), 'aria-label': 'Zoom out', title: 'Zoom out (-)' }, '\u2212'), h('button', { onclick: () => page.zoomBy(1.6), 'aria-label': 'Zoom in', title: 'Zoom in (+)' }, '+')), this.track);
    this.track.addEventListener('pointerdown', e => this.grab(e));
    this.track.addEventListener('dblclick', () => this.twice && this.view.fit());        // on the track: it holds the pointer, so the grip never hears of it
    this.grip.addEventListener('keydown', e => {
      const d = { ArrowLeft: -0.1, ArrowRight: 0.1, PageUp: -0.9, PageDown: 0.9 }[e.key];
      if (!d) return;
      e.preventDefault();
      e.stopPropagation();
      this.move(() => this.view.set(this.view.start + d * this.view.span, this.view.span));
    });
    this.track.addEventListener('wheel', e => { e.preventDefault(); const { view } = this; this.move(() => view.set(view.start + (e.deltaX || e.deltaY) / 100 * view.span * 0.12, view.span)); }, { passive: false });
    new ResizeObserver(() => { this.drawMap(); this.draw(); }).observe(this.track);
  }

  /** The view does not run back to the playhead while someone is looking elsewhere. */
  move(f) { this.page.touched = performance.now(); f(); }

  grab(e) {
    if (e.button) return;
    const { view } = this, W = this.track.clientWidth, box = this.track.getBoundingClientRect(), end = e.target.dataset.end, on = this.grip.contains(e.target);
    this.twice = on && this.was;                          // both clicks on the grip, not one beside it that brought the grip here
    this.was = on;
    if (!on) this.move(() => view.set((e.clientX - box.left) / W * view.total - view.span / 2, view.span));      // beside the grip: go there, and keep dragging
    const x0 = e.clientX, a = view.start, b = a + view.span, least = Math.min(2, view.total);
    this.track.setPointerCapture(e.pointerId);
    this.track.classList.add('held');
    const drag = q => {
      const d = (q.clientX - x0) / W * view.total;
      this.move(() => {
        if (end === 'left') { const s = Math.max(0, Math.min(b - least, a + d)); view.set(s, b - s); }
        else if (end === 'right') view.set(a, Math.min(view.total - a, Math.max(least, b - a + d)));
        else view.set(a + d, b - a);
      });
    };
    const done = () => { this.track.removeEventListener('pointermove', drag); this.track.classList.remove('held'); this.page.touched = performance.now(); };
    this.track.addEventListener('pointermove', drag);
    this.track.addEventListener('pointerup', done, { once: true });
    this.track.addEventListener('pointercancel', done, { once: true });
  }

  /** The song in small behind the grip, so that you see where you are going. */
  drawMap() {
    const c = surface(this.map), { page } = this;
    if (!c) return;
    const W = this.map.clientWidth, H = this.map.clientHeight, n = page.bins, cols = Math.max(1, Math.floor(W / 3)), v = [];
    for (let i = 0; i < cols; i++) {
      const a = Math.floor(i * n / cols), b = Math.max(a + 1, Math.floor((i + 1) * n / cols)), by = Math.max(1, Math.floor((b - a) / 12));
      let s = 0, k = 0;
      for (let q = a; q < b; q += by, k++) for (let j = 0; j < 6; j++) s += page.peaks[(2 * j + 1) * n + q] ** 2;
      v.push(Math.sqrt(s / k));
    }
    const top = Math.max(1, ...v);
    c.fillStyle = `${DIM}66`;
    v.forEach((x, i) => { const y = Math.max(1, x / top * (H - 4)); c.fillRect(i * W / cols, (H - y) / 2, W / cols - 1, y); });
    c.fillStyle = '#1a2125';
    for (const p of page.song.info.parts.slice(1)) c.fillRect(Math.round(p.start / this.view.total * W) - 1, 0, 1, H);
  }

  draw() {
    const { view } = this, W = this.track.clientWidth, all = view.span >= view.total - 0.01;
    if (!W) return;
    const w = Math.max(LEAST, view.span / view.total * W), free = view.total - view.span, x = free > 0.001 ? view.start / free * (W - w) : 0;
    this.grip.style.width = `${w}px`;
    this.grip.style.transform = `translateX(${x}px)`;
    this.grip.setAttribute('aria-valuenow', String(free > 0.001 ? Math.round(view.start / free * 100) : 0));
    this.track.classList.toggle('all', all);
    this.range.textContent = all ? '' : `${clock(view.start)} to ${clock(view.start + view.span)}`;
  }

  head(t) { this.now.style.transform = `translateX(${(t / this.view.total * this.track.clientWidth).toFixed(1)}px)`; }
}
