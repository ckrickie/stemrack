"""Tempo, key, chords, parts and loudness of a separated song, as plain JSON for the app."""

from __future__ import annotations

import logging

from pathlib import Path

import numpy as np

from . import SR, STEMS, grid as G, sections as S, tonality as K
from .notemaps import FPS, RATE, note_maps

log = logging.getLogger("stemrack")
MELODIC = tuple(s for s in STEMS if s != "drums")


def to_rate(x: np.ndarray, rate: int) -> np.ndarray:
    """(n, 2) at 44.1 kHz -> mono float32 at rate."""
    import soxr

    return soxr.resample(np.asarray(x).mean(1, dtype=np.float32), SR, rate, quality="HQ").astype(np.float32)


# ---------------------------------------------------------------- loudness (ITU-R BS.1770)
def loudness(x: np.ndarray) -> float:
    """Integrated loudness in LUFS."""
    from scipy.signal import lfilter

    def shelf():
        g, q, f = 3.999843853973347, 0.7071752369554196, 1681.974450955533
        k, vh = np.tan(np.pi * f / SR), 10 ** (g / 20)
        vb, a0 = vh ** 0.4996667741545416, 1 + k / q + k * k
        return [(vh + vb * k / q + k * k) / a0, 2 * (k * k - vh) / a0, (vh - vb * k / q + k * k) / a0], [1, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0]

    def highpass():
        q, f = 0.5003270373238773, 38.13547087602444
        k = np.tan(np.pi * f / SR)
        a0 = 1 + k / q + k * k
        return [1, -2, 1], [1, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0]

    y = lfilter(*highpass(), lfilter(*shelf(), np.asarray(x), axis=0), axis=0)
    step = SR // 10
    n = len(y) // step
    if n < 4:
        return -70.0
    e = (y[:n * step] ** 2).reshape(n, step, -1).mean(1).sum(1)
    z = np.convolve(e, np.ones(4) / 4, "valid")
    lk = -0.691 + 10 * np.log10(np.maximum(z, 1e-12))
    on = z[lk > -70]
    if not len(on):
        return -70.0
    on = z[lk > max(-70, -0.691 + 10 * np.log10(on.mean()) - 10)]
    return float(-0.691 + 10 * np.log10(on.mean()))


# ---------------------------------------------------------------- beats
# The authors' own server first, then two exact copies. The code and the weights are MIT, (c) Institute of Computational Perception,
# JKU Linz.
BEAT_SIZE, BEAT_SHA256 = 81058141, "8c328b45f59d8dd3dff219253ff6a8d6482be57d0133a29140e2febbf8eb8331"
BEAT_URLS = ["https://cloud.cp.jku.at/public.php/dav/files/7ik4RrBKTS273gp/final0.ckpt",
             "https://huggingface.co/teamup-tech/Beat-This-weights/resolve/4afbe376535aaab71b76ae2ca2d7c16b08877321/final0.ckpt",
             "https://huggingface.co/Audante/beat-this-final0/resolve/5aabbf7a134a5db080d2a07050ca7f4d2b49dbfa/beat_this-final0.ckpt"]


def beat_model(on_progress=None) -> str:
    """The file with the beat tracker, downloaded the first time. on_progress is a function that makes the function for the progress,
    so that nothing is said about a download when there is none."""
    import torch

    from .net import fetch

    path = Path(torch.hub.get_dir()) / "checkpoints" / "beat_this-final0.ckpt"
    if not path.exists() or path.stat().st_size != BEAT_SIZE:
        fetch(BEAT_URLS, path, BEAT_SHA256, on_progress() if on_progress else lambda p: None)
    return str(path)


def beat_logits(mono22k: np.ndarray, device: str) -> tuple[np.ndarray, np.ndarray]:
    from beat_this.inference import Audio2Frames

    b, d = Audio2Frames(beat_model(), device)(mono22k, RATE)
    return b.float().cpu().numpy(), d.float().cpu().numpy()


def kick_envelope(drums: np.ndarray) -> np.ndarray:
    """Rise of energy below 150 Hz, 100 values per second."""
    from scipy.signal import butter, sosfilt

    x = np.asarray(drums).mean(1)
    y = sosfilt(butter(4, 150, fs=SR, output="sos"), x)
    h = SR // 100
    n = len(y) // h
    e = np.log1p(200 * np.sqrt((y[:n * h].reshape(n, h) ** 2).mean(1)))
    return np.maximum(np.diff(e, prepend=e[:1]), 0)


def is_double_time(g: G.Grid, kick: np.ndarray) -> bool:
    """Counted 100 but the kick hits 200 times a minute (Frenchcore, hardstyle, uptempo): then it is 200."""
    if g.bpm >= 118:
        return False
    at = lambda t: np.array([kick[max(0, int(x * 100) - 3):int(x * 100) + 4].max(initial=0) for x in t])
    on, off = at(g.beats[:-1]), at((g.beats[1:] + g.beats[:-1]) / 2)
    top = np.percentile(kick, 99)
    playing = on > 0.35 * top
    return bool(playing.sum() >= 32 and np.mean(off[playing] > 0.55 * on[playing]) > 0.75)


# ---------------------------------------------------------------- everything
def analyse(mix: np.ndarray, stems: np.ndarray, rms: np.ndarray, device: str, on_progress=lambda p, m="": None) -> dict:
    """mix (n, 2), stems (6, n, 2), rms (6, bins of 10 ms)."""
    seconds = len(mix) / SR
    on_progress(0.02, "Finding the beat")
    g = G.build(*beat_logits(to_rate(mix, RATE), device), seconds)
    if g is not None and is_double_time(g, kick_envelope(stems[STEMS.index("drums")])):
        g = G.scale(g, 2)
    maps, more = {}, None
    alone = rms[[STEMS.index("guitar"), STEMS.index("piano")]].max() > 0             # or are they inside "other"?
    for i, s in enumerate(MELODIC):
        on_progress(0.35 + 0.11 * i, f"Listening to the {s}")
        maps[s] = note_maps(to_rate(stems[STEMS.index(s)], RATE)).note
    on_progress(0.92, "Reading key and parts")
    if not alone:
        more = texture({s: to_rate(stems[STEMS.index(s)], RATE) for s in S.STRUCK}, bar_edges(g, seconds)[0])
    base = {"seconds": seconds, "lufs": round(loudness(mix), 1)}
    return {**base, **describe(g, maps, rms, seconds, more)}


def _spectra(x: np.ndarray, size: int, hop: int):
    """Magnitudes (frames, bins) of a mono signal, a few thousand frames at a time."""
    w = np.hanning(size + 1)[:-1].astype(np.float32)
    x = np.pad(x, (0, max(0, size - len(x))))
    view = np.lib.stride_tricks.sliding_window_view(x, size)[::hop]
    for i in range(0, len(view), 4096):
        yield (np.abs(np.fft.rfft(view[i:i + 4096] * w)) / w.sum()).astype(np.float32)


def texture(mono: dict, edges: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """mono: name -> signal at RATE. Per bar: the power of "other" in six frequency bands, and how much every one of them strikes."""
    def per_bar(v: np.ndarray, first: float, step: float) -> np.ndarray:
        at = np.clip(np.searchsorted(first + step * np.arange(len(v)), edges), 0, len(v) - 1)
        return np.stack([v[a:max(b, a + 1)].mean(0) for a, b in zip(at, at[1:])])

    size, hop = 2048, 512
    borders = np.round(np.array([60, 250, 500, 1000, 2000, 4000, RATE / 2]) * size / RATE).astype(int)
    power = np.concatenate([np.stack([(m[:, a:b] ** 2).sum(1) for a, b in zip(borders, borders[1:])], 1) for m in _spectra(mono["other"], size, hop)])
    struck = []
    for x in mono.values():
        rise, last = [], None
        for m in _spectra(x, 1024, 256):
            m = np.log1p(200 * m)
            rise.append(np.maximum(np.diff(m, axis=0, prepend=m[:1] if last is None else last), 0).mean(1))
            last = m[-1:]
        struck.append(per_bar(np.concatenate(rise), 512 / RATE, 256 / RATE))
    return per_bar(power, size / 2 / RATE, hop / RATE), np.stack(struck, 1)


def bar_edges(g: G.Grid | None, seconds: float) -> tuple[np.ndarray, int]:
    """Bar borders from 0 to the end, and how many of them come before bar 1 (0 or 1, an upbeat)."""
    if g is None:
        n = max(2, int(round(seconds / 2)))
        return np.linspace(0, seconds, n + 1), 0
    d = g.downs
    bar = g.meter * 60 / g.bpm
    pickup = int(d[0] > 0.12 * bar)
    d = d[d < seconds - 0.12 * bar]
    e = np.concatenate([[0.0], d if pickup else d[1:], [seconds]])
    return e, pickup


def describe(g: G.Grid | None, maps: dict, rms: np.ndarray, seconds: float, more: tuple | None = None) -> dict:
    """Grid + pitch maps + stem levels (+ texture()) -> tempo, key, chords and parts."""
    edges, pickup = bar_edges(g, seconds)
    frames = len(next(iter(maps.values())))
    level = {s: _frame_level(rms[STEMS.index(s)], frames) for s in MELODIC}
    top = max(float(np.percentile(v, 95)) for v in level.values()) or 1e-6
    w = {s: np.sqrt(np.clip(level[s] / top, 0, 1)) for s in MELODIC}
    act = sum(maps[s] * (w[s] * (0.7 if s == "vocals" else 1.0))[:, None] for s in MELODIC)
    loud = sum(w.values())[:, None]

    fe = np.round(edges * FPS)
    chroma = K.fold(K.spans(act, fe))
    much = K.spans(loud, fe)[:, 0]
    much = np.clip(much / max(np.percentile(much, 90), 1e-6), 0, 1)
    half = np.unique(np.concatenate([edges, (edges[1:] + edges[:-1]) / 2])) if g is not None and g.meter == 4 else edges
    he = np.round(half * FPS)
    hc, hl = K.fold(K.spans(act, he)), K.spans(loud, he)[:, 0]
    hb = K.fold(K.spans(maps["bass"][:, :40] * w["bass"][:, None], he))
    bar_of = np.clip(np.searchsorted(edges, (half[1:] + half[:-1]) / 2, side="right") - 1, 0, len(edges) - 2)
    votes = K.chord_votes(K.chord_path(hc, hb, hl, None), bar_of, len(edges) - 1)
    keys, evidence = K.key_path(chroma, much, votes)
    hk = keys[bar_of]
    cp = K.chord_path(hc, hb, hl, hk)                    # once more, now that the key can break ties
    chords = []
    for i, c in enumerate(cp):
        name = K.chord_name(c, int(hk[i])) if c >= 0 else ""
        if chords and chords[-1]["name"] == name:
            chords[-1]["end"] = float(half[i + 1])
        else:
            chords.append({"start": float(half[i]), "end": float(half[i + 1]), "name": name})

    levels = S.bar_levels(rms, edges * 100)
    plays = S.arrangement(levels, None if more is None else S.texture(*more, levels))
    feat = S.features(plays, chroma, keys)
    cuts = [c + pickup for c in S.boundaries(feat[pickup:])]
    cuts[0] = 0
    groups = S._groups(plays, cuts, chroma)
    names = S.name_parts(levels, cuts, groups, g.bpm if g is not None else None)
    whole = evidence.sum(0)
    parts = []
    for i, (a, b) in enumerate(zip(cuts, cuts[1:])):
        k = np.bincount(keys[a:b], weights=much[a:b] + 1e-3, minlength=24)
        k = int(np.argmax(k))
        parts.append({"name": names[i], "group": groups[i], "start": float(edges[a]), "end": float(edges[b]), **key_info(k, evidence[a:b].sum(0)),
                      "levels": {s: round(float(10 * np.log10(np.mean(10 ** (levels[a:b, j] / 10)))), 1) for j, s in enumerate(STEMS)},
                      "lufs": None})
    main = np.bincount(keys, weights=much + 1e-3, minlength=24)
    out = {"key": key_info(int(np.argmax(main)), whole), "chords": chords, "parts": parts,
           "grid": None if g is None else grid_json(g)}
    return retime(out)


def _frame_level(row: np.ndarray, frames: int) -> np.ndarray:
    t = np.minimum((np.arange(frames) / FPS * 100).astype(int), len(row) - 1)
    return np.convolve(row, np.ones(5) / 5, "same")[t]


def key_info(k: int, evidence: np.ndarray) -> dict:
    """Key name, Camelot code, the runner-up and how clear the call was (0..1)."""
    order = [int(i) for i in np.argsort(-evidence) if int(i) != k]
    e = evidence - evidence.mean()
    margin = (e[k] - e[order[0]]) / max(np.abs(e).max(), 1e-9)
    return {"key": K.key_name(k), "camelot": K.camelot(k), "second": K.key_name(order[0]), "clarity": round(float(np.clip(0.5 + 1.5 * margin, 0, 1)), 2)}


def grid_json(g: G.Grid) -> dict:
    return {"beats": [round(float(t), 4) for t in g.beats], "place": [int(p) for p in g.place], "meter": g.meter, "bpm": round(g.bpm, 3),
            "steady": g.steady, "pieces": [{"start": round(p["start"], 3), "end": round(p["end"], 3), "bpm": round(p["bpm"], 3)} for p in g.pieces]}


def grid_from_json(d: dict) -> G.Grid:
    return G.Grid(np.array(d["beats"]), np.array(d["place"]), d["meter"], d["bpm"], d["steady"], d["pieces"])


def retime(info: dict) -> dict:
    """Fill in what follows from the grid: tempo and bar count of every part."""
    g = info.get("grid")
    for p in info["parts"]:
        if not g:
            p["bpm"], p["bars"], p["bar"] = None, None, None
            continue
        mid = [q for q in g["pieces"] if q["start"] < p["end"] - 0.5 and q["end"] > p["start"] + 0.5] or g["pieces"][-1:]
        share = [min(q["end"], p["end"]) - max(q["start"], p["start"]) for q in mid]
        p["bpm"] = round(mid[int(np.argmax(share))]["bpm"], 2)
        beats, place = np.array(g["beats"]), np.array(g["place"])
        downs = beats[place == 0]
        p["bars"] = int(((downs >= p["start"] - 0.05) & (downs < p["end"] - 0.05)).sum())
        p["bar"] = int((downs < p["start"] + 0.05).sum()) or 1
    return info


def rescale(info: dict, factor: float) -> dict:
    """The user pressed x2 or /2 on the tempo."""
    if not info.get("grid"):
        return info
    out = {**info, "grid": grid_json(G.scale(grid_from_json(info["grid"]), factor)), "parts": [dict(p) for p in info["parts"]]}
    return retime(out)
