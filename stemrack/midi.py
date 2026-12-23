"""Notes in seconds -> notes on the beat grid, pattern clips for the playlist, and .mid files."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from . import STEMS
from .transcribe import DRUM_NAMES

PPQ = 480
STEPS = {"off": None, "1/8": 2, "1/16": 4, "1/16t": 6, "1/32": 8}        # grid lines per beat
LABEL = {"vocals": "Vocals", "drums": "Drums", "bass": "Bass", "guitar": "Guitar", "piano": "Piano", "other": "Other"}
PROGRAM = {"vocals": 53, "bass": 33, "guitar": 27, "piano": 0, "other": 50}   # General MIDI sounds, 0-based
CLIP_BARS = 4


class Timeline:
    """Seconds <-> beats, and where beat and bar numbers start. Without a grid it counts at 120."""

    def __init__(self, grid: dict | None, seconds: float):
        self.seconds = seconds
        self.meter = grid["meter"] if grid else 4
        self.beats = np.array(grid["beats"]) if grid else np.arange(0, seconds, 0.5)
        self.place = np.array(grid["place"]) if grid else np.arange(len(self.beats)) % 4
        if len(self.beats) < 2:
            self.beats, self.place = np.array([0.0, 0.5]), np.array([0, 1])
        self.down = np.nonzero(self.place == 0)[0]
        self.first = int(self.down[0]) if len(self.down) else 0

    def beat(self, t):
        t = np.asarray(t, float)
        b, n = self.beats, len(self.beats)
        q = np.interp(t, b, np.arange(n))
        q = np.where(t < b[0], (t - b[0]) / (b[1] - b[0]), q)
        return np.where(t > b[-1], n - 1 + (t - b[-1]) / (b[-1] - b[-2]), q)

    def time(self, q):
        q = np.asarray(q, float)
        b, n = self.beats, len(self.beats)
        t = np.interp(q, np.arange(n), b)
        t = np.where(q < 0, b[0] + q * (b[1] - b[0]), t)
        return np.where(q > n - 1, b[-1] + (q - n + 1) * (b[-1] - b[-2]), t)

    def lead_in(self) -> tuple[int, float]:
        """Whole bars to put before the first downbeat so nothing is cut, and the silence that takes in seconds."""
        step = self.beats[1] - self.beats[0]
        bar, down = self.meter * step, float(self.time(self.first))
        bars = int(np.ceil((down - 0.02) / bar)) if down > 0.02 else 0
        return bars, bars * bar - down


def late(q: np.ndarray, per_beat: int = 4) -> float:
    """How far a whole track sits behind the grid, in beats. Detected notes lag a little, all by the same amount."""
    if len(q) < 12:
        return 0.0
    z = np.exp(2j * np.pi * q * per_beat).mean()
    return float(np.angle(z) / (2 * np.pi * per_beat)) if abs(z) > 0.3 else 0.0


def on_grid(notes: list, tl: Timeline, quantize: str) -> list[list]:
    """[[start s, end s, pitch, velocity]] -> [[start beat, length in beats, pitch, velocity]], sorted, no two alike."""
    if not notes:
        return []
    n = np.array(notes, float)
    a, b = tl.beat(n[:, 0]), tl.beat(n[:, 1])
    per = STEPS[quantize]
    if per:
        a = a - late(a)
        long = b - a
        a = np.round(a * per) / per
        size = np.maximum(np.round(long * per), 1) / per
    else:
        size = np.maximum(b - a, 0.03)
    low = -tl.first if tl.first else 0
    a = np.maximum(a, low)
    rows, seen = [], {}
    for i in np.lexsort((n[:, 2], a)):
        k = (round(float(a[i]), 4), int(n[i, 2]))
        if k in seen:                                    # two hits rounded onto one step: keep the louder, longer one
            r = rows[seen[k]]
            r[1], r[3] = max(r[1], round(float(size[i]), 4)), max(r[3], int(n[i, 3]))
            continue
        seen[k] = len(rows)
        rows.append([k[0], round(float(size[i]), 4), k[1], int(n[i, 3])])
    after = {}
    for r in reversed(rows):                             # a note ends where the same pitch starts again
        nxt = after.get(r[2])
        if nxt is not None and r[0] + r[1] > nxt:
            r[1] = round(max(nxt - r[0], 0.02), 4)
        after[r[2]] = r[0]
    return rows


def clips(rows: list, tl: Timeline, part_starts: list[float], stem: str) -> list[dict]:
    """Cut a track into 4-bar clips that restart at every song part. Clips that play (nearly) the same notes share a pattern number."""
    if not rows:
        return []
    down = list(tl.down)
    if tl.first > 0:
        down = [tl.first - tl.meter, *down]
    down.append(len(tl.beats) if len(tl.beats) - down[-1] >= tl.meter else down[-1] + tl.meter)
    starts = {int(np.argmin([abs(float(tl.time(d)) - s) for d in down[:-1]])) for s in part_starts} | {0}
    if tl.first > 0:
        starts.add(1)                                    # an upbeat is a clip of its own, the first pattern begins on bar 1
    edges = []
    for i in range(len(down) - 1):
        if i in starts or not edges or i - edges[-1] >= CLIP_BARS:
            edges.append(i)
    edges.append(len(down) - 1)
    q = np.array([r[0] for r in rows])
    alike = 0.75 if stem == "drums" else 0.6            # the same riff never comes out of the detector exactly the same twice
    kinds, out = [], []
    for a, b in zip(edges, edges[1:]):
        lo, hi = down[a], down[b]
        i, j = np.searchsorted(q, lo - 1e-6), np.searchsorted(q, hi - 1e-6)
        if i == j:
            continue
        here = {(round((r[0] - lo) * 4), r[2]) for r in rows[i:j]}
        hit = next((k for k, (size, notes) in enumerate(kinds) if size == b - a and 2 * len(here & notes) / (len(here) + len(notes)) >= alike), None)
        if hit is None:
            hit = len(kinds)
            kinds.append((b - a, here))
        out.append({"beat": int(lo), "beats": int(hi - lo), "bar": a + (0 if tl.first > 0 else 1), "pattern": hit + 1, "name": f"{LABEL[stem]} {hit + 1}"})
    return out


def view(song: dict, midi: dict, quantize: str) -> dict:
    """Everything the MIDI page draws, in beats."""
    info = song["info"]
    tl = Timeline(info.get("grid"), info["seconds"])
    starts = [p["start"] for p in info["parts"]]
    tracks = []
    for s in STEMS:
        rows = on_grid(midi["tracks"].get(s) or [], tl, quantize)
        t = {"stem": s, "name": LABEL[s], "notes": rows, "clips": clips(rows, tl, starts, s)}
        if s == "drums":
            used = {r[2] for r in rows}
            t["lanes"] = [{"pitch": p, "name": n} for p, n in DRUM_NAMES.items() if p in used]
        tracks.append(t)
    return {"engine": midi["engine"], "quantize": quantize, "tracks": tracks, "first": tl.first}


# ---------------------------------------------------------------- files
def _key(name: str) -> str:
    note, mode = name.split()
    return note + ("m" if mode == "minor" else "")


def _ascii(text: str) -> str:
    return text.encode("latin-1", "replace").decode("latin-1")


def write(path: Path, song: dict, tracks: dict[str, list], quantize: str, align: bool) -> None:
    """One .mid with tempo map, bar lines, key and part markers. tracks: {stem: notes in seconds}.

    With align, bar 1 of the file is bar 1 of the exported audio, so both can be dropped at the start of a project."""
    import mido

    info = song["info"]
    tl = Timeline(info.get("grid"), info["seconds"])
    bars, _ = tl.lead_in()
    zero = tl.first - bars * tl.meter if align else float(tl.beat(0.0))
    tick = lambda q: max(0, int(round((float(q) - zero) * PPQ)))
    mid = mido.MidiFile(type=1, ticks_per_beat=PPQ)
    ev = []
    span = np.diff(tl.beats)
    last = None
    for i in range(-1, len(span)):                       # one tempo event wherever the beat length changes
        us = int(round(1e6 * (span[0] if i < 0 else span[i])))
        if last is None or abs(us - last) > max(30, last * 2e-4):
            ev.append((0 if i < 0 else tick(i), mido.MetaMessage("set_tempo", tempo=us)))
            last = us
    if info.get("grid"):
        steady = info["grid"]["pieces"]
        if len(steady) == 1:
            ev = [(0, mido.MetaMessage("set_tempo", tempo=int(round(60e6 / steady[0]["bpm"]))))]
    ev.append((0, mido.MetaMessage("time_signature", numerator=tl.meter, denominator=4)))
    if align:
        size = tl.meter
        for a, b in zip(tl.down, tl.down[1:]):
            if b - a != size:
                size = int(b - a)
                ev.append((tick(a), mido.MetaMessage("time_signature", numerator=size, denominator=4)))
    ev.append((0, mido.MetaMessage("key_signature", key=_key(info["key"]["key"]))))
    for p in info["parts"]:
        ev.append((tick(tl.beat(p["start"])), mido.MetaMessage("marker", text=_ascii(p["name"]))))
    mid.tracks.append(_track(_ascii(song["title"]), ev))
    channel = {"vocals": 0, "bass": 1, "guitar": 2, "piano": 3, "other": 4, "drums": 9}
    for s in STEMS:
        if s not in tracks:
            continue
        ch, ev = channel[s], []
        if s != "drums":
            ev.append((0, mido.Message("program_change", channel=ch, program=PROGRAM[s])))
        for a, size, p, v in on_grid(tracks[s], tl, quantize):
            on, off = tick(a), max(tick(a) + 1, tick(a + size))
            ev.append((on, mido.Message("note_on", channel=ch, note=p, velocity=v)))
            ev.append((off, mido.Message("note_off", channel=ch, note=p, velocity=0)))
        mid.tracks.append(_track(LABEL[s], ev))
    mid.save(str(path))


def _track(name: str, events: list):
    import mido

    t = mido.MidiTrack()
    t.append(mido.MetaMessage("track_name", name=name))
    order = {"note_off": 0, "set_tempo": 0, "time_signature": 0, "key_signature": 0, "marker": 1, "program_change": 1, "note_on": 2}
    now = 0
    for at, m in sorted(events, key=lambda e: (e[0], order[e[1].type])):
        t.append(m.copy(time=at - now))
        now = at
    t.append(mido.MetaMessage("end_of_track", time=0))
    return t
