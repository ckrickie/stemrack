// Plays six stems in step. Audio is fetched in short pieces and scheduled sample by sample on one clock, so stems cannot
// drift apart, a song starts at once, and an hour of music needs no more memory than a minute.
import { Synth } from './synth.js';

export const SR = 44100;
const PIECE = 3 * SR;
const AHEAD = 2.5;             // seconds scheduled in advance; hidden windows only get one timer per second
const KEEP = 16;

export class Player {
  constructor(stems) {
    this.stems = stems;
    this.channels = 2 * (stems.length + 1);
    this.worker = new Worker('pcm-worker.js');
    this.worker.onmessage = e => this._arrived(e.data);
    this.cache = new Map();
    this.asked = new Set();
    this.playing = false;
    this.pos = 0;              // samples; valid while paused
    this.total = 0;
    this.loop = null;
    this.runs = [];
    this.sources = new Set();
    this.mix = stems.map(() => ({ gain: 1, mute: false, solo: false }));
    this.volume = 1;
    this.hear = 'stems';       // stems | midi | both
    this.original = false;
    this.notes = null;
    this.onend = () => {};
    this.onerror = () => {};
    setInterval(() => this._schedule(), 100);
  }

  _open() {
    if (this.ctx) return;
    const c = this.ctx = new AudioContext({ sampleRate: SR, latencyHint: 'interactive' });
    this.master = c.createGain();
    this.master.gain.value = this.volume;
    this.masterMeter = c.createAnalyser();
    this.masterMeter.fftSize = 2048;
    this.gate = c.createGain();
    this.gate.connect(this.master).connect(this.masterMeter).connect(c.destination);
    this.bus = this.stems.map(() => {
      const audio = c.createGain(), midi = c.createGain(), fader = c.createGain(), meter = c.createAnalyser();
      meter.fftSize = 2048;
      audio.connect(fader);
      midi.connect(fader);
      fader.connect(meter).connect(this.gate);
      return { audio, midi, fader, meter };
    });
    this.orig = c.createGain();
    this.orig.connect(this.gate);
    this.synth = new Synth(c);
    this.buf = new Float32Array(2048);
    this._levels();
  }

  load(id, samples) {
    this.stop();
    this.id = id;
    this.total = samples;
    this.cache.clear();
    this.asked.clear();
    this.pos = 0;
    this.loop = null;
    this.notes = null;
    if (id) this._want(0);
  }

  // ---- mixer
  audible(i) {
    const any = this.mix.some(m => m.solo), m = this.mix[i];
    return !m.mute && (!any || m.solo);
  }

  _levels() {
    if (!this.ctx) return;
    const t = this.ctx.currentTime, set = (p, v) => p.setTargetAtTime(v, t, 0.012);
    this.bus.forEach((b, i) => {
      set(b.fader.gain, this.audible(i) && !this.original ? this.mix[i].gain : 0);
      set(b.audio.gain, { stems: 1, midi: 0, both: 0.6 }[this.hear]);      // both at full level would clip
      set(b.midi.gain, { stems: 0, midi: 1, both: 0.8 }[this.hear]);
    });
    set(this.orig.gain, this.original ? 1 : 0);
    set(this.master.gain, this.volume);
  }

  set(i, change) { Object.assign(this.mix[i], change); this._levels(); }
  setVolume(v) { this.volume = v; this._levels(); }
  setHear(h) {
    const before = this.hear;
    this.hear = h;
    this._levels();
    if (this.playing && before === 'stems') this.seek(this.time());      // notes were not scheduled so far
  }
  setOriginal(on) { this.original = on; this._levels(); }

  /** {stem: sorted [[start s, length s, pitch, velocity]]} */
  setNotes(notes) { this.notes = notes; if (this.playing) this.seek(this.time()); }

  _read(an) {
    an.getFloatTimeDomainData(this.buf);
    let p = 0, s = 0;
    for (const x of this.buf) { const a = Math.abs(x); if (a > p) p = a; s += x * x; }
    return [Math.sqrt(s / this.buf.length), p];
  }

  /** [rms, peak] of every stem after its fader, then of the master. */
  meters() {
    if (!this.ctx || !this.playing) return null;
    return { stems: this.bus.map(b => this._read(b.meter)), master: this._read(this.masterMeter) };
  }

  // ---- transport
  time() {
    if (!this.playing) return this.pos / SR;
    const now = this.ctx.currentTime - (this.ctx.outputLatency || 0);
    let r = this.runs[0];
    for (const q of this.runs) if (q.at <= now) r = q;
    if (!r) return this.pos / SR;
    return (r.pos + Math.min(Math.max(0, (now - r.at) * SR), r.len)) / SR;
  }

  async play() {
    if (this.playing || !this.id) return;
    this._open();
    if (this.ctx.state !== 'running') await this.ctx.resume();
    if (this.pos >= this.total - 100) this.pos = this.loop ? this.loop[0] : 0;
    this.playing = true;
    this._start();
  }

  _start() {
    this.next = this.pos;
    this.when = 0;             // set when the first piece is ready
    this.runs = [];
    this.done = false;
    this._schedule();
  }

  _silence() {
    if (!this.ctx) return;
    const t = this.ctx.currentTime;
    this.gate.gain.cancelScheduledValues(t);
    this.gate.gain.setTargetAtTime(0, t, 0.004);
    for (const s of this.sources) { try { s.stop(t + 0.025); } catch { /* not started */ } }
    this.sources.clear();
    this.synth.stop();
  }

  pause() {
    if (!this.playing) return;
    this.pos = Math.round(this.time() * SR);
    this.playing = false;
    this._silence();
  }

  stop() { this.pause(); this.pos = 0; }

  seek(t) {
    const p = Math.max(0, Math.min(this.total - 1, Math.round(t * SR)));
    if (this.playing) { this._silence(); this.pos = p; this._start(); } else { this.pos = p; this._want(Math.floor(p / PIECE)); }
  }

  setLoop(range) {
    this.loop = range ? [Math.round(range[0] * SR), Math.min(this.total, Math.round(range[1] * SR))] : null;
    if (this.playing) {
      const t = this.time() * SR;
      this.seek((this.loop && (t < this.loop[0] || t >= this.loop[1]) ? this.loop[0] : t) / SR);
    }
  }

  // ---- pieces
  _want(k) {
    if (k < 0 || k * PIECE >= this.total || this.cache.has(k) || this.asked.has(k)) return;
    this.asked.add(k);
    this.worker.postMessage({ key: `${this.id}/${k}`, channels: this.channels, url: `/api/songs/${this.id}/pcm?start=${k * PIECE}&count=${Math.min(PIECE, this.total - k * PIECE)}` });
  }

  _arrived({ key, out, error }) {
    const [id, k] = key.split('/');
    if (id !== this.id) return;
    this.asked.delete(+k);
    if (error) { if (this.playing) { this.pause(); this.onerror(error); } return; }
    this.cache.set(+k, { raw: out, buffers: null });
    while (this.cache.size > KEEP) this.cache.delete(this.cache.keys().next().value);
    if (this.playing) this._schedule();
  }

  _buffers(k) {
    const c = this.cache.get(k);
    this.cache.delete(k);      // move to the young end
    this.cache.set(k, c);
    if (!c.buffers) {
      c.buffers = [];
      for (let i = 0; i < c.raw.length; i += 2) {
        const b = this.ctx.createBuffer(2, c.raw[i].length, SR);
        b.copyToChannel(c.raw[i], 0);
        b.copyToChannel(c.raw[i + 1], 1);
        c.buffers.push(b);
      }
      c.raw = null;
    }
    return c.buffers;
  }

  _schedule() {
    if (!this.playing || !this.ctx) return;
    const now = this.ctx.currentTime;
    if (this.done) {
      if (now >= this.when) { this.playing = false; this.pos = 0; this.onend(); }
      return;
    }
    while (!this.when || this.when < now + AHEAD) {
      const loop = this.loop && this.next < this.loop[1] ? this.loop : null;
      const k = Math.floor(this.next / PIECE);
      this._want(k + 1);
      this._want(k + 2);
      if (loop) this._want(Math.floor(loop[0] / PIECE));
      if (!this.cache.has(k)) { this._want(k); break; }
      const rest = (k + 1) * PIECE - this.next;        // do not start on the last crumbs of a piece before the next one is here
      if (!this.when && rest < SR && (k + 1) * PIECE < this.total && !this.cache.has(k + 1)) break;
      if (this.when < now + 0.03) {                    // first piece, or the disk was too slow
        this.when = (Math.ceil(now * SR) + Math.round(0.05 * SR)) / SR;
        this.gate.gain.cancelScheduledValues(now);
        this.gate.gain.setValueAtTime(0, now + 0.03);
        this.gate.gain.setTargetAtTime(1, this.when - 0.004, 0.003);
      }
      const end = Math.min((k + 1) * PIECE, this.total, loop ? loop[1] : Infinity), len = end - this.next;
      const off = this.next - k * PIECE;
      this._buffers(k).forEach((b, i) => {
        const s = this.ctx.createBufferSource();
        s.buffer = b;
        s.connect(i < this.stems.length ? this.bus[i].audio : this.orig);
        s.start(this.when, off / SR, len / SR);
        s.onended = () => this.sources.delete(s);
        this.sources.add(s);
      });
      this._notes(this.next / SR, end / SR, this.when);
      this.runs.push({ at: this.when, pos: this.next, len });
      while (this.runs.length > 2 && this.runs[1].at < now - 1) this.runs.shift();
      this.when = Math.round((this.when * SR) + len) / SR;
      this.next = loop && end >= loop[1] ? loop[0] : end;
      if (this.next >= this.total) { this.done = true; break; }
    }
  }

  _notes(from, to, at) {
    if (!this.notes || this.hear === 'stems') return;
    this.stems.forEach((s, i) => {
      const list = this.notes[s];
      if (!list || !list.length) return;
      let lo = 0, hi = list.length;
      while (lo < hi) { const m = (lo + hi) >> 1; if (list[m][0] < from) lo = m + 1; else hi = m; }
      for (; lo < list.length && list[lo][0] < to; lo++) {
        const [t, len, p, v] = list[lo], when = at + t - from;
        if (s === 'drums') this.synth.drum(this.bus[i].midi, when, p, v); else this.synth.note(s, this.bus[i].midi, when, len, p, v);
      }
    });
  }
}
