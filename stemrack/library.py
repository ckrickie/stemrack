"""The songs on disk. One folder per song: source file, six stems + mix as FLAC, waveforms, song.json, midi.json."""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

from .paths import songs_dir

_ID = re.compile(r"^[0-9a-f]{12}$")
_lock = threading.RLock()


def folder(song_id: str) -> Path:
    if not _ID.match(song_id or ""):
        raise KeyError(song_id)
    return songs_dir() / song_id


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    for tries in range(5):                       # Windows refuses while someone else has the file open
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.05 * (tries + 1))
    os.replace(tmp, path)


def create(title: str, source: dict) -> dict:
    sid = uuid.uuid4().hex[:12]
    f = songs_dir() / sid
    f.mkdir()
    song = {"id": sid, "title": title, "artist": "", "cover": None, "created": time.time(), "source": source, "status": "waiting"}
    write_json(f / "song.json", song)
    return song


def load(song_id: str) -> dict:
    p = folder(song_id) / "song.json"
    if not p.exists():
        raise KeyError(song_id)
    return read_json(p)


def update(song_id: str, **changes) -> dict:
    with _lock:
        song = load(song_id)
        song.update(changes)
        write_json(folder(song_id) / "song.json", song)
        return song


def everything() -> list[dict]:
    """Newest first, without the bulky parts."""
    out = []
    for p in songs_dir().glob("*/song.json"):
        try:
            s = read_json(p)
        except (OSError, ValueError):
            continue
        info = s.get("info") or {}
        grid = info.get("grid") or {}
        out.append({k: s.get(k) for k in ("id", "title", "artist", "cover", "created", "status", "error", "quality", "strip")}
                   | {"seconds": info.get("seconds"), "bpm": grid.get("bpm"), "key": (info.get("key") or {}).get("key"),
                      "camelot": (info.get("key") or {}).get("camelot"), "midi": (p.parent / "midi.json").exists()})
    return sorted(out, key=lambda s: -(s["created"] or 0))


def delete(song_id: str) -> None:
    f = folder(song_id)
    if f.exists():
        shutil.rmtree(f, ignore_errors=True)
        if f.exists():                           # a file was still being played: finish the job a moment later
            threading.Timer(3, shutil.rmtree, (f,), {"ignore_errors": True}).start()
