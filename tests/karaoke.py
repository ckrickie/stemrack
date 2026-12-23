"""The karaoke add-on for real, in a running Stemrack: install it, let it listen to a song with known words, save the video, remove it.

python tests/karaoke.py [address] [folder for pictures]        needs the add-on's 2 GB of models, so it is not part of pytest
"""
from __future__ import annotations

import difflib
import json
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from stemrack.paths import data_dir  # noqa: E402

URL = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:47630").rstrip("/")
SHOTS = Path(sys.argv[2] if len(sys.argv) > 2 else "shots").resolve()


def call(method: str, path: str, body=None, raw: bytes | None = None, kind: str = "application/json"):
    data = raw if raw is not None else json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(URL + path, method=method, data=data, headers={"Content-Type": kind})
    with urllib.request.urlopen(r, timeout=120) as f:
        return json.loads(f.read() or b"{}")


def finish(what: str) -> None:
    t, last = time.time(), None
    while True:
        jobs = call("GET", "/api/state")["jobs"]
        now = [j for j in jobs if j["state"] in ("running", "waiting")]
        if not now:
            break
        if now[0]["stage"] != last:
            last = now[0]["stage"]
            print(f"      {time.time() - t:4.0f} s  {last}", flush=True)
        time.sleep(0.5)
    bad = [j for j in jobs if j["state"] == "failed"]
    if bad:
        raise SystemExit(f"FAILED {what}: {bad[-1]['error']}")
    print(f"ok    {what} ({time.time() - t:.0f} s)", flush=True)


def compare(d: dict, truth: list) -> tuple[float, np.ndarray]:
    """How many words are right, and how far off the start of each of them is."""
    bare = lambda w: re.sub(r"[^\w']", "", w).lower()  # noqa: E731
    a = [(bare(w[0]), w[1]) for line in d["lines"] for w in line["w"]]
    b = [(bare(w), s) for line in truth for w, s, _ in line]
    off = [a[m.a + i][1] - b[m.b + i][1] for m in difflib.SequenceMatcher(None, [x[0] for x in a], [x[0] for x in b], False).get_matching_blocks() for i in range(m.size)]
    return len(off) / len(b), np.array(off)


def frame(video: Path, at: float, out: Path) -> None:
    from stemrack.media import ffmpeg

    subprocess.run([ffmpeg(), "-v", "error", "-y", "-ss", str(at), "-i", str(video), "-frames:v", "1", "-vf", "scale=1280:-1", str(out)], check=True)
    assert out.stat().st_size > 20_000, "The picture is empty."


SHOTS.mkdir(parents=True, exist_ok=True)
truth = json.loads((HERE / "data" / "slow-train.json").read_text(encoding="utf-8"))["lines"]
song = (HERE / "data" / "slow-train.mp3").read_bytes()
head = b'--x\r\nContent-Disposition: form-data; name="file"; filename="slow-train.mp3"\r\nContent-Type: audio/mpeg\r\n\r\n'
sid = call("POST", "/api/import/file", raw=head + song + b"\r\n--x--\r\n", kind="multipart/form-data; boundary=x")["id"]
finish("song split")

addon = next(a for a in call("GET", "/api/state")["addons"] if a["id"] == "karaoke")
if not addon["installed"]:
    call("POST", "/api/addons/karaoke")
    finish("add-on installed")
assert next(a for a in call("GET", "/api/state")["addons"] if a["id"] == "karaoke")["installed"]
for name in ("lib", "models"):
    print(f"      {sum(p.stat().st_size for p in (data_dir() / 'addons' / 'karaoke' / name).rglob('*') if p.is_file()) / 1e9:.2f} GB  {name}")

K = f"/addons/karaoke/api/{sid}"
call("POST", f"{K}/make", {"lookup": False, "video": False})
finish("lyrics written down by ear")
d = call("GET", K)
right, off = compare(d, truth)
print(f"      {right:.0%} of the words are right, they start {np.median(np.abs(off)):.3f} s off (worst {np.abs(off).max():.2f} s)")
assert d["source"] == "heard" and right > 0.85 and np.median(np.abs(off)) < 0.06 and np.mean(np.abs(off) < 0.2) > 0.95
assert not any(re.search(r"[,.]\w", "".join(w[0] for w in line["w"])) for line in d["lines"]), "A space is missing after a comma."

call("POST", f"{K}/make", {"text": "\n".join(" ".join(w for w, _, _ in line) for line in truth), "lang": "en"})
finish("own lyrics timed")
d = call("GET", K)
right, off = compare(d, truth)
print(f"      they start {np.median(np.abs(off)):.3f} s off (worst {np.abs(off).max():.2f} s)")
assert d["source"] == "typed" and right == 1 and len(d["lines"]) == len(truth) and np.abs(off).max() < 0.3

for what in ("lrc", "ultrastar"):
    out = Path(call("POST", f"{K}/save", {"what": what})["folder"])
assert "[00:" in (out / "Slow Train.lrc").read_text(encoding="utf-8")
notes = (out / "Slow Train.txt").read_text(encoding="utf-8")
assert notes.count("\n: ") >= sum(map(len, truth)) and (out / "Slow Train.mp3").stat().st_size > 500_000

call("POST", f"{K}/save", {"what": "video"})
finish("video drawn")
frame(out / "Slow Train (Karaoke).mp4", truth[1][2][1] + 0.1, SHOTS / "karaoke-video.png")

# Japanese: the dictionary has to work, and the system has to have the letters. Nobody sings these words, so their times are made up.
call("POST", f"{K}/make", {"text": "夜の電車がゆれて\n窓の外は青い\n遠い町が光る", "lang": "ja"})
finish("Japanese words read")
d = call("GET", K)
assert d["lang"] == "ja" and {w[3] for line in d["lines"] for w in line["w"]} & {"yoru", "mado", "machi", "aoi", "yurete"}, d["lines"]
from stemrack import library  # noqa: E402

path = library.folder(sid) / "karaoke.json"
d = json.loads(path.read_text(encoding="utf-8"))
d["lines"] = [{"from": 4 * i + 1.0, "to": 4 * i + 5.0, "w": [[t, 4 * i + 1.5 + 0.8 * k, 4 * i + 2.3 + 0.8 * k, r] for k, (t, r) in enumerate(line)]} for i, line in enumerate(
    [[("夜の", "yoru no"), ("電車が", "densha ga"), ("ゆれて", "yurete")], [("窓の", "mado no"), ("外は", "soto wa"), ("青い", "aoi")]])]
d["notes"] = []
path.write_text(json.dumps(d), encoding="utf-8")
call("POST", f"{K}/save", {"what": "video", "roman": True})
finish("video with Japanese drawn")
frame(out / "Slow Train (Karaoke).mp4", 2.7, SHOTS / "karaoke-video-ja.png")

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    pass
else:                                                      # the page itself, in the engine that Stemrack's window uses
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge" if sys.platform == "win32" else "chrome")
        page = b.new_page(viewport={"width": 1440, "height": 900})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(URL)
        page.click('.row:has-text("Slow Train")')
        page.click('.tabs button:has-text("Karaoke")')
        page.wait_for_selector(".karaoke .sheet button")
        page.evaluate("app.seek(2.7)")
        page.wait_for_timeout(900)
        page.screenshot(path=str(SHOTS / "karaoke-page.png"))
        assert not errors, errors
        assert page.locator(".stage .cur .row").count() == 2, "The line and its reading"
        b.close()
    print("ok    page")

call("DELETE", "/api/addons/karaoke")
assert not next(a for a in call("GET", "/api/state")["addons"] if a["id"] == "karaoke")["installed"]
print("ok    removed")
