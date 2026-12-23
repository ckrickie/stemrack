"""Song parts. Finds where the arrangement changes and names the parts by what plays in them.

Works on bars, not seconds: a part starts on a bar line and parts of 4, 8 or 16 bars are preferred. What counts as a change is
mostly which stems play and how loud, which separated stems show far more clearly than the finished mix does.
"""

from __future__ import annotations

import numpy as np

from . import STEMS

STRUCK = ("drums", "bass", "other")


def bar_levels(rms: np.ndarray, edges: np.ndarray) -> np.ndarray:
    """rms (6, bins) and bar edges in bins -> level of every stem per bar in dB, 0 = loudest stem bar of the song."""
    e = np.clip(np.round(edges).astype(int), 0, rms.shape[1])
    c = np.concatenate([np.zeros((len(rms), 1)), np.cumsum(rms.astype(np.float64) ** 2, 1)], 1)
    p = (c[:, e[1:]] - c[:, e[:-1]]) / np.maximum(np.diff(e), 1)
    db = 10 * np.log10(np.maximum(p, 1e-12))
    return np.maximum(db - db.max(), -80).T


def _length_cost(n: int) -> float:
    if n % 8 == 0:
        return 0.0
    if n % 4 == 0:
        return 0.25
    return 0.8 if n % 2 == 0 else 1.2


def boundaries(feat: np.ndarray, shortest: int = 4, longest: int = 32, weight: float = 1.0) -> list[int]:
    """Bars where parts begin, plus the end. Dynamic programming: homogeneous parts, few of them, of musical length."""
    n = len(feat)
    if n < 2 * shortest:
        return [0, n]
    c1 = np.concatenate([np.zeros((1, feat.shape[1])), np.cumsum(feat, 0)])
    c2 = np.concatenate([[0], np.cumsum((feat ** 2).sum(1))])
    spread = lambda i, j: c2[j] - c2[i] - ((c1[j] - c1[i]) ** 2).sum(-1) / (j - i)
    price = weight * (0.022 * spread(0, n) + 0.35)
    best, prev = np.full(n + 1, np.inf), np.zeros(n + 1, int)
    best[0] = 0
    for j in range(2, n + 1):
        for i in range(max(0, j - longest), j - 1):
            size = j - i
            edge = i == 0 or j == n
            if size < shortest and not edge:
                continue
            c = best[i] + spread(i, j) + price * (1 + (0.3 if edge else 1.0) * _length_cost(size))
            if c < best[j]:
                best[j], prev[j] = c, i
    cuts, j = [n], n
    while j > 0:
        j = int(prev[j])
        cuts.append(j)
    return cuts[::-1]


def texture(bands: np.ndarray, struck: np.ndarray, levels: np.ndarray) -> np.ndarray:
    """What still tells the parts of a song apart when guitar and piano are inside "other", per bar: the frequency bands of "other"
    (power), and how much drums, bass and "other" strike compared with their usual. Twice as much counts like most of a stem coming in."""
    db = 10 * np.log10(np.maximum(bands, 1e-12))
    out = [0.5 * np.clip((db - np.percentile(db, 95, axis=0) + 30) / 30, 0, 1)]
    for row, stem in zip(struck.T, STRUCK):
        on = levels[:, STEMS.index(stem)] > -28
        usual = np.median(row[on]) if on.sum() > 3 else 1.0
        out.append((0.9 * np.where(on, np.clip(np.log2(np.maximum(row, 1e-9) / max(usual, 1e-9)), -1.5, 1.5), 0))[:, None])
    return np.concatenate(out, 1)


def arrangement(levels: np.ndarray, more: np.ndarray | None = None) -> np.ndarray:
    """Per bar: how much each stem plays (smooth on/off plus level), and what texture() adds."""
    on = 1 / (1 + np.exp(-(levels + 32) / 4))
    lvl = np.clip((levels + 40) / 40, 0, 1)
    f = np.concatenate([1.0 * on, 1.2 * lvl] + ([] if more is None else [more]), 1)
    return np.array([np.median(f[max(0, i - 1):i + 2], 0) for i in range(len(f))])       # ignore one-bar fills


def features(plays: np.ndarray, chroma: np.ndarray, keys: np.ndarray) -> np.ndarray:
    """Per bar: the arrangement, the slow harmony, and the key."""
    c = chroma / np.maximum(np.linalg.norm(chroma, axis=1, keepdims=True), 1e-9)
    slow = np.array([c[max(0, i - 3):i + 5].mean(0) for i in range(len(c))])
    key = np.zeros((len(keys), 24))
    key[np.arange(len(keys)), keys] = 0.45
    return np.concatenate([plays, 0.6 * slow, key], 1)


def _groups(plays: np.ndarray, cuts: list[int], chroma: np.ndarray, limit: float = 0.62) -> list[int]:
    """Parts that sound alike share a number (average linkage on arrangement and harmony)."""
    means = [np.median(plays[a:b], 0) for a, b in zip(cuts, cuts[1:])]
    harm = []
    for a, b in zip(cuts, cuts[1:]):
        v = np.maximum(chroma[a:b].sum(0), 0)
        harm.append(v / max(np.linalg.norm(v), 1e-9))
    n = len(means)
    d = np.array([[np.linalg.norm(means[i] - means[j]) + 1.5 * (1 - harm[i] @ harm[j]) for j in range(n)] for i in range(n)])
    sets = [[i] for i in range(n)]
    while len(sets) > 1:
        q = min(((np.mean([d[i, j] for i in a for j in b]), x, y) for x, a in enumerate(sets) for y, b in enumerate(sets) if x < y))
        if q[0] > limit:
            break
        sets[q[1]] += sets.pop(q[2])
    out = [0] * n
    for g, s in enumerate(sorted(sets, key=min)):
        for i in s:
            out[i] = g
    return out


def name_parts(levels: np.ndarray, cuts: list[int], groups: list[int], bpm: float | None = None) -> list[str]:
    """Plain names from what plays. Which part is the chorus is a guess: the loudest part with vocals that comes back."""
    v, dr = STEMS.index("vocals"), STEMS.index("drums")
    parts = list(zip(cuts, cuts[1:]))
    n = len(parts)
    power = lambda a, b: 10 * np.log10(np.mean((10 ** (levels[a:b] / 10)).sum(1)) + 1e-9)
    loud = np.array([power(a, b) for a, b in parts])
    sings = np.array([np.mean(levels[a:b, v] > -26) for a, b in parts])
    beats = np.array([np.mean(levels[a:b, dr] > -28) for a, b in parts])
    song_has_vocals = (levels[:, v] > -26).mean() > 0.2
    names = [""] * n
    if song_has_vocals:
        sung = [i for i in range(n) if sings[i] >= 0.4]
        by = {}
        for i in sung:
            by.setdefault(groups[i], []).append(i)
        score = {g: loud[m].mean() + (2.0 if len(m) > 1 else 0.0) + 1.0 * beats[m].mean() + (1.0 if min(m) > 1 else 0.0) for g, m in by.items()}
        chorus = max(score, key=score.get) if score else None
        first = min(by[chorus]) if chorus is not None else n
        for i in range(n):
            a, b = parts[i]
            if i in sung:
                if len(by) == 1:                         # one texture from start to end: nothing tells verse from chorus
                    names[i] = "Part"
                elif groups[i] == chorus:
                    names[i] = "Chorus"
                elif beats[i] < 0.35:
                    names[i] = "Vocal break" if i > first else "Verse"
                elif i + 1 < n and groups[i + 1] == chorus and b - a <= 8 and i > 0 and i - 1 in sung and groups[i - 1] not in (groups[i], chorus):
                    names[i] = "Pre-chorus"
                elif len(by[groups[i]]) == 1 and i > first + 1:
                    names[i] = "Bridge"
                else:
                    names[i] = "Verse"
            else:
                names[i] = "Instrumental" if beats[i] >= 0.35 else "Break"
    else:
        top = loud.max()
        for i in range(n):
            jump = i > 0 and loud[i] - loud[i - 1] > 4 and (bpm or 0) >= 120
            names[i] = "Break" if beats[i] < 0.35 else "Drop" if loud[i] > top - 3 and jump else "Main" if loud[i] > top - 6 else "Groove"
    if n > 1 and (sings[0] < 0.4 or not song_has_vocals):
        names[0] = "Intro"
    if n > 2 and (sings[-1] < 0.4 or not song_has_vocals) and (loud[-1] < loud.max() - 1.5 or parts[-1][1] - parts[-1][0] < 8):
        names[-1] = "Outro"
    total, seen = {}, {}
    for x in names:
        total[x] = total.get(x, 0) + 1
    out = []
    for x in names:
        seen[x] = seen.get(x, 0) + 1
        out.append(f"{x} {seen[x]}" if total[x] > 1 else x)
    return out
