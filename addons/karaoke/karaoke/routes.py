"""What the karaoke page asks the local server for."""

from __future__ import annotations

import re
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import FileResponse, JSONResponse

from stemrack import library
from stemrack.media import MediaError

from . import render, video

LANGS = {"", "en", "ja", "ko", "zh", "de", "es", "fr", "it", "pt", "ru", "el"}
router = APIRouter()


def _data(song_id: str) -> tuple[dict, Path, dict]:
    song, folder = library.load(song_id), library.folder(song_id)
    p = folder / "karaoke.json"
    if not p.exists():
        raise HTTPException(404, "No karaoke for this song yet.")
    return song, folder, library.read_json(p)


@router.get("/{song_id}")
def get(song_id: str):
    if not (library.folder(song_id) / "karaoke.json").exists():
        return {"lines": None}
    _, folder, d = _data(song_id)
    d.pop("heard", None)
    v = video.here(folder)
    return JSONResponse({**d, "video": v.name if v else None}, headers={"Cache-Control": "no-cache"})


@router.get("/{song_id}/video")
def picture(song_id: str):
    p = video.here(library.folder(song_id))
    if not p:
        raise HTTPException(404, "No video")
    return FileResponse(p, headers={"Cache-Control": "no-cache"})


@router.post("/{song_id}/make")
def make(song_id: str, body: dict = Body(...)):
    from stemrack.server import jobs

    song = library.load(song_id)
    if song.get("status") != "ready":
        raise MediaError("This song is not finished yet.")
    lang = str(body.get("lang") or "")
    if lang not in LANGS:
        raise ValueError("Unknown language.")
    opts = {"text": str(body.get("text") or "")[:20000], "lookup": bool(body.get("lookup", True)), "lang": lang, "video": bool(body.get("video", True)), "fresh": bool(body.get("fresh"))}
    return {"job": jobs.add(song_id, "karaoke", opts)["id"]}


@router.post("/{song_id}/save")
def save(song_id: str, body: dict = Body(...)):
    """what = lrc or ultrastar: written at once. what = video: a job, it takes a minute or two."""
    from stemrack.paths import safe_name
    from stemrack.server import _opened, jobs, settings

    song, folder, d = _data(song_id)
    what = body.get("what")
    root = Path(settings.load()["export_dir"]).expanduser() / safe_name(re.sub(r"\s+", " ", f"{song.get('artist') or ''} - {song['title']}".strip(" -"))) / "Karaoke"
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise MediaError("Stemrack can't write to this folder. Choose another one in Settings.") from e
    _opened.add(str(root))
    name = safe_name(song["title"])
    if what == "lrc":
        (root / f"{name}.lrc").write_text(render.lrc(song, d), encoding="utf-8")
    elif what == "ultrastar":
        render.ultrastar(song, folder, d, root, name)
    elif what == "video":
        jobs.add(song_id, "karaoke-video", {"out": str(root / f"{name} (Karaoke).mp4"), "guide": max(0.0, min(1.0, float(body.get("guide") or 0))), "roman": bool(body.get("roman", True))})
    else:
        raise ValueError("Unknown format.")
    return {"folder": str(root)}
