// Small helpers shared by all pages.
export const STEMS = ['vocals', 'drums', 'bass', 'guitar', 'piano', 'other'];
/** The tracks a song was split into, as places in STEMS: all six, or four with guitar and piano inside "Other". */
export const tracks = song => STEMS.flatMap((s, i) => (song.quality === 'four' && (s === 'guitar' || s === 'piano') ? [] : [i]));
/** fast says what it is: quick, with two tracks more, and not very exact. */
export const QUALITY = { four: '4 tracks', fast: '6 tracks, experimental', best: '6 tracks, best quality' };
export const LABEL = { vocals: 'Vocals', drums: 'Drums', bass: 'Bass', guitar: 'Guitar', piano: 'Piano', other: 'Other' };
const css = getComputedStyle(document.documentElement);
export const COLOR = Object.fromEntries(STEMS.map(s => [s, css.getPropertyValue(`--${s}`).trim()]));
export const INK = css.getPropertyValue('--ink').trim(), FOG = css.getPropertyValue('--fog').trim(), DIM = css.getPropertyValue('--dim').trim(), WELL = css.getPropertyValue('--well').trim(), EDGE = css.getPropertyValue('--edge').trim();

/** h('div.card', {onclick}, child, 'text') */
export function h(tag, props = {}, ...kids) {
  const [name, ...cls] = tag.split('.');
  const e = document.createElement(name);
  if (cls.length) e.className = cls.join(' ');
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === 'style') for (const [p, q] of Object.entries(v)) e.style.setProperty(p, q);
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (k in e && typeof v !== 'string') e[k] = v;
    else e.setAttribute(k, v === true ? '' : v);
  }
  e.append(...kids.flat().filter(x => x != null && x !== false));
  return e;
}

export async function api(method, path, body) {
  const form = body instanceof FormData;
  let r;
  try {
    r = await fetch('/api' + path, { method, body: body == null ? undefined : form ? body : JSON.stringify(body), headers: body == null || form ? {} : { 'Content-Type': 'application/json' } });
  } catch {
    throw new Error('Stemrack is not answering. Close the window and start it again.');
  }
  const j = (r.headers.get('content-type') || '').includes('json') ? await r.json() : null;
  if (!r.ok) throw Object.assign(new Error(typeof j?.detail === 'string' ? j.detail : `That did not work (error ${r.status}).`), { status: r.status });
  return j;
}

export function toast(text, action, seconds = 6) {
  const box = document.getElementById('toasts');
  const t = h('div', {}, h('span', {}, text), action && h('button', { onclick: () => { action.run(); t.remove(); } }, action.label));
  box.append(t);
  while (box.children.length > 3) box.firstChild.remove();
  setTimeout(() => t.remove(), seconds * 1000);
}

export const clock = (t, tenths = false) => {
  const s = Math.max(0, t), m = Math.floor(s / 60), r = s - m * 60;
  return tenths ? `${m}:${(Math.floor(r * 10) / 10).toFixed(1).padStart(4, '0')}` : `${m}:${String(Math.floor(r)).padStart(2, '0')}`;
};
export const tempo = b => (b == null ? '?' : String(+(+b).toFixed(2)));
export const wait = s => (s == null ? '' : s < 75 ? `about ${Math.max(5, Math.round(s / 5) * 5)} s left` : `about ${Math.round(s / 60)} min left`);

/** Size a canvas to its box in device pixels. Returns the context, scaled to CSS pixels, or null while hidden. */
export function surface(c, w = c.clientWidth, hgt = c.clientHeight) {
  if (!w || !hgt) return null;
  const d = devicePixelRatio || 1, W = Math.round(w * d), H = Math.round(hgt * d);
  if (c.width !== W || c.height !== H) { c.width = W; c.height = H; }
  const x = c.getContext('2d');
  x.setTransform(d, 0, 0, d, 0, 0);
  x.clearRect(0, 0, w, hgt);
  return x;
}

export const alpha = (hex, a) => hex + Math.round(a * 255).toString(16).padStart(2, '0');

/** Fader travel 0..1 <-> gain. Three quarters is 0 dB, the top +7.5 dB, the bottom silence. */
export const toGain = p => (p / 0.75) ** 3;
export const toTravel = g => 0.75 * Math.cbrt(g);
export const decibel = g => (g < 0.0005 ? '-\u221e dB' : `${20 * Math.log10(g) > 0.05 ? '+' : ''}${(20 * Math.log10(g)).toFixed(1).replace('-', '\u2212')} dB`);

export function remember(key, value) {
  try {
    if (value === undefined) return JSON.parse(localStorage.getItem(key));
    localStorage.setItem(key, JSON.stringify(value));
  } catch { /* private window */ }
  return null;
}

/** The stretch of the song on screen, shared by waveforms, parts and playlist. */
export class View {
  constructor() { this.total = 1; this.start = 0; this.span = 1; this.width = 1; this.listeners = new Set(); }
  get pps() { return this.width / this.span; }
  x(t) { return (t - this.start) * this.pps; }
  t(x) { return this.start + x / this.pps; }
  set(start, span) {
    this.span = Math.min(this.total, Math.max(2, span));
    this.start = Math.max(0, Math.min(this.total - this.span, start));
    for (const f of this.listeners) f();
  }
  fit() { this.set(0, this.total); }
  zoom(k, at) { const t = this.t(at); const s = Math.min(this.total, Math.max(2, this.span / k)); this.set(t - at / this.width * s, s); }
  scroll(px) { this.set(this.start + px / this.pps, this.span); }
}

/** Beat numbers <-> seconds, the same rules as the exporter uses. */
export class Beats {
  constructor(info) {
    const g = info.grid;
    this.meter = g ? g.meter : 4;
    this.b = g && g.beats.length > 1 ? g.beats : Array.from({ length: Math.max(2, Math.ceil(info.seconds * 2)) }, (_, i) => i / 2);
    const place = g && g.beats.length > 1 ? g.place : this.b.map((_, i) => i % 4);
    this.downs = [];
    place.forEach((p, i) => p === 0 && this.downs.push(i));
    this.real = !!g;
  }
  beat(t) {
    const b = this.b, n = b.length;
    if (t < b[0]) return (t - b[0]) / (b[1] - b[0]);
    if (t >= b[n - 1]) return n - 1 + (t - b[n - 1]) / (b[n - 1] - b[n - 2]);
    let lo = 0, hi = n - 1;
    while (hi - lo > 1) { const m = (lo + hi) >> 1; if (b[m] <= t) lo = m; else hi = m; }
    return lo + (t - b[lo]) / (b[lo + 1] - b[lo]);
  }
  time(q) {
    const b = this.b, n = b.length;
    if (q < 0) return b[0] + q * (b[1] - b[0]);
    if (q >= n - 1) return b[n - 1] + (q - n + 1) * (b[n - 1] - b[n - 2]);
    const i = Math.floor(q);
    return b[i] + (q - i) * (b[i + 1] - b[i]);
  }
  /** Bar at a beat: {n: number shown (0 = upbeat), from, to} in beats. */
  bar(q) {
    const d = this.downs;
    let lo = -1, hi = d.length;
    while (hi - lo > 1) { const m = (lo + hi) >> 1; if (d[m] <= q + 1e-6) lo = m; else hi = m; }
    const from = lo < 0 ? (d[0] ?? 0) - this.meter : d[lo];
    return { n: lo + 1, from, to: d[lo + 1] ?? from + this.meter };
  }
}
