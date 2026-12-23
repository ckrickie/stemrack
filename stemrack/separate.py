"""Separation with unblend. Four tracks: SCNet (four). Six: HTDemucs 6s (fast) or BS-RoFormer SW (best)."""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

import numpy as np

from . import SR, STEMS
from .paths import data_dir

log = logging.getLogger("stemrack")
# four: vocals, drums, bass and the rest. fast and best: guitar and piano as tracks of their own
MODELS = {"four": "scnet", "fast": "htdemucs_6s", "best": "bs_roformer_sw"}
# SCNet as its author released it. He confirmed that the MIT licence covers the trained model: https://github.com/starrytong/SCNet/issues/35
# His larger one under the same licence is about 1.4 dB cleaner and takes four times as long (dims 4, 64, 128, 256; band_SR 0.225, 0.372, 0.403).
SCNET = ("https://github.com/ZFTurbo/Music-Source-Separation-Training/releases/download/v.1.0.6/scnet_checkpoint_musdb18.ckpt",
         "1bc0d1abb20bfdf966dcd07637bafd03e4bc13653d09ef18bc9b3e342eafe2aa")
OTHER = STEMS.index("other")
BLOCK_S = 360          # longer songs are split in blocks so memory stays flat
FADE_S = 2.0


def pick_device() -> str:
    import torch

    if torch.cuda.is_available():
        return "cuda"
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def pick_quality(setting: str, device: str) -> str:
    return setting if setting in MODELS else ("best" if device == "cuda" else "four")


def tracks(quality: str) -> int:
    return 4 if quality == "four" else len(STEMS)


def separator(quality: str, device: str):
    """The model, downloaded the first time."""
    from unblend import Separator

    return Separator(_scnet() if quality == "four" else MODELS[quality], device=device, custom_kernels=False)      # no compiler needed, same result


def _scnet():
    from unblend.importer import build_and_verify, read_tensors

    from . import net

    path = data_dir() / "models" / "scnet.ckpt"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        net.fetch([SCNET[0]], path, SCNET[1])
    config = {"audio_channels": 2, "dims": [4, 32, 64, 128], "nfft": 4096, "hop_size": 1024, "win_size": 4096, "normalized": True,
              "band_SR": [0.175, 0.392, 0.433], "band_stride": [1, 4, 16], "band_kernel": [3, 4, 16], "conv_depths": [3, 2, 1],
              "compress": 4, "conv_kernel": 3, "num_dplayer": 6, "expand": 1, "external_normalization": True}
    return build_and_verify("scnet", config, sources=["drums", "bass", "other", "vocals"], samplerate=SR, segment_samples=485100, state=read_tensors(path))


def blocks(n: int, size: int, fade: int) -> list[tuple[int, int]]:
    """[start, end) spans covering n samples, neighbours overlapping by fade, no tiny last block."""
    if n <= size + size // 3:
        return [(0, n)]
    out, a = [], 0
    while True:
        b = a + size
        if n - b < size // 3:
            out.append((a, n))
            return out
        out.append((a, b))
        a = b - fade


def split(mix: np.ndarray, quality: str, device: str, folder: Path, on_progress=lambda p: None) -> np.ndarray:
    """mix (n, 2) float32 -> memory-mapped (6, n, 2) float32 in STEMS order, same scale as the mix. With four tracks, guitar and
    piano stay silent."""
    import torch

    n = len(mix)
    sep = separator(quality, device)
    out = np.lib.format.open_memmap(folder / "stems.npy", mode="w+", dtype=np.float32, shape=(len(STEMS), n, 2))
    spans = blocks(n, BLOCK_S * SR, int(FADE_S * SR))
    done, began = 0.0, time.time()

    for i, (a, b) in enumerate(spans):
        share = (b - a) / sum(q - p for p, q in spans)

        def progress(kind, d, base=done, share=share):
            total = d.get("total_chunks") or 0
            if kind == "chunk_complete" and total:
                on_progress(base + share * d["completed_chunks"] / total)

        r = sep.separate((torch.from_numpy(np.array(mix[a:b].T, np.float32)), SR), shifts=0, split_overlap=0.25, progress_callback=progress)
        fade = int(FADE_S * SR) if i else 0
        ramp = np.linspace(0, 1, fade, dtype=np.float32)[:, None]
        for k, name in enumerate(STEMS):
            if name not in r.sources:
                continue
            y = r.sources[name].float().cpu().numpy().T
            if fade:
                out[k, a:a + fade] = out[k, a:a + fade] * (1 - ramp) + y[:fade] * ramp
            out[k, a + fade:b] = y[fade:b - a]
        done += share
        on_progress(done)
    complete(out, mix)
    note_speed(quality, device, (time.time() - began) / (n / SR))
    return out


def complete(stems: np.ndarray, mix: np.ndarray) -> None:
    """Make the six tracks add up to the song. The models leave some of the sound in none of them, Fast at times a whole instrument
    for a moment, and the song without its singer would have a hole there. What is left over belongs to "Other"."""
    for i in range(0, len(mix), SR * 20):
        part = stems[:, i:i + SR * 20]
        part[OTHER] += mix[i:i + SR * 20] - part.sum(0)


def complete_files(folder: Path, known: dict) -> bool:
    """The same for a song that was split before version 1.3.1, from its files. False when it has to wait for another time."""
    import soundfile as sf

    note = folder / "split.json"
    try:
        done = json.loads(note.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        done = {"quality": known.get("quality") or "fast", "gain": known.get("gain") or 1.0}
    if done.get("whole"):
        return True
    new, files = folder / "other.new.flac", []
    try:
        files = [sf.SoundFile(folder / f"{s}.flac") for s in (*STEMS, "mix")]
        n, rows = files[-1].frames, []
        if any(f.frames != n for f in files):
            return False
        with sf.SoundFile(new, "w", SR, 2, "PCM_16", format="FLAC") as out:
            for _ in range(0, n, SR * 20):
                x = np.stack([f.read(SR * 20, dtype="float32", always_2d=True) for f in files])
                complete(x[:-1], x[-1])
                out.write(x[OTHER])
                rows.append(waveform(np.clip(x[OTHER], -1, 1)))
        for f in files:
            f.close()
        peaks = np.fromfile(folder / "peaks.bin", np.uint8).reshape(len(STEMS), 2, -1)
        peaks[OTHER] = np.stack([np.concatenate([r[k] for r in rows]) for k in (0, 1)])
        os.replace(new, folder / "other.flac")           # Windows refuses while the song is being played
        peaks.tofile(folder / "peaks.bin")
        note.write_text(json.dumps({**done, "whole": True}), encoding="utf-8")
        return True
    except (OSError, ValueError, sf.LibsndfileError) as e:
        log.info("The leftover of %s waits: %s", folder.name, e)
        return False
    finally:
        for f in files:
            f.close()
        new.unlink(missing_ok=True)


def split_auto(mix: np.ndarray, setting: str, device: str, folder: Path, on_progress=lambda p: None) -> tuple[np.ndarray, str]:
    """split() with the quality the setting means. When Automatic chose Best and the graphics card is too full for it, four tracks
    do the job. -> (stems, quality used)"""
    quality = pick_quality(setting, device)
    try:
        return split(mix, quality, device, folder, on_progress), quality
    except RuntimeError as e:                            # torch raises out of memory as a RuntimeError
        if quality != "best" or setting == "best" or "out of memory" not in str(e).lower():
            raise
        log.warning("Best does not fit on the graphics card, making four tracks: %s", e)
    import gc

    gc.collect()
    if device == "cuda":
        import torch

        torch.cuda.empty_cache()
    return split(mix, "four", device, folder, on_progress), "four"


def speeds() -> dict:
    """Measured on this computer: {"four": seconds of work per second of music, "fast": ..., "best": ..., "device": ...}."""
    try:
        return json.loads((data_dir() / "speed.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def note_speed(quality: str, device: str, rate: float) -> None:
    s = speeds()
    s = {**(s if s.get("device") == device else {}), "device": device, quality: round(rate, 4)}
    try:
        (data_dir() / "speed.json").write_text(json.dumps(s), encoding="utf-8")
    except OSError:
        pass


def write_flac(folder: Path, stems: np.ndarray, mix: np.ndarray) -> float:
    """Stems and mix as 16-bit FLAC. One common gain when anything would clip, so the balance and the sum stay right.
    Returns that gain (1.0 = untouched)."""
    import soundfile as sf

    peak = max(float(np.abs(mix).max()), *(float(np.abs(s).max()) for s in stems))
    gain = 1.0 if peak <= 0.999 else 0.999 / peak
    for name, x in [*zip(STEMS, stems), ("mix", mix)]:
        with sf.SoundFile(folder / f"{name}.flac", "w", SR, 2, "PCM_16", format="FLAC") as f:
            for i in range(0, len(x), SR * 20):
                f.write(np.asarray(x[i:i + SR * 20]) * gain)
    return gain


PEAK_HOP = SR // 100    # 10 ms per waveform bin


def waveform(x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(n, 2) -> peak and RMS per 10 ms, square-root companded to uint8 (so quiet parts keep detail)."""
    bins = -(-len(x) // PEAK_HOP)
    pk, rms = np.zeros(bins, np.float32), np.zeros(bins, np.float32)
    step = PEAK_HOP * 4096
    for i in range(0, len(x), step):
        y = np.asarray(x[i:i + step])
        if len(y) % PEAK_HOP:
            y = np.pad(y, ((0, PEAK_HOP - len(y) % PEAK_HOP), (0, 0)))
        z = y.reshape(-1, PEAK_HOP, 2)
        a = i // PEAK_HOP
        pk[a:a + len(z)] = np.abs(z).max((1, 2))
        rms[a:a + len(z)] = np.sqrt((z * z).mean((1, 2)))
    to8 = lambda v: np.round(255 * np.sqrt(np.clip(v, 0, 1))).astype(np.uint8)
    return to8(pk), to8(rms)


def write_peaks(folder: Path, stems: np.ndarray, gain: float) -> None:
    """peaks.bin: for every stem its peak row, then its RMS row (uint8)."""
    with open(folder / "peaks.bin", "wb") as f:
        for s in stems:
            for row in waveform(s):
                f.write((row if gain == 1 else np.round(row * np.sqrt(gain)).astype(np.uint8)).tobytes())
