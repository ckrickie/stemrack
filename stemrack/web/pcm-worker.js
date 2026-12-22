// Fetches one stretch of audio and turns 16-bit samples into floats, away from the drawing thread.
onmessage = async ({ data: { key, url, channels } }) => {
  try {
    const r = await fetch(url);
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const raw = new Int16Array(await r.arrayBuffer());
    const n = raw.length / channels;
    const out = [];
    for (let c = 0; c < channels; c++) {
      const f = new Float32Array(n), o = c * n;
      for (let i = 0; i < n; i++) f[i] = raw[o + i] / 32768;
      out.push(f);
    }
    postMessage({ key, out }, out.map(f => f.buffer));
  } catch (e) {
    postMessage({ key, error: String(e) });
  }
};
