// The karaoke tab: the video with the lyrics on it, sung word by word, over the song without its singer.
import { h, toast, clock, wait, remember, surface, STEMS, tracks } from '/ui.js';

const LANGS = { '': 'Find out', en: 'English', ja: 'Japanese', ko: 'Korean', zh: 'Chinese', de: 'German', es: 'Spanish', fr: 'French', it: 'Italian', pt: 'Portuguese', ru: 'Russian', el: 'Greek' };
const FROM = { lrclib: 'Lyrics from LRCLIB', captions: 'Lyrics from the captions of the video', heard: 'Lyrics written down by ear', typed: 'Your lyrics' };
const SINGER = { off: 0, quiet: 0.28, full: 1 };
const mid = (a, x, b) => Math.max(a, Math.min(b, x));

async function ask(method, path, body) {
  const r = await fetch(`/addons/karaoke/api${path}`, { method, body: body && JSON.stringify(body), headers: body ? { 'Content-Type': 'application/json' } : {} });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : 'That did not work.');
  return d;
}

if (!document.querySelector('link[data-karaoke]')) document.head.append(h('link', { rel: 'stylesheet', href: '/addons/karaoke/web/karaoke.css', 'data-karaoke': '1' }));

export default class Karaoke {
  constructor(page) {
    this.page = page;
    this.app = page.app;
    this.id = page.song.id;
    this.el = h('div.karaoke');
    this.opts = { roman: true, melody: false, singer: 'off', ...remember('karaoke') };
    this.key = e => { if (e.key.toLowerCase() === 'f' && !e.ctrlKey && !e.metaKey && !e.target.closest('input, select, textarea, dialog')) this.full(); };
    this.left = () => { if (!document.fullscreenElement) this.grow(false); this.fit(); };
    addEventListener('keydown', this.key);
    document.addEventListener('fullscreenchange', this.left);
    this.load();
  }

  close() {
    this.closed = true;
    removeEventListener('keydown', this.key);
    document.removeEventListener('fullscreenchange', this.left);
    if (document.fullscreenElement) document.exitFullscreen();
    this.video?.pause();
    if (this.voice) this.app.player.set(0, this.voice);   // the mixer finds the vocals as it left them
  }

  // ---------------------------------------------------------------- before there are any lyrics
  async load() {
    let d;
    try { d = await ask('GET', `/${this.id}`); } catch (e) { toast(e.message); }
    if (this.closed) return;
    if (d?.lines) this.build(d); else this.intro();
  }

  job(action = 'karaoke') { return this.app.state.jobs.find(j => j.song === this.id && j.action === action && (j.state === 'running' || j.state === 'waiting')); }

  intro() {
    this.data = null;
    const { song } = this.page, web = song.source?.kind === 'url';
    const text = h('textarea', { rows: 7, placeholder: 'One line of the song per line', 'aria-label': 'Lyrics', spellcheck: 'false' });
    const lang = this.langs(''), look = h('input', { type: 'checkbox', checked: true }), pic = h('input', { type: 'checkbox', checked: true });
    this.go = h('button.main', { onclick: () => this.make({ text: text.value, lang: lang.value, lookup: look.checked, video: pic.checked }) }, 'Make karaoke');
    this.bar = h('b');
    this.meter = h('div.bar', { hidden: true }, this.bar);
    this.txt = h('p');
    this.more = h('details', {}, h('summary', {}, 'Options'), h('div.options', {},
      h('label', {}, 'Language', lang),
      h('label.check', {}, look, h('span', {}, 'Look the lyrics up on lrclib.net', h('small', {}, 'Sends title and artist there. Without it, and for songs nobody has written down, the lyrics are written down by ear.'))),
      web && h('label.check', {}, pic, h('span', {}, 'Get the video')),
      h('label.text', {}, 'Paste the lyrics if you have them', text)));
    const silent = song.info.live?.vocals === false;
    this.el.replaceChildren(this.page.scroll.el, h('div.convert', {}, h('h2', {}, silent ? 'Nobody sings in this song' : 'Sing it yourself'),
      h('p', {}, silent ? 'Stemrack found no vocals, so there is nothing to time the lyrics on.' : 'The lyrics are found or written down, timed word by word on the vocal track and shown on the video, with the singer turned off.'), !silent && this.go, this.meter, this.txt, !silent && this.more));
    this.progress();
  }

  langs(now) { return h('select', { 'aria-label': 'Language' }, ...Object.entries(LANGS).map(([k, v]) => h('option', { value: k, selected: k === now }, v))); }

  async make(opts) {
    try { await ask('POST', `/${this.id}/make`, opts); await this.app.poll(); this.progress(); } catch (e) { toast(e.message); }
  }

  progress() {
    const j = this.job();
    if (this.data) { this.busy.hidden = !j; if (j) this.busy.textContent = [j.stage, wait(j.left)].filter(Boolean).join(', '); return; }
    if (!this.go) return;
    this.go.hidden = this.more.hidden = !!j;
    this.meter.hidden = !j;
    this.txt.textContent = j ? [j.state === 'waiting' ? 'Waiting for the song before it' : j.stage, wait(j.left)].filter(Boolean).join(', ') : '';
    this.bar.style.width = `${(j?.p || 0) * 100}%`;
  }

  jobOver(j) {
    if (!j.action.startsWith('karaoke') || j.song !== this.id) return false;
    if (j.action === 'karaoke') this.load();
    else toast('The video is ready.', { label: 'Open folder', run: () => this.app.openFolder(this.folder) }, 14);
    return true;
  }

  // ---------------------------------------------------------------- the stage
  build(d) {
    this.data = d;
    const { song } = this.page, { opts } = this;
    let w = 0;
    this.lines = d.lines.map(l => ({ ...l, first: (w += l.w.length) - l.w.length }));
    this.notes = d.notes || [];
    this.reading = this.lines.some(l => l.w.some(x => x[3]));
    this.now = null;
    this.voice ??= { ...this.app.player.mix[0] };
    this.sing(opts.singer);
    if (d.video) {
      this.video = h('video', { muted: true, playsInline: true, preload: 'auto', src: `/addons/karaoke/api/${this.id}/video?v=${Math.round(d.made)}`, tabindex: '-1' });
      this.video.muted = true;
      this.video.addEventListener('error', () => { this.video.replaceWith(this.still()); this.video = null; });
    } else this.video = null;
    this.tune = h('canvas.tune', { hidden: !opts.melody });
    this.cur = h('div.line.cur');
    this.next = h('div.line.next');
    this.dots = h('div.dots', {}, h('i'), h('i'), h('i'));
    this.stage = h('div.stage', { ondblclick: () => this.full(), onclick: () => this.click() }, this.video || this.still(), h('div.shadow'), h('div.words', {}, this.dots, this.tune, this.cur, this.next));
    this.rows = this.lines.map(l => h('button', { onclick: () => this.app.seek(Math.max(0, l.w[0][1] - 0.4)) }, h('span', {}, clock(l.w[0][1])), l.w.map(x => x[0]).join('')));
    this.sheet = h('div.sheet', {}, h('div.rows', {}, ...this.rows), h('p', {}, FROM[d.source], d.note && h('small', {}, d.note)));
    const seg = (name, pairs, now, put) => {
      const el = h('div.seg', { role: 'group', 'aria-label': name }, ...pairs.map(([k, l]) => h('button', { 'data-k': k, onclick: () => { put(k); show(k); } }, l))), show = v => { for (const b of el.children) b.classList.toggle('on', b.dataset.k === v); };
      show(now);
      return h('div.with', {}, h('span', {}, name), el);
    };
    const flip = (label, key, then) => { const b = h('button', { 'aria-pressed': opts[key], onclick: () => { opts[key] = !opts[key]; b.classList.toggle('on', opts[key]); b.setAttribute('aria-pressed', opts[key]); this.keep(); then(); } }, label); b.classList.toggle('on', opts[key]); return b; };
    this.busy = h('span.busy', { hidden: true });
    this.tools = h('div.tools', {}, seg('Singer', [['off', 'Off'], ['quiet', 'Quiet'], ['full', 'Full']], opts.singer, k => this.sing(k)),
      this.reading && flip(d.lang === 'zh' ? 'Pinyin' : 'Romaji', 'roman', () => { this.now = null; }), flip('Melody', 'melody', () => { this.tune.hidden = !opts.melody; this.now = null; this.fit(); }),
      this.busy, h('i.space'), h('button', { onclick: () => this.edit() }, 'Edit lyrics'), h('button', { onclick: () => this.save() }, 'Save'), h('button', { title: 'F', onclick: () => this.full() }, 'Full screen'));
    this.el.replaceChildren(this.page.scroll.el, h('div.show', {}, this.stage, this.sheet), this.tools);
    this.watch?.disconnect();
    this.watch = new ResizeObserver(() => this.fit());
    this.watch.observe(this.stage);
    this.fit();
    this.progress();
  }

  /** No video: the cover far out of focus, and the stems moving with the music. */
  still() {
    this.bars = tracks(this.page.song).map(i => [i, h('i', { style: { background: `var(--${STEMS[i]})` } })]);
    return h('div.still', {}, this.page.song.cover && h('div.cover', { style: { 'background-image': `url(/api/songs/${this.id}/cover)` } }), h('div.stems', {}, ...this.bars.map(b => b[1])));
  }

  sing(k) { this.opts.singer = k; this.keep(); this.app.player.set(0, { gain: SINGER[k], mute: false, solo: false }); }
  keep() { remember('karaoke', this.opts); }
  click() { clearTimeout(this.clicked); this.clicked = setTimeout(() => this.app.toggle(), 230); }

  grow(on) { fetch('/api/fullscreen', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ on }) }).catch(() => {}); }
  async full() {
    clearTimeout(this.clicked);
    if (!this.stage) return;
    if (document.fullscreenElement) { await document.exitFullscreen(); return; }
    this.grow(true);
    await this.stage.requestFullscreen().catch(() => this.grow(false));
  }

  fit() {
    if (!this.data) return;
    const H = this.stage.clientHeight, W = this.stage.clientWidth;
    this.size = mid(20, Math.min(H * 0.105, W * 0.056), 92);
    this.stage.style.setProperty('--size', `${this.size}px`);
    this.now = null;
  }
  resize() { this.fit(); }
  redraw() {}

  // ---------------------------------------------------------------- every frame
  frame(m, t, playing) {
    if (!this.data || !this.cur) return;
    this.follow(t, playing);
    if (this.bars) this.bars.forEach(([i, b]) => { const v = m ? Math.min(1, m.stems[i][0] * 3.2) : 0; this.lvl ??= []; this.lvl[i] = Math.max(v, (this.lvl[i] || 0) * 0.93); b.style.transform = `scaleY(${(0.04 + this.lvl[i] * 0.96).toFixed(3)})`; });
    let i = this.lines.findIndex(l => t < l.to);
    if (i < 0) i = this.lines.length;
    const on = i < this.lines.length && t >= this.lines[i].from, state = on ? i : -1 - i;
    if (state !== this.now) { this.now = state; this.turn(i, on); }
    if (on) for (const [e, a, b] of this.spans) {
      const p = mid(0, (t - a) / Math.max(0.01, b - a), 1);
      if (e.p !== p) { e.p = p; e.style.clipPath = `inset(-20% ${((1 - p) * 100).toFixed(2)}% -20% -5%)`; }
    }
    const l = this.lines[i], before = i ? this.lines[i - 1].to : 0, rest = l ? l.w[0][1] - t : 0, count = l && on && l.w[0][1] - before > 2.6 && rest > 0 && rest < 3;
    this.dots.classList.toggle('on', !!count);
    if (count) [...this.dots.children].forEach((d, k) => d.classList.toggle('off', rest < k + 0.02));
    if (on && this.opts.melody) this.drawTune(i, t);
  }

  /** The picture follows the sound: small differences by playing a little faster or slower, large ones by jumping. */
  follow(t, playing) {
    const v = this.video;
    if (!v || v.readyState < 1) return;
    const at = Math.min(t, (v.duration || 1e9) - 0.05), off = v.currentTime - at;
    if (!playing) { if (!v.paused) v.pause(); if (Math.abs(off) > 0.05 && !v.seeking) v.currentTime = at; return; }
    if (v.paused && t < (v.duration || 1e9) - 0.1) v.play().catch(() => {});
    if (v.seeking) return;
    if (Math.abs(off) > 0.35) { v.currentTime = at + 0.08; v.playbackRate = 1; } else { const r = Math.abs(off) < 0.015 ? 1 : mid(0.75, 1 - off * 1.8, 1.3); if (Math.abs(v.playbackRate - r) > 0.004) v.playbackRate = r; }
  }

  turn(i, on) {
    const l = this.lines[i], after = this.lines[on ? i + 1 : i];
    this.spans = [];
    const row = (w, k) => h('div.row', {}, ...w.map(x => {
      const text = k === 3 ? x[3] || x[0].trim() : x[0], top = h('b', {}, text), e = h('span', { 'data-gap': k === 3 ? '1' : null }, h('i', {}, text), top);
      this.spans.push([top, x[1], x[2]]);
      return e;
    }));
    const roman = this.reading && this.opts.roman;
    this.cur.replaceChildren(...(on ? [roman && l.w.some(x => x[3]) && Object.assign(row(l.w, 3), { className: 'row read' }), row(l.w, 0)].filter(Boolean) : []));
    const soon = after && (on ? after.from - l.to < 4 : after.from - (this.lines[i - 1]?.to ?? -9) < 4);
    this.next.textContent = soon ? after.w.map(x => x[0]).join('') : '';
    for (const e of this.cur.children) {                   // one long line gets smaller rather than breaking
      const room = this.stage.clientWidth * 0.94, k = e.scrollWidth > room ? room / e.scrollWidth : 1;
      e.style.fontSize = k < 1 ? `${(e.classList.contains('read') ? 0.5 : 1) * Math.max(0.5, k)}em` : '';
      e.classList.toggle('wrap', k < 0.5);
    }
    this.cur.classList.remove('in');
    if (on) { void this.cur.offsetWidth; this.cur.classList.add('in'); }
    this.rows.forEach((r, q) => r.classList.toggle('on', on && q === i));
    const r = this.rows[Math.min(i, this.rows.length - 1)], box = this.sheet.firstChild;
    if (r) box.scrollTo({ top: r.offsetTop - box.clientHeight * 0.4, behavior: 'smooth' });
  }

  /** The tune of this line as bars, high notes high. */
  drawTune(i, t) {
    const c = surface(this.tune), l = this.lines[i];
    if (!c) return;
    const W = this.tune.clientWidth, H = this.tune.clientHeight, a = l.w[0][1], b = l.w[l.w.length - 1][2], n = this.notes.filter(q => q[3] >= l.first && q[3] < l.first + l.w.length);
    if (!n.length) return;
    const lo = Math.min(...n.map(q => q[2])), hi = Math.max(...n.map(q => q[2])), range = Math.max(7, hi - lo), high = Math.max(6, Math.min(16, H / (range + 2))), x = s => (0.08 + 0.84 * (s - a) / (b - a)) * W;
    for (const [s, len, p] of n) {
      const y = (H - high) * (1 - (p - lo + (range - hi + lo) / 2) / range), w = Math.max(3, x(s + len) - x(s) - 2), done = mid(0, (t - s) / len, 1);
      c.fillStyle = '#141a1dcc'; c.beginPath(); c.roundRect(x(s) - 2, y - 2, w + 4, high + 4, high / 2 + 2); c.fill();
      c.fillStyle = '#f2eef6cc'; c.beginPath(); c.roundRect(x(s), y, w, high, high / 2); c.fill();
      if (done > 0) { c.save(); c.clip(); c.fillStyle = '#de6cbb'; c.fillRect(x(s), y, w * done, high); c.restore(); }
    }
  }

  // ---------------------------------------------------------------- dialogs
  dialog(title, kids, label, run) {
    const box = document.getElementById('dialog'), note = h('p');
    const go = h('button.main', {}, label);
    box.replaceChildren(h('form', { onsubmit: async e => { e.preventDefault(); go.disabled = true; try { await run(note); box.close(); } catch (x) { note.textContent = x.message; } go.disabled = false; } }, h('h2', {}, title), ...kids, h('div.end', {}, note, h('button', { type: 'button', onclick: () => box.close() }, 'Cancel'), go)));
    box.showModal();
  }

  edit() {
    const text = h('textarea', { rows: 16, spellcheck: 'false', 'aria-label': 'Lyrics' });
    text.value = this.lines.map(l => l.w.map(x => x[0]).join('').trim()).join('\n');
    const lang = this.langs(this.data.lang in LANGS ? this.data.lang : ''), was = text.value;
    const again = h('button', { type: 'button', onclick: async () => { document.getElementById('dialog').close(); await this.make({ lang: lang.value, fresh: true, lookup: false }); } }, 'Write down again');
    this.dialog('Edit lyrics', [h('div.field.lyrics', {}, text, h('p', {}, 'Correct words, add or remove lines, or paste the right lyrics over everything. The timing is made again for the whole song, that takes a few seconds.')), h('div.field', {}, h('div.line', {}, h('span', {}, 'Language'), lang, again))], 'Save', async () => {
      if (text.value === was && lang.value === this.data.lang) return;
      await ask('POST', `/${this.id}/make`, { text: text.value, lang: lang.value });
      await this.app.poll();
    });
  }

  save() {
    const pick = (v, label, small, on) => h('label.check', {}, h('input', { type: 'radio', name: 'kind', value: v, checked: !!on }), h('span', {}, label, h('small', {}, small)));
    const kinds = h('div.field', {}, pick('video', 'Video, MP4 in Full HD', `As on the stage, singer ${this.opts.singer}. Takes a minute or two.`, true), pick('lrc', 'Lyrics, LRC', 'For music players that show lyrics, timed word by word.'), pick('ultrastar', 'Song for singing games', 'UltraStar text file with notes and the instrumental as MP3. Opens in Pitchlane, UltraStar Deluxe, Vocaluxe.'));
    this.dialog('Save karaoke', [kinds, h('p', {}, 'Goes into the export folder, under the name of the song.')], 'Save', async () => {
      const what = kinds.querySelector(':checked').value, r = await ask('POST', `/${this.id}/save`, { what, guide: SINGER[this.opts.singer], roman: this.opts.roman });
      this.folder = r.folder;
      await this.app.poll();
      toast(what === 'video' ? 'Drawing the video. You can keep singing.' : 'Saved.', { label: 'Open folder', run: () => this.app.openFolder(r.folder) }, 10);
    });
  }
}
