"""Whole run with the real models: import a link, split, analyse, MIDI, export. The song is generated, so every answer is known.

    python tests/endtoend.py [folder to keep the results in]
"""
from __future__ import annotations

import functools
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import mido  # noqa: E402
import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402
from makesong import SR, make  # noqa: E402

from stemrack.media import ffmpeg  # noqa: E402

PORT = 47999
bad = []


def check(ok: bool, text: str) -> None:
    print(("  ok    " if ok else "  WRONG ") + text, flush=True)
    if not ok:
        bad.append(text)


def call(method: str, path: str, body=None):
    r = urllib.request.Request(f"http://127.0.0.1:{PORT}/api{path}", method=method, data=None if body is None else json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=60) as a:
        return json.load(a)


def wait(action: str, song: str, limit: float = 1800) -> dict:
    t0, said = time.time(), ""
    while time.time() - t0 < limit:
        j = [x for x in call("GET", "/state")["jobs"] if x["song"] == song and x["action"] == action][-1]
        if j["stage"] != said:
            said = j["stage"]
            print(f"    {time.time() - t0:5.0f} s  {said}", flush=True)
        if j["state"] in ("done", "failed", "cancelled"):
            print(f"    {time.time() - t0:5.0f} s  {j['state']} {j['error'] or ''}", flush=True)
            return j
        time.sleep(0.5)
    raise SystemExit(f"{action} took longer than {limit} s")


def score(truth, found, slack=0.06) -> float:
    """F1 of (time, pitch) pairs."""
    left, hits = list(found), 0
    for t, p in truth:
        m = next((x for x in left if abs(x[0] - t) < slack and x[1] == p), None)
        if m:
            left.remove(m)
            hits += 1
    return 2 * hits / max(1, len(truth) + len(found))


def adds_up(sid: str) -> float:
    """How loud the difference between the song and the sum of its tracks is, in dB below the song."""
    raw = urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/songs/{sid}/pcm?start={SR * 10}&count={SR * 3}", timeout=60).read()
    pcm = np.frombuffer(raw, np.int16).reshape(14, -1) / 32768
    mix, parts = pcm[12:], pcm[:12].reshape(6, 2, -1).sum(0)
    return 10 * np.log10(((mix - parts) ** 2).mean() / (mix ** 2).mean())


def main() -> int:
    keep = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="stemrack-e2e-"))
    home, web, out = keep / "home \u00fc", keep / "web", keep / "Export \u00e4\u5343"
    for d in (home, web):
        d.mkdir(parents=True, exist_ok=True)
    x, truth = make()
    sf.write(web / "t.wav", x, SR, subtype="PCM_16")
    subprocess.run([ffmpeg(), "-v", "error", "-y", "-i", str(web / "t.wav"), "-b:a", "256k", str(web / "Test_Artist - Known Song.mp3")], check=True)
    files = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(web)))
    http.server.SimpleHTTPRequestHandler.log_message = lambda *a: None
    files.handle_error = lambda *a: None                 # yt-dlp hangs up as soon as it has seen enough
    threading.Thread(target=files.serve_forever, daemon=True).start()

    env = {**os.environ, "STEMRACK_HOME": str(home)}
    app = subprocess.Popen([sys.executable, "-m", "stemrack", "--headless", "--port", str(PORT)], cwd=ROOT, env=env)
    try:
        for _ in range(120):
            try:
                call("GET", "/ping")
                break
            except OSError:
                time.sleep(0.5)
        call("PUT", "/settings", {"quality": "four"})
        print("Import from a link (yt-dlp), split and analyse", flush=True)
        sid = call("POST", "/import/url", {"url": f"http://127.0.0.1:{files.server_port}/Test_Artist%20-%20Known%20Song.mp3"})["id"]
        check(wait("import", sid)["state"] == "done", "import finished")
        song = call("GET", f"/songs/{sid}")
        info = song["info"]
        print(f"    {song['artist']} / {song['title']}: {info['grid']['bpm']} BPM, {info['key']['key']}, {info['lufs']} LUFS")
        for p in info["parts"]:
            print(f"      {p['name']:<16}{p['start']:6.1f} to {p['end']:6.1f} s  {p['bars']} bars  {p['bpm']} BPM  {p['key']}")
        check(info["grid"]["bpm"] == truth["bpm"], f"tempo {info['grid']['bpm']} is exactly {truth['bpm']}")
        check(info["key"]["key"] == truth["key"], f"key {info['key']['key']}")
        starts = [p["start"] for p in info["parts"]]
        check(all(min(abs(s - a) for s in starts) < 0.1 for a, _ in truth["parts"][1:]), "every change of the arrangement is a part border")
        check(song["quality"] == "four" and not info["live"]["guitar"] and not info["live"]["piano"], "four tracks, no guitar and no piano")
        err = adds_up(sid)
        check(err < -15, f"the tracks add up to the song (error {err:.0f} dB)")

        print("Convert to MIDI", flush=True)
        call("POST", f"/songs/{sid}/midi", {"engine": "quick"})
        check(wait("midi", sid)["state"] == "done", "MIDI finished")
        found = json.loads((home / "songs" / sid / "midi.json").read_text(encoding="utf-8"))["tracks"]
        hits = [(n[0], n[2]) for n in found["drums"]]
        for name, key in (("kick", 36), ("snare", 38)):
            f = score([n for n in truth["notes"]["drums"] if n[1] == key], [h for h in hits if h[1] == key])
            check(f > 0.85, f"{name} hits right: {f:.0%}")
        f = score(truth["notes"]["bass"], [(n[0], n[2]) for n in found["bass"]])
        check(f > 0.6, f"bass notes right: {f:.0%}")

        print("Export", flush=True)
        r = call("POST", f"/songs/{sid}/export", {"export_dir": str(out), "stems": True, "midi": True, "audio_format": "wav", "align_to_bars": True})
        folder = Path(r["folder"])
        print("   ", folder)
        for f in r["files"]:
            print("     ", f)
        check(folder.is_dir() and any(f.endswith("all tracks.mid") for f in r["files"]), "files are where they should be")
        check(not [f for f in r["files"] if "Guitar" in f or "Piano" in f], "nothing exported for guitar and piano")
        m = mido.MidiFile(next(folder.glob("*.mid")))
        tempo = next(e.tempo for e in m.tracks[0] if e.type == "set_tempo")
        drums = next(t for t in m.tracks if t.name == "Drums")
        t, kicks = 0, []
        for e in drums:
            t += e.time
            if e.type == "note_on" and e.note == 36:
                kicks.append(mido.tick2second(t, m.ticks_per_beat, tempo))
        y, _ = sf.read(next((folder / "Stems").glob("*Drums.wav")))
        loud = np.abs(y).max(1)
        at = [np.argmax(loud[int((k - 0.05) * SR):int((k + 0.09) * SR)] > 0.25 * loud.max()) / SR - 0.05 for k in kicks[2:30]]
        check(abs(float(np.median(at))) < 0.015, f"MIDI kicks and exported drum audio line up (median {1000 * float(np.median(at)):.0f} ms)")
        beats = np.array(kicks) / (60 / truth["bpm"])
        check(np.abs(beats - np.round(beats)).max() < 0.01, "kicks sit on the project grid")

        print("Split again into six tracks", flush=True)
        call("POST", f"/songs/{sid}/split", {"quality": "fast"})
        check(wait("split", sid)["state"] == "done", "second split finished")
        song, err = call("GET", f"/songs/{sid}"), adds_up(sid)
        check(song["quality"] == "fast" and err < -15, f"six tracks that add up to the song (error {err:.0f} dB)")
        check(any(song["info"]["live"][s] for s in ("guitar", "piano")) and not song["has_midi"], "the keys have a track of their own now, and the old MIDI is gone")
    finally:
        app.terminate()
        app.wait(20)
    print("\nAll good." if not bad else f"\n{len(bad)} wrong: " + "; ".join(bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
