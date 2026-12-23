"""settings.json: defaults, validation, atomic save."""

from __future__ import annotations

import json
import os
import threading

from .paths import data_dir, music_dir

CHOICES = {
    "quality": ("auto", "four", "fast", "best"),        # auto = best with an NVIDIA GPU, else four
    "midi_engine": ("auto", "quick", "accurate"),
    "audio_format": ("wav", "flac", "mp3"),
    "quantize": ("off", "1/8", "1/16", "1/16t", "1/32"),
}
_lock = threading.Lock()


def defaults() -> dict:
    return {"export_dir": str(music_dir() / "Stemrack"), "quality": "auto", "midi_engine": "auto",
            "audio_format": "wav", "quantize": "1/16", "align_to_bars": True, "volume": 1.0, "auto_update": True}


def load() -> dict:
    out = defaults()
    try:
        saved = json.loads((data_dir() / "settings.json").read_text(encoding="utf-8"))
        out.update({k: v for k, v in saved.items() if k in out and _ok(k, v)})
    except (OSError, ValueError, AttributeError):
        pass
    return out


def _ok(key: str, value) -> bool:
    if key in CHOICES:
        return value in CHOICES[key]
    if key == "export_dir":
        return isinstance(value, str) and bool(value.strip())
    if key in ("align_to_bars", "auto_update"):
        return isinstance(value, bool)
    if key == "volume":
        return isinstance(value, (int, float)) and 0 <= value <= 2
    return False


def save(changes: dict) -> dict:
    """Apply known, valid keys and write the file. Raises ValueError on a bad value."""
    with _lock:
        cur = load()
        for k, v in changes.items():
            if k not in cur:
                raise ValueError(f"Unknown setting: {k}")
            if not _ok(k, v):
                raise ValueError(f"Not a valid value for {k}: {v!r}")
            cur[k] = v.strip() if isinstance(v, str) else v
        path = data_dir() / "settings.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(cur, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
        return cur
