"""Stems -> notes in seconds: [start, end, MIDI pitch, velocity].

Quick engine: Basic Pitch maps, decoded to one line for bass and voice and to chords for the rest. Accurate engine: Dettato,
which hears far more but is slow without a GPU. "mixed" uses Dettato where it pays most, for voice and bass (on songs with known
notes it got 93 % of a slow vocal line right, the quick engine 12 %), and the quick one for chords.
Everything then goes through the same clean-up: notes far quieter than what the stem plays around them, or that sit almost
entirely in another stem, are leftovers of the separation and are dropped.
"""

from __future__ import annotations

import logging

import numpy as np

from . import SR, STEMS
from .notemaps import FPS, LOW, RATE, NoteMaps, note_maps

log = logging.getLogger("stemrack")
RANGE = {"vocals": (41, 86), "bass": (26, 64), "guitar": (38, 88), "piano": (24, 105), "other": (28, 100)}
ONE_LINE = ("vocals", "bass")
SHARE = 0.002            # part of a note's energy that must sit in its own stem
SURE = 0.65              # how certain Dettato must be of a note inside a chord
QUIET_DB = 40.0          # a stem this far below the loudest one holds only leftovers


# ---------------------------------------------------------------- energy per semitone
class Energy:
    """Power of every stem per semitone and time step, to tell notes from bleed and to set velocities."""

    HOP, SIZE = 1024, 8192

    def __init__(self, mono: dict[str, np.ndarray]):
        self.fps = RATE / self.HOP
        freq = np.fft.rfftfreq(self.SIZE, 1 / RATE)
        midi = 69 + 12 * np.log2(np.maximum(freq, 1e-3) / 440)
        band = np.round(midi).astype(int) - LOW
        self.bands = 88 + 24
        low = [i for i in range(self.bands) if not (band == i).any()]
        self.near = {i: int(np.argmin(np.abs(freq - 440 * 2 ** ((i + LOW - 69) / 12)))) for i in low}
        self.p = {}
        win = np.hanning(self.SIZE).astype(np.float32)
        ok = (band >= 0) & (band < self.bands)
        for s, x in mono.items():
            pad = np.pad(x, self.SIZE // 2)
            n = max(1, (len(pad) - self.SIZE) // self.HOP + 1)
            out = np.zeros((n, self.bands), np.float32)
            for a in range(0, n, 256):
                f = np.lib.stride_tricks.sliding_window_view(pad, self.SIZE)[a * self.HOP:(min(n, a + 256) - 1) * self.HOP + 1:self.HOP]
                q = np.abs(np.fft.rfft(f * win, axis=1)) ** 2
                for i in range(self.bands):
                    sel = ok & (band == i)
                    out[a:a + len(q), i] = q[:, sel].sum(1) if sel.any() else q[:, self.near[i]]
            self.p[s] = out

    def of(self, stem: str, notes: np.ndarray) -> np.ndarray:
        """Energy of each note in one stem: fundamental, octave and twelfth over its first quarter second."""
        p = self.p[stem]
        c = getattr(self, "_c", {})
        if stem not in c:
            c[stem] = np.concatenate([np.zeros((1, self.bands)), np.cumsum(p, 0, dtype=np.float64)])
            self._c = c
        c = c[stem]
        a = np.clip(np.round(notes[:, 0] * self.fps).astype(int), 0, len(p) - 1)
        b = np.clip(np.round(np.minimum(notes[:, 1], notes[:, 0] + 0.25) * self.fps).astype(int), a + 1, len(p))
        k = notes[:, 2].astype(int) - LOW
        total = np.zeros(len(notes))
        for h, w in ((0, 1.0), (12, 0.7), (19, 0.4)):
            q = np.clip(k + h, 0, self.bands - 1)
            total += w * (c[b, q] - c[a, q]) / (b - a)
        return total


# ---------------------------------------------------------------- quick engine
def one_line(m: NoteMaps, lo: int, hi: int, change: float = 3.2, rest: float = 0.24) -> np.ndarray:
    """The single most likely melody through the pitch map (Viterbi), cut where notes start anew."""
    a, b = lo - LOW, hi - LOW + 1
    n = np.maximum(m.note[:, a:b], 1e-3)
    e = np.concatenate([np.log(n) - 0.004 * np.arange(b - a), np.full((len(n), 1), np.log(rest))], 1)
    # an octave above a sounding note is usually its overtone
    e[:, 12:b - a] -= 0.8 * (n[:, :b - a - 12] > 0.45 * n[:, 12:])
    T, S = e.shape
    cost, back = e[0].copy(), np.zeros((T, S), np.int16)
    here = np.arange(S)
    for t in range(1, T):
        q = int(np.argmax(cost))
        stay = cost >= cost[q] - change
        back[t] = np.where(stay, here, q)
        cost = np.where(stay, cost, cost[q] - change) + e[t]
    path = np.zeros(T, int)
    path[-1] = int(np.argmax(cost))
    for t in range(T - 1, 0, -1):
        path[t - 1] = back[t, path[t]]
    out = []
    edges = np.nonzero(np.diff(path))[0] + 1
    for i, j in zip(np.r_[0, edges], np.r_[edges, T]):
        k = path[i]
        if k == S - 1 or j - i < 5:
            continue
        o = m.onset[i:j, a + k]
        cuts = [q for q in range(6, j - i - 4) if o[q] > 0.32 and o[q] == o[max(0, q - 5):q + 6].max()]
        last = 0
        for q in [*cuts, j - i]:
            if q - last >= 5:
                out.append((( i + last) / FPS, (i + q) / FPS, k + lo, float(m.note[i + last:i + q, a + k].mean())))
                last = q
    return np.array(out).reshape(-1, 4)


def many(m: NoteMaps, lo: int, hi: int, start: float = 0.5, hold: float = 0.3, shortest: int = 9, patience: int = 11) -> np.ndarray:
    """Chords: follow every onset for as long as its pitch keeps sounding (after Basic Pitch's own decoder)."""
    n, o = m.note.copy(), m.onset.copy()
    for x in (n, o):
        x[:, :max(0, lo - LOW)] = 0
        x[:, hi - LOW + 1:] = 0
    T = len(n)
    if T < 8 or n.max() <= 0:
        return np.zeros((0, 4))
    d = np.minimum(n - np.r_[np.zeros((1, 88), np.float32), n[:-1]], n - np.r_[np.zeros((2, 88), np.float32), n[:-2]])
    d = np.maximum(d, 0)
    d[:2] = 0
    if d.max() > 0:
        o = np.maximum(o, o.max() * d / d.max())
    top = np.zeros(o.shape, bool)
    top[1:-1] = (o[1:-1] > o[:-2]) & (o[1:-1] >= o[2:]) & (o[1:-1] >= start)
    left, out = n.copy(), []
    ts, fs = np.nonzero(top)
    for t, f in zip(ts[::-1], fs[::-1]):
        i, k = t + 1, 0
        row = left[:, f]
        while i < T - 1 and k < patience:
            k = k + 1 if row[i] < hold else 0
            i += 1
        i -= k
        if i - t <= shortest:
            continue
        left[t:i, max(0, f - 1):f + 2] = 0
        out.append((t / FPS, i / FPS, f + LOW, float(n[t:i, f].mean())))
    out.sort()
    return np.array(out).reshape(-1, 4)


# ---------------------------------------------------------------- accurate engine
def _use_cache_first() -> None:
    """Dettato asks Hugging Face about its files at every start. Once they are here, work without internet."""
    from dettato import hub
    from huggingface_hub import hf_hub_download

    if getattr(hub, "_cached_first", False):
        return
    online = hub.fetch

    def fetch(stage, filename, revision=None):
        try:
            return hf_hub_download(hub.REPOS[stage], filename, revision=revision, local_files_only=True)
        except Exception:  # noqa: BLE001 - not here yet
            return online(stage, filename, revision)

    hub.fetch, hub._cached_first = fetch, True


class Dettato:
    """The note stages of Dettato without its instrument grouping, which separated stems do not need."""

    def __init__(self, device: str):
        from dettato.evidence import EvidenceRepairer
        from dettato.transcriber import Transcriber

        _use_cache_first()
        self.device = device
        self.t, self.r = Transcriber.from_pretrained(device), EvidenceRepairer.from_pretrained(device)
        self.step = 0.25 if device != "cpu" else 0.75      # window overlap: three times faster, same notes within a percent

    def notes(self, x16k: np.ndarray, on_progress=lambda p: None) -> np.ndarray:
        """Rows of start, end, pitch, certainty. Silence is skipped, which saves a third of the time on a typical vocal."""
        spans = sounding(x16k, 16000)
        out, total, done = [np.zeros((0, 4))], sum(b - a for a, b in spans) or 1, 0
        for a, b in spans:
            n = self._run(x16k[a:b])
            n[:, :2] += a / 16000
            out.append(n)
            done += b - a
            on_progress(done / total)
        return np.concatenate(out)

    def _run(self, x16k: np.ndarray) -> np.ndarray:
        host = len(x16k) > 200 * 16000 and self.device == "cuda"
        maps, taps = self.t.run(x16k, hop_frac=self.step, batch=4 if self.device == "cuda" else 1, taps=("hidden",), buf_device="cpu" if host else None)
        n, _, _ = self.r.from_run(self.t, maps, taps["hidden"])
        return np.stack([np.maximum(n["onset"], 0), np.maximum(n["offset"], n["onset"] + 0.04), n["pitch"].astype(float), n["score"].astype(float)], 1)


def sounding(x: np.ndarray, rate: int, pause: float = 2.5, longest: float = 45.0) -> list[tuple[int, int]]:
    """Stretches that are not silent, with a little air around them. Long ones are cut so progress keeps moving."""
    h = rate // 10
    n = len(x) // h
    if not n:
        return []
    e = np.sqrt((x[:n * h].reshape(n, h) ** 2).mean(1))
    on = np.nonzero(e > max(1e-4, np.percentile(e, 95) * 0.02))[0]
    if not len(on):
        return []
    groups = np.split(on, np.nonzero(np.diff(on) > pause * 10)[0] + 1)
    out = []
    for g in groups:
        a, b = max(0, g[0] - 6), min(n, g[-1] + 8)
        while b - a > longest * 10 * 1.3:                # cut at the quietest moment near the end of the piece
            lo, hi = a + int(longest * 7), a + int(longest * 10)
            c = lo + int(np.argmin(np.convolve(e[lo:hi], np.ones(3) / 3, "same")))
            out.append((a * h, c * h))
            a = c
        out.append((a * h, len(x) if b == n else b * h))
    return out


def thin_to_line(notes: np.ndarray, energy: np.ndarray, low_first: bool) -> np.ndarray:
    """One note at a time from a chordal transcription: the stronger one wins, near ties go to the lower (bass) or higher one."""
    if not len(notes):
        return notes
    e = 10 * np.log10(energy + 1e-12) + (-0.25 if low_first else 0.05) * notes[:, 2]
    keep = np.ones(len(notes), bool)
    for i in np.argsort(-e):
        if not keep[i]:
            continue
        a, b = notes[i, 0], notes[i, 1]
        over = np.minimum(notes[:, 1], b) - np.maximum(notes[:, 0], a)
        hit = keep & (over > 0.03) & (e < e[i])
        hit[i] = False
        keep[hit & (over > 0.5 * (notes[:, 1] - notes[:, 0]))] = False
        cut = hit & keep
        late = cut & (notes[:, 0] >= a)
        notes[late, 0] = np.maximum(notes[late, 0], b)
        early = cut & (notes[:, 0] < a)
        notes[early, 1] = np.minimum(notes[early, 1], a)
        keep &= notes[:, 1] - notes[:, 0] > 0.04
    return notes[keep]


# ---------------------------------------------------------------- drums
DRUM_NAMES = {36: "Kick", 38: "Snare", 37: "Rim", 39: "Clap", 42: "Hat", 46: "Open hat", 41: "Low tom", 45: "Mid tom", 48: "High tom",
              49: "Crash", 51: "Ride", 54: "Tambourine", 56: "Cowbell", 70: "Shaker", 75: "Percussion"}
_DRUM_TO = {35: 36, 40: 38, 44: 42, 43: 41, 47: 45, 50: 48, 57: 49, 55: 49, 52: 49, 53: 51, 59: 51, 69: 70, 82: 70}


def drums(x: np.ndarray, device: str) -> np.ndarray:
    """Drum stem (n, 2) at 44.1 kHz -> hits on a small set of General MIDI drum keys."""
    from dettato.drums import DrumTranscriber

    _use_cache_first()
    mono = np.asarray(x).mean(1, dtype=np.float32)
    hits = DrumTranscriber.from_pretrained(device).transcribe(mono, SR)
    rows = []
    for h in hits:
        k = _DRUM_TO.get(h["pitch"], h["pitch"])
        rows.append((h["onset"], k if k in DRUM_NAMES else 75, h["velocity"]))
    rows.sort()
    rise = _attack(mono)
    out, last = [], {}
    for t, k, v in rows:
        t = _sharpen(t, rise)
        if t - last.get(k, -1) < 0.045:
            continue
        last[k] = t
        out.append((t, t + 0.1, k, int(np.clip(round(25 + 102 * v), 20, 127))))
    out = [h for h in out if not (h[2] == 42 and abs(last_near(out, 46, h[0])) < 0.03)]
    return np.array(out, float).reshape(-1, 4)


def last_near(rows, key, t):
    d = [r[0] - t for r in rows if r[2] == key]
    return min(d, key=abs) if d else 9.0


def _attack(mono: np.ndarray) -> np.ndarray:
    """Rise of the level, one value per 128 samples (2.9 ms)."""
    n = len(mono) // 128
    e = np.log1p(100 * np.sqrt((mono[:n * 128].reshape(n, 128) ** 2).mean(1)))
    return np.maximum(e[2:] - e[:-2], 0)


def _sharpen(t: float, rise: np.ndarray) -> float:
    """The drum network answers in 20 ms steps. Move a hit to the steepest rise close by."""
    i = int(t * SR / 128)
    a, b = max(0, i - 8), min(len(rise), i + 9)
    if b - a < 3:
        return t
    j = a + int(np.argmax(rise[a:b]))
    return (j + 1) * 128 / SR if rise[j] > 0.05 else t


# ---------------------------------------------------------------- everything
def clean(raw: dict[str, np.ndarray], en: Energy) -> dict[str, np.ndarray]:
    """Drop bleed and ghosts, thin bass and voice to one line, set velocities. raw rows: start, end, pitch, confidence."""
    out = {}
    for s, n in raw.items():
        n = n.copy()
        if not len(n):
            out[s] = n
            continue
        own = en.of(s, n)
        share = own / np.maximum(sum(en.of(q, n) for q in en.p), 1e-12)
        db = 10 * np.log10(own + 1e-12)
        around = np.array([np.percentile(db[np.abs(n[:, 0] - t) < 4], 80) for t in n[:, 0]])
        ok = (share > SHARE) & (db > np.percentile(db, 90) - 28) & (db > around - 15)      # leftovers are far quieter than the part itself
        n, db, own = n[ok], db[ok], own[ok]
        if s in ONE_LINE and len(n):
            n = thin_to_line(n, own, s == "bass")
            db = 10 * np.log10(en.of(s, n) + 1e-12) if len(n) else db[:0]
        if len(n):
            n[:, 3] = np.clip(np.round(98 + 1.5 * (db - np.percentile(db, 75))), 32, 124)
        out[s] = n
    return out


def present(rms: np.ndarray) -> dict[str, bool]:
    """Which stems hold real sound. rms (6, bins)."""
    lvl = np.array([10 * np.log10(np.mean(np.sort(r.astype(float) ** 2)[-max(1, len(r) // 5):]) + 1e-12) for r in rms])
    return {s: bool(lvl[i] > lvl.max() - QUIET_DB) for i, s in enumerate(STEMS)}


def transcribe(stems: np.ndarray, rms: np.ndarray, engine: str, device: str, on_progress=lambda p, m="": None) -> dict[str, list]:
    """stems (6, n, 2) -> {stem: [[start, end, pitch, velocity], ...]}. Silent stems give an empty list."""
    from .analysis import to_rate

    live = present(rms)
    tonal = [s for s in STEMS if s != "drums" and live[s]]
    mono = {s: to_rate(stems[STEMS.index(s)], RATE) for s in tonal}
    result = {s: [] for s in STEMS}
    raw = {}
    fine = [s for s in tonal if engine == "accurate" or engine == "mixed" and s in ONE_LINE]
    model = Dettato(device) if fine else None
    cost = {s: (12.0 if device == "cpu" else 2.0) if s in fine else 1.0 for s in tonal}
    at, whole = 0.02, sum(cost.values()) or 1
    for s in tonal:
        share = 0.8 * cost[s] / whole
        on_progress(at, f"Writing notes for the {s}")
        lo, hi = RANGE[s]
        if s in fine:
            n = model.notes(to_rate(stems[STEMS.index(s)], 16000), lambda p, at=at, share=share: on_progress(at + share * p))
            raw[s] = n[(n[:, 2] >= lo) & (n[:, 2] <= hi) & ((n[:, 3] >= SURE) | (s in ONE_LINE))]
        else:
            m = note_maps(mono[s])
            raw[s] = one_line(m, lo, hi) if s in ONE_LINE else many(m, lo, hi)
        at += share
    if tonal:
        on_progress(0.83, "Removing notes that leaked from other stems")
        for s, n in clean(raw, Energy(mono)).items():
            result[s] = n
    if live["drums"]:
        on_progress(0.88, "Writing the drums")
        result["drums"] = drums(stems[STEMS.index("drums")], device)
    return {s: [[round(float(a), 4), round(float(b), 4), int(p), int(v)] for a, b, p, v in n] for s, n in result.items()}
