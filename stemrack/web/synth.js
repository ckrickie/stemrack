// Small built-in sounds so the MIDI can be heard next to the stems it came from. Not meant to replace FL's.
const hz = p => 440 * 2 ** ((p - 69) / 12);

const VOICE = {
  vocals: { waves: ['triangle', 'sine'], mix: [0.7, 0.35], ratio: [1, 2], attack: 0.03, decay: 0.2, hold: 0.75, release: 0.12, cut: 3200, level: 0.3 },
  bass: { waves: ['sawtooth', 'square'], mix: [0.6, 0.3], ratio: [1, 1], attack: 0.004, decay: 0.18, hold: 0.6, release: 0.06, cut: 700, sweep: 2.2, level: 0.42 },
  guitar: { waves: ['sawtooth', 'triangle'], mix: [0.35, 0.5], ratio: [1, 1.003], attack: 0.003, decay: 0.5, hold: 0.25, release: 0.09, cut: 2400, sweep: 1.8, level: 0.17 },
  piano: { waves: ['triangle', 'sine'], mix: [0.8, 0.25], ratio: [1, 3], attack: 0.002, decay: 0.9, hold: 0.12, release: 0.14, cut: 4200, level: 0.24 },
  other: { waves: ['sawtooth', 'sawtooth'], mix: [0.35, 0.35], ratio: [0.997, 1.003], attack: 0.02, decay: 0.3, hold: 0.7, release: 0.16, cut: 2600, level: 0.13 },
};

export class Synth {
  constructor(ctx) {
    this.ctx = ctx;
    const n = ctx.sampleRate;
    this.noise = ctx.createBuffer(1, n, n);
    const d = this.noise.getChannelData(0);
    for (let i = 0; i < n; i++) d[i] = Math.random() * 2 - 1;
    this.live = new Set();
  }

  _keep(node, end) {
    this.live.add(node);
    node.onended = () => this.live.delete(node);
    node.stop(end);
  }

  stop() {
    for (const n of this.live) { try { n.stop(); } catch { /* already over */ } }
    this.live.clear();
  }

  note(stem, out, at, len, pitch, vel) {
    const v = VOICE[stem];
    if (!v) return;
    const { ctx } = this, g = ctx.createGain(), lp = ctx.createBiquadFilter(), top = v.level * (vel / 100) ** 1.4, f = hz(pitch);
    const end = at + Math.max(len, 0.05);
    lp.type = 'lowpass';
    lp.Q.value = 0.8;
    const cut = Math.min(16000, v.cut + f * 2);
    lp.frequency.setValueAtTime(cut * (v.sweep || 1), at);
    lp.frequency.setTargetAtTime(cut, at, 0.08);
    g.gain.setValueAtTime(0, at);
    g.gain.linearRampToValueAtTime(top, at + v.attack);
    g.gain.setTargetAtTime(top * v.hold, at + v.attack, v.decay / 2);
    g.gain.setTargetAtTime(0, end, v.release / 3);
    lp.connect(g).connect(out);
    v.waves.forEach((w, i) => {
      const o = ctx.createOscillator(), m = ctx.createGain();
      o.type = w;
      o.frequency.value = f * v.ratio[i];
      m.gain.value = v.mix[i];
      o.connect(m).connect(lp);
      o.start(at);
      this._keep(o, end + v.release * 2);
    });
  }

  _burst(out, at, len, type, freq, q, level) {
    const { ctx } = this, s = ctx.createBufferSource(), f = ctx.createBiquadFilter(), g = ctx.createGain();
    s.buffer = this.noise;
    f.type = type;
    f.frequency.value = freq;
    f.Q.value = q;
    g.gain.setValueAtTime(level, at);
    g.gain.exponentialRampToValueAtTime(0.0008, at + len);
    s.connect(f).connect(g).connect(out);
    s.start(at, Math.random() * 0.4);
    this._keep(s, at + len + 0.02);
  }

  _tone(out, at, len, from, to, level, wave = 'sine') {
    const { ctx } = this, o = ctx.createOscillator(), g = ctx.createGain();
    o.type = wave;
    o.frequency.setValueAtTime(from, at);
    o.frequency.exponentialRampToValueAtTime(to, at + len * 0.5);
    g.gain.setValueAtTime(level, at);
    g.gain.exponentialRampToValueAtTime(0.0008, at + len);
    o.connect(g).connect(out);
    o.start(at);
    this._keep(o, at + len + 0.02);
  }

  drum(out, at, key, vel) {
    const v = (vel / 100) ** 1.3;
    switch (key) {
      case 36: this._tone(out, at, 0.32, 165, 46, 0.95 * v); this._burst(out, at, 0.02, 'highpass', 2000, 0.5, 0.16 * v); break;
      case 38: this._tone(out, at, 0.14, 230, 170, 0.35 * v, 'triangle'); this._burst(out, at, 0.18, 'highpass', 1500, 0.5, 0.42 * v); break;
      case 37: this._burst(out, at, 0.05, 'bandpass', 1900, 3, 0.7 * v); break;
      case 39: for (const d of [0, 0.011, 0.022]) this._burst(out, at + d, d === 0.022 ? 0.16 : 0.02, 'bandpass', 1400, 1.1, 0.5 * v); break;
      case 42: this._burst(out, at, 0.05, 'highpass', 8200, 0.6, 0.26 * v); break;
      case 46: this._burst(out, at, 0.26, 'highpass', 7200, 0.6, 0.24 * v); break;
      case 49: this._burst(out, at, 1.1, 'highpass', 4800, 0.5, 0.3 * v); break;
      case 51: this._burst(out, at, 0.45, 'bandpass', 6200, 1.6, 0.26 * v); break;
      case 41: this._tone(out, at, 0.34, 120, 78, 0.6 * v); break;
      case 45: this._tone(out, at, 0.3, 170, 112, 0.55 * v); break;
      case 48: this._tone(out, at, 0.26, 230, 155, 0.5 * v); break;
      default: this._burst(out, at, 0.09, 'bandpass', 5200, 2, 0.3 * v);
    }
  }
}
