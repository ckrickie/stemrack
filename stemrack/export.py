"""Writes a song to the folder the user picked: stems, MIDI and a text sheet, all starting at the same bar line."""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

from . import SR, STEMS, library, midi
from .media import NO_WINDOW, MediaError, ffmpeg
from .paths import safe_name

BLOCK = SR * 20


def stamp(t: float) -> str:
    return f"{int(t // 60)}:{t % 60:04.1f}"


def bpm_text(bpm: float | None) -> str:
    return "?" if bpm is None else f"{bpm:.2f}".rstrip("0").rstrip(".")


def target(song: dict, root: Path) -> Path:
    name = f"{song['artist']} - {song['title']}" if song.get("artist") else song["title"]
    info = song["info"]
    bpm = bpm_text((info.get("grid") or {}).get("bpm"))
    return root / f"{safe_name(name)} ({bpm} BPM, {info['key']['key']})"


def _stem(src: Path, dst: Path, fmt: str, pad: float) -> None:
    import soundfile as sf

    lead = int(round(pad * SR))
    with sf.SoundFile(src) as f:
        if lead < 0:
            f.seek(-lead)
        silence = np.zeros((max(0, lead), 2), np.int16)
        if fmt == "mp3":
            p = subprocess.Popen([ffmpeg(), "-v", "error", "-y", "-f", "s16le", "-ar", str(SR), "-ac", "2", "-i", "-", "-b:a", "320k", str(dst)],
                                 stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
            try:
                p.stdin.write(silence.tobytes())
                for b in f.blocks(BLOCK, dtype="int16", always_2d=True):
                    p.stdin.write(b.tobytes())
                p.stdin.close()
            except OSError:
                pass
            if p.wait():
                raise MediaError("Writing the MP3 failed. Is the disk full or the file open in another program?")
            return
        with sf.SoundFile(dst, "w", SR, 2, "PCM_16", format=fmt.upper()) as o:
            o.write(silence)
            for b in f.blocks(BLOCK, dtype="int16", always_2d=True):
                o.write(b)


def sheet(song: dict, bars: int, pad: float, align: bool) -> str:
    info = song["info"]
    g = info.get("grid")
    out = [song["title"] + (f" by {song['artist']}" if song.get("artist") else ""), ""]
    out.append(f"Tempo   {bpm_text(g['bpm']) if g else 'none found'} BPM" + ("" if not g or g["steady"] else " (changes, see below)"))
    out.append(f"Metre   {g['meter']}/4" if g else "Metre   none found")
    out.append(f"Key     {info['key']['key']} (Camelot {info['key']['camelot']})")
    out.append(f"Volume  {info['lufs']} LUFS")
    out.append("")
    if align and g:
        out += [f"Set the project to {bpm_text(g['bpm'])} BPM and drop every file at bar 1.",
                f"The first downbeat of the song is then on bar {bars + 1}." + (f" {pad:.3f} s of silence were added in front for that." if pad > 0.001 else ""), ""]
    out.append(f"{'Part':<18}{'Time':<16}{'Bars':<7}{'BPM':<9}{'Key':<11}{'Camelot':<9}Chords")
    for p in info["parts"]:
        ch = []
        for c in info["chords"]:
            if c["name"] and c["start"] < p["end"] - 0.05 and c["end"] > p["start"] + 0.05:
                ch.append(c["name"])
        out.append(f"{p['name']:<18}{stamp(p['start']) + ' - ' + stamp(p['end']):<16}{p['bars'] or '':<7}{bpm_text(p['bpm']):<9}{p['key']:<11}{p['camelot']:<9}{' '.join(ch[:16])}{' ...' if len(ch) > 16 else ''}")
    return "\n".join(out) + "\n"


def export(song_id: str, root: str, stems: bool, notes: bool, fmt: str, quantize: str, align: bool, on_progress=lambda p: None) -> Path:
    song = library.load(song_id)
    src = library.folder(song_id)
    if song.get("status") != "ready":
        raise MediaError("This song is not finished yet.")
    base = Path(root).expanduser()
    if not base.is_absolute():
        raise MediaError("Give the full path of the folder, for example C:\\Users\\you\\Music\\Stemrack.")
    out = target(song, base)
    try:
        out.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise MediaError(f"Can't write to {base}. Choose another folder.") from e
    tl = midi.Timeline(song["info"].get("grid"), song["info"]["seconds"])
    bars, pad = tl.lead_in() if align and song["info"].get("grid") else (0, 0.0)
    try:
        live = song["info"].get("live") or {}
        jobs = [s for s in STEMS if live.get(s, True)] if stems else []
        if stems:
            (out / "Stems").mkdir(exist_ok=True)
            for i, s in enumerate(jobs):
                on_progress(i / (len(jobs) + 1))
                _stem(src / f"{s}.flac", out / "Stems" / f"{i + 1} {midi.LABEL[s]}.{fmt}", fmt, pad)
        if notes:
            m = library.read_json(src / "midi.json")
            tracks = {s: n for s, n in m["tracks"].items() if n}
            (out / "MIDI").mkdir(exist_ok=True)
            midi.write(out / f"{safe_name(song['title'], limit=60)} - all tracks.mid", song, tracks, quantize, align)
            for i, s in enumerate(s for s in STEMS if s in tracks):
                midi.write(out / "MIDI" / f"{i + 1} {midi.LABEL[s]}.mid", song, {s: tracks[s]}, quantize, align)
        (out / "Song info.txt").write_text(sheet(song, bars, pad, align), encoding="utf-8-sig")
    except FileNotFoundError as e:
        raise MediaError("The MIDI is not made yet. Press Convert to MIDI first.") from e
    except PermissionError as e:
        raise MediaError(f"{Path(e.filename or '').name} is open in another program. Close it there and export again.") from e
    except OSError as e:
        raise MediaError(f"Writing failed: {e.strerror or e}") from e
    on_progress(1.0)
    return out
