"""A small song made from sine waves and noise with everything known about it: tempo, key, parts, notes."""
from __future__ import annotations

import numpy as np

SR = 44100
NOTE = {"C": 0, "Db": 1, "D": 2, "Eb": 3, "E": 4, "F": 5, "Gb": 6, "G": 7, "Ab": 8, "A": 9, "Bb": 10, "B": 11}


def _env(n, attack, decay):
    t = np.arange(n) / SR
    return np.minimum(1, t / attack) * np.exp(-t / decay)


def _tone(freq, seconds, harmonics, attack=0.004, decay=0.4):
    n = int(seconds * SR)
    t = np.arange(n) / SR
    x = sum(a * np.sin(2 * np.pi * freq * (k + 1) * t) for k, a in enumerate(harmonics) if freq * (k + 1) < SR / 2)
    fade = np.minimum(1, (n - np.arange(n)) / (0.01 * SR))
    return x * _env(n, attack, decay) * fade


def make(bpm=140.0, lead=0.6, bars=(4, 8, 4, 8), chords=("Am", "F", "Dm", "E"), seed=1):
    """Intro (keys), full, break (keys), full. Returns (samples (n, 2), truth)."""
    rng = np.random.default_rng(seed)
    beat = 60 / bpm
    total = lead + sum(bars) * 4 * beat + 1.5
    out = np.zeros((int(total * SR), 2), np.float32)
    notes = {"bass": [], "drums": [], "keys": []}

    def put(x, at, gain, pan=0.0):
        i = int(round(at * SR))
        n = min(len(x), len(out) - i)
        out[i:i + n, 0] += x[:n] * gain * (1 - max(0, pan))
        out[i:i + n, 1] += x[:n] * gain * (1 + min(0, pan))

    kick_t = np.arange(int(0.3 * SR)) / SR
    kick = np.sin(2 * np.pi * (45 * kick_t + 110 * 0.03 * (1 - np.exp(-kick_t / 0.03)))) * np.exp(-kick_t / 0.11)
    noise = rng.standard_normal(int(0.25 * SR))
    snare = (0.8 * np.diff(noise, prepend=0) + 0.5 * np.sin(2 * np.pi * 190 * np.arange(len(noise)) / SR)) * _env(len(noise), 0.001, 0.06)
    hat = np.diff(np.diff(noise[:int(0.06 * SR)], prepend=0), prepend=0) * _env(int(0.06 * SR), 0.0005, 0.015)
    parts, bar0 = [], 0
    for p, size in enumerate(bars):
        full = p % 2 == 1
        start = lead + bar0 * 4 * beat
        parts.append((start, start + size * 4 * beat))
        for b in range(size):
            t0 = start + b * 4 * beat
            name = chords[b % len(chords)]
            root = NOTE[name.rstrip("m")]
            third = 3 if name.endswith("m") else 4
            for step in (0, 1.5, 2.5):
                for iv in (0, third, 7):
                    pitch = 60 + (root + iv) % 12
                    put(_tone(440 * 2 ** ((pitch - 69) / 12), 0.9 * beat, (1, 0.5, 0.25, 0.12)), t0 + step * beat, 0.09, pan=0.3)
                    notes["keys"].append((t0 + step * beat, pitch))
            if full:
                for k in range(8):
                    pitch = 33 + (root - 9) % 12
                    put(_tone(440 * 2 ** ((pitch - 69) / 12), 0.46 * beat, (1, 0.7, 0.4, 0.2, 0.1), decay=0.5), t0 + k * beat / 2, 0.2)
                    notes["bass"].append((t0 + k * beat / 2, pitch))
                    put(hat, t0 + k * beat / 2, 0.1)
                    notes["drums"].append((t0 + k * beat / 2, 42))
                for k in range(4):
                    put(kick if k % 2 == 0 else snare, t0 + k * beat, 0.75 if k % 2 == 0 else 0.3)
                    notes["drums"].append((t0 + k * beat, 36 if k % 2 == 0 else 38))
        bar0 += size
    out *= 0.85 / np.abs(out).max()
    return out, {"bpm": bpm, "lead": lead, "parts": parts, "notes": {k: sorted(v) for k, v in notes.items()}, "key": "A minor"}


if __name__ == "__main__":
    import sys

    import soundfile as sf

    x, truth = make()
    sf.write(sys.argv[1], x, SR, subtype="PCM_16")
    print(truth["parts"])
