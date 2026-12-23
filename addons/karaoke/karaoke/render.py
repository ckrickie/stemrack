"""Out of Stemrack: a video with the lyrics in it, an LRC file for music players, and an UltraStar song for singing games."""

from __future__ import annotations

import logging
import re
import subprocess
from pathlib import Path

log = logging.getLogger("stemrack")
FONTS = Path(__file__).resolve().parent.parent / "fonts"
SUNG, UNSUNG = "&H00CD7FF0", "&H00EEF2F6"                  # ASS writes colours as BGR: the pink of the vocals, and white


def _clock(t: float) -> str:
    return f"{int(t // 60):02d}:{t % 60:05.2f}"


def lrc(song: dict, d: dict) -> str:
    out = [f"[ti:{song.get('title', '')}]", f"[ar:{song.get('artist', '')}]", f"[length:{_clock(song['info']['seconds'])}]", "[re:Stemrack Karaoke]"]
    for line in d["lines"]:
        w = line["w"]
        out.append(f"[{_clock(w[0][1])}]" + "".join(f"<{_clock(s)}>{t}" for t, s, _, _ in w).rstrip() + f"<{_clock(w[-1][2])}>")
    return "\n".join(out) + "\n"


def ultrastar(song: dict, folder: Path, d: dict, root: Path, name: str) -> None:
    """One text file plus the instrumental. Reads in UltraStar Deluxe, Vocaluxe, Performous and Pitchlane."""
    from stemrack.media import NO_WINDOW, ffmpeg

    bpm = 300.0                                          # a fine, even grid: 4 ticks per beat are 20 per second
    tick = 60 / bpm / 4
    gap = d["lines"][0]["w"][0][1]
    head = [("TITLE", song.get("title") or "Song"), ("ARTIST", song.get("artist") or "Unknown"), ("LANGUAGE", {"en": "English", "ja": "Japanese", "de": "German", "es": "Spanish", "fr": "French", "ko": "Korean", "it": "Italian"}.get(d["lang"], "")),
            ("CREATOR", "Stemrack Karaoke"), ("MP3", f"{name}.mp3"), ("BPM", f"{bpm:g}"), ("GAP", str(round(gap * 1000)))]
    out = [f"#{k}:{v}" for k, v in head if v]
    notes: dict[int, list] = {}
    for n in d.get("notes") or []:
        notes.setdefault(n[3], []).append(n)
    w, last = 0, -1
    for li, line in enumerate(d["lines"]):
        if li:
            out.append(f"- {max(last, round((line['from'] - gap) / tick))}")
        for k, (text, s, e, _) in enumerate(line["w"]):
            text = text.rstrip() if k + 1 < len(line["w"]) else text.strip()
            own = notes.get(w) or [[s, e - s, 60, w]]
            for i, (a, length, pitch, _) in enumerate(own):
                at = max(last, round((a - gap) / tick), 0)
                n = max(1, round((a + length - gap) / tick) - at)
                show = (" " if k and line["w"][k - 1][0].endswith(" ") else "") + text if i == 0 else "~"
                out.append(f": {at} {n} {pitch - 60} {show}")
                last = at + n
            w += 1
    out.append("E")
    (root / f"{name}.txt").write_text("\n".join(out) + "\n", encoding="utf-8")
    wav = _sound(folder, 0.0)
    try:
        r = subprocess.run([ffmpeg(), "-v", "error", "-nostdin", "-y", "-i", str(wav), "-c:a", "libmp3lame", "-b:a", "256k", str(root / f"{name}.mp3")], capture_output=True, creationflags=NO_WINDOW)
        if r.returncode:
            raise OSError(r.stderr.decode("utf-8", "replace")[-300:])
    finally:
        wav.unlink(missing_ok=True)


def _sound(folder: Path, guide: float) -> Path:
    """Everything but the singer, or with a little of the singer left in."""
    import numpy as np
    import soundfile as sf

    from stemrack import SR, STEMS

    out = folder / "karaoke.wav"
    files = [(sf.SoundFile(folder / f"{s}.flac"), 1.0 if s != "vocals" else guide) for s in STEMS if s != "vocals" or guide > 0]
    try:
        with sf.SoundFile(out, "w", SR, 2, "PCM_16") as f:
            while True:
                part = [(a.read(SR * 10, dtype="float32", always_2d=True), g) for a, g in files]
                n = max(len(x) for x, _ in part)
                if not n:
                    break
                y = np.zeros((n, 2), np.float32)
                for x, g in part:
                    y[:len(x)] += x * g
                f.write(np.clip(y, -1, 1))
    finally:
        for a, _ in files:
            a.close()
    return out


def _t(t: float) -> str:
    t = max(0.0, t)
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def _safe(text: str) -> str:
    return text.replace("\\", "\u29f5").replace("{", "(").replace("}", ")").replace("\n", " ")


def _em(text: str) -> float:
    """Roughly how wide a text is, in heights of the letters."""
    return sum(1.0 if ord(c) > 0x2e7f else 0.21 if c == " " else 0.26 if c in ",.'\u2019!:;il|" else 0.6 if c.isupper() or c.isdigit() else 0.5 for c in text)


def ass(song: dict, d: dict, roman: bool) -> str:
    """The same picture as on the stage: the line that is sung, its reading above it, the next one below. Sizes are for 1920 x 1080."""
    roman = roman and any(w[3] for line in d["lines"] for w in line["w"])
    big, room, up = 104, 1770, 1.31                      # size of the letters, width for a line, and how much taller than its letters this font is
    style = "Style: {},Sofia Sans Semi Condensed,{},{},{},&H0015130F,&H0015130F,{},0,0,0,100,100,0,0,1,{},0,{},60,60,{},1"
    size = lambda px: round(px * up)  # noqa: E731
    out = ["[Script Info]", "ScriptType: v4.00+", "PlayResX: 1920", "PlayResY: 1080", "WrapStyle: 0", "ScaledBorderAndShadow: yes", "", "[V4+ Styles]",
           "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
           style.format("Now", size(big), SUNG, UNSUNG, -1, 6, 2, 118), style.format("Read", size(52), SUNG, UNSUNG, -1, 4, 2, 232), style.format("Next", size(56), "&H38EEF2F6", "&H38EEF2F6", 0, 4, 2, 46),
           style.format("Dots", size(150), SUNG, SUNG, -1, 5, 2, 262 if roman else 202), style.format("Title", size(124), UNSUNG, UNSUNG, -1, 6, 5, 0), "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]

    def sweep(w: list, start: float, k: int, sep: str = "") -> str:
        text, at = "", start
        for i, q in enumerate(w):
            t = (q[k] or q[0]).strip() + sep if k == 3 else q[0]
            wait = max(0, round((q[1] - at) * 100))
            took = max(1, round((q[2] - q[1]) * 100))
            text += (f"{{\\k{wait}}}" if wait else "") + f"{{\\kf{took}}}" + _safe(t if i + 1 < len(w) else t.rstrip())
            at += (wait + took) / 100
        return text

    def fit(text: str, px: int) -> str:                  # one long line gets smaller rather than breaking
        k = min(1.0, room / max(1.0, _em(text) * px))
        return f"\\fs{size(px * max(0.55, k))}" if k < 1 else ""

    def put(layer: int, a: float, b: float, style: str, text: str, tags: str = "") -> None:
        out.append(f"Dialogue: {layer},{_t(a)},{_t(b)},{style},,0,0,0,,{{\\fad(140,120){tags}}}{text}")

    lines = d["lines"]
    if lines and lines[0]["from"] > 2.5:
        name, by = _safe(song.get("title") or ""), _safe(song.get("artist") or "")
        put(0, 0.4, min(6.0, lines[0]["from"] - 0.2), "Title", name + (f"\\N{{\\fs{size(62)}\\b0}}{by}" if by else ""), fit(name, 124))
    for i, line in enumerate(lines):
        a, b, w = line["from"], line["to"], line["w"]
        text = "".join(q[0] for q in w).rstrip()
        put(1, a, b, "Now", sweep(w, a, 0), fit(text, big))
        if roman and any(q[3] for q in w):
            put(1, a, b, "Read", sweep(w, a, 3, " "), fit(" ".join(q[3] or q[0] for q in w), 52))
        nxt = lines[i + 1] if i + 1 < len(lines) else None
        if nxt and nxt["from"] - b < 4:
            text = "".join(q[0] for q in nxt["w"]).rstrip()
            put(0, a, min(b, nxt["from"]), "Next", _safe(text), fit(text, 56))
        begin, before = w[0][1], lines[i - 1]["to"] if i else 0.0
        if begin - before > 2.6:                         # three dots count down to the first word
            t0 = max(a, begin - 3)
            off = [round((begin - k - t0) * 1000) for k in range(3)]
            dots = "".join(f"{{\\alpha&H00&\\t({max(0, o - 120)},{o},\\alpha&HC8&)}}\u2022 " if o > 0 else "{\\alpha&HC8&}\u2022 " for o in off)
            put(1, t0, begin + 0.1, "Dots", dots.rstrip())
    return "\n".join(out) + "\n"


_SHADE = "color=c=0x0f1315:s=16x1080:d=0.04,format=rgba,geq=r=15:g=19:b=21:a='255*clip(0.72*(Y/1080-0.45)/0.3,0,0.72)+255*clip(0.13*(Y/1080-0.75)/0.25,0,0.13)',scale=1920:1080"


def film(song: dict, folder: Path, opts: dict, stage) -> None:
    """The video file. Job "karaoke-video"."""
    import shutil

    from stemrack import library
    from stemrack.media import NO_WINDOW, MediaError, ffmpeg

    from . import video

    s = stage(0.0, 0.05, "Mixing the sound")
    d, seconds = library.read_json(folder / "karaoke.json"), song["info"]["seconds"]
    out = Path(opts["out"])
    wav, sub, part, fonts, back = _sound(folder, float(opts.get("guide") or 0)), folder / "karaoke.ass", out.with_name(out.stem + ".part.mp4"), folder / "karaoke-fonts", folder / "karaoke.png"
    # the filter reads file names in a language of its own, so the names are plain and the tool runs inside the folder
    shutil.copytree(FONTS, fonts, dirs_exist_ok=True)
    sub.write_text(ass(song, d, bool(opts.get("roman", True))), encoding="utf-8-sig")
    pic, cover = video.here(folder), song.get("cover")
    cover = folder / Path(cover).name if cover else None
    quiet = [ffmpeg(), "-v", "error", "-nostdin", "-y"]
    if pic:
        rate = video.rate(pic)
        src = ["-i", pic.name, "-f", "lavfi", "-i", _SHADE]
        look = f"[0:v]scale=1920:1080:force_original_aspect_ratio=decrease:flags=bicubic,pad=1920:1080:-1:-1:color=0x0f1315,setsar=1,fps={rate},tpad=stop_mode=clone:stop=-1[p];[1:v]format=yuva420p[s];[p][s]overlay=eof_action=repeat"
    else:                                                # one still picture, drawn once
        look = "scale=480:270:force_original_aspect_ratio=increase,crop=480:270,boxblur=14:3,scale=1920:1080:flags=bicubic,eq=brightness=-0.2:saturation=1.1"
        first = ["-i", cover.name] if cover and cover.exists() else ["-f", "lavfi", "-i", "color=c=0x2a3339:s=480x270:d=0.04"]
        subprocess.run([*quiet, *first, "-f", "lavfi", "-i", _SHADE, "-filter_complex", f"[0:v]{look if cover and cover.exists() else 'scale=1920:1080'}[p];[p][1:v]overlay,format=rgb24", "-frames:v", "1", back.name], cwd=folder, capture_output=True, creationflags=NO_WINDOW)
        src = ["-i", back.name, "-f", "lavfi", "-i", "anullsrc"]
        look = "[0:v]format=yuv420p,setsar=1,loop=-1:1:0,setpts=N/30/TB,fps=30"
    s = stage(0.05, 1.0, "Drawing the video")
    cmd = [*quiet, "-progress", "pipe:1", *src, "-i", wav.name, "-filter_complex", f"{look},ass=karaoke.ass:fontsdir=karaoke-fonts,format=yuv420p[v]", "-map", "[v]", "-map", "2:a", "-t", f"{seconds:.3f}",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart", str(part.resolve())]
    try:
        p = subprocess.Popen(cmd, cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
        for row in p.stdout:
            m = re.match(r"out_time_us=(\d+)", row)
            if m:
                s(min(1.0, int(m.group(1)) / 1e6 / seconds))
        err = p.stderr.read()
        if p.wait() or not part.exists():
            log.warning("Video: %s", err[-600:])
            raise MediaError("The video could not be written. The details are in the log (Settings, Open log).")
        try:
            part.replace(out)
        except OSError as e:
            raise MediaError("The old video is still open in another program. Close it and try again.") from e
    finally:
        for x in (wav, sub, part, back):
            x.unlink(missing_ok=True)
        shutil.rmtree(fonts, ignore_errors=True)
