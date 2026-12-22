"""Pitch activity over time from Spotify's Basic Pitch network (Apache-2.0, models/basic_pitch.onnx).

Runs the network directly with ONNX Runtime instead of the basic-pitch package, whose dependencies are stuck on old Python
versions. 60x faster than real time on two CPU cores, so key, chords and quick MIDI all read these maps.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

RATE, HOP = 22050, 256
FPS = RATE / HOP                     # 86.13 frames per second
LOW = 21                             # MIDI pitch of column 0
WINDOW = RATE * 2 - HOP              # samples per network window
EDGE = 15                            # frames dropped at each window side
STEP = WINDOW - 2 * EDGE * HOP


@dataclass
class NoteMaps:
    note: np.ndarray                 # (frames, 88): is this pitch sounding, 0..1
    onset: np.ndarray                # (frames, 88): does it start here, 0..1


@lru_cache(maxsize=1)
def _session():
    import onnxruntime as ort

    ort.set_default_logger_severity(3)
    return ort.InferenceSession(str(Path(__file__).parent / "models" / "basic_pitch.onnx"), providers=["CPUExecutionProvider"])


def note_maps(mono22k: np.ndarray) -> NoteMaps:
    s = _session()
    n = len(mono22k)
    frames = n // HOP + 1
    x = np.concatenate([np.zeros(EDGE * HOP, np.float32), np.asarray(mono22k, np.float32)])
    note, onset = np.zeros((frames, 88), np.float32), np.zeros((frames, 88), np.float32)
    starts = range(0, len(x), STEP)
    for b in range(0, len(starts), 16):
        part = [x[i:i + WINDOW] for i in starts[b:b + 16]]
        live = [k for k, w in enumerate(part) if len(w) and np.abs(w).max() > 1e-4]      # skip silence
        if not live:
            continue
        batch = np.stack([np.pad(part[k], (0, WINDOW - len(part[k]))) for k in live])[..., None]
        ns, on = s.run(["StatefulPartitionedCall:1", "StatefulPartitionedCall:2"], {"serving_default_input_2:0": batch})
        for j, k in enumerate(live):
            first = round(starts[b + k] / HOP)
            count = min(frames - first, ns.shape[1] - 2 * EDGE)
            if count > 0:
                note[first:first + count] = ns[j, EDGE:EDGE + count]
                onset[first:first + count] = on[j, EDGE:EDGE + count]
    return NoteMaps(note, onset)
