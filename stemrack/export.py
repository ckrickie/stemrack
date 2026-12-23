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


def _write(dst: Path, fmt: str, pad: float, parts) -> None:
    """16-bit audio, block by block, into a file. pad: seconds of silence in front, below zero cuts them off."""
    import soundfile as sf

    lead = int(round(pad * SR))

    def shifted():
        cut = max(0, -lead)
        if lead > 0:
            yield np.zeros((lead, 2), np.int16)
        for x in parts:
            if cut:
                cut, x = max(0, cut - len(x)), x[cut:]
            if len(x):
                yield x

    if fmt != "mp3":
        with sf.SoundFile(dst, "w", SR, 2, "PCM_16", format=fmt.upper()) as o:
            for x in shifted():
                o.write(x)
        return
    p = subprocess.Popen([ffmpeg(), "-v", "error", "-y", "-f", "s16le", "-ar", str(SR), "-ac", "2", "-i", "-", "-b:a", "320k", str(dst)],
                         stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
    try:
        for x in shifted():
            p.stdin.write(x.tobytes())
        p.stdin.close()
    except OSError:
        pass
    if p.wait():
        raise MediaError("Writing the MP3 failed. Is the disk full or the file open in another program?")


def _stem(src: Path, dst: Path, fmt: str, pad: float) -> None:
    import soundfile as sf

    with sf.SoundFile(src) as f:
        _write(dst, fmt, pad, f.blocks(BLOCK, dtype="int16", always_2d=True))


def mix_name(gains: dict[str, float]) -> str:
    """What people call it: the song without its singer, or the singer alone."""
    on = {s for s, g in gains.items() if g > 0}
    return "Acapella" if on == {"vocals"} else "Instrumental" if on and "vocals" not in on and len(on) == len(STEMS) - 1 else "Mix"


def _mix(src: Path, dst: Path, fmt: str, pad: float, gains: dict[str, float]) -> None:
    """Everything that is heard, at the volumes of the mixer, in one file. Turned down as a whole where it would be too loud for the file."""
    import soundfile as sf

    files = [(sf.SoundFile(src / f"{s}.flac"), g) for s, g in gains.items() if g > 0]

    def blocks():
        for f, _ in files:
            f.seek(0)
        while True:
            got = [(f.read(BLOCK, dtype="float32", always_2d=True), g) for f, g in files]
            n = max((len(x) for x, _ in got), default=0)
            if not n:
                return
            y = np.zeros((n, 2), np.float32)
            for x, g in got:
                y[:len(x)] += x * g
            yield y

    try:
        top = max((float(np.abs(y).max()) for y in blocks()), default=0.0)
        k = 32767 * min(1.0, 0.985 / max(top, 1e-9))
        _write(dst, fmt, pad, ((y * k).round().astype(np.int16) for y in blocks()))
    finally:
        for f, _ in files:
            f.close()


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


def export(song_id: str, root: str, stems: bool, notes: bool, fmt: str, quantize: str, align: bool, on_progress=lambda p: None, gains: dict[str, float] | None = None) -> Path:
    """gains: volume of every stem, for one file with all of them together."""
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
        if gains:
            _mix(src, out / f"{safe_name(song['title'], limit=60)} - {mix_name(gains)}.{fmt}", fmt, pad, gains)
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
