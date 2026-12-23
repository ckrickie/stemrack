"""The karaoke add-on without its big models."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

import test_units  # noqa: F401 - sets a folder of its own for the data

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "addons" / "karaoke"))

from karaoke import align, lyrics, render, routes, sounds, work  # noqa: E402
from stemrack import addons  # noqa: E402

VOCAB = {p: i for i, p in enumerate(["<pad>", *"a b d e f h i j k l m n o p r s t u v w z ə ɛ ɪ ɔ ʊ ʌ æ ɑː iː uː ɔː eɪ aɪ oʊ aʊ θ ð ʃ tʃ dʒ ŋ ɹ ɡ ɯ ɾ ɕ tɕ ts".split()])}


class Ear(align.Ear):
    def __init__(self):
        self.learn(VOCAB)


def heard(marks: list[tuple[int, float]], seconds: float) -> np.ndarray:
    """What the network would give for sounds at these times: short peaks, silence in between."""
    x = np.full((int(seconds * 50), len(VOCAB)), -9.0, np.float32)
    x[:, 0] = -0.05
    for i, t in marks:
        x[int(t * 50), i], x[int(t * 50), 0] = -0.1, -4
    return x


def test_every_addon_is_complete():
    for a in addons.known():
        assert a["id"] == "karaoke" and not a["installed"] and a["actions"] and a["about"] and a["download"]
        assert (ROOT / "addons" / a["id"] / "web" / f"{a['id']}.js").exists() and addons.owner(a["actions"][0]) == a["id"]
    with pytest.raises(ValueError):
        addons._home("../../windows")


def test_words_land_where_they_are_sung():
    ear, at = Ear(), [1.0, 1.6, 2.4, 5.0, 5.5, 6.3]
    ly = align.Lyrics(["bad dab bed", "bad dab bed"], "en", ear)
    marks = [(i, t + 0.08 * k + align.LEAD) for w, t in zip(["bæd", "dæb", "bɛd"] * 2, at) for k, i in enumerate(VOCAB[c] for c in w)]
    x = np.random.default_rng(1).normal(0, 1e-4, 8 * 16000).astype(np.float32)
    for t in at:
        x[int(t * 16000):int((t + 0.4) * 16000)] += 0.2 * np.sin(np.arange(6400) / 9)
    got = align.align(ly, heard(marks, 8), x, [], [])
    assert np.abs(np.array([g[0] for g in got]) - at).max() < 0.05
    assert all(a < b for a, b, _ in got)


def test_a_line_is_not_torn_apart():
    """The last word is hardly heard where it belongs, but the same word is sung again ten seconds later."""
    ear = Ear()
    ly = align.Lyrics(["bad dab bed dad"], "en", ear)
    marks = [(VOCAB[c], t + 0.08 * k + align.LEAD) for w, t in (("bæd", 1.0), ("dæb", 1.6), ("bɛd", 2.4), ("dæd", 14.0)) for k, c in enumerate(w)]
    lp = heard(marks, 18)
    for k, c in enumerate("dæd"):
        lp[int((3.1 + 0.08 * k) * 50), VOCAB[c]] = -3.5
    x = np.zeros(18 * 16000, np.float32)
    x[16000:16000 * 4] = 0.1
    assert align.align(ly, lp, x, [], [])[-1][0] < 4


def test_repeats_are_no_fixed_points():
    la, other = [1, 2] * 9, [3, 4, 5, 6, 7, 8, 9, 10]
    ok = align.alone(np.array(other + la + other))
    assert ok[:7].all() and ok[-7:].all() and not ok[9:25].any()


def test_match_finds_the_same_sounds():
    a, b = [1, 2, 3, 4, 5, 6, 7], [9, 9, 1, 2, 3, 8, 5, 6, 7]
    assert align.match(a, b).tolist() == [2, 3, 4, -1, 6, 7, 8]


def test_spelling():
    assert sounds.guess("夜の電車") == "ja" and sounds.guess("안녕 하세요") == "ko" and sounds.guess("hello there") not in ("ja", "ko", "zh")
    assert sounds.kana("きょうはがっこう")[1] == "kyouhagakkou" and sounds.kana("コーヒー")[1] == "koohii"
    word, sound, reading = sounds.spell("Straße im Schnee", "de")[0]
    assert word == "Straße " and "ʃ" in sound and "s" in sound and not reading
    assert "".join(w for w, _, _ in sounds.spell("One, two  - three", "en")).startswith("One, two")


def test_lyrics_files():
    f = lyrics.from_lrc("[ti:x]\n[00:12.50]First line\n[00:15.00][00:40.00]Chorus\n[00:20.00]♪\n[00:22.10](instrumental)\n")
    assert f.lines == ["First line", "Chorus", "Chorus"] and f.starts == [12.5, 15, 40]
    c = lyrics.from_captions("WEBVTT\n\n00:01.000 --> 00:03.000\n<b>Hello</b>\nthere\n\n00:00:04.500 --> 00:00:06.000\nAgain\n")
    assert c.lines == ["Hello", "there", "Again"] and c.starts == [1, None, 4.5]
    assert lyrics._bare("Song Name (Official Video) [4K] feat. Someone") == "Song Name"


def test_lines_break_where_the_singer_breathes():
    words = [["one,", "", 0.0, 0.4, 0, 0], ["two", "", 0.5, 0.9, 0, 0], ["three", "", 1.0, 1.4, 0, 0], ["four.", "", 3.6, 4.0, 0, 0], ["five", "", 4.1, 4.5, 0, 0], ["six,", "", 4.6, 5.0, 0, 0]]
    lines = ["".join(w[0] for w in line) for line in work._break(words, "en")]
    assert lines == ["One, two three", "Four. five six"]
    long = [[f"word{i} ", "", i * 0.5 + (1 if i > 5 else 0), i * 0.5 + 0.4 + (1 if i > 5 else 0), 0, 0] for i in range(12)]
    assert [len(p) for p in work._halve(long, 46)] == [6, 6]


def test_lines_are_shown_before_they_are_sung():
    out = work.show_times([[["a", 5.0, 6.0, ""]], [["b", 6.2, 7.0, ""]], [["c", 20.0, 21.0, ""]]], 30)
    assert out[0]["from"] < 5 and all(q["from"] <= q["w"][0][1] and q["to"] >= q["w"][-1][2] for q in out)
    assert all(a["to"] <= b["from"] + 1e-6 for a, b in zip(out, out[1:])) and out[2]["from"] < 17


def test_files_for_other_programs(tmp_path):
    song = {"title": "T {x}", "artist": "A", "info": {"seconds": 12.0}}
    d = {"lang": "en", "lines": [{"from": 3.0, "to": 6.0, "w": [["Hello ", 4.0, 4.5, ""], ["you", 4.6, 5.5, ""]]}, {"from": 6.5, "to": 9.0, "w": [["Again", 7.0, 8.0, ""]]}], "notes": [[4.0, 0.5, 62, 0], [4.6, 0.4, 64, 1], [5.0, 0.5, 66, 1], [7.0, 1.0, 60, 2]]}
    assert "[00:04.00]<00:04.00>Hello <00:04.60>you<00:05.50>" in render.lrc(song, d)
    text = render.ass(song, d, True)
    assert "T {x}" not in text and "T (x)" in text
    assert text.count("Dialogue:") == 5                  # the title, both lines, the second one announced below the first, and dots before the first
    assert "\\k100" in text and "\\kf50" in text


def test_the_page_cannot_ask_for_anything_odd():
    assert "" in routes.LANGS and "ja" in routes.LANGS
    json.dumps(sorted(routes.LANGS))
