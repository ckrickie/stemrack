"""The picture. YouTube links: the video without its sound (the stems are the sound). Files: the file itself, if it has a picture."""

from __future__ import annotations

import logging
import re
import subprocess
from pathlib import Path

log = logging.getLogger("stemrack")
NAMES = ("video.mp4", "video.webm")


def here(folder: Path) -> Path | None:
    return next((folder / n for n in NAMES if (folder / n).exists()), None)


def rate(p: Path) -> str:
    """Pictures per second for the export: those of the video, unless they are odd."""
    from stemrack import media

    say = subprocess.run([media.ffmpeg(), "-hide_banner", "-i", str(p)], capture_output=True, stdin=subprocess.DEVNULL, creationflags=media.NO_WINDOW).stderr.decode("utf-8", "replace")
    m = re.search(r"Video:.*?, ([\d.]+) fps", say)
    return {"23.98": "24000/1001", "29.97": "30000/1001"}.get(m.group(1), m.group(1)) if m and 23.9 <= float(m.group(1)) <= 30 else "30"


def _options(folder: Path, hook) -> dict:
    from stemrack import media

    o = {"quiet": True, "no_warnings": True, "noprogress": True, "logger": media._YtLog(), "progress_hooks": [hook], "retries": 3, "fragment_retries": 3, "socket_timeout": 20,
         "ffmpeg_location": media.ffmpeg(), "overwrites": True, "noplaylist": True, "playlist_items": "1", "cachedir": str(folder.parent.parent / "yt-cache"),
         # H.264 first: every PC plays it in hardware. The small frame rates are enough behind lyrics.
         "format": "bv[vcodec^=avc1][height<=1080][fps<=30]/bv[vcodec^=avc1][height<=1080]/bv[ext=webm][height<=1080]/b[ext=mp4]", "outtmpl": str(folder / "video.%(ext)s")}
    try:
        import deno

        o["js_runtimes"] = {"deno": {"path": deno.find_deno_bin()}}
    except (ImportError, FileNotFoundError):
        pass
    return o


def fetch(song: dict, folder: Path, want: bool = True, on_progress=lambda p: None) -> list[tuple[str, str]]:
    """Downloads the picture into the song's folder. Gives back the captions people wrote for the video: [(language, WebVTT)]."""
    src = song.get("source") or {}
    if src.get("kind") != "url":
        if want and not here(folder):
            _from_file(folder)
        return []
    import yt_dlp
    from yt_dlp.utils import YoutubeDLError

    def hook(d):
        total = d.get("total_bytes") or d.get("total_bytes_estimate")
        if d.get("status") == "downloading" and total:
            on_progress(min(1.0, d.get("downloaded_bytes", 0) / total))

    captions = []
    try:
        with yt_dlp.YoutubeDL(_options(folder, hook)) as y:
            info = y.extract_info(src["url"], download=False)
            if info.get("_type") == "playlist":
                info = next(e for e in info["entries"] if e)
            for lang, forms in (info.get("subtitles") or {}).items():
                url = next((f["url"] for f in forms if f.get("ext") == "vtt" and f.get("url")), None)
                if url and lang != "live_chat" and len(captions) < 8:
                    try:
                        captions.append((lang, y.urlopen(url).read().decode("utf-8", "replace")))
                    except (YoutubeDLError, OSError) as e:
                        log.info("Captions %s: %s", lang, e)
            if want and not here(folder):
                try:
                    y.process_ie_result(info, download=True)
                except YoutubeDLError as e:
                    log.warning("No picture: %s", e)
    except (YoutubeDLError, StopIteration, OSError, KeyError) as e:
        log.warning("Video page: %s", e)
    for p in folder.glob("video.*"):                     # leftovers, or a container no browser plays
        if p.name not in NAMES:
            p.unlink(missing_ok=True)
    return captions


def _from_file(folder: Path) -> None:
    """A video file that was dropped into Stemrack brings its own picture."""
    from stemrack import media

    src = next((p for p in sorted(folder.glob("source.*")) if p.suffix.lower() in (".mp4", ".mkv", ".mov", ".webm")), None)
    if not src:
        return
    say = subprocess.run([media.ffmpeg(), "-hide_banner", "-i", str(src)], capture_output=True, stdin=subprocess.DEVNULL, creationflags=media.NO_WINDOW).stderr.decode("utf-8", "replace")
    m = re.search(r"Stream #\S+.*?: Video: (\w+)(?!.*attached pic)", say)
    if not m:
        return
    fits = m.group(1) in ("h264",)
    out, part = folder / "video.mp4", folder / "video.part.mp4"
    code = ["-c:v", "copy"] if fits else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p", "-vf", "scale='min(1920,iw)':-2"]
    r = subprocess.run([media.ffmpeg(), "-v", "error", "-nostdin", "-y", "-i", str(src), "-map", "0:v:0", "-an", *code, "-movflags", "+faststart", str(part)], capture_output=True, creationflags=media.NO_WINDOW)
    if r.returncode == 0 and part.exists() and part.stat().st_size > 1000:
        part.replace(out)
    else:
        log.warning("No picture from the file: %s", r.stderr.decode("utf-8", "replace")[-300:])
        part.unlink(missing_ok=True)
