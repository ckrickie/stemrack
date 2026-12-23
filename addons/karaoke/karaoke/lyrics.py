"""Finds the words of a song: LRCLIB (a free, open lyrics database) and the video's own captions. What is found has to agree with what is sung."""

from __future__ import annotations

import html
import json
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from urllib.parse import quote, urlencode

log = logging.getLogger("stemrack")
SITE = "https://lrclib.net"


@dataclass
class Found:
    lines: list[str]
    starts: list[float | None] = field(default_factory=list)
    source: str = ""
    note: str = ""


_STAMP = re.compile(r"\[(\d+):(\d+(?:[.:]\d+)?)\]")
_JUNK = re.compile(r"^\s*(?:[\[(\uff08\u3010<][^\])\uff09\u3011>]*[\])\uff09\u3011>]|[\W_]*)\s*$")      # [Chorus], (instrumental), ♪
_CREDIT = re.compile(r"^\s*(?:作词|作曲|编曲|作詞|編曲|lyrics?|written|composed|music|arranged|produced|vocals?)\s*(?:by)?\s*[:：]", re.I)


def tidy(text: str, starts: list[float | None] | None = None) -> tuple[list[str], list[float | None]]:
    """Drops headings, signs and credits. Keeps the line breaks, they are how the song is phrased."""
    out, when = [], []
    lines = text.replace("\r", "").split("\n")
    for i, line in enumerate(lines):
        line = re.sub(r"\s+", " ", unicodedata.normalize("NFC", re.sub(r"[♪♫♬\u200b\ufeff]", "", html.unescape(line)))).strip()
        if not line or _JUNK.match(line) or _CREDIT.match(line):
            continue
        out.append(line)
        when.append(starts[i] if starts else None)
    return out, when


def from_lrc(text: str) -> Found:
    lines, starts = [], []
    for raw in text.replace("\r", "").split("\n"):
        stamps = _STAMP.findall(raw)
        body = re.sub(r"<\d+:\d+(?:\.\d+)?>", "", _STAMP.sub("", raw)).strip()
        for m, s in stamps or []:
            lines.append(body)
            starts.append(int(m) * 60 + float(s.replace(":", ".")))
    order = sorted(range(len(lines)), key=lambda i: starts[i])
    a, b = tidy("\n".join(lines[i] for i in order), [starts[i] for i in order])
    return Found(a, b)


def _ask(path: str, **query) -> list | dict | None:
    from stemrack import __version__
    from stemrack.net import open_url

    url = f"{SITE}{path}?{urlencode(query, quote_via=quote)}"
    try:
        with open_url(url, 15, {"User-Agent": f"Stemrack/{__version__} (https://github.com/ckrickie/stemrack)"}) as r:
            return json.loads(r.read(4_000_000).decode("utf-8"))
    except Exception as e:  # noqa: BLE001 - no lyrics is an answer too, the song can still be written down
        log.info("LRCLIB: %s", e)
        return None


def _bare(title: str) -> str:
    """A title without what people add on YouTube."""
    t = re.sub(r"[\(\[\u3010\uff08][^\)\]\u3011\uff09]*[\)\]\u3011\uff09]", " ", title)
    t = re.split(r"\s+(?:feat\.?|ft\.?|/|\|)\s*", t, flags=re.I)[0]
    return re.sub(r"\s+", " ", t).strip(" -\u2013\"'\u300c\u300d\u300e\u300f") or title.strip()


def lookup(title: str, artist: str, seconds: float) -> list[Found]:
    """Up to six candidates, the likeliest first."""
    name = _bare(title)
    inside = re.findall(r"[\u300c\u300e]([^\u300d\u300f]+)[\u300d\u300f]", title)      # 「song」 in the title of a Japanese video
    tries = [{"track_name": name, "artist_name": artist}] if artist else []
    tries += [{"track_name": x, **({"artist_name": artist} if artist else {})} for x in inside]
    tries += [{"q": f"{name} {artist}".strip()}, {"track_name": inside[0] if inside else name}]
    seen, out = set(), []
    for q in tries:
        got = _ask("/api/search", **q)
        for s in got if isinstance(got, list) else []:
            if s.get("instrumental") or s.get("id") in seen:
                continue
            seen.add(s.get("id"))
            off = abs((s.get("duration") or 0) - seconds)
            f = from_lrc(s["syncedLyrics"]) if s.get("syncedLyrics") else Found(*tidy(s.get("plainLyrics") or ""))
            if len(f.lines) < 3:
                continue
            f.source, f.note = "lrclib", f"{s.get('artistName', '')}: {s.get('trackName', '')}".strip(": ")
            out.append((off > 4, off > 25, not f.starts or f.starts[0] is None, off, f))
        if sum(not x[0] for x in out) >= 3:
            break
    out.sort(key=lambda x: x[:4])
    unique, texts = [], set()
    for *_, f in out:
        key = re.sub(r"\W", "", "".join(f.lines).lower())[:400]
        if key not in texts:
            texts.add(key)
            unique.append(f)
    return unique[:6]


def from_captions(vtt: str) -> Found:
    """WebVTT -> lines with their start."""
    lines, starts = [], []
    for block in re.split(r"\n\s*\n", vtt.replace("\r", "")):
        m = re.search(r"(?:(\d+):)?(\d+):(\d+)[.,](\d+)\s*-->", block)
        if not m:
            continue
        t = int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) + int(m.group(4)) / 10 ** len(m.group(4))
        for line in block[m.end():].split("\n")[1:]:
            line = re.sub(r"<[^>]+>", "", line)
            if line.strip() and (not lines or lines[-1] != line):
                lines.append(line)
                starts.append(t)
                t = None                                 # a second line in the same caption starts somewhere later
    a, b = tidy("\n".join(lines), starts)
    return Found(a, b, "captions")
