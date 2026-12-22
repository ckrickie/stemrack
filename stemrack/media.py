"""Getting audio in: yt-dlp for links, ffmpeg for files, tags and cover art."""

from __future__ import annotations

import logging
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np

from . import SR

log = logging.getLogger("stemrack")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
AUDIO_EXT = {".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".wma", ".aif", ".aiff", ".mp4", ".webm", ".mkv", ".mov"}
MAX_SECONDS = 30 * 60


class MediaError(Exception):
    """A problem the user can act on. The message is shown as is."""


def ffmpeg() -> str:
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def decode(path: Path) -> np.ndarray:
    """Any audio or video file -> float32 (samples, 2) at 44.1 kHz."""
    cmd = [ffmpeg(), "-v", "error", "-nostdin", "-i", str(path), "-map", "0:a:0", "-t", str(MAX_SECONDS + 1),
           "-f", "f32le", "-ac", "2", "-ar", str(SR), "-"]
    r = subprocess.run(cmd, capture_output=True, creationflags=NO_WINDOW)
    if not r.stdout:
        why = r.stderr.decode("utf-8", "replace").strip().splitlines()
        log.warning("ffmpeg: %s", " | ".join(why[-3:]))
        raise MediaError("This file has no readable audio in it.")
    x = np.frombuffer(r.stdout, np.float32).reshape(-1, 2)
    if len(x) > MAX_SECONDS * SR:
        raise MediaError(f"This is longer than {MAX_SECONDS // 60} minutes. Stemrack takes single songs up to that length.")
    if len(x) < 3 * SR:
        raise MediaError("This is shorter than 3 seconds, too short to split.")
    if not np.isfinite(x).all():
        x = np.nan_to_num(x)
    if np.abs(x).max() < 1e-4:
        raise MediaError("This file is silent.")
    return x


def looks_like_url(text: str) -> bool:
    try:
        u = urlsplit(text.strip())
    except ValueError:
        return False
    return u.scheme in ("http", "https") and "." in (u.hostname or "")


def clean_title(title: str, artist: str = "") -> tuple[str, str]:
    """"Artist - Song (Official Video)" -> ("Song", "Artist")."""
    t = re.sub(r"[\(\[\u3010](?:[^\)\]\u3011]*\b)?(?:official|lyrics?|lyric video|music video|audio|visuali[sz]er|mv|m/v|hd|hq|4k)\b[^\)\]\u3011]*[\)\]\u3011]", " ", title or "", flags=re.I)
    t = re.sub(r"\s+", " ", t).strip(" -|\u00b7")
    a = re.sub(r"\s*-\s*Topic$", "", artist or "").strip()
    m = re.match(r"^(.{1,60}?)\s+[-\u2013\u2014]\s+(.{1,150})$", t)
    if m and (not a or m.group(1).casefold() in a.casefold() or a.casefold() in m.group(1).casefold()):
        return m.group(2).strip(), m.group(1).strip()
    return t or (title or "").strip() or "Untitled", a


class _YtLog:
    def debug(self, m): pass
    def info(self, m): pass
    def warning(self, m): log.info("yt-dlp: %s", m)
    def error(self, m): log.warning("yt-dlp: %s", m)


def _explain(err: str) -> str:
    e = re.sub(r"\x1b\[[0-9;]*m", "", err)
    low = e.lower()
    if "not a bot" in low or "too many requests" in low or "http error 429" in low:
        return "YouTube refused the download because it takes this connection for a bot. Try again later, or drop the audio file in instead."
    if "private video" in low:
        return "This video is private."
    if "age" in low and "confirm" in low:
        return "This video is age-restricted, so it can't be downloaded without a login."
    if "not available in your country" in low or "geo" in low and "restrict" in low:
        return "This video is blocked in your country."
    if "video unavailable" in low or "has been removed" in low or "404" in low:
        return "There is no video at this link."
    if "unsupported url" in low:
        return "Stemrack can't download from this site."
    if "timed out" in low or "getaddrinfo" in low or "name resolution" in low or "unable to connect" in low or "connection" in low:
        return "No connection to this site. Check your internet."
    if "drm" in low:
        return "This is copy-protected and can't be downloaded."
    return "The download failed. YouTube changes often: open Settings, press Check for updates, then try again."


def download(url: str, folder: Path, on_progress=lambda p: None) -> dict:
    """Best audio of one video into folder/source.<ext>. Returns path, title, artist, cover, page."""
    import yt_dlp
    from yt_dlp.utils import YoutubeDLError

    def hook(d):
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            if total:
                on_progress(min(1.0, d.get("downloaded_bytes", 0) / total))

    opts = {"format": "bestaudio/best", "outtmpl": str(folder / "source.%(ext)s"), "noplaylist": True, "playlist_items": "1",
            "quiet": True, "no_warnings": True, "noprogress": True, "logger": _YtLog(), "progress_hooks": [hook],
            "retries": 3, "fragment_retries": 3, "socket_timeout": 20, "ffmpeg_location": ffmpeg(), "overwrites": True,
            "writethumbnail": False, "cachedir": str(folder.parent.parent / "yt-cache")}
    try:
        import deno      # YouTube needs a JavaScript runtime since late 2025; this wheel brings one along

        opts["js_runtimes"] = {"deno": {"path": deno.find_deno_bin()}}
    except (ImportError, FileNotFoundError):
        log.warning("No Deno found, YouTube may refuse")
    try:
        with yt_dlp.YoutubeDL(opts) as y:
            info = y.extract_info(url, download=False)
            if info.get("_type") == "playlist":
                entries = [e for e in (info.get("entries") or []) if e]
                if not entries:
                    raise MediaError("There is no video at this link.")
                info = entries[0]
            if info.get("is_live"):
                raise MediaError("This is a live stream. Wait until it is over.")
            if (info.get("duration") or 0) > MAX_SECONDS:
                raise MediaError(f"This is longer than {MAX_SECONDS // 60} minutes. Stemrack takes single songs up to that length.")
            info = y.process_ie_result(info, download=True)
    except YoutubeDLError as e:
        log.warning("Download failed: %s", e)
        raise MediaError(_explain(str(e))) from e
    files = sorted((p for p in folder.glob("source.*") if p.suffix not in (".part", ".ytdl")), key=lambda p: -p.stat().st_size)
    if not files:
        raise MediaError("The download finished without a file. Try again.")
    title, artist = clean_title(info.get("track") or info.get("title") or "", info.get("artist") or info.get("uploader") or info.get("channel") or "")
    cover = None
    thumbs = [t for t in (info.get("thumbnails") or []) if t.get("url")]
    if info.get("thumbnail") or thumbs:
        cover = _fetch_cover(info.get("thumbnail") or thumbs[-1]["url"], folder)
    return {"path": files[0], "title": title, "artist": artist, "cover": cover, "page": info.get("webpage_url") or url}


def _fetch_cover(url: str, folder: Path) -> str | None:
    import urllib.request

    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=15) as r:
            return _save_cover(r.read(8_000_000), folder)
    except (OSError, ValueError):
        return None


def _save_cover(data: bytes, folder: Path) -> str | None:
    kind = ".jpg" if data[:3] == b"\xff\xd8\xff" else ".png" if data[:8] == b"\x89PNG\r\n\x1a\n" else ".webp" if data[8:12] == b"WEBP" else None
    if not kind:
        return None
    (folder / f"cover{kind}").write_bytes(data)
    return f"cover{kind}"


def read_tags(path: Path, folder: Path, original_name: str = "") -> dict:
    """Title, artist and embedded cover of a file; falls back to its name."""
    title = artist = ""
    cover = None
    try:
        import mutagen

        f = mutagen.File(str(path))
        if f is not None:
            easy = mutagen.File(str(path), easy=True)
            if easy is not None and easy.tags:
                title = str((easy.tags.get("title") or [""])[0]).strip()
                artist = str((easy.tags.get("artist") or [""])[0]).strip()
            art = None
            if getattr(f, "pictures", None):
                art = f.pictures[0].data
            elif f.tags is not None:
                for k in list(f.tags.keys()):
                    if str(k).startswith("APIC"):
                        art = f.tags[k].data
                        break
                    if k == "covr" and f.tags[k]:
                        art = bytes(f.tags[k][0])
                        break
            if art:
                cover = _save_cover(art, folder)
    except Exception as e:  # noqa: BLE001 - broken tags must never stop an import
        log.info("Tags of %s unreadable: %s", path.name, e)
    if not title:
        stem = Path(original_name or path.name).stem.replace("_", " ")
        title, artist = clean_title(stem, artist)
    return {"title": title, "artist": artist, "cover": cover}


if __name__ == "__main__":  # python -m stemrack.media <file>: quick decode check
    print(decode(Path(sys.argv[1])).shape)
