"""The local web server behind the window. Listens on 127.0.0.1 only and refuses requests that other websites send."""

from __future__ import annotations

import logging
import mimetypes
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np
from fastapi import Body, FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import SR, STEMS, __version__, addons, library, media, midi, separate, settings, updates
from .export import export
from .jobs import Jobs
from .media import MediaError
from .paths import console_python, data_dir

log = logging.getLogger("stemrack")
WEB = Path(__file__).parent / "web"
MAX_UPLOAD = 1 << 30

# Windows keeps MIME types in the registry, where other programs break them. A wrong one stops the page's scripts from loading.
for ext, kind in {".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".woff2": "font/woff2", ".webp": "image/webp"}.items():
    mimetypes.add_type(kind, ext)


class Bridge:
    """What only the native window can do. Empty when the page runs in a normal browser."""

    window = None
    full = False                 # fills the screen
    quit = None                  # closes the program
    watch = None                 # updates.Watch, unless the program runs without a window
    news = None                  # after an update: which one, or what went wrong
    selftest = None              # where --selftest wants its report


bridge = Bridge()
jobs = Jobs()
app = FastAPI(title="Stemrack", docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def only_this_app(request: Request, call_next):
    """A page on the internet can send requests to localhost. Same host and same origin, or nothing."""
    host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]")
    origin = request.headers.get("origin")
    if host not in ("127.0.0.1", "localhost") or (origin and urlsplit(origin).netloc != request.headers.get("host")):
        return JSONResponse({"detail": "Not allowed"}, 403)
    if request.headers.get("sec-fetch-site") in ("cross-site", "same-site"):
        return JSONResponse({"detail": "Not allowed"}, 403)
    r = await call_next(request)
    if not request.url.path.startswith("/api/songs/") or request.method != "GET":
        r.headers["Cache-Control"] = "no-cache"
    return r


@app.exception_handler(MediaError)
async def media_error(_, e: MediaError):
    return JSONResponse({"detail": str(e)}, 400)


@app.exception_handler(KeyError)
async def missing(_, e: KeyError):
    return JSONResponse({"detail": "This song is no longer in the library."}, 404)


@app.exception_handler(ValueError)
async def bad_value(_, e: ValueError):
    return JSONResponse({"detail": str(e)}, 400)


# ---------------------------------------------------------------- app
_gpu: dict = {}


def _find_gpu() -> None:
    """Ask torch in another process, so the window itself never loads it."""
    code = ("import torch;c=torch.cuda.is_available();print('cuda|'+torch.cuda.get_device_name(0) if c else "
            "'mps|Apple GPU' if torch.backends.mps.is_available() else 'cpu|')")
    try:
        r = subprocess.run([console_python(), "-c", code], capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL, creationflags=media.NO_WINDOW)
        kind, name = (r.stdout.strip().splitlines() or ["cpu|"])[-1].split("|", 1)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        kind, name = "cpu", ""
    _gpu.update(kind=kind, name=name)


def _keep_downloader_fresh() -> None:
    """Once a day, and only while nothing is being worked on."""
    time.sleep(30)
    while True:
        if settings.load()["auto_update"] and time.time() - updates.notes().get("downloader", 0) > 20 * 3600:
            with jobs.paused() as free:
                if free:
                    updates.notes(downloader=time.time())
                    said = updates.renew_downloader()
                    if said:
                        log.info(said)
        time.sleep(1800)


def _complete_library() -> None:
    """Songs split before version 1.3.1 lack what the model had put into none of the six tracks. One at a time, between jobs."""
    time.sleep(8)
    for s in library.everything():
        if s["status"] == "ready":
            with jobs.paused() as free:
                if free:
                    separate.complete_files(library.folder(s["id"]), s)


def start_background() -> None:
    threading.Thread(target=_find_gpu, daemon=True).start()
    threading.Thread(target=_keep_downloader_fresh, daemon=True).start()
    threading.Thread(target=_complete_library, daemon=True).start()
    addons.web()
    addons.load_all()
    if settings.load()["auto_update"]:
        for a in addons.known():                         # an update of Stemrack brought a version that needs other packages
            if a["outdated"]:
                jobs.add("-", "addon", {"name": a["id"]})
    for s in library.everything():                       # closed while a song was being split
        if s["status"] in ("waiting", "working"):
            library.update(s["id"], status="failed", error="Stemrack was closed before this song was finished.")


@app.get("/api/ping")
def ping():
    return {"app": "stemrack"}


@app.post("/api/focus")
def focus():
    """A second start of the program brings the running window to the front."""
    if bridge.window is None:
        raise HTTPException(501, "No window")
    bridge.window.restore()
    bridge.window.show()
    return {"ok": True}


@app.post("/api/selftest")
def selftest(report: dict = Body(...)):
    """Only with --selftest: the page says what works, then the program closes."""
    if not bridge.selftest:
        raise HTTPException(404, "Not found")
    library.write_json(Path(bridge.selftest), report)
    if bridge.quit:
        threading.Timer(6, bridge.quit).start()
    return {"ok": True}


@app.get("/api/state")
def state():
    extras = addons.known()
    for a in extras:
        if a["installed"]:                               # just now, perhaps
            addons.load(a["id"])
    return {"addons": extras, "version": __version__, "commit": _commit(), "songs": library.everything(), "jobs": jobs.snapshot(), "settings": settings.load(),
            "choices": settings.CHOICES, "device": _gpu or None, "speed": separate.speeds(), "native": bridge.window is not None, "stems": STEMS, "update": _update_state()}


_version_cache: list = []


def _commit() -> str:
    if not _version_cache:
        commit, day = updates.folder().version()
        _version_cache.append(", ".join(x for x in (commit[:7], day) if x))
    return _version_cache[0]


def _update_state() -> dict:
    a = (bridge.watch.answer if bridge.watch else None) or {}
    return {"ready": bool(a.get("available")), "blocked": a.get("blocked"), "news": bridge.news, "site": updates.SITE}


@app.put("/api/settings")
def put_settings(changes: dict = Body(...)):
    return settings.save(changes)


@app.post("/api/pick-folder")
def pick_folder(start: str = Body("", embed=True)):
    if bridge.window is None:
        raise HTTPException(501, "Type the path into the field. Browsing works in the Stemrack window only.")
    import webview

    here = Path(start).expanduser() if start else Path.home()
    while not here.is_dir() and here != here.parent:
        here = here.parent
    got = bridge.window.create_file_dialog(webview.FileDialog.FOLDER, directory=str(here))
    return {"path": (got[0] if isinstance(got, (list, tuple)) else got) if got else None}


_opened: set[str] = set()


@app.post("/api/open")
def open_path(what: str = Body(..., embed=True)):
    """"log", or a folder this session exported to."""
    if what == "log":
        path = data_dir() / "worker.log"
        path.touch()
    elif what in _opened or what == settings.load()["export_dir"]:
        path = Path(what)
        if what not in _opened:
            path.mkdir(parents=True, exist_ok=True)
    else:
        raise HTTPException(403, "Not allowed")
    if not path.exists():
        raise HTTPException(404, "The folder is gone.")
    if sys.platform == "win32":
        os.startfile(path)  # noqa: S606
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {"ok": True}


@app.post("/api/update")
def update():
    """The button. updates.py installs a new version as a program of its own while this one is closed."""
    if jobs.now or jobs.queue:
        raise HTTPException(409, "Stemrack is still working on a song. Update when it is finished.")
    try:
        c = updates.folder().check()
    except updates.UpdateError as e:
        raise HTTPException(502, str(e)) from e
    if c["available"] and bridge.quit:
        updates.finish_later(by_hand=True)
        threading.Timer(0.5, bridge.quit).start()
        return {"message": "Installing the new version. Stemrack opens again by itself.", "restart": True}
    said = [c["blocked"] or "You have the newest version."]
    with jobs.paused() as free:
        if free:
            updates.notes(downloader=time.time())
            said.append(updates.renew_downloader() or "")
    return {"message": " ".join(x for x in said if x), "restart": False}


@app.post("/api/addons/{name}")
def install_addon(name: str):
    if name not in {a["id"] for a in addons.known()}:
        raise ValueError("There is no such add-on.")
    return {"job": jobs.add("-", "addon", {"name": name})["id"]}


@app.delete("/api/addons/{name}")
def remove_addon(name: str):
    if jobs.now or jobs.queue:
        raise HTTPException(409, "Stemrack is still working. Remove it when that is finished.")
    addons.remove(name)
    return {"ok": True}


@app.post("/api/fullscreen")
def fullscreen(on: bool = Body(..., embed=True)):
    """The page can only fill its window. The window itself has to grow, too."""
    if bridge.window is not None and on != bridge.full:
        bridge.window.toggle_fullscreen()
        bridge.full = on
    return {"ok": True}


@app.post("/api/quit")
def quit_program():
    """The installer asks for this before it replaces anything."""
    if not bridge.quit:
        raise HTTPException(501, "Close it by hand.")
    threading.Timer(0.2, bridge.quit).start()
    return {"ok": True}


# ---------------------------------------------------------------- songs
def _opts(**more) -> dict:
    s = settings.load()
    return {"quality": s["quality"], "midi_engine": s["midi_engine"], **more}


@app.post("/api/import/url")
def import_url(url: str = Body(..., embed=True)):
    url = url.strip()
    if re.match(r"^(www\.|m\.|music\.)?(youtube\.com|youtu\.be)/", url, re.I):
        url = "https://" + url
    if not media.looks_like_url(url):
        raise MediaError("This is not a link. Paste a YouTube address or drop an audio file.")
    song = library.create(url, {"kind": "url", "url": url})
    jobs.add(song["id"], "import", _opts())
    return {"id": song["id"]}


@app.post("/api/import/file")
def import_file(file: UploadFile):
    name = Path((file.filename or "song.mp3").replace("\\", "/")).name
    ext = Path(name).suffix.lower()
    if ext not in media.AUDIO_EXT:
        raise MediaError(f"{ext or 'This file'} is not an audio format Stemrack knows. Use MP3, WAV, FLAC, M4A, OGG or a video file.")
    song = library.create(Path(name).stem, {"kind": "file", "name": name})
    dst = library.folder(song["id"]) / f"source{ext}"
    size = 0
    with open(dst, "wb") as f:
        while chunk := file.file.read(1 << 20):
            size += len(chunk)
            if size > MAX_UPLOAD:
                break
            f.write(chunk)
    if not size or size > MAX_UPLOAD:
        library.delete(song["id"])
        raise MediaError("This file is empty." if not size else "This file is larger than 1 GB.")
    jobs.add(song["id"], "import", _opts())
    return {"id": song["id"]}


def _full(song_id: str) -> dict:
    song = library.load(song_id)
    song["has_midi"] = (library.folder(song_id) / "midi.json").exists()
    return song


@app.get("/api/songs/{song_id}")
def get_song(song_id: str):
    return JSONResponse(_full(song_id), headers={"Cache-Control": "no-cache"})


@app.patch("/api/songs/{song_id}")
def patch_song(song_id: str, changes: dict = Body(...)):
    song = library.load(song_id)
    new = {}
    for k in ("title", "artist"):
        if isinstance(changes.get(k), str):
            new[k] = changes[k].strip()[:200] or song[k]
    if "tempo_factor" in changes and song.get("info"):
        from .analysis import rescale

        f = changes["tempo_factor"]
        now = song.get("tempo_factor", 1)
        if f not in (0.5, 1, 2):
            raise ValueError("The tempo can be halved or doubled.")
        info = song["info"]
        if now != f:
            if now != 1:
                info = {**info, **song["base_timing"]}
            else:
                new["base_timing"] = {"grid": info["grid"], "parts": [dict(p) for p in info["parts"]]}
            names = [p["name"] for p in song["info"]["parts"]]
            info = rescale(info, f) if f != 1 else info
            for p, n in zip(info["parts"], names):
                p["name"] = n
            new["info"], new["tempo_factor"] = info, f
    if isinstance(changes.get("part"), dict) and song.get("info"):
        i, name = changes["part"].get("index"), str(changes["part"].get("name", "")).strip()[:40]
        info = new.get("info", song["info"])
        if name and isinstance(i, int) and 0 <= i < len(info["parts"]):
            info["parts"][i]["name"] = name
            new["info"] = info
    if new:
        library.update(song_id, **new)
    return _full(song_id)


@app.delete("/api/songs/{song_id}")
def delete_song(song_id: str):
    library.folder(song_id)
    jobs.cancel(song_id)
    library.delete(song_id)
    return {"ok": True}


@app.post("/api/songs/{song_id}/cancel")
def cancel(song_id: str):
    return {"ok": jobs.cancel(song_id)}


@app.post("/api/songs/{song_id}/retry")
def retry(song_id: str):
    library.update(song_id, status="waiting", error=None)
    return {"job": jobs.add(song_id, "import", _opts())["id"]}


@app.post("/api/songs/{song_id}/split")
def split_again(song_id: str, quality: str = Body(..., embed=True)):
    if quality not in separate.MODELS:
        raise ValueError(f"Quality is one of {', '.join(separate.MODELS)}.")
    library.load(song_id)
    return {"job": jobs.add(song_id, "split", _opts(quality=quality))["id"]}


@app.post("/api/songs/{song_id}/midi")
def make_midi(song_id: str, engine: str = Body("", embed=True)):
    if library.load(song_id).get("status") != "ready":
        raise MediaError("This song is not finished yet.")
    return {"job": jobs.add(song_id, "midi", _opts(**({"midi_engine": engine} if engine in ("quick", "accurate") else {})))["id"]}


@app.get("/api/songs/{song_id}/midi")
def get_midi(song_id: str, quantize: str = "1/16"):
    if quantize not in midi.STEPS:
        raise ValueError("Unknown quantize step.")
    p = library.folder(song_id) / "midi.json"
    if not p.exists():
        raise HTTPException(404, "No MIDI yet.")
    return JSONResponse(midi.view(library.load(song_id), library.read_json(p), quantize), headers={"Cache-Control": "no-cache"})


@app.post("/api/songs/{song_id}/export")
def do_export(song_id: str, body: dict = Body(...)):
    s = settings.load()
    pick = lambda k, d: body.get(k, d)
    fmt, step = pick("audio_format", s["audio_format"]), pick("quantize", s["quantize"])
    if fmt not in settings.CHOICES["audio_format"] or step not in midi.STEPS:
        raise ValueError("Unknown format.")
    root = str(pick("export_dir", s["export_dir"])).strip()
    mix = body.get("mix")
    gains = {k: min(4.0, max(0.0, float(mix.get(k, 0)))) for k in STEMS} if isinstance(mix, dict) else None
    if gains and not any(gains.values()):
        raise ValueError("Every track is muted, so the mix would be silent.")
    out = export(song_id, root, bool(pick("stems", True)), bool(pick("midi", True)), fmt, step, bool(pick("align_to_bars", s["align_to_bars"])), gains=gains)
    settings.save({"export_dir": root, "audio_format": fmt, "align_to_bars": bool(pick("align_to_bars", s["align_to_bars"]))})
    _opened.add(str(out))
    return {"folder": str(out), "files": sorted(str(p.relative_to(out)).replace("\\", "/") for p in out.rglob("*") if p.is_file())}


# ---------------------------------------------------------------- audio and pictures
@app.get("/api/songs/{song_id}/peaks")
def peaks(song_id: str):
    return FileResponse(library.folder(song_id) / "peaks.bin", media_type="application/octet-stream", headers={"Cache-Control": "no-cache"})


@app.get("/api/songs/{song_id}/cover")
def cover(song_id: str):
    name = library.load(song_id).get("cover")
    if not name:
        raise HTTPException(404, "No cover")
    return FileResponse(library.folder(song_id) / Path(name).name)


@app.get("/api/songs/{song_id}/pcm")
def pcm(song_id: str, start: int, count: int):
    """16-bit samples of all stems and the mix, one channel after the other: vocals L, vocals R, drums L, ... mix R."""
    import soundfile as sf

    if start < 0 or not 0 < count <= SR * 12:
        raise ValueError("Bad range")
    f = library.folder(song_id)
    names = [*STEMS, "mix"]
    out = np.zeros((2 * len(names), count), np.int16)
    for i, s in enumerate(names):
        with sf.SoundFile(f / f"{s}.flac") as a:
            if start < len(a):
                a.seek(start)
                x = a.read(count, dtype="int16", always_2d=True)
                out[2 * i:2 * i + 2, :len(x)] = x.T
    return Response(out.tobytes(), media_type="application/octet-stream", headers={"Cache-Control": "no-store"})


app.mount("/addons", addons.app)
app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
