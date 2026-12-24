// The list of songs, with a picture of each arrangement.
import { h, api, clock, tempo, wait, surface, toast, STEMS, tracks, COLOR } from './ui.js';

/** The stems stacked around a middle line: height is loudness, colour is the stem. */
function arrangement(canvas, b64) {
  const c = surface(canvas);
  if (!c || !b64) return;
  const raw = Uint8Array.from(atob(b64), x => x.charCodeAt(0)), n = raw.length / 6, W = canvas.clientWidth, H = canvas.clientHeight;
  const sum = Array.from({ length: n }, (_, i) => { let s = 0; for (let k = 0; k < 6; k++) s += raw[k * n + i]; return s; });
  const w = W / n;
  for (let i = 0; i < n; i++) {
    let y = (H - sum[i] / 255 * H) / 2;
    for (let k = 0; k < 6; k++) {
      const v = raw[k * n + i] / 255 * H;
      c.fillStyle = COLOR[STEMS[k]];
      if (v > 0.2) c.fillRect(i * w, y, Math.max(1, w - 0.6), v);
      y += v;
    }
  }
}

/** A picture for songs without a cover: how much of each stem is in them. */
function makeup(song) {
  if (!song.strip) return [];
  const raw = Uint8Array.from(atob(song.strip), x => x.charCodeAt(0)), n = raw.length / 6, sum = STEMS.map((_, k) => { let s = 0; for (let i = 0; i < n; i++) s += raw[k * n + i]; return s; }), top = Math.max(...sum, 1);
  return tracks(song).map(k => h('i', { style: { height: `${Math.max(4, sum[k] / top * 100)}%`, background: COLOR[STEMS[k]] } }));
}

export class Home {
  constructor(app) { this.app = app; this.el = h('div.list'); this.shown = ''; }

  update() {
    const { songs, jobs } = this.app.state;
    const live = new Map(jobs.filter(j => j.action === 'import' && (j.state === 'running' || j.state === 'waiting')).map(j => [j.song, j]));
    const key = JSON.stringify(songs.map(s => [s.id, s.status, s.title, s.bpm, live.has(s.id)]));
    if (key !== this.shown) { this.shown = key; this.build(songs, live); }
    for (const [id, j] of live) {
      const w = this.el.querySelector(`[data-id="${id}"] .work`);
      if (!w) continue;
      w.querySelector('b').style.width = `${j.p * 100}%`;
      w.querySelector('.txt').textContent = j.state === 'waiting' ? 'Waiting for the song before it' : [j.stage, wait(j.left)].filter(Boolean).join(', ');
    }
  }

  build(songs, live) {
    if (!songs.length) {
      this.el.replaceChildren(h('div.empty', {},
        h('div.six', {}, ...[62, 100, 78, 46, 34, 55].map((v, i) => h('i', { style: { height: `${v}%`, background: COLOR[STEMS[i]] } }))),
        h('h1', {}, 'Pull a song apart'),
        h('p', {}, 'Paste a YouTube link above or drop an MP3 here. You get vocals, drums, bass and the rest as separate tracks, with key and BPM for every part. Guitar and piano on their own? Pick 6 tracks in the settings.')));
      return;
    }
    this.el.replaceChildren(...songs.map(s => this.row(s, live.get(s.id))));
    requestAnimationFrame(() => this.draw());
  }

  draw() {                                               // the window can change its size before the first answer is here
    for (const s of this.app.state?.songs || []) { const c = this.el.querySelector(`[data-id="${s.id}"] canvas`); if (c) arrangement(c, s.strip); }
  }

  row(s, job) {
    const ready = s.status === 'ready', failed = s.status === 'failed';
    const open = () => ready && this.app.open(s.id);
    const remove = async e => {
      e.stopPropagation();
      try {
        if (job) await api('POST', `/songs/${s.id}/cancel`);
        else if (confirmed(e.currentTarget)) await api('DELETE', `/songs/${s.id}`); else return;
        await this.app.poll();
      } catch (err) { toast(err.message); }
    };
    const retry = async e => { e.stopPropagation(); try { await api('POST', `/songs/${s.id}/retry`); await this.app.poll(); } catch (err) { toast(err.message); } };
    return h('div.row', { 'data-id': s.id, role: 'button', tabindex: ready ? '0' : null, style: ready ? {} : { cursor: 'default' }, onclick: open, onkeydown: e => e.key === 'Enter' && e.target === e.currentTarget && open() },
      s.cover ? h('div.art', { style: { 'background-image': `url(/api/songs/${s.id}/cover)` } }) : h('div.art.bars', {}, ...makeup(s)),
      h('div.who', {}, h('b', {}, s.title), s.artist && h('span', {}, s.artist)),
      ...(ready ? [h('canvas', { title: 'Loudness of the stems over the song' }), h('div.num.len', {}, clock(s.seconds)), h('div.num', {}, tempo(s.bpm), h('small', {}, 'BPM')), h('div', {}, s.key, h('small', { style: { color: 'var(--fog)', 'margin-left': '7px' } }, s.camelot))]
        : failed ? [h('div.work.bad', {}, h('span', { style: { flex: 1, overflow: 'hidden' } }, s.error || 'This song could not be finished.'), h('button', { onclick: retry }, 'Try again'))]
          : [h('div.work', {}, h('div.bar', {}, h('b', { style: { width: '0' } })), h('span.txt', {}, 'Starting'))]),
      h('button.act', { onclick: remove, style: ready ? {} : { opacity: 1 } }, job ? 'Cancel' : 'Remove'));
  }
}

/** First click arms the button, the second one within three seconds does it. */
function confirmed(b) {
  if (b.dataset.armed) return true;
  b.dataset.armed = '1';
  const old = b.textContent;
  b.textContent = 'Really?';
  setTimeout(() => { delete b.dataset.armed; b.textContent = old; }, 3000);
  return false;
}
