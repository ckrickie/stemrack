"""When is every word sung? The vocal stem goes through a network that hears speech sounds (wav2vec2, 50 times a second), and the lyrics are laid over what it
heard along the most likely path. What the transcription understood is used as fixed points, so a chorus cannot slip onto another one.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from . import sounds

RATE = 16000
STEP = 320                                               # samples per frame of the network, 20 ms
LEAD = 0.01                                              # the network reacts this much after a sound begins. Median over songs with known timing: words come up 0.02 s early


class Ear:
    """The sound network. forward(audio) gives log-probabilities (frames, sounds)."""

    def __init__(self, model: Path, vocab: Path, threads: int = 0):
        import onnxruntime as ort

        o = ort.SessionOptions()
        o.intra_op_num_threads = threads
        o.log_severity_level = 3
        self.net = ort.InferenceSession(str(model), o, providers=["CPUExecutionProvider"])
        self.name = self.net.get_inputs()[0].name
        self.learn(json.loads(vocab.read_text(encoding="utf-8")))

    def learn(self, vocab: dict[str, int]) -> None:
        self.vocab = vocab
        self.rough = np.arange(max(vocab.values()) + 1)      # sounds without telling the vowels apart
        self.rough[[i for p, i in vocab.items() if p[0] in "aɑʌɐæäəɜɚɪiᵻɨyɛeœøɔoɒʊuʉɯ"]] = -1

    def __call__(self, x: np.ndarray, on_progress=lambda p: None, window: int = 30, around: int = 2) -> np.ndarray:
        """A song in overlapping windows: only the middle of each counts."""
        out, n, w, c = [], len(x), window * RATE, around * RATE
        for a in range(0, n, w):
            lo, hi = max(0, a - c), min(n, a + w + c)
            p = x[lo:hi]
            if len(p) < RATE:
                p = np.pad(p, (0, RATE - len(p)))
            y = self.net.run(None, {self.name: ((p - p.mean()) / (p.std() + 1e-5))[None].astype(np.float32)})[0]
            s = (a - lo) // STEP
            out.append(y[s:s + (min(n, a + w) - a) // STEP])
            on_progress(min(1.0, (a + w) / n))
        return np.concatenate(out)

    def ids(self, ph: list[str]) -> list[int]:
        return [self.vocab[p] for p in ph if p in self.vocab]


# Sounds that are taken for each other, above all when they are sung.
_ALIKE = ["a aː ɑ ɑː ʌ ɐ æ ä", "ə ɐ ʌ ɜ ɚ", "ɪ i iː ᵻ ɨ y", "i iː ɪ j", "ɛ e eː ɛː æ œ", "e eː ɛ eɪ", "ɔ ɔː o oː ɑː ɒ ʌ", "o oː ɔ oʊ", "ʊ u uː ɯ ʉ", "u uː ʊ ɯ", "ɯ u uː ʊ ɨ", "ɚ ɜː ɜ ɹ ə", "oʊ o oː ɔ əʊ ʊ", "eɪ e eː ɛ ɪ", "aɪ a ɑ ɪ", "aʊ a ɑ ʊ", "ɔɪ ɔ oɪ",
          "ɹ r ɾ ʁ", "ɾ r l ɹ d", "ʁ r ɾ ɹ x", "r ɾ ʁ ɹ", "t d ɾ ts", "d t ɾ", "s z", "z s", "ʃ s ɕ ʒ tʃ", "ɕ ʃ s", "ʒ ʃ dʒ", "tʃ ʃ t tɕ", "tɕ tʃ t ʃ", "dʒ ʒ d dʑ", "dʑ dʒ z ʒ", "θ t s f", "ð d θ z", "v f b", "f v h", "β b v", "b p v", "p b", "k ɡ", "ɡ k", "m n", "n m ŋ", "ŋ n ɡ", "h x ç", "x h ç ʁ", "ç h x ʃ", "w ʊ u v", "j i ɪ", "l ɫ əl ɹ"]


def soften(lp: np.ndarray, vocab: dict[str, int], price: float = 2.0) -> np.ndarray:
    """Every sound may also be heard as one of its neighbours, at a price."""
    out = lp.copy()
    for group in _ALIKE:
        a, *rest = (vocab.get(p, -1) for p in group.split())
        rest = [r for r in rest if r >= 0]
        if a >= 0 and rest:
            out[:, a] = np.maximum(lp[:, a], lp[:, rest].max(1) - price)
    return out


def path(lp: np.ndarray, tokens: np.ndarray, lo: np.ndarray | None = None, hi: np.ndarray | None = None, wild: float = -1.0, outside: float = -8.0, pause: float = 0.0):
    """Most likely way through the song (Viterbi over a CTC lattice). tokens: sound ids, -1 stands for anything that is not in the lyrics.
    lo and hi: the frames between which each token is expected. pause: price of a second of waiting inside a line.
    Returns first frame, last frame and mean score of every token."""
    T, S = len(lp), len(tokens)
    N = 2 * S + 1
    ids = np.zeros(N, int)
    ids[1::2] = tokens
    free = ids < 0
    ids = np.maximum(ids, 0)
    wait = np.zeros(N, np.float32)
    wait[2:-1:2][(tokens[:-1] >= 0) & (tokens[1:] >= 0)] = pause * STEP / RATE
    anything = np.maximum(lp[:, 1:].max(1), lp[:, 0]) + wild

    def row(t: int) -> np.ndarray:                       # one at a time: all of them would take gigabytes for a long song
        e = lp[t, ids] - wait
        e[free] = anything[t]
        if lo is not None:
            e[1::2][(t < lo) | (t > hi)] += outside
        return e

    skip = np.zeros(N, bool)                             # the pause between two different sounds can be left out
    skip[3::2] = (ids[3::2] != ids[1:-2:2]) | (free[3::2] != free[1:-2:2])
    best = np.full(N, -1e30, np.float32)
    best[:2] = row(0)[:2]
    back, score = np.zeros((T, N), np.int8), np.zeros(S)
    one, two = np.full(N, -1e30, np.float32), np.full(N, -1e30, np.float32)
    for t in range(1, T):
        one[1:] = best[:-1]
        two[2:] = np.where(skip[2:], best[:-2], -1e30)
        b = (one > best).astype(np.int8)
        m = np.maximum(best, one)
        k = two > m
        b[k] = 2
        back[t] = b
        best = np.where(k, two, m) + row(t)
    j = N - 1 if best[N - 1] >= best[N - 2] else N - 2
    first, last = np.full(S, -1), np.full(S, -1)
    for t in range(T - 1, -1, -1):
        if j % 2:
            k = j // 2
            first[k] = t
            last[k] = t if last[k] < 0 else last[k]
            score[k] += anything[t] if free[j] else lp[t, ids[j]] + (outside if lo is not None and not lo[k] <= t <= hi[k] else 0)
        j -= int(back[t, j])
    return first, last, score / np.maximum(1, last - first + 1)


def fit(lp: np.ndarray, ids: list[int]) -> float:
    """How well a text explains what the network hears, 1 for perfectly. Tells whether a voice was written down in the right language."""
    if not len(lp):
        return 0.0
    free = lp.max(1)
    peaks = lp.argmax(1)
    n = int(((peaks != 0) & (np.concatenate([[0], peaks[:-1]]) != peaks)).sum())      # sounds that are heard, whatever they are
    if n < 4 or len(ids) * 1.3 > len(lp):
        return 0.0
    first, last, _ = path(lp, np.array(ids if ids else [-1]))
    got = lp[:, 0].copy()
    for k, i in enumerate(ids):
        got[first[k]:last[k] + 1] = lp[first[k]:last[k] + 1, i]
    return float(1 - (free - got).sum() / (n * 7.0))


def match(a: list[int], b: list[int], gap: float = 0.6, miss: float = 0.9) -> np.ndarray:
    """Two sequences of sounds side by side: for each of a the place of the same sound in b, or -1."""
    n, m = len(a), len(b)
    out = np.full(n, -1)
    if not n or not m:
        return out
    bb, J = np.array(b), np.arange(m + 1) * gap
    d, how = np.zeros(m + 1), np.zeros((n + 1, m + 1), np.int8)
    for i, x in enumerate(a, 1):
        dg = np.empty(m + 1)
        dg[0] = -1e9
        dg[1:] = d[:-1] + np.where(bb == x, 1.0, -miss)
        up = d - gap
        c = np.maximum(dg, up)
        d = np.maximum.accumulate(c + J) - J
        how[i] = np.where(d > c + 1e-9, 2, np.where(dg >= up, 0, 1))
    i, j = n, int(np.argmax(d))
    while i > 0 and j > 0:
        if how[i, j] == 2:
            j -= 1
        elif how[i, j] == 0:
            if bb[j - 1] == a[i - 1]:
                out[i - 1] = j - 1
            i, j = i - 1, j - 1
        else:
            i -= 1
    return out


def runs(m: np.ndarray, least: int = 5) -> np.ndarray:
    """Only stretches of several sounds in a row count, single ones agree by chance."""
    ok, i = np.zeros(len(m), bool), 0
    while i < len(m):
        j = i
        while j + 1 < len(m) and m[j] >= 0 and m[j + 1] == m[j] + 1:
            j += 1
        if m[i] >= 0 and j - i + 1 >= least:
            ok[i:j + 1] = True
        i = j + 1
    return ok


def alone(a: np.ndarray, reach: int = 4, near: int = 14) -> np.ndarray:
    """False inside la la la and yeah yeah yeah: the same few sounds stand next to themselves there, so what was heard may be the repeat before or after."""
    n, need = len(a), 2 * reach + 1
    ok = np.ones(n, bool)
    for d in range(1, min(near, n - need) + 1):
        run = 0
        for i in range(n - d):                           # how long do the sounds agree with those d places further on
            run = run + 1 if a[i] == a[i + d] else 0
            if run >= need:
                ok[i - run + 1:i + d + 1] = False
    return ok


class Lyrics:
    """Lines of words with their sounds."""

    def __init__(self, lines: list[str], lang: str, ear: Ear):
        self.lines = [sounds.spell(x, lang) for x in lines]
        self.lines = [x for x in self.lines if any(ph for _, ph, _ in x)]
        self.words = [(i, k) for i, x in enumerate(self.lines) for k in range(len(x))]
        tok, own = [-1], [-1]                            # anything may be sung before, between and after the lines
        for w, (i, k) in enumerate(self.words):
            ids = ear.ids(self.lines[i][k][1])
            tok += ids
            own += [w] * len(ids)
            if k == len(self.lines[i]) - 1:
                tok.append(-1)
                own.append(-1)
        self.tokens, self.owner = np.array(tok), np.array(own)
        self.spoken = [int(t) for t in tok if t >= 0]
        self.rough = np.array([ear.rough[t] for t in self.spoken])


def heard_times(lp: np.ndarray, heard: list[tuple[float, float, str]], lang: str, ear: Ear) -> tuple[list[int], list[int]]:
    """The sounds of the transcription and the frame of each, piece by piece. Pieces are short, so nothing can go far wrong."""
    ids, at = [], []
    for a, b, text in heard:
        q = [p for _, ph, _ in sounds.spell(text, lang) for p in ear.ids(ph)]
        fa, fb = int(a * RATE / STEP), min(len(lp), int(b * RATE / STEP))
        if not q or fb - fa < 5:
            continue
        if len(q) * 1.3 < fb - fa:
            f = path(lp[fa:fb], np.array(q))[0]
        else:
            f = np.linspace(0, fb - fa - 1, len(q)).astype(int)
        ids += q
        at += [int(v) + fa for v in f]
    return ids, at


def agreement(ly: Lyrics, ids: list[int]) -> float:
    """How much of two texts is the same, 0 to 1, measured in sounds. Tells the right lyrics from those of another song."""
    if not ly.spoken or not ids:
        return 0.0
    return float(runs(match(ly.spoken, ids)).sum() / min(len(ly.spoken), len(ids)))


def fixed_points(ly: Lyrics, ids: list[int], at: list[int], frames: int, slack: float = 1.2) -> tuple[np.ndarray, np.ndarray]:
    """The stretch of the song in which each sound of the lyrics has to be, from what was heard."""
    n, s = len(ly.tokens), slack * RATE / STEP
    lo, hi = np.zeros(n), np.full(n, float(frames))
    real = np.where(ly.tokens >= 0)[0]
    m = match(ly.spoken, ids)
    ok = runs(m) & alone(ly.rough)
    if ok.any():
        an, t = real[ok], np.array(at)[m[ok]]
        pos = np.searchsorted(an, np.arange(n), "right")
        lo = np.where(pos > 0, t[np.maximum(pos - 1, 0)] - s, 0)
        hi = np.where(pos < len(an), t[np.minimum(pos, len(an) - 1)] + s, frames)
        lo[an], hi[an] = t - s, t + s
    return lo, hi


def narrow(ly: Lyrics, lo, hi, first: np.ndarray, starts: list[float | None], frames: int, slack: float = 1.5):
    """Lyrics that came with a time for every line: use it, after finding out by how much they are shifted against this recording."""
    one = {}
    for k, o in enumerate(ly.owner):
        if o >= 0:
            one.setdefault(ly.words[o][0], k)
    d = np.array([first[one[i]] * STEP / RATE - s for i, s in enumerate(starts) if s is not None and i in one])
    if len(d) < 4:
        return None
    shift = float(np.median(d))
    if np.median(np.abs(d - shift)) > 0.8:               # another recording, or another tempo
        return None
    s = slack * RATE / STEP
    lo, hi = lo.copy(), hi.copy()
    line_of = np.array([ly.words[o][0] if o >= 0 else -1 for o in ly.owner])
    for i, a in enumerate(starts):
        if a is None:
            continue
        z = next((q for q in starts[i + 1:] if q is not None), None)
        k = line_of == i
        lo[k] = np.maximum(lo[k], (a + shift) * RATE / STEP - s)
        hi[k] = np.minimum(hi[k], ((z + shift) * RATE / STEP if z is not None else frames) + s)
    bad = lo >= hi
    lo[bad], hi[bad] = 0, frames
    return lo, hi


def tighten(ly: Lyrics, lo, hi, first: np.ndarray, last: np.ndarray, frames: int, most: float = 4.0):
    """Nobody rests for seconds in the middle of a line (never more than 2.5 s in 3400 words with known times). Where a line is torn apart,
    a few of its words were taken for something else that is sung later or earlier: they have to stay near the rest. None if all is well."""
    far, found = most * RATE / STEP, False
    line = np.array([ly.words[o][0] if o >= 0 else -1 for o in ly.owner])
    lo, hi = (np.zeros(len(line)), np.full(len(line), float(frames))) if lo is None else (lo.copy(), hi.copy())
    for i in range(len(ly.lines)):
        k = np.where(line == i)[0]
        cuts = np.where(first[k][1:] - last[k][:-1] > far)[0] + 1 if len(k) else []
        if not len(cuts):
            continue
        found = True
        keep = max(np.split(k, cuts), key=len)
        before, after = k[k < keep[0]], k[k > keep[-1]]
        lo[before], hi[before] = first[keep[0]] - far, first[keep[0]]
        lo[after], hi[after] = last[keep[-1]], last[keep[-1]] + far
    return (lo, hi) if found else None


def loudness(x: np.ndarray) -> np.ndarray:
    """dB of the vocal stem, 100 times a second."""
    h = RATE // 100
    n = len(x) // h
    return 10 * np.log10(np.convolve((x[:n * h].reshape(n, h) ** 2).mean(1), np.ones(3) / 3, "same") + 1e-10)


def times(ly: Lyrics, first: np.ndarray, last: np.ndarray, score: np.ndarray, db: np.ndarray) -> list[tuple[float, float, float]]:
    """(start, end, score) of every word. Starts are pulled to where the voice sets in, ends to where it stops."""
    n = len(ly.words)
    s, e, q = np.full(n, np.nan), np.full(n, np.nan), np.full(n, -9.0)
    for w in range(n):
        k = np.where(ly.owner == w)[0]
        if len(k):
            s[w], e[w], q[w] = first[k[0]] * STEP / RATE - LEAD, (last[k[-1]] + 1) * STEP / RATE - LEAD, score[k].mean()
    have = np.where(~np.isnan(s))[0]
    if not len(have):
        return []
    idx = np.arange(n)
    s = np.interp(idx, have, s[have])                    # words without sounds, like a lone number sign, sit between their neighbours
    e = np.where(np.isnan(e), s, e)
    s = np.maximum(np.maximum.accumulate(s), 0)
    top = np.percentile(db, 95)
    out = []
    for w in range(n):
        a = int(s[w] * 100)
        before = e[w - 1] if w else 0
        if s[w] - before > 0.12:                         # after a breath: the first sound begins where the voice gets loud
            here = db[a:a + 12].max(initial=-90)
            k = a
            while k > max(0, int(before * 100) + 2, a - 20) and db[k - 1] > max(here - 14, top - 38):
                k -= 1
            s[w] = min(s[w], k / 100)
        nxt = s[w + 1] if w + 1 < n else len(db) / 100
        i, z = int(max(e[w], s[w] + 0.05) * 100), int(nxt * 100)
        loud = db[int(s[w] * 100):max(i, int(s[w] * 100) + 5)].max(initial=-90)
        quiet, end = 0, i
        while i < z and quiet < 9:                       # a held note lasts as long as the voice does
            quiet = quiet + 1 if db[min(i, len(db) - 1)] < max(loud - 20, top - 42) else 0
            end = i if quiet else i + 1
            i += 1
        out.append((float(s[w]), float(min(nxt, max(end / 100, s[w] + 0.08))), float(q[w])))
        e[w] = out[-1][1]
    return out


def align(ly: Lyrics, lp: np.ndarray, x: np.ndarray, ids: list[int], at: list[int], starts: list[float | None] | None = None):
    """[(start, end, score)] for every word of the lyrics, in seconds."""
    lo, hi = fixed_points(ly, ids, at, len(lp))
    got = path(lp, ly.tokens, lo, hi, pause=2.0)
    if starts:
        better = narrow(ly, lo, hi, got[0], starts, len(lp))
        if better:
            lo, hi = better
            got = path(lp, ly.tokens, lo, hi, pause=2.0)
    for _ in range(2):
        better = tighten(ly, lo, hi, got[0], got[1], len(lp))
        if not better:
            break
        lo, hi = better
        got = path(lp, ly.tokens, lo, hi, pause=2.0)
    return times(ly, *got, loudness(x))
