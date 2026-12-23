// The app: keeps the server's state, switches between the list and a song, and runs the transport.
import { h, api, toast, clock, remember, wait, STEMS, tracks, toGain } from './ui.js';
import { Player } from './player.js';
import { Home } from './home.js';
import { SongPage } from './song.js';
import { fader } from './mixer.js';
import { exportDialog, settingsDialog, againDialog, keysDialog, addonsDialog } from './dialogs.js';

const $ = id => document.getElementById(id);
const ICON = { play: '<svg viewBox="0 0 20 20"><path d="M4 2l13 8-13 8z"/></svg>', pause: '<svg viewBox="0 0 20 20"><path d="M4 2h4.5v16H4zM11.5 2H16v16h-4.5z"/></svg>' };

class App {
  constructor() {
    this.state = null;
    this.player = new Player(STEMS);
    this.player.volume = remember('volume') ?? 1;
    this.player.onend = () => this.drawTransport();
    this.player.onerror = () => { this.drawTransport(); toast('The audio could not be read. Is Stemrack still running?'); };
    this.home = new Home(this);
    this.page = null;
    this.finished = new Set();
    this.waiting = new Set();                              // songs added in this session: open the first one when it is done
  }

  async start() {
    this.wire();
    await this.poll();
    this.showHome();
    this.loop();
    const tick = async () => { await this.poll().catch(() => {}); setTimeout(tick, this.state?.jobs.some(j => j.state === 'running' || j.state === 'waiting') ? 500 : 4000); };
    setTimeout(tick, 800);
  }

  // ---------------------------------------------------------------- state
  async poll() {
    if (this.leaving) return;
    const s = await api('GET', '/state');
    const first = !this.state;
    this.state = s;
    $('update').hidden = !s.update.ready || this.leaving;
    if (first && s.update.news) this.tellNews(s.update);
    for (const j of s.jobs) {
      if (!['done', 'failed', 'cancelled'].includes(j.state) || this.finished.has(j.id)) continue;
      this.finished.add(j.id);
      if (!first) this.jobOver(j);
    }
    if (!this.page) this.home.update();
    this.page?.pane?.progress?.();
    this.addons?.();                                       // the dialog, while it is open
    const now = s.jobs.find(j => j.state === 'running'), b = $('busy');
    b.hidden = !now || (!this.page);
    if (now && this.page) {
      const song = s.songs.find(x => x.id === now.song) || (now.action === 'addon' && { title: 'an add-on' }), what = { import: 'Splitting', split: 'Splitting', midi: 'Writing notes for', addon: 'Installing' }[now.action] || 'Working on';
      b.replaceChildren(h('i', {}, h('b', { style: { width: `${now.p * 100}%` } })), h('span', {}, `${what} ${song?.title || 'a song'}${now.left ? ', ' + wait(now.left) : ''}`));
    }
  }

  /** The first thing after an update. */
  tellNews({ news, site }) {
    if (news.error) toast(`The update did not work. ${news.error}`, null, 15);
    else if (news.done) toast('Stemrack was updated.', news.done.from && { label: 'What is new', run: () => open(`${site}/compare/${news.done.from}...${news.done.to}`) }, 10);
  }

  /** Install a new version now. Gives back a sentence when nothing happens. */
  async updateNow() {
    const r = await api('POST', '/update');
    if (!r.restart) return r.message;
    this.leaving = true;
    this.player.pause();
    $('update').hidden = true;
    document.body.replaceChildren(h('div.bye', {}, h('h1', {}, 'Updating'), h('p', {}, this.state.native ? 'Stemrack closes now and opens again by itself.' : 'Stemrack opens again in a new tab. You can close this one.')));
    return '';
  }

  async jobOver(j) {
    const song = this.state.songs.find(s => s.id === j.song), here = this.page?.song.id === j.song;
    if (j.state === 'failed') {
      if (j.action !== 'import') toast(j.error, null, 12); else if (this.page) toast(`${song?.title || 'The song'}: ${j.error}`, null, 12);      // the list shows it in the row
      if (here) this.page.pane.progress?.();
      return;
    }
    if (j.state !== 'done') return;
    if (j.action === 'addon') { toast('The add-on is ready.'); this.page?.buildTabs(this.wanted); this.wanted = null; return; }
    if (this.page?.pane.jobOver?.(j)) return;
    const extra = this.state.addons.find(a => a.actions.includes(j.action));
    if (extra) { toast(`${extra.name}: ${song?.title || 'the song'} is ready.`, { label: 'Open', run: () => { this.lastTab = extra.id; this.open(j.song); } }, 10); return; }
    if (j.action === 'midi' && here) { this.page.song.has_midi = true; this.page.tab('midi'); return; }
    if (j.action === 'split' && here) { await this.open(j.song); toast('Split again. Listen to the difference.'); return; }
    if (j.action === 'import') {
      if (this.waiting.has(j.song) && !this.page) this.open(j.song); else toast(`${song?.title || 'The song'} is ready.`, { label: 'Open', run: () => this.open(j.song) }, 10);
      this.waiting.delete(j.song);
    }
  }

  // ---------------------------------------------------------------- pages
  showHome() {
    this.player.pause();
    this.page = null;
    this.player.load(null, 0);
    $('page').replaceChildren(this.home.el);
    $('transport').hidden = $('songs').hidden = true;
    document.title = 'Stemrack';
    this.home.shown = '';
    this.home.update();
  }

  async open(id) {
    try {
      const [song, peaks] = await Promise.all([api('GET', `/songs/${id}`), fetch(`/api/songs/${id}/peaks`).then(r => (r.ok ? r.arrayBuffer() : Promise.reject(new Error('This song has no stems. Remove it and split it again.'))))]);
      this.player.load(id, Math.round(song.info.seconds * 44100));
      this.player.setOriginal(false);
      const mix = remember(`mix-${id}`) || [];
      this.player.mix.forEach((m, i) => Object.assign(m, { gain: 1, mute: false, solo: false }, mix[i]));
      this.page = new SongPage(this, song, new Uint8Array(peaks));
      $('page').replaceChildren(this.page.el);
      $('transport').hidden = $('songs').hidden = false;
      document.title = `${song.title} - Stemrack`;
      this.clockText = this.barText = null;
      this.drawTransport();
    } catch (e) { toast(e.message); }
  }

  exportDialog() { exportDialog(this); }
  splitAgain() { againDialog(this); }
  openFolder(path) { return api('POST', '/open', { what: path }).catch(e => toast(e.message)); }
  addonsDialog() { addonsDialog(this); }

  // ---------------------------------------------------------------- adding songs
  async addUrl(text) {
    try { const r = await api('POST', '/import/url', { url: text }); this.added(r.id); $('link').value = ''; } catch (e) { toast(e.message); }
  }

  async addFiles(files) {
    for (const f of files) {
      const form = new FormData();
      form.append('file', f);
      try { this.added((await api('POST', '/import/file', form)).id); } catch (e) { toast(e.message); }
    }
  }

  async added(id) {
    this.waiting.add(id);
    if (this.page) toast('Added to the list. You can keep listening.');
    await this.poll();
  }

  // ---------------------------------------------------------------- mixer and transport
  mute(i) { this.player.set(i, { mute: !this.player.mix[i].mute }); this.mixed(); }
  solo(i) { this.player.set(i, { solo: !this.player.mix[i].solo }); this.mixed(); }
  mixed() { this.page?.pane?.sync?.(); this.keepMix(); }
  keepMix() { clearTimeout(this.saving); this.saving = setTimeout(() => this.page && remember(`mix-${this.page.song.id}`, this.player.mix), 400); }

  async toggle() { if (!this.page) return; if (this.player.playing) this.player.pause(); else await this.player.play(); this.drawTransport(); }
  seek(t) { this.player.seek(t); if (this.page) this.page.moveHead(t); }
  setLoop(r) { this.player.setLoop(r); this.page?.drawLoop(); this.drawTransport(); }
  loopHere() {
    if (this.player.loop) return this.setLoop(null);
    const t = this.player.time(), p = this.page.song.info.parts.find(q => t < q.end) || this.page.song.info.parts[0];
    this.setLoop([p.start, p.end]);
  }

  drawTransport() {
    if (!this.page) return;
    const p = this.player, t = this.t;
    if (!t) {
      const o = this.t = {};
      o.play = h('button.main.play', { title: 'Play or pause (Space)', onclick: () => this.toggle() });
      o.clock = h('div.clock');
      o.bars = h('div.bars');
      o.loop = h('button', { title: 'Loop this part (L). Drag on the bar numbers for any range.', onclick: () => this.loopHere() }, 'Loop');
      o.orig = h('button', { title: 'Hear the song as it was (O)', onclick: () => this.compare() }, 'Original');
      o.hear = h('div.seg', { role: 'group', 'aria-label': 'What to hear' }, ...[['stems', 'Stems'], ['midi', 'MIDI'], ['both', 'Both']].map(([k, l]) => h('button', { 'data-k': k, onclick: () => { p.setHear(k); this.drawTransport(); } }, l)));
      o.volume = fader({ name: 'Volume', color: '#b9c6cc', gain: p.volume, onset: g => { p.setVolume(g); remember('volume', g); } });
      $('transport').replaceChildren(o.play, o.clock, o.bars, o.loop, o.orig, o.hear, h('div.space'), o.volume.el);
    }
    this.t.play.innerHTML = p.playing ? ICON.pause : ICON.play;
    this.t.play.setAttribute('aria-label', p.playing ? 'Pause' : 'Play');
    this.t.loop.classList.toggle('on', !!p.loop);
    this.t.orig.classList.toggle('on', p.original);
    this.t.hear.hidden = !p.notes || this.lastTab !== 'midi';
    if (this.t.hear.hidden && p.hear !== 'stems') p.setHear('stems');
    for (const b of this.t.hear.children) b.classList.toggle('on', b.dataset.k === p.hear);
  }

  compare() { this.player.setOriginal(!this.player.original); this.drawTransport(); }

  loop() {
    const frame = () => {
      requestAnimationFrame(frame);
      const { page, player: p } = this;
      if (!page || !this.t) return;
      const t = p.time(), m = p.meters();
      page.frame(t, m, p.playing);
      this.t.volume.meter(m && m.master);
      const text = clock(t, true);
      if (text !== this.clockText) { this.clockText = text; this.t.clock.replaceChildren(text, h('small', {}, ` / ${clock(page.song.info.seconds)}`)); }
      if (page.beats.real) { const q = page.beats.beat(t + 0.025), b = page.beats.bar(q), s = `${b.n}.${Math.floor(q - b.from + 1e-6) + 1}`; if (s !== this.barText) this.t.bars.textContent = `Bar ${this.barText = s}`; } else this.t.bars.textContent = '';
    };
    requestAnimationFrame(frame);
  }

  // ---------------------------------------------------------------- input
  wire() {
    $('add').addEventListener('submit', e => { e.preventDefault(); const v = $('link').value.trim(); if (v) this.addUrl(v); else $('link').focus(); });
    $('browse').onclick = () => $('file').click();
    $('file').onchange = e => { this.addFiles([...e.target.files]); e.target.value = ''; };
    $('songs').onclick = $('busy').onclick = $('brand').onclick = () => { if (this.page) this.showHome(); };
    $('settings').onclick = () => settingsDialog(this);
    $('update').onclick = () => this.updateNow().then(m => m && toast(m), e => toast(e.message));
    addEventListener('paste', e => {
      const files = [...(e.clipboardData?.files || [])];
      if (files.length) { e.preventDefault(); this.addFiles(files); return; }
      const text = e.clipboardData?.getData('text')?.trim() || '';
      if (e.target.closest?.('input, dialog') && e.target.id !== 'link') return;
      if (/^https?:\/\/\S+$/i.test(text) || /^(www\.|m\.|music\.)?(youtube\.com|youtu\.be)\/\S+$/i.test(text)) { e.preventDefault(); this.addUrl(text); }
    });
    let depth = 0;
    const has = e => [...(e.dataTransfer?.types || [])].some(t => t === 'Files' || t === 'text/uri-list');
    addEventListener('dragenter', e => { if (has(e)) { depth++; $('drop').hidden = false; } });
    addEventListener('dragleave', e => { if (has(e) && --depth <= 0) { depth = 0; $('drop').hidden = true; } });
    addEventListener('dragover', e => e.preventDefault());
    addEventListener('drop', e => {
      e.preventDefault();
      depth = 0;
      $('drop').hidden = true;
      const files = [...e.dataTransfer.files], url = e.dataTransfer.getData('text/uri-list') || e.dataTransfer.getData('text');
      if (files.length) this.addFiles(files); else if (/^https?:/i.test(url)) this.addUrl(url.split('\n')[0].trim());
    });
    addEventListener('keydown', e => {
      if (e.key === '?' && !e.target.closest('input, select, textarea, dialog')) { keysDialog(); return; }
      if (!this.page || e.ctrlKey || e.metaKey || e.altKey || e.target.closest('input, select, textarea, dialog')) return;
      const n = /^Digit([1-6])$/.exec(e.code), { beats } = this.page, t = this.player.time();
      if (n) { const i = tracks(this.page.song)[n[1] - 1]; if (i != null) { if (e.shiftKey) this.mute(i); else this.solo(i); } }
      else if (e.code === 'Space') { if (e.target.closest('button') && !e.target.closest('.play')) e.target.blur(); this.toggle(); }
      else if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
        const b = beats.bar(beats.beat(t)), back = beats.beat(t) - b.from < 0.4 ? beats.bar(b.from - 0.5).from : b.from;
        this.seek(Math.max(0, beats.time(e.key === 'ArrowRight' ? b.to : back)));
      } else if (e.key === '+' || e.key === '-') this.page.zoomBy(e.key === '+' ? 1.6 : 1 / 1.6);
      else if (e.key === 'Home') this.seek(this.player.loop ? this.player.loop[0] / 44100 : 0);
      else if (e.key.toLowerCase() === 'l') this.loopHere();
      else if (e.key.toLowerCase() === 'o') this.compare();
      else return;
      e.preventDefault();
    });
    addEventListener('resize', () => { if (!this.page) this.home.draw(); });
  }
}

const app = window.app = new App(), errors = [];
addEventListener('error', e => errors.push(e.message));
addEventListener('unhandledrejection', e => errors.push(String(e.reason)));
await document.fonts.ready;
await app.start().catch(e => toast(e.message, null, 60));

// python stemrack.pyw --selftest report.json: open a song, play it, show the MIDI, report. Used on the Windows test machine.
if (new URLSearchParams(location.search).has('selftest')) {
  const nap = ms => new Promise(r => setTimeout(r, ms)), out = { agent: navigator.userAgent, native: app.state.native, errors };
  const song = app.state.songs.find(s => s.status === 'ready');
  if (song) {
    await app.open(song.id);
    await app.toggle();
    await nap(4000);
    Object.assign(out, { time: app.player.time(), playing: app.player.playing, audio: app.player.ctx?.state, meters: app.player.meters() });
    if (song.midi) app.page.tab('midi');
    await nap(1500);
  }
  await api('POST', '/selftest', out);
}
export { toGain };
