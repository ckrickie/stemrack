"""Key per bar and chords per half bar, from pitch activity of the separated stems (no drums, so no noise in the chroma)."""

from __future__ import annotations

import numpy as np

NAMES = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")
MINOR_NAMES = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "G#", "A", "Bb", "B")
CAMELOT_MAJOR = (8, 3, 10, 5, 12, 7, 2, 9, 4, 11, 6, 1)       # C major = 8B, C# major = 3B, ...
CAMELOT_MINOR = (5, 12, 7, 2, 9, 4, 11, 6, 1, 8, 3, 10)       # C minor = 5A, ...

# Pitch-class weights per key: Sha'ath (KeyFinder), tuned on pop and dance music
_MAJOR = np.array([7.24, 3.50, 3.58, 2.85, 5.82, 4.56, 2.45, 6.99, 3.39, 4.56, 4.07, 4.46])
_MINOR = np.array([7.00, 3.14, 4.36, 5.40, 3.67, 4.09, 3.91, 6.20, 3.63, 2.87, 5.35, 3.83])


def _unit(v):
    v = v - v.mean()
    return v / np.linalg.norm(v)


PROFILES = np.stack([np.roll(_unit(_MAJOR), k) for k in range(12)] + [np.roll(_unit(_MINOR), k) for k in range(12)])


def key_name(k: int) -> str:
    return f"{NAMES[k]} major" if k < 12 else f"{MINOR_NAMES[k - 12]} minor"


def camelot(k: int) -> str:
    return f"{CAMELOT_MAJOR[k]}B" if k < 12 else f"{CAMELOT_MINOR[k - 12]}A"


def key_index(name: str) -> int:
    note, mode = name.split()
    return NAMES.index(note) if mode == "major" else 12 + MINOR_NAMES.index(note)


def spans(act: np.ndarray, edges: np.ndarray) -> np.ndarray:
    """Mean of act (frames, bins) over each [edges[i], edges[i+1])."""
    c = np.concatenate([np.zeros((1, act.shape[1])), np.cumsum(act, 0, dtype=np.float64)])
    e = np.clip(edges, 0, len(act)).astype(int)
    n = np.maximum(np.diff(e), 1)[:, None]
    return (c[e[1:]] - c[e[:-1]]) / n


def fold(pitch: np.ndarray, low: int = 21) -> np.ndarray:
    """(spans, 88) pitch activity -> (spans, 12) pitch classes."""
    out = np.zeros((len(pitch), 12))
    for p in range(pitch.shape[1]):
        out[:, (p + low) % 12] += pitch[:, p]
    return out


def key_scores(chroma: np.ndarray) -> np.ndarray:
    """(spans, 12) -> (spans, 24) correlation with every key's profile."""
    c = np.sqrt(np.maximum(chroma, 0))
    c = c - c.mean(1, keepdims=True)
    n = np.linalg.norm(c, axis=1, keepdims=True)
    return np.where(n > 1e-6, c / np.maximum(n, 1e-6), 0) @ PROFILES.T


# What a chord says about the key: (semitones above the tonic, shape) -> weight. The note profile alone confuses keys a fifth
# apart; E major before A minor is what makes a song A minor and not D minor.
_ROLE_MINOR = {(0, "m"): 1.0, (7, ""): 0.75, (5, "m"): 0.45, (8, ""): 0.4, (7, "m"): 0.35, (10, ""): 0.35, (3, ""): 0.3, (2, "dim"): 0.3, (5, ""): 0.15, (1, ""): 0.05}
_ROLE_MAJOR = {(0, ""): 1.0, (7, ""): 0.7, (5, ""): 0.6, (9, "m"): 0.35, (2, "m"): 0.35, (4, "m"): 0.25, (11, "dim"): 0.2, (10, ""): 0.1, (5, "m"): 0.05, (2, ""): 0.0, (4, ""): -0.05}


def chord_votes(path: np.ndarray, bars: np.ndarray, n: int) -> np.ndarray:
    """(n bars, 24) from a chord per span and the bar every span lies in."""
    out, seen = np.zeros((n, 24)), np.zeros((n, 1))
    for c, b in zip(path, bars):
        seen[b] += 1
        if c < 0:
            continue
        r, q = CHORDS[c]
        q = {"7": "", "maj7": "", "sus4": "", "m7": "m"}.get(q, q)
        for k in range(12):
            out[b, k] += _ROLE_MAJOR.get(((r - k) % 12, q), -0.4)
            out[b, 12 + k] += _ROLE_MINOR.get(((r - k) % 12, q), -0.4)
    return out / np.maximum(seen, 1)


def _soften(x: np.ndarray) -> np.ndarray:
    """Weighted mean over seven bars."""
    n, w = len(x), np.array([1, 2, 3, 4, 3, 2, 1.0])
    return np.array([(x[max(0, i - 3):i + 4] * w[max(0, 3 - i):7 - max(0, i + 4 - n), None]).sum(0) / w[max(0, 3 - i):7 - max(0, i + 4 - n)].sum() for i in range(n)])


def key_path(chroma: np.ndarray, level: np.ndarray, votes: np.ndarray | None = None, change: float = 3.0) -> tuple[np.ndarray, np.ndarray]:
    """Key of every bar. Holds a key until several bars argue against it. chroma (bars, 12), level (bars,) 0..1, votes from
    chord_votes. -> (key index per bar, evidence (bars, 24))"""
    n = len(chroma)
    ev = key_scores(_soften(chroma))
    if votes is not None:
        ev = ev + 0.2 * _soften(votes)
    ev = ev * level[:, None]
    cost, back = ev[0].copy(), np.zeros((n, 24), int)
    for i in range(1, n):
        q = int(np.argmax(cost))
        stay = cost >= cost[q] - change
        back[i] = np.where(stay, np.arange(24), q)
        cost = np.where(stay, cost, cost[q] - change) + ev[i]
    path = np.zeros(n, int)
    path[-1] = int(np.argmax(cost))
    for i in range(n - 1, 0, -1):
        path[i - 1] = back[i, path[i]]
    return path, ev


# ---------------------------------------------------------------- chords
_SHAPES = {"": (0, 4, 7), "m": (0, 3, 7), "7": (0, 4, 7, 10), "m7": (0, 3, 7, 10), "maj7": (0, 4, 7, 11), "sus4": (0, 5, 7), "dim": (0, 3, 6)}
CHORDS = [(r, q) for q in _SHAPES for r in range(12)]
_T = np.zeros((len(CHORDS), 12))
for _i, (_r, _q) in enumerate(CHORDS):
    for _x in _SHAPES[_q]:
        _T[_i, (_r + _x) % 12] = 1.0
_T = _T - _T.mean(1, keepdims=True)
_T /= np.linalg.norm(_T, axis=1, keepdims=True)
_BIAS = np.array([{"": 0.0, "m": 0.0, "7": -0.05, "m7": -0.05, "maj7": -0.06, "sus4": -0.16, "dim": -0.12}[q] for _, q in CHORDS])


def chord_name(i: int, key: int | None = None) -> str:
    r, q = CHORDS[i]
    flat = key is not None and (NAMES[key % 12] in ("F", "Bb", "Eb", "Ab") if key < 12 else MINOR_NAMES[key - 12] in ("D", "G", "C", "F", "Bb", "Eb"))
    sharp = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
    flats = ("C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B")
    return (flats if flat else sharp)[r] + q


def chord_path(chroma: np.ndarray, bass: np.ndarray, level: np.ndarray, keys: np.ndarray | None, change: float = 0.25) -> np.ndarray:
    """Most likely chord per span (-1 = none). The bass note votes for the root, chords inside the key get a small head start."""
    c = np.sqrt(np.maximum(chroma, 0))
    c = c - c.mean(1, keepdims=True)
    norm = np.linalg.norm(c, axis=1, keepdims=True)
    fit = np.where(norm > 1e-6, c / np.maximum(norm, 1e-6), 0) @ _T.T + _BIAS
    b = bass / np.maximum(bass.max(1, keepdims=True), 1e-6)
    roots = np.array([r for r, _ in CHORDS])
    fit += 0.22 * b[:, roots] * (bass.max(1, keepdims=True) > 0.02)
    scale = {0: (0, 2, 4, 5, 7, 9, 11), 1: (0, 2, 3, 5, 7, 8, 10, 11)}
    for i, k in enumerate(keys if keys is not None else ()):
        inside = {(k % 12 + s) % 12 for s in scale[int(k >= 12)]}
        fit[i] += [0.12 if all((r + x) % 12 in inside for x in _SHAPES[q]) else 0.0 for r, q in CHORDS]
    n = len(fit)
    cost, back = fit[0].copy(), np.zeros((n, fit.shape[1]), int)
    for i in range(1, n):
        q = int(np.argmax(cost))
        stay = cost >= cost[q] - change
        back[i] = np.where(stay, np.arange(fit.shape[1]), q)
        cost = np.where(stay, cost, cost[q] - change) + fit[i]
    path = np.zeros(n, int)
    path[-1] = int(np.argmax(cost))
    for i in range(n - 1, 0, -1):
        path[i - 1] = back[i, path[i]]
    path[level < 0.04] = -1
    return path
