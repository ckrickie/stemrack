// Export and settings.
import { h, api, toast, wait, STEMS, QUALITY, LABEL } from './ui.js';

const box = document.getElementById('dialog');

function show(title, kids, main, note) {
  const status = h('p', {}, note || '');
  const form = h('form', { onsubmit: async e => { e.preventDefault(); if (main) { main.b.disabled = true; try { await main.run(status); } catch (err) { status.textContent = err.message; } main.b.disabled = false; } } },
    h('h2', {}, title), ...kids, h('div.end', {}, status, !main?.only && h('button', { type: 'button', onclick: () => box.close() }, main ? 'Cancel' : 'Close'), main && (main.b = h('button.main', {}, main.label))));
  box.replaceChildren(form);
  if (!box.open) box.showModal();
  return status;
}
box.addEventListener('click', e => { if (e.target === box) box.close(); });

function folderField(app, value) {
  const input = h('input', { type: 'text', value, spellcheck: 'false', 'aria-label': 'Folder' });
  const pick = h('button', { type: 'button', onclick: async () => { try { const r = await api('POST', '/pick-folder', { start: input.value }); if (r.path) input.value = r.path; } catch (e) { toast(e.message); input.focus(); } } }, 'Browse');
  return { input, el: h('div.line', {}, input, app.state.native && pick) };
}

/** How long a split takes here, from what earlier songs took. Four and six tracks take about the same, Best without a graphics card 15 times as long. */
function takes(app, quality, seconds) {
  const s = app.state.speed || {}, quick = s.four ?? s.fast, rate = s[quality] ?? (quality !== 'best' ? quick : s.device === 'cpu' && quick ? quick * 15 : null);
  if (rate == null) return '';
  const t = rate * seconds;
  return t < 90 ? `about ${Math.max(5, Math.round(t / 5) * 5)} seconds` : `about ${Math.round(t / 60)} minutes`;
}

const radio = (name, value, options, onchange) => h('div.radio', { role: 'radiogroup', style: { 'grid-template-columns': `repeat(${options.length === 3 ? 3 : 2}, 1fr)` } }, ...options.map(([v, label]) => h('label', {}, h('input', { type: 'radio', name, value: v, checked: v === value, onchange: () => onchange?.(v) }), label)));

export function exportDialog(app) {
  const { settings } = app.state, { song } = app.page, hasMidi = song.has_midi;
  const dir = folderField(app, settings.export_dir);
  const stems = h('input', { type: 'checkbox', checked: true }), notes = h('input', { type: 'checkbox', checked: hasMidi, disabled: !hasMidi }), align = h('input', { type: 'checkbox', checked: settings.align_to_bars && !!song.info.grid, disabled: !song.info.grid });
  const { player } = app, on = STEMS.filter((s, i) => player.audible(i) && song.info.live?.[s] !== false), off = STEMS.filter(s => song.info.live?.[s] !== false && !on.includes(s));
  const changed = off.length > 0 || player.mix.some(m => Math.abs(m.gain - 1) > 0.01), names = l => l.map(s => LABEL[s]).join(', ');
  const mixed = h('input', { type: 'checkbox', checked: changed && on.length > 0, disabled: !on.length });
  const fmt = h('select', { 'aria-label': 'Audio format' }, ...[['wav', 'WAV'], ['flac', 'FLAC'], ['mp3', 'MP3 320k']].map(([v, l]) => h('option', { value: v, selected: v === settings.audio_format }, l)));
  const main = {
    label: 'Export',
    async run(status) {
      if (!stems.checked && !notes.checked && !mixed.checked) throw new Error('Pick at least one of them.');
      status.textContent = 'Writing files';
      const r = await api('POST', `/songs/${song.id}/export`, { export_dir: dir.input.value, stems: stems.checked, midi: notes.checked, mix: mixed.checked ? Object.fromEntries(STEMS.map((s, i) => [s, player.audible(i) ? player.mix[i].gain : 0])) : null, audio_format: fmt.value, align_to_bars: align.checked, quantize: settings.quantize });
      box.close();
      await app.poll();
      toast(`Exported ${r.files.length} files.`, { label: 'Open folder', run: () => api('POST', '/open', { what: r.folder }).catch(e => toast(e.message)) }, 14);
    },
  };
  show('Export', [
    h('div.field', {}, h('span.cap', {}, 'Folder'), dir.el, h('p', {}, 'Every song gets its own folder in there, named with BPM and key.')),
    h('div.field', {}, h('span.cap', {}, 'What'),
      h('div.line', {}, h('label.check', { style: { flex: 1 } }, stems, h('span', {}, 'Stems, one audio file each')), fmt),
      h('label.check', {}, mixed, h('span', {}, 'What you hear now, as one file', h('small', {}, !on.length ? 'Every track is muted.' : on.length === 1 ? `Only ${names(on)}.` : off.length ? `Without ${names(off)}.` : 'All tracks at the volumes of the mixer. Mute the vocals first for an instrumental.'))),
      h('label.check', {}, notes, h('span', {}, 'MIDI, one file with all tracks and one per stem', !hasMidi && h('small', {}, 'Not made yet. Open the MIDI tab and press Convert to MIDI first.'))),
      h('label.check', {}, align, h('span', {}, 'Line everything up with bar 1', h('small', {}, 'Adds a moment of silence in front so the first downbeat sits on a bar line. Audio and MIDI then fit together in FL Studio.')))),
  ], main);
}

export function settingsDialog(app) {
  const { settings, device, version, commit } = app.state;
  const save = async change => { try { app.state.settings = await api('PUT', '/settings', change); } catch (e) { toast(e.message); } };
  const dir = folderField(app, settings.export_dir);
  const gpu = device?.kind === 'cuda';
  const runs = !device ? 'Looking for a graphics card' : gpu ? `Runs on your ${device.name}.` : device.kind === 'mps' ? 'Runs on the Apple GPU.' : 'Runs on the processor. No NVIDIA card was found.';
  const update = h('button', { type: 'button', onclick: async () => {
    update.disabled = true;
    note.textContent = 'Asking GitHub';
    try { note.textContent = await app.updateNow(); } catch (e) { note.textContent = e.message; }
    update.disabled = false;
  } }, 'Check for updates');
  const auto = h('input', { type: 'checkbox', checked: settings.auto_update, onchange: () => save({ auto_update: auto.checked }) });
  const note = h('p', {}, `Stemrack ${version}${commit ? ` (${commit})` : ''}. ${app.state.update.blocked || ''}`);
  const main = { label: 'Done', only: true, async run() { if (dir.input.value.trim() !== settings.export_dir) app.state.settings = await api('PUT', '/settings', { export_dir: dir.input.value }); box.close(); } };
  show('Settings', [
    h('div.field', {}, h('span.cap', {}, 'Export folder'), dir.el),
    h('div.field', {}, h('span.cap', {}, 'Splitting'), radio('quality', settings.quality, [['auto', 'Automatic'], ...Object.entries(QUALITY)], v => save({ quality: v })),
      h('p', {}, `4 tracks are vocals, drums, bass and everything else. The experimental 6 add guitar and piano but are less accurate, and those two often end up in each other's track. Best quality is the cleanest for all 6${gpu ? '.' : ', but slow without an NVIDIA card.'}`),
      h('p', {}, `${runs} ${takes(app, 'four', 240) ? `A 4-minute song takes ${takes(app, 'four', 240)}${takes(app, 'best', 240) ? `, in best quality ${takes(app, 'best', 240)}` : ''}. ` : ''}Automatic picks ${QUALITY[gpu ? 'best' : 'four']} here.`)),
    h('div.field', {}, h('span.cap', {}, 'MIDI'), radio('midi', settings.midi_engine, [['auto', 'Automatic'], ['quick', 'Quick'], ['accurate', 'Accurate']], v => save({ midi_engine: v })),
      h('p', {}, gpu ? 'Accurate finds more notes and is fast on your card, so Automatic uses it for everything.' : 'Accurate finds more notes but is slow without an NVIDIA card. Automatic uses it for vocals and bass, where it matters most, and Quick for the chords.')),
    h('div.field', {}, h('span.cap', {}, 'Add-ons'), h('div.line', {}, h('button', { type: 'button', onclick: () => addonsDialog(app) }, app.state.addons.some(a => a.installed) ? 'Manage add-ons' : `Get ${app.state.addons.map(a => a.name).join(', ')}`), h('p', {}, 'Bigger extras. They stay off this computer until you install them.'))),
    h('div.field', {}, h('span.cap', {}, 'Updates'), h('label.check', {}, auto, h('span', {}, 'Install new versions automatically when Stemrack starts')), h('div.line', {}, update, h('button', { type: 'button', onclick: () => api('POST', '/open', { what: 'log' }).catch(e => toast(e.message)) }, 'Open log'), h('button', { type: 'button', onclick: keysDialog }, 'Keyboard shortcuts')), note),
  ], main);
}

/** Extras with their own download. Nothing of them is on the disk before Install is pressed. */
export function addonsDialog(app) {
  const list = h('div.addons');
  const draw = () => {
    if (!box.open || !list.isConnected) { if (drawn) app.addons = null; return; }
    const job = app.state.jobs.find(j => j.action === 'addon' && (j.state === 'running' || j.state === 'waiting')), key = JSON.stringify([app.state.addons, job]);
    if (key === drawn) return;
    drawn = key;
    list.replaceChildren(...app.state.addons.map(a => h('section', {}, h('div', {}, h('h3', {}, a.name), h('p', {}, a.about)),
      job ? h('div.work', {}, h('div.bar', {}, h('b', { style: { width: `${job.p * 100}%` } })), h('span', {}, [job.state === 'waiting' ? 'Waiting for a song' : job.stage, wait(job.left)].filter(Boolean).join(', ')), h('button', { type: 'button', onclick: () => api('POST', '/songs/-/cancel').then(() => app.poll()) }, 'Cancel'))
        : a.installed ? h('div.line', {}, h('span', {}, 'Installed'), h('button', { type: 'button', onclick: e => { const b = e.currentTarget; if (b.dataset.sure) api('DELETE', `/addons/${a.id}`).then(() => app.poll()).then(() => { if (app.page) { app.page.buildTabs(); app.page.tab('mixer'); } }).catch(x => toast(x.message)); else { b.dataset.sure = 1; b.textContent = 'Really remove?'; } } }, 'Remove'))
          : h('div.line', {}, h('button.main', { type: 'button', onclick: async () => { app.wanted = a.id; try { await api('POST', `/addons/${a.id}`); await app.poll(); } catch (e) { toast(e.message); } } }, `Install ${a.name}`), h('span', {}, `${a.download} to download, once`)))));
  };
  let drawn = '';
  show('Add-ons', [list]);
  app.addons = draw;
  draw();
}

export function keysDialog() {
  const row = (keys, what) => [h('dt', {}, ...keys.map(k => (k === 'to' ? 'to' : h('kbd', {}, k)))), h('dd', {}, what)];
  show('Keyboard', [h('dl.keys', {},
    ...row(['Space'], 'Play and pause'), ...row(['\u2190', '\u2192'], 'One bar back or forward'), ...row(['Home'], 'Back to the start'),
    ...row(['L'], 'Loop the part that is playing'), ...row(['O'], 'Compare with the original'),
    ...row(['1', 'to', '6'], 'Solo a track, from the top'), ...row(['Shift', '1', 'to', '6'], 'Mute a track'),
    ...row(['+', '\u2212'], 'Zoom in and out'), ...row(['Wheel'], 'Zoom at the mouse, with Shift it scrolls'))]);
}

export function againDialog(app) {
  const { song } = app.page, others = Object.keys(QUALITY).filter(q => q !== song.quality);
  let to = others.includes('best') ? 'best' : others[0];
  const about = { four: 'Vocals, drums, bass and everything else in one track.', fast: 'Guitar and piano as well, but less accurate, and the two often end up in each other\'s track.', best: 'Guitar and piano as well, and the cleanest of all.' };
  const says = h('p'), tell = () => { const time = takes(app, to, song.info.seconds); says.textContent = about[to] + (time ? ` It takes ${time} on this computer.` : ''); };
  tell();
  show('Split again', [h('p', {}, `This song was split into ${QUALITY[song.quality] || QUALITY.fast}.`), radio('again', to, others.map(q => [q, QUALITY[q]]), q => { to = q; tell(); }), says, h('p', {}, 'The MIDI has to be made again afterwards.')],
    { label: 'Split again', async run() { await api('POST', `/songs/${song.id}/split`, { quality: to }); box.close(); await app.poll(); } });
}
