"""From beat probabilities to a bar grid: steady tempo pieces, downbeats, metre.

A detected beat is only good to about 10 ms and some are missing. Fitting straight lines through (beat number, time) gives the
tempo to a few thousandths of a BPM and fills the gaps, which is what a DAW grid needs.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

FPS = 50                  # beat network frames per second
LATENCY = 0.005           # it marks beats this much late, measured on songs with a known grid
TOLERANCE = 0.035         # a beat this close to the grid counts as on it
PATIENCE = 45.0           # seconds a grid may go unheard (a break) before its tempo is given up


@dataclass
class Grid:
    beats: np.ndarray                         # seconds
    place: np.ndarray                         # beat number inside its bar, 0 = downbeat
    meter: int
    bpm: float                                # main tempo
    steady: bool                              # one tempo from start to end
    pieces: list = field(default_factory=list)  # [{"start", "end", "bpm"}]

    @property
    def downs(self) -> np.ndarray:
        return self.beats[self.place == 0]


def peaks(logits: np.ndarray, reach: int = 3) -> np.ndarray:
    """Local maxima with probability over one half, in seconds, placed between frames by a parabola."""
    x = np.asarray(logits, np.float64)
    if len(x) < 2 * reach + 1:
        return np.zeros(0)
    pad = np.pad(x, reach, constant_values=-1e9)
    top = np.max(np.lib.stride_tricks.sliding_window_view(pad, 2 * reach + 1), axis=1)
    i = np.nonzero((x == top) & (x > 0))[0]
    if len(i):
        i = i[np.concatenate([[True], np.diff(i) > 1])]
    i = i[(i > 0) & (i < len(x) - 1)]
    a, b, c = x[i - 1], x[i], x[i + 1]
    return (i + np.clip(0.5 * (a - c) / np.minimum(a - 2 * b + c, -1e-9), -0.5, 0.5)) / FPS - LATENCY


def number_beats(b: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Give every detected beat its number, counting the missed ones. Drops strays that sit between beats."""
    d = np.diff(b)
    p0 = float(np.median(d))
    near = d[np.abs(d - p0) < 0.2 * p0]
    p0 = float(near.mean()) if len(near) else p0
    keep, num = [0], [0.0]
    for i in range(1, len(b)):
        lo, hi = max(0, i - 9), min(len(d), i + 8)
        local = float(np.median(d[lo:hi]))
        gap = b[i] - b[keep[-1]]
        r = gap / p0
        if abs(r - round(r)) > 0.15 or round(r) == 0:       # not a multiple of the main beat: trust the neighbourhood
            r = gap / local
            if round(r) == 0 or (r < 0.75 and i + 1 < len(b)):
                continue
        num.append(num[-1] + round(r))
        keep.append(i)
    return b[keep], np.array(num)


def fit_pieces(num: np.ndarray, b: np.ndarray, penalty: float = 0.03, shortest: int = 12) -> list[tuple[int, int, float, float]]:
    """Fewest straight lines through (num, b): [(first, last + 1, time of beat 0, seconds per beat)], by dynamic programming."""
    n = len(b)
    k0, b0 = num.mean(), b.mean()
    k, t = num - k0, b - b0
    S = [np.concatenate([[0], np.cumsum(v)]) for v in (k, t, k * k, k * t, t * t)]

    def line(i, j):
        m = j - i
        sk, st, skk, skt, stt = (s[j] - s[i] for s in S)
        vk, c, vt = skk - sk * sk / m, skt - sk * st / m, stt - st * st / m
        vk = np.maximum(vk, 1e-12)
        return np.maximum(vt - c * c / vk, 0), c / vk, sk, st, m

    if n < 2 * shortest:
        cuts = [(0, n)]
    else:
        best, prev = np.full(n + 1, np.inf), np.zeros(n + 1, int)
        best[0] = 0
        for j in range(shortest, n + 1):
            i = np.arange(0, j - shortest + 1)
            i = i[np.isfinite(best[i])]
            c = best[i] + line(i, j)[0] + penalty
            q = int(np.argmin(c))
            best[j], prev[j] = c[q], i[q]
        cuts, j = [], n
        while j > 0:
            cuts.append((int(prev[j]), j))
            j = int(prev[j])
        cuts.reverse()
    out = []
    for i, j in cuts:
        _, slope, sk, st, m = line(i, j)
        out.append((i, j, float(st / m - slope * sk / m + b0 - slope * k0), float(slope)))
    return out


def _line(b: np.ndarray, a: float, s: float) -> tuple[float, float]:
    """Least squares through the beats that lie on the grid a + s*k already (35 ms), twice."""
    for _ in range(2):
        k = np.round((b - a) / s)
        ok = np.abs(b - a - k * s) < TOLERANCE
        if ok.sum() < 6 or np.ptp(k[ok]) < 4:
            break
        s, a = (float(v) for v in np.polyfit(k[ok], b[ok], 1))
    return a, s


def _hits(b: np.ndarray, a: float, s: float, lo: float, hi: float) -> tuple[int, int]:
    """How many grid beats in [lo, hi) were heard, out of how many."""
    k = np.arange(np.ceil((lo - a) / s), np.ceil((hi - a) / s))
    if not len(k) or not len(b):
        return 0, len(k)
    g = a + s * k
    i = np.clip(np.searchsorted(b, g), 1, len(b) - 1) if len(b) > 1 else np.zeros(len(g), int)
    near = np.minimum(np.abs(b[i] - g), np.abs(b[i - 1] - g)) if len(b) > 1 else np.abs(b[0] - g)
    return int((near < TOLERANCE).sum()), len(k)


def _cover(b: np.ndarray, lo: float, hi: float, least: int = 12) -> list[tuple[float, float, float, float]]:
    """Tempo pieces [(start, end, time of a beat, seconds per beat)] inside [lo, hi).

    Takes the longest steady stretch and follows its grid outwards through breaks and miscounted passages for as long as
    beats keep landing on it. Only what is left on either side, if it has a clear tempo of its own, becomes another piece.
    So a song made to a click stays one piece however confused the beat tracker gets in the quiet part."""
    b = b[(b >= lo) & (b < hi)]
    if len(b) < least:
        return []
    t, num = number_beats(b)
    if len(t) < least:
        return []
    options = []
    for i, j, a, s in fit_pieces(num, t):
        off = np.abs(t[i:j] - a - s * num[i:j])
        if j - i >= least and np.median(off) < 0.015:
            options.append((j - i, float(t[i]), float(t[j - 1]), a, s))
    if not options:
        return []
    _, first, last, a, s = max(options)
    inside = lambda: b[(b >= first - 0.05) & (b <= last + 0.05)]
    a, s = _line(inside(), a, s)
    for way in (1, -1):
        edge, lost = (last if way > 0 else first), 0.0
        while lo < edge < hi and lost < PATIENCE:
            nxt = edge + way * 8 * s
            u, v = max(lo, min(edge, nxt)), min(hi, max(edge, nxt))
            got, of = _hits(b, a, s, u, v)
            if of >= 4 and got / of >= 0.5:
                first, last = min(first, u), max(last, v)
                a, s = _line(inside(), a, s)
                lost = 0.0
            else:
                lost += 8 * s
            edge = nxt
    return [*_cover(b, lo, first - s / 2, 28), (first, last, a, s), *_cover(b, last + s / 2, hi, 28)]


def snap_bpm(bpm: float, seconds: float) -> float:
    """173.99 -> 174 when that moves the ends of the piece by no more than 12 ms. Producers type round numbers."""
    for digits, drift in ((0, 0.024), (1, 0.006)):
        r = round(bpm, digits)
        if r and abs(bpm - r) / r * seconds < drift:
            return float(r)
    return float(bpm)


def _downbeats(times: np.ndarray, logits: np.ndarray, meter: int) -> tuple[float, np.ndarray]:
    """Most likely bar position of every beat. A bar cut short (the odd 2/4) is allowed at a price."""
    f = np.round((times + LATENCY) * FPS).astype(int)
    pad = np.pad(np.asarray(logits, np.float64), 3, constant_values=-8.0)
    near = np.lib.stride_tricks.sliding_window_view(pad, 7).max(1)
    d = np.where((f >= 0) & (f < len(near)), near[np.clip(f, 0, len(near) - 1)], 0.0)
    d = np.clip(d, -5, 5)
    yes, no = -np.logaddexp(0, -d), -np.logaddexp(0, d)
    n = len(times)
    cost, back = np.full((n, meter), -1e18), np.zeros((n, meter), int)
    emit = np.repeat(no[:, None], meter, 1)
    emit[:, 0] = yes
    cost[0] = emit[0]
    for i in range(1, n):
        prev = cost[i - 1]
        cost[i, 1:] = prev[:-1] + emit[i, 1:]
        back[i, 1:] = np.arange(meter - 1)
        jump = prev - 9.0
        jump[-1] = prev[-1]
        q = int(np.argmax(jump))
        cost[i, 0], back[i, 0] = jump[q] + emit[i, 0], q
    p = np.zeros(n, int)
    p[-1] = int(np.argmax(cost[-1]))
    for i in range(n - 1, 0, -1):
        p[i - 1] = back[i, p[i]]
    return float(cost[-1].max()) / n, p


def build(beat_logits: np.ndarray, down_logits: np.ndarray, seconds: float) -> Grid | None:
    """The bar grid of a song, or None when it has no beat to speak of."""
    raw = peaks(beat_logits)
    raw = raw[(raw > -0.02) & (raw < seconds)]
    if len(raw) < 8:
        return None
    lines = _cover(raw, -0.05, seconds)
    if not lines:                                        # no steady stretch at all: follow the beats one by one
        b, num = number_beats(raw)
        lines = [(float(b[i]), float(b[j - 1]), at, s) for i, j, at, s in fit_pieces(num, b, 0.004)] if len(b) >= 8 else []
        if not lines:
            return None
    times, pieces = [], []
    for q, (first, last, a, s) in enumerate(lines):
        k0 = np.ceil((-0.02 - a) / s) if q == 0 else np.round((first - a) / s)
        if q:
            while a + s * k0 < times[-1] + 0.6 * s:      # never two beats on top of each other at the seam
                k0 += 1
        stop = seconds if q == len(lines) - 1 else last
        t = a + s * np.arange(k0, np.floor((stop - a) / s + 1e-6) + 1)
        if not len(t):
            continue
        if q:                                            # beats nobody heard between two pieces
            gap = t[0] - times[-1]
            missing = int(round(gap / ((s + 60 / pieces[-1]["bpm"]) / 2))) - 1
            if missing > 0:
                times.extend(times[-1] + gap * np.arange(1, missing + 1) / (missing + 1))
            pieces[-1]["end"] = float(t[0])
        times.extend(t)
        pieces.append({"start": float(t[0]) if q else 0.0, "end": seconds, "bpm": 60.0 / s})
    times = np.array(times)
    times = times[times < seconds]
    for p in pieces:
        p["bpm"] = snap_bpm(p["bpm"], p["end"] - p["start"])
    if len(pieces) == 1:                                 # lay the whole grid with the rounded tempo, centred on the beats heard
        step = 60.0 / pieces[0]["bpm"]
        off = raw - lines[0][2]
        off = off - np.round(off / lines[0][3]) * lines[0][3]
        ok = np.abs(off) < TOLERANCE
        k = np.round((raw - lines[0][2]) / lines[0][3])[ok]
        at = float(np.median(raw[ok] - step * k))
        times = at + step * np.arange(np.ceil((-0.02 - at) / step), np.floor((seconds - at) / step) + 1)
        times = times[times < seconds]
    span = {}
    for p in pieces:
        key = round(p["bpm"], 1)
        span[key] = span.get(key, 0) + p["end"] - p["start"]
    main = max(span, key=span.get)
    bpm = next(p["bpm"] for p in pieces if round(p["bpm"], 1) == main)
    prior = {4: 0.0, 3: -0.03, 2: -0.06, 5: -0.08, 7: -0.08}
    tried = {m: _downbeats(times, down_logits, m) for m in prior}
    meter = max(prior, key=lambda m: tried[m][0] + prior[m])
    return Grid(times, tried[meter][1], meter, bpm, len(pieces) == 1, pieces)


def scale(g: Grid, factor: float) -> Grid:
    """The same song counted twice as fast (2) or half as fast (0.5)."""
    if factor == 2:
        mids = (g.beats[1:] + g.beats[:-1]) / 2
        beats = np.empty(2 * len(g.beats) - 1)
        beats[::2], beats[1::2] = g.beats, mids
        # one bar becomes two, so bar lines stay where the ear puts them
        place = np.empty(len(beats), int)
        place[::2], place[1::2] = (2 * g.place) % g.meter, (2 * g.place[:-1] + 1) % g.meter
    elif factor == 0.5:
        first = int(np.argmax(g.place == 0)) % 2
        beats = g.beats[first::2]
        bar = np.cumsum(g.place == 0)[first::2]
        place = (g.place[first::2] // 2 + (bar - bar[0]) % 2 * (g.meter // 2)) % g.meter
    else:
        return g
    pieces = [{**p, "bpm": p["bpm"] * factor} for p in g.pieces]
    return Grid(beats, place, g.meter, g.bpm * factor, g.steady, pieces)
