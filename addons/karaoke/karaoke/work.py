"""The job behind the button: vocals in, timed lyrics out. Runs in Stemrack's worker process."""

from __future__ import annotations

import logging
import re
import threading
import time
from pathlib import Path

import numpy as np

log = logging.getLogger("stemrack")
RATE = 16000


def vocals(folder: Path) -> np.ndarray:
    import soundfile as sf
    import soxr

    x, sr = sf.read(folder / "vocals.flac", dtype="float32", always_2d=True)
    return soxr.resample(x.mean(1), sr, RATE)


def run(song: dict, folder: Path, opts: dict, stage) -> None:
    """opts: text = lyrics typed in by hand, lookup = ask the internet, lang = language if known, video = get the picture, fresh = listen again."""
    from stemrack import library, separate
    from stemrack.media import MediaError

    from . import align, listen, lyrics, models, sounds, video

    s = stage(0.0, 0.03, "Getting ready")
    models.link_sounds()
    ear = align.Ear(models.get("sounds.onnx", s), models.get("sounds.json"), _cores())
    before = library.read_json(folder / "karaoke.json") if (folder / "karaoke.json").exists() else {}
    typed = str(opts.get("text") or "").strip()

    # the picture comes over the internet while the processor is busy with the voice
    captions: list = []
    bring = threading.Thread(target=lambda: captions.extend(video.fetch(song, folder, bool(opts.get("video", True)))), daemon=True)
    if not typed or not video.here(folder):
        bring.start()

    x = vocals(folder)
    kept = folder / "karaoke.npy"
    if kept.exists() and not opts.get("fresh"):
        raw = np.load(kept).astype(np.float32)
    else:
        raw = ear(x, stage(0.03, 0.3, "Listening to the voice"))
        np.save(kept, raw.astype(np.float16))
    lp = align.soften(raw, ear.vocab)

    lang = opts.get("lang") or ""
    heard = [] if opts.get("fresh") or (lang and lang != before.get("lang")) else [tuple(h) for h in before.get("heard") or []]
    if heard:
        lang = lang or before.get("heard_lang") or ""
    else:
        said = stage(0.3, 0.8, "Writing down what is sung")
        device = separate.pick_device()
        model = models.listener(lambda p: said(p * 0.5, "Downloading the model that writes lyrics down"))
        said(0.05, "Writing down what is sung")
        name = sounds.guess(f"{song.get('title') or ''} {song.get('artist') or ''}")
        judge = lambda a, b, text, code: align.fit(lp[int(a * 50):int(b * 50)], [i for _, ph, _ in sounds.spell(text, code) for i in ear.ids(ph)])  # noqa: E731
        heard, found = listen.Listener(model, device)(x, lang or None, said, judge, name if name in ("ja", "ko") else "")
        lang = lang or found
    if not heard and not typed:
        raise MediaError("There is no singing in this song that could be written down. If you know the words, type them in.")

    stage(0.8, 0.86, "Looking for the lyrics")
    lang = lang or sounds.guess(typed or " ".join(h[2] for h in heard)) or "en"
    ids, at = align.heard_times(lp, heard, lang, ear)
    choice, ly = None, None
    if typed:
        lines, _ = lyrics.tidy(typed)
        choice = lyrics.Found(lines, [], "typed")
        ly = align.Lyrics(lines, _language(lines, lang), ear)
        if not ly.lines:
            raise MediaError("There are no words in this text.")
    else:
        if bring.ident:
            bring.join(25)                               # the captions come first, the picture may take longer
        cands = [lyrics.from_captions(v) for _, v in captions]
        if opts.get("lookup", True):
            cands += lyrics.lookup(song.get("title") or "", song.get("artist") or "", song["info"]["seconds"])
        best = 0.0
        for c in cands:
            if len(c.lines) < 3:
                continue
            q = align.Lyrics(c.lines, _language(c.lines, lang), ear)
            a = align.agreement(q, ids)
            if sounds.has_latin_reading(lang) and sounds.guess(" ".join(c.lines)) not in ("ja", "ko", "zh"):
                a -= 0.15                                # romaji only: the real spelling is better, the reading is added anyway
            log.info("Lyrics from %s (%s): agreement %.2f", c.source, c.note, a)
            if a > max(best, 0.25):
                best, choice, ly = a, c, q
    stage(0.86, 0.9, "Timing every word")
    if ly is None:
        lines = [p for h in heard for p in _phrases(h[2])]
        choice, ly = lyrics.Found(lines, [], "heard"), align.Lyrics(lines, lang, ear)
    when = align.align(ly, lp, x, ids, at, choice.starts if any(v is not None for v in choice.starts or []) else None)
    if not when:
        raise MediaError("The words could not be placed. Check the text and the language.")
    words = [[*ly.lines[i][k][::2], *when[n], i] for n, (i, k) in enumerate(ly.words)]      # text, reading, start, end, score, line
    lines = _break(words, lang) if choice.source == "heard" else _drop_unsung([[w for w in words if w[5] == i] for i in range(len(ly.lines))], ly)
    lines = [part for line in lines if line for part in _halve(line, 23 if lang in ("ja", "zh", "ko") else 46)]
    out = {"version": 1, "lang": lang, "heard_lang": lang, "source": choice.source, "note": choice.note, "made": time.time(), "heard": [[round(a, 2), round(b, 2), t] for a, b, t in heard],
           "lines": show_times([[[w[0], round(w[2], 3), round(w[3], 3), w[1]] for w in line] for line in lines if line], song["info"]["seconds"]), "notes": melody(x, [w for line in lines for w in line])}
    if bring.ident and bring.is_alive():
        wait = stage(0.9, 1.0, "Fetching the video")
        for i in range(1800):
            if not bring.is_alive():
                break
            wait(1 - 0.985 ** i)
            time.sleep(0.5)
    library.write_json(folder / "karaoke.json", out)


def _cores() -> int:
    import os

    return max(1, (os.cpu_count() or 2) // 2)


def _language(lines: list[str], lang: str) -> str:
    """The lyrics' letters know better than the ear when it comes to Japanese, Korean and so on."""
    from . import sounds

    g = sounds.guess(" ".join(lines))
    return g if g in ("ja", "ko", "zh", "ru", "el") or lang in ("", "xx") or (lang in ("ja", "ko", "zh") and g != "xx") else lang


def _phrases(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"(?<=[.?!;,\u3001\u3002\uff01\uff1f\uff0c])\s*", text) if p.strip()]


def _break(words: list, lang: str) -> list[list]:
    """Lines for text that has none: break where the singer breathes, and keep them short enough to read."""
    wide = lang in ("ja", "zh", "ko")
    goal, most = (13, 20) if wide else (28, 42)
    n = len(words)
    size = np.concatenate([[0], np.cumsum([len(w[0]) for w in words])])
    cost, prev = np.full(n + 1, 1e9), np.zeros(n + 1, int)
    cost[0] = 0
    for j in range(1, n + 1):
        gap = words[j][2] - words[j - 1][3] if j < n else 9
        stop = 1.6 - 2.6 * min(gap, 0.6) - (0.9 if re.search(r"[.?!\u3002\uff01\uff1f]\s*$", words[j - 1][0]) else 0.5 if re.search(r"[,;\u3001\uff0c]\s*$", words[j - 1][0]) else 0)
        for i in range(j - 1, max(-1, j - 30), -1):
            long = size[j] - size[i]
            if long > most * 1.5 and i < j - 1:
                break
            c = cost[i] + stop + ((long - goal) / goal) ** 2 * (0.8 if long < goal else 1.4) + max(0, long - most) * 0.4
            c += sum(2.5 for q in range(i + 1, j) if words[q][2] - words[q - 1][3] > 1.2)          # a line does not run on through a long pause
            if c < cost[j]:
                cost[j], prev[j] = c, i
    out, j = [], n
    while j > 0:
        out.append(words[prev[j]:j])
        j = prev[j]
    out.reverse()
    for line in out:
        if not wide:
            for w in line[:-1]:                          # phrases were heard one by one, their spaces got lost
                w[0] = w[0].rstrip() + " "
        t = re.sub(r"[,;.\u3001\u3002\uff0c]+\s*$", "", line[-1][0])                               # no full stops in lyrics
        line[-1][0] = (t or line[-1][0]).rstrip()
        if not wide:
            line[0][0] = line[0][0][:1].upper() + line[0][0][1:]
    return out


def _halve(words: list, most: int) -> list[list]:
    """A line that is too long for the screen becomes two, where the singer takes a breath, a comma stands or the middle is."""
    size = np.cumsum([len(w[0]) for w in words])
    if len(words) < 2 or size[-1] <= most:
        return [words]
    cost = [abs(2 * size[k - 1] / size[-1] - 1) - 1.6 * min(0.5, words[k][2] - words[k - 1][3]) - (0.35 if re.search(r"[,;.?!\u2013\u2014)\u3001\u3002\uff0c\u3000]\s*$", words[k - 1][0]) else 0) for k in range(1, len(words))]
    k = 1 + int(np.argmin(cost))
    return _halve(words[:k], most) + _halve(words[k:], most)


def _drop_unsung(lines: list[list], ly) -> list[list]:
    """A verse that this version of the song leaves out ends up squeezed into no time. Take it out."""
    out = []
    for i, line in enumerate(lines):
        n = sum(len(ly.lines[i][k][1]) for k in range(len(line)))
        took = sum(min(w[3] - w[2], 1.5) for w in line)
        if n >= 6 and took / n < 0.035 and np.mean([w[4] for w in line]) < -5:
            log.info("Not sung here: line %d", i + 1)
            continue
        out.append(line)
    return out


def show_times(lines: list, seconds: float) -> list[dict]:
    """When each line is on the screen: a little before it is sung, longer after a pause, so that nobody is taken by surprise."""
    out = []
    for i, w in enumerate(lines):
        a, b = w[0][1], w[-1][2]
        last = lines[i - 1][-1][2] if i else 0.0
        show = max(last + min(0.25, max(0.0, a - last) * 0.5), a - (1.2 if i and a - last < 4 else 3.4))
        out.append({"from": round(max(0.0, min(show, a)), 3), "to": 0.0, "w": w})
    for i, line in enumerate(out):
        nxt = out[i + 1]["from"] if i + 1 < len(out) else seconds
        line["to"] = round(max(line["w"][-1][2], min(nxt, line["w"][-1][2] + 1.5)), 3)
        if i + 1 < len(out) and out[i + 1]["from"] < line["to"]:
            out[i + 1]["from"] = line["to"] if line["to"] <= out[i + 1]["w"][0][1] else out[i + 1]["from"]
    return out


def melody(x: np.ndarray, words: list) -> list[list]:
    """The sung notes, word by word: [start, length, MIDI pitch, number of the word]. YIN on the vocal stem."""
    hop, win, low, high = 160, 1024, 65.0, 1100.0
    n = max(0, (len(x) - 2 * win) // hop)
    f0 = np.full(n, np.nan)
    hi, lo = int(RATE / low), int(RATE / high)
    for a in range(0, n, 2000):
        k = np.arange(a, min(n, a + 2000))
        fr = x[(k[:, None] * hop) + np.arange(2 * win)]
        size = 4096
        F, G = np.fft.rfft(fr, size), np.fft.rfft(fr[:, :win], size)
        ac = np.fft.irfft(F * np.conj(G), size)[:, :hi + 2]
        e = np.concatenate([np.zeros((len(k), 1)), np.cumsum(fr.astype(np.float64) ** 2, 1)], 1)
        tau = np.arange(hi + 2)
        d = e[:, [win]] + e[:, tau + win] - e[:, tau] - 2 * ac
        cm = d[:, 1:] * np.arange(1, hi + 2) / np.maximum(np.cumsum(d[:, 1:], 1), 1e-9)       # normalised difference, index 0 is lag 1
        cm = np.concatenate([np.ones((len(k), 1)), cm], 1)
        for r in range(len(k)):
            c = cm[r, lo:hi]
            under = np.where(c < 0.15)[0]
            if not len(under) or e[r, win] < 1e-5 * win:
                continue
            j = under[0]
            while j + 1 < len(c) and c[j + 1] < c[j]:
                j += 1
            t = j + lo
            p, q, s = cm[r, t - 1], cm[r, t], cm[r, t + 1]
            f0[k[r]] = RATE / (t + 0.5 * (p - s) / (p - 2 * q + s) if p - 2 * q + s > 1e-9 else t)
    with np.errstate(divide="ignore", invalid="ignore"):
        pitch = 69 + 12 * np.log2(f0 / 440)
    out = []
    for w, (_, _, s, e, *_) in enumerate(words):
        a, b = int(s * RATE / hop), min(n, int(e * RATE / hop))
        p = pitch[a:b]
        ok = ~np.isnan(p)
        if ok.sum() < 5:
            continue
        idx = np.arange(len(p))
        p = np.interp(idx, idx[ok], p[ok])
        p = np.array([np.median(p[max(0, i - 6):i + 7]) for i in idx])                      # 130 ms: vibrato and slides out
        r = np.round(p).astype(int)
        i, notes = 0, []
        while i < len(r):
            j = i
            while j < len(r) and abs(p[j] - r[i]) < 0.8:
                j += 1
            j = max(j, i + 1)
            notes.append([i, j, int(round(float(np.median(p[i:j]))))])
            i = j
        long = [q for q in notes if q[1] - q[0] >= 9] or [max(notes, key=lambda q: q[1] - q[0])]
        for q, z in zip(long, long[1:]):
            q[1] = z[0]
        long[0][0], long[-1][1] = 0, len(p)
        merged = [long[0]]
        for q in long[1:]:
            if q[2] == merged[-1][2]:
                merged[-1][1] = q[1]
            else:
                merged.append(q)
        out += [[round(s + q[0] * hop / RATE, 3), round((q[1] - q[0]) * hop / RATE, 3), q[2], w] for q in merged]
    return out
