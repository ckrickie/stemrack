"""Writes down what is sung, from the vocal stem (Qwen3-ASR, which was trained on songs as well as speech)."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import numpy as np

RATE = 16000
CODES = {"Chinese": "zh", "Cantonese": "zh", "English": "en", "Japanese": "ja", "Korean": "ko", "German": "de", "French": "fr", "Spanish": "es", "Portuguese": "pt", "Italian": "it", "Russian": "ru", "Greek": "el", "Ukrainian": "ru"}
NAMES = {"en": "English", "ja": "Japanese", "ko": "Korean", "zh": "Chinese", "de": "German", "fr": "French", "es": "Spanish", "pt": "Portuguese", "it": "Italian", "ru": "Russian", "el": "Greek"}


def pieces(x: np.ndarray, longest: float = 28.0) -> list[tuple[float, float]]:
    """The sung stretches, cut where the voice is quietest and at most `longest` seconds long. Silence is left out: models invent words there."""
    h = 320
    k = len(x) // h
    if not k:
        return []
    db = 20 * np.log10(np.sqrt((x[:k * h].reshape(k, h) ** 2).mean(1)) + 1e-6)
    top = np.percentile(db, 95)
    if top < -55:
        return []
    on = db > max(top - 35, -58)
    out, i = [], 0
    while i < k:
        if not on[i]:
            i += 1
            continue
        j = end = i
        while j < k and j - end < 40:                    # pauses under 0.8 s belong to the phrase
            if on[j]:
                end = j
            j += 1
        if end - i > 12:
            out.append([max(0, i - 8), min(k, end + 10)])
        i = j
    cut = []
    soft = np.convolve(db, np.ones(9) / 9, "same")
    for a, b in out:
        while (b - a) / 50 > longest:
            lo, hi = a + int(0.45 * longest * 50), a + int(longest * 50)
            c = lo + int(np.argmin(soft[lo:hi]))
            cut.append([a, c])
            a = c
        cut.append([a, b])
    joined: list[list[int]] = []
    for a, b in cut:                                     # the model likes context, so short ones go together
        if joined and (b - joined[-1][0]) / 50 <= longest and (a - joined[-1][1]) / 50 < 2.5:
            joined[-1][1] = b
        else:
            joined.append([a, b])
    return [(a / 50, b / 50) for a, b in joined]


class Listener:
    def __init__(self, model: Path, device: str):
        import torch
        from transformers import AutoModelForMultimodalLM, AutoProcessor

        self.torch, self.device = torch, device
        half = device != "cpu" or _quick_half(torch)
        self.type = torch.bfloat16 if half else torch.float32
        self.tools = AutoProcessor.from_pretrained(model)
        self.net = AutoModelForMultimodalLM.from_pretrained(model, dtype=self.type).eval().to(device)

    def one(self, x: np.ndarray, language: str | None) -> tuple[str, str]:
        t = self.torch
        more = {"language": language} if language else {}
        q = self.tools.apply_transcription_request(audio=x, **more).to(self.device, self.type)
        with t.inference_mode():
            y = self.net.generate(**q, max_new_tokens=int(30 + 14 * len(x) / RATE), do_sample=False)
        got = self.tools.decode(y[:, q["input_ids"].shape[1]:], return_format="parsed")[0]
        if isinstance(got, dict):
            return (got.get("transcription") or "").strip(), got.get("language") or language or ""
        return str(got).strip(), language or ""

    def __call__(self, x: np.ndarray, lang: str | None = None, on_progress=lambda p: None) -> tuple[list[tuple[float, float, str]], str]:
        """[(start, end, text)] and the language as a code."""
        want = NAMES.get(lang or "")
        parts, got = pieces(x), []
        for i, (a, b) in enumerate(parts):
            text, said = self.one(x[int(a * RATE):int(b * RATE)], want)
            got.append([a, b, _unloop(text), said])
            on_progress((i + 1) / max(1, len(parts) + 1))
        count = Counter()
        for a, b, text, said in got:
            count[said] += len(text)
        main = want or (count.most_common(1)[0][0] if count else "")
        if not want and main:                            # a short piece can be taken for another language: ask again
            for g in got:
                if g[3] != main and CODES.get(g[3]) != "en" and count[g[3]] < 0.25 * sum(count.values()):
                    g[2] = _unloop(self.one(x[int(g[0] * RATE):int(g[1] * RATE)], main)[0])
        on_progress(1.0)
        return [(a, b, t) for a, b, t, _ in got if t], CODES.get(main, "xx" if main else "")


def _quick_half(torch) -> bool:
    """Half precision is faster only on processors that can do it natively."""
    try:
        return bool(torch.backends.cpu.get_cpu_capability().startswith("AVX512") and (torch.cpu._is_amx_tile_supported() or torch.cpu._is_avx512_bf16_supported()))
    except (AttributeError, RuntimeError):
        return False


def _unloop(text: str) -> str:
    """A model that got stuck repeats itself without end. Four times is enough for any song."""
    words = text.split() if " " in text else list(text)
    glue = " " if " " in text else ""
    for size in range(1, 13):
        i = 0
        while i + size * 6 <= len(words):
            n = 1
            while words[i + n * size:i + (n + 1) * size] == words[i:i + size]:
                n += 1
            if n >= 6:
                del words[i + 4 * size:i + n * size]
            i += 1
    return glue.join(words)
