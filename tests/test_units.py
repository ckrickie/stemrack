"""Everything that works without the big sound models."""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

os.environ["STEMRACK_HOME"] = tempfile.mkdtemp(prefix="stemrack-test-")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import mido  # noqa: E402
import numpy as np  # noqa: E402
import pytest  # noqa: E402
import soundfile as sf  # noqa: E402

from stemrack import SR, STEMS, analysis, export, grid, library, media, midi, paths, sections, settings, tonality, transcribe  # noqa: E402


# ---------------------------------------------------------------- beat grid
def logits(beats, downs, seconds, miss=(), jitter=0.004, seed=0):
    """What the beat network would say about a song with these beats."""
    rng = np.random.default_rng(seed)
    n = int(seconds * grid.FPS) + 1
    t = np.arange(n) / grid.FPS
    out = []
    for marks in (beats, downs):
        x = np.full(n, -6.0)
        for i, b in enumerate(marks):
            if i in miss:
                continue
            c = b + grid.LATENCY + rng.normal(0, jitter)
            near = np.abs(t - c) < 0.06
            x[near] = np.maximum(x[near], 5 - ((t[near] - c) / 0.02) ** 2 * 3)
        out.append(x)
    return out


@pytest.mark.parametrize("bpm", [70, 92.5, 128, 174, 200])
def test_steady_tempo_is_exact(bpm):
    beats = 0.73 + np.arange(int(200 * bpm / 60)) * 60 / bpm
    g = grid.build(*logits(beats, beats[::4], 201, miss=set(range(40, 72)) | {5, 9}), 201)
    assert g.steady and g.meter == 4
    assert abs(g.bpm - bpm) < 0.02
    assert np.abs(g.downs[:, None] - beats[::4][None]).min(0).max() < 0.012, "every downbeat found, even where no beat was heard"


def test_tempo_change_makes_two_pieces():
    a = 0.5 + np.arange(200) * 60 / 130
    b = a[-1] + 60 / 130 + np.arange(150) * 60 / 95
    beats = np.concatenate([a, b])
    g = grid.build(*logits(beats, beats[::4], beats[-1] + 1), beats[-1] + 1)
    assert [round(p["bpm"], 1) for p in g.pieces] == [130.0, 95.0]
    assert abs(g.pieces[1]["start"] - b[0]) < 0.7


def test_odd_bar_and_waltz():
    beats = np.arange(240) * 0.5 + 0.2
    downs = np.concatenate([beats[:80:4], beats[82::4]])                  # one bar of 2/4 in the middle
    g = grid.build(*logits(beats, downs, 121), 121)
    assert np.abs(g.downs[:, None] - downs[None]).min(0).max() < 0.02
    w = grid.build(*logits(beats, beats[::3], 121), 121)
    assert w.meter == 3


def test_no_beat_at_all():
    assert grid.build(np.full(3000, -5.0), np.full(3000, -5.0), 60) is None


@pytest.mark.parametrize("factor", [2, 0.5])
def test_double_and_half(factor):
    beats = 0.4 + np.arange(160) * 0.6
    g = grid.build(*logits(beats, beats[::4], 97), 97)
    s = grid.scale(g, factor)
    assert abs(s.bpm - 100 * factor) < 0.05
    assert np.allclose(np.diff(s.beats), 0.6 / factor, atol=1e-3)
    assert set(np.round(s.downs, 2)) <= set(np.round(np.concatenate([g.downs, (g.downs[1:] + g.downs[:-1]) / 2]), 2)), "bar lines stay on bar lines or their middle"
    assert (np.diff(np.nonzero(s.place == 0)[0]) == 4).all()


def test_frenchcore_is_not_counted_at_half_speed():
    g = grid.build(*logits(np.arange(0.3, 100, 0.6), np.arange(0.3, 100, 2.4), 100), 100)
    kick = np.zeros(10000)
    kick[(np.arange(0.3, 100, 0.3) * 100).astype(int)] = 1.0
    assert analysis.is_double_time(g, kick)
    kick[:] = 0
    kick[(np.arange(0.3, 100, 1.2) * 100).astype(int)] = 1.0
    assert not analysis.is_double_time(g, kick)


# ---------------------------------------------------------------- key and chords
def chroma_of(names):
    shapes = {"": (0, 4, 7), "m": (0, 3, 7)}
    out = []
    for n in names:
        minor = n.endswith("m")
        r = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11, "Bb": 10, "Eb": 3, "Ab": 8, "Db": 1, "Gb": 6, "F#": 6}[n.rstrip("m")]
        v = np.full(12, 0.03)
        for x in shapes["m" if minor else ""]:
            v[(r + x) % 12] = 1.0
        out.append(v)
    return np.array(out)


def test_key_and_modulation():
    song = ["Am", "Dm", "E", "Am"] * 6 + ["Bbm", "Ebm", "F", "Bbm"] * 6
    path, _ = tonality.key_path(chroma_of(song), np.ones(len(song)))
    names = [tonality.key_name(k) for k in path]
    assert names[4] == "A minor" and names[-4] == "Bb minor"
    assert abs(names.index("Bb minor") - 24) <= 1


@pytest.mark.parametrize("song, key", [(["Am", "F", "Dm", "E"], "A minor"), (["Ab", "Db", "Bbm", "Eb"], "Ab major"), (["C", "G", "Am", "F"], "C major"), (["Em", "C", "Am", "B"], "E minor")])
def test_chords_decide_between_neighbouring_keys(song, key):
    """Am F Dm E has as many notes of D minor as of A minor. The E major chord settles it."""
    song = song * 6
    c, n = chroma_of(song), len(song)
    chords = tonality.chord_path(c, np.zeros_like(c), np.ones(n), None)
    path, _ = tonality.key_path(c, np.ones(n), tonality.chord_votes(chords, np.arange(n), n))
    assert {tonality.key_name(k) for k in path} == {key}


def test_camelot():
    assert tonality.camelot(tonality.key_index("A minor")) == "8A"
    assert tonality.camelot(tonality.key_index("C major")) == "8B"
    assert tonality.camelot(tonality.key_index("Eb minor")) == "2A"


def test_chords():
    song = ["Am", "F", "C", "G"] * 4
    c = chroma_of(song)
    bass = np.zeros_like(c)
    for i, n in enumerate(song):
        bass[i, {"A": 9, "F": 5, "C": 0, "G": 7}[n[0]]] = 1
    keys = np.full(len(song), tonality.key_index("A minor"))
    assert [tonality.chord_name(i, 21) for i in tonality.chord_path(c, bass, np.ones(len(song)), keys)] == song


def test_parts_follow_the_arrangement():
    levels = np.full((40, 6), -60.0)
    levels[:, STEMS.index("piano")] = -12
    for a, b in ((8, 24), (32, 40)):
        levels[a:b, STEMS.index("drums")] = -3
        levels[a:b, STEMS.index("bass")] = -5
    levels[8:24, 0] = -4
    f = sections.features(sections.arrangement(levels), np.tile(np.eye(12)[0], (40, 1)), np.zeros(40, int))
    assert sections.boundaries(f) == [0, 8, 24, 32, 40]


def test_parts_when_guitar_and_piano_are_inside_other():
    """Everything plays all the time, only the drums strike twice as often in the chorus and "other" gets brighter."""
    levels = np.full((32, 6), -5.0)
    levels[:, [STEMS.index("guitar"), STEMS.index("piano")]] = -80
    struck, bands = np.full((32, 3), 0.01), np.tile([1.0, 1.0, 1.0, 0.1, 0.01, 0.001], (32, 1))
    for a, b in ((8, 16), (24, 32)):
        struck[a:b, 0] *= 2
        bands[a:b, 4:] *= 10
    more = sections.texture(bands, struck, levels)
    where = lambda plays: sections.boundaries(sections.features(plays, np.tile(np.eye(12)[0], (32, 1)), np.zeros(32, int)))  # noqa: E731
    assert where(sections.arrangement(levels)) == [0, 32]
    plays = sections.arrangement(levels, more)
    assert where(plays) == [0, 8, 16, 24, 32]
    assert sections._groups(plays, [0, 8, 16, 24, 32], np.ones((32, 12))) == [0, 1, 0, 1]


def test_texture_hears_pitch_and_strokes():
    t = np.arange(8 * 22050) / 22050
    other = np.where(t < 4, np.sin(2 * np.pi * 150 * t), np.sin(2 * np.pi * 3000 * t)).astype(np.float32)
    drums = np.zeros_like(other)
    for at in np.concatenate([np.arange(0, 4, 0.5), np.arange(4, 8, 0.25)]):
        i = int(at * 22050)
        drums[i:i + 500] = np.random.default_rng(1).normal(0, 0.2, 500)
    bands, struck = analysis.texture({"drums": drums, "bass": drums * 0, "other": other}, np.arange(0, 9, 2.0))
    assert bands.shape == (4, 6) and struck.shape == (4, 3)
    assert list(bands.argmax(1)) == [0, 0, 4, 4]
    assert struck[3, 0] / struck[1, 0] == pytest.approx(2, abs=0.1) and not struck[:, 1].any()


# ---------------------------------------------------------------- notes and files
def info(bpm=120.0, lead=0.8, seconds=60.0, meter=4):
    beats = np.arange(lead % (60 / bpm), seconds, 60 / bpm)
    first = int(round((lead - beats[0]) / (60 / bpm)))
    g = {"beats": beats.tolist(), "place": [int((i - first) % meter) for i in range(len(beats))], "meter": meter, "bpm": bpm, "steady": True,
         "pieces": [{"start": 0, "end": seconds, "bpm": bpm}]}
    k = {"key": "Bb minor", "camelot": "3A", "second": "Db major", "clarity": 1}
    parts = [{"name": "Intro", "start": 0.0, "end": lead + 16.0, **k}, {"name": "Chorus", "start": lead + 16.0, "end": seconds, **k}]
    return analysis.retime({"seconds": seconds, "lufs": -9.0, "key": k, "chords": [{"start": 0, "end": seconds, "name": "Bbm"}], "parts": parts, "grid": g})


def absolute(track, tpb, tempo):
    t, out = 0, []
    for m in track:
        t += m.time
        if m.type == "note_on":
            out.append((round(mido.tick2second(t, tpb, tempo), 4), m.note))
    return out


@pytest.mark.parametrize("bpm,lead", [(120, 0.8), (174, 0.73), (92, 3.9), (128, 0.0)])
def test_midi_lines_up_with_the_exported_audio(tmp_path, bpm, lead):
    i = info(bpm, lead)
    song = {"title": "T\u00e4st", "info": i}
    beat = 60 / bpm
    notes = [[lead + k * beat / 4 + 0.007, lead + k * beat / 4 + 0.1, 60 + k % 5, 90] for k in range(40)]
    midi.write(tmp_path / "a.mid", song, {"bass": notes}, "1/16", True)
    m = mido.MidiFile(tmp_path / "a.mid")
    tempo = next(x.tempo for x in m.tracks[0] if x.type == "set_tempo")
    assert abs(mido.tempo2bpm(tempo) - bpm) < 0.001
    bars, pad = midi.Timeline(i["grid"], i["seconds"]).lead_in()
    got = absolute(m.tracks[1], m.ticks_per_beat, tempo)
    assert len(got) == 40
    for (t, _), k in zip(got, range(40)):
        assert abs(t - (lead + k * beat / 4 + pad)) < 0.002, "note and padded audio at the same moment"
    at = got[0][0] / (4 * beat)
    assert abs(at - round(at)) < 0.001 and round(at) >= bars, "the downbeat sits on a bar line"
    assert -0.021 < pad < 4 * beat
    assert [x.text for x in m.tracks[0] if x.type == "marker"] == ["Intro", "Chorus"]
    assert next(x.key for x in m.tracks[0] if x.type == "key_signature") == "Bbm"


def test_quantize_removes_a_constant_lag():
    tl = midi.Timeline(info()["grid"], 60)
    notes = [[0.8 + k * 0.125 + 0.055, 0.8 + k * 0.125 + 0.15, 60, 80] for k in range(60)]      # 55 ms late, a sixteenth is 125 ms
    rows = midi.on_grid(notes, tl, "1/16")
    assert [round((r[0] - rows[0][0]) * 4) for r in rows] == list(range(60))
    assert abs(rows[0][0] % 0.25) < 1e-6
    assert all(a[0] + a[1] <= b[0] + 1e-6 for a, b in zip(rows, rows[1:])), "same pitch never overlaps itself"
    loose = midi.on_grid(notes, tl, "off")
    assert abs(tl.time(loose[7][0]) - notes[7][0]) < 1e-3


def test_same_riff_same_pattern():
    i = info(120, 0.0, 64.0)
    tl = midi.Timeline(i["grid"], 64)
    riff = [(0, 40), (1, 43), (2.5, 45), (4, 40), (6, 47), (8, 40), (10, 43), (13, 45)]
    notes = [[(16 * r + b) * 0.5, (16 * r + b) * 0.5 + 0.3, p + (2 if r == 2 else 0), 90] for r in range(4) for b, p in riff]
    c = midi.clips(midi.on_grid(notes, tl, "1/16"), tl, [0.0], "bass")
    assert [x["pattern"] for x in c] == [1, 1, 2, 1]
    assert [x["beats"] for x in c] == [16] * 4


def test_upbeat_does_not_shift_the_patterns():
    i = info(120, 1.0, 66.0)                             # two beats before bar 1
    tl = midi.Timeline(i["grid"], 66)
    notes = [[0.5, 0.8, 50, 90]] + [[1 + 0.5 * b, 1.3 + 0.5 * b, 40 + b % 3, 90] for b in range(120)]
    c = midi.clips(midi.on_grid(notes, tl, "1/16"), tl, [0.0], "bass")
    assert [(x["bar"], x["beats"]) for x in c[:3]] == [(0, 4), (1, 16), (5, 16)]


def test_thin_to_line_keeps_the_strong_note():
    n = np.array([[0, 1, 40, 0.9], [0, 1, 52, 0.9], [1.0, 2.0, 43, 0.9], [1.2, 1.5, 60, 0.5]], float)
    out = transcribe.thin_to_line(n, np.array([1.0, 0.2, 1.0, 0.01]), True)
    assert out[:, 2].tolist() == [40, 43]


def test_silence_is_skipped():
    x = np.zeros(16000 * 60, np.float32)
    x[16000 * 10:16000 * 20] = 0.3
    x[16000 * 40:16000 * 45] = 0.3
    s = transcribe.sounding(x, 16000)
    assert len(s) == 2 and s[0][0] / 16000 < 10 < 20 < s[0][1] / 16000 and sum(b - a for a, b in s) / 16000 < 19
    assert transcribe.sounding(np.zeros(16000), 16000) == []


# ---------------------------------------------------------------- names, settings, library
def test_safe_names():
    assert paths.safe_name('AC/DC: "Live"?') == "AC DC Live"
    assert paths.safe_name("\u5343\u672c\u685c") == "\u5343\u672c\u685c"
    assert paths.safe_name("con") == "con_"
    assert paths.safe_name("...") == "Song"


def test_titles_and_links():
    assert media.clean_title("Darude - Sandstorm (Official Music Video)", "Darude") == ("Sandstorm", "Darude")
    assert media.clean_title("Never Gonna Give You Up", "Rick Astley - Topic") == ("Never Gonna Give You Up", "Rick Astley")
    assert media.looks_like_url("https://youtu.be/dQw4w9WgXcQ") and not media.looks_like_url("song.mp3")
    assert "bot" in media._explain("ERROR: Sign in to confirm you\u2019re not a bot")


def test_settings_reject_nonsense():
    assert settings.save({"quality": "best"})["quality"] == "best"
    with pytest.raises(ValueError):
        settings.save({"quality": "ultra"})
    with pytest.raises(ValueError):
        settings.save({"hack": 1})
    (paths.data_dir() / "settings.json").write_text("{broken")
    assert settings.load()["quality"] == "auto"


def fake_song(title="S\u00f6ng / 1", seconds=60.0):
    s = library.create(title, {"kind": "file", "name": "x.mp3"})
    f = library.folder(s["id"])
    n = int(seconds * SR)
    rng = np.random.default_rng(3)
    for i, name in enumerate([*STEMS, "mix"]):
        sf.write(f / f"{name}.flac", (rng.standard_normal((n, 2)) * 0.02 + 0.1 * (i == 2)).astype(np.float32), SR, subtype="PCM_16")
    library.write_json(f / "midi.json", {"engine": "quick", "tracks": {s: [] for s in STEMS} | {"bass": [[0.8, 1.2, 40, 90], [1.3, 1.7, 43, 90]], "drums": [[0.8, 0.9, 36, 100]]}})
    return library.update(s["id"], status="ready", quality="fast", info={**info(), "live": {s: s != "guitar" for s in STEMS}})


@pytest.mark.parametrize("fmt", ["wav", "flac", "mp3"])
def test_export_writes_aligned_files(tmp_path, fmt):
    s = fake_song()
    root = tmp_path / "Musik \u00fc\u5343"
    out = export.export(s["id"], str(root), True, True, fmt, "1/16", True)
    names = sorted(str(p.relative_to(out)).replace("\\", "/") for p in out.rglob("*") if p.is_file())
    assert out.name == "S\u00f6ng 1 (120 BPM, Bb minor)"
    assert names == sorted(["MIDI/1 Drums.mid", "MIDI/2 Bass.mid", *[f"Stems/{i} {n}.{fmt}" for i, n in enumerate(("Vocals", "Drums", "Bass", "Piano", "Other"), 1)], "Song info.txt", "S\u00f6ng 1 - all tracks.mid"])
    if fmt != "mp3":
        x, sr = sf.read(out / "Stems" / f"3 Bass.{fmt}")
        assert sr == SR and abs(len(x) - (60 + 1.2) * SR) < 3, "0.8 s before the first downbeat become one full bar of 2 s"
        assert not x[:int(1.19 * SR)].any() and x[int(1.25 * SR):].mean() > 0.05
    text = (out / "Song info.txt").read_text(encoding="utf-8-sig")
    assert "120 BPM" in text and "Chorus" in text and "bar 2" in text


def test_export_of_what_is_heard(tmp_path):
    s = fake_song()
    src = library.folder(s["id"])
    out = export.export(s["id"], str(tmp_path), False, False, "wav", "1/16", False, gains={k: 0.0 if k == "vocals" else 1.0 for k in STEMS})
    x, _ = sf.read(out / "S\u00f6ng 1 - Instrumental.wav", dtype="float32")
    want = sum(sf.read(src / f"{k}.flac", dtype="float32")[0] for k in STEMS if k != "vocals")
    want *= min(1, 0.985 / np.abs(want).max())
    assert x.shape == want.shape and np.abs(x - want).max() < 2e-4 and not (out / "Stems").exists()
    loud = export.export(s["id"], str(tmp_path), False, False, "wav", "1/16", False, gains=dict.fromkeys(STEMS, 4.0))
    y, _ = sf.read(loud / "S\u00f6ng 1 - Mix.wav", dtype="float32")
    assert 0.9 < np.abs(y).max() < 0.99, "turned down as a whole, not cut off"
    assert export.mix_name({"vocals": 1.0, "bass": 0.0}) == "Acapella"


def test_song_ids_cannot_leave_the_library():
    for bad in ("..", "../../etc", "abc", "A" * 12, ""):
        with pytest.raises(KeyError):
            library.folder(bad)


# ---------------------------------------------------------------- server
@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    from stemrack import server

    return TestClient(server.app, base_url="http://127.0.0.1:47630")


def test_other_websites_are_refused(client):
    assert client.get("/api/ping").json() == {"app": "stemrack"}
    assert client.get("/api/state", headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.get("/api/state", headers={"Host": "evil.example"}).status_code == 403
    assert client.put("/api/settings", json={}, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.put("/api/settings", json={"quality": "fast"}, headers={"Origin": "http://127.0.0.1:47630"}).status_code == 200


def test_bad_input_gets_a_sentence(client):
    r = client.post("/api/import/url", json={"url": "hello"})
    assert r.status_code == 400 and "link" in r.json()["detail"]
    r = client.post("/api/import/file", files={"file": ("virus.exe", b"MZ")})
    assert r.status_code == 400 and ".exe" in r.json()["detail"]
    assert client.get("/api/songs/000000000000").status_code == 404
    assert client.get("/api/songs/..%2f..%2fetc").status_code == 404
    assert client.post("/api/open", json={"what": "C:\\Windows"}).status_code == 403
    assert client.post("/api/pick-folder", json={"start": ""}).status_code == 501


def test_song_calls(client):
    s = fake_song("Calls")
    u = f"/api/songs/{s['id']}"
    raw = np.frombuffer(client.get(f"{u}/pcm?start={SR}&count=1000").content, np.int16).reshape(14, -1)
    want, _ = sf.read(library.folder(s["id"]) / "bass.flac", start=SR, stop=SR + 1000, dtype="int16")
    assert (raw[4] == want[:, 0]).all() and (raw[5] == want[:, 1]).all()
    assert client.get(f"{u}/pcm?start=0&count=99999999").status_code == 400
    d = client.patch(u, json={"tempo_factor": 2, "part": {"index": 1, "name": "Drop"}}).json()
    assert d["info"]["grid"]["bpm"] == 240 and d["info"]["parts"][1]["name"] == "Drop" and d["info"]["parts"][0]["bpm"] == 240
    d = client.patch(u, json={"tempo_factor": 1}).json()
    assert d["info"]["grid"]["bpm"] == 120 and d["info"]["parts"][1]["name"] == "Drop"
    m = client.get(f"{u}/midi?quantize=1/16").json()
    assert [len(t["notes"]) for t in m["tracks"]] == [0, 1, 2, 0, 0, 0] and m["tracks"][1]["lanes"] == [{"pitch": 36, "name": "Kick"}]
    assert client.delete(u).json() == {"ok": True}
    assert client.get(u).status_code == 404


def test_page_is_served_with_working_script_types(client):
    assert "Stemrack" in client.get("/").text
    for f, kind in (("main.js", "javascript"), ("style.css", "css"), ("fonts/semi-latin.woff2", "font")):
        r = client.get(f"/{f}")
        assert r.status_code == 200 and kind in r.headers["content-type"]


def test_waveform_and_loudness():
    from stemrack.separate import waveform

    x = np.zeros((SR * 4, 2), np.float32)
    x[SR:3 * SR] = 0.25 * np.sin(2 * np.pi * 1000 * np.arange(2 * SR) / SR)[:, None]
    pk, rms = waveform(x)
    assert len(pk) == 400 and pk[50] == 0 and abs((pk[200] / 255) ** 2 - 0.25) < 0.01 and abs((rms[200] / 255) ** 2 - 0.1768) < 0.01
    assert abs(analysis.loudness(x) - (-12.04)) < 0.6
    assert json.dumps(transcribe.present(np.tile(rms, (6, 1)).astype(np.float32)))


def test_the_six_tracks_add_up_to_the_song(tmp_path, monkeypatch):
    import soundfile as sf

    from stemrack import separate

    rng = np.random.default_rng(3)
    mix = (0.3 * rng.standard_normal((SR * 21, 2))).clip(-0.9, 0.9).astype(np.float32)
    stems = np.stack([mix * k for k in (0.3, 0.2, 0.1, 0.1, 0.05, 0.05)])      # a fifth of the song is in none of them
    new = stems.copy()
    separate.complete(new, mix)
    assert np.abs(new.sum(0) - mix).max() < 1e-5 and np.array_equal(new[:5], stems[:5])

    # a song from an older version: only "Other" and its waveform change, once, and not while it is being played
    separate.write_flac(tmp_path, stems, mix)
    separate.write_peaks(tmp_path, stems, 1.0)
    read = lambda s: sf.read(tmp_path / f"{s}.flac", dtype="float32")[0]
    old, peaks = (tmp_path / "other.flac").read_bytes(), np.fromfile(tmp_path / "peaks.bin", np.uint8).reshape(6, 2, -1)

    def busy(*a):
        raise PermissionError("in use")

    with monkeypatch.context() as m:
        m.setattr(separate.os, "replace", busy)
        assert not separate.complete_files(tmp_path, {"quality": "fast"})
    assert (tmp_path / "other.flac").read_bytes() == old and not (tmp_path / "other.new.flac").exists() and not (tmp_path / "split.json").exists()
    assert separate.complete_files(tmp_path, {"quality": "fast"})
    assert np.abs(sum(read(s) for s in STEMS) - read("mix")).max() < 3e-4
    now = np.fromfile(tmp_path / "peaks.bin", np.uint8).reshape(6, 2, -1)
    assert np.array_equal(now[:5], peaks[:5]) and now.shape == peaks.shape and now[5].mean() > 1.5 * peaks[5].mean()
    assert json.loads((tmp_path / "split.json").read_text())["whole"]
    first = (tmp_path / "other.flac").read_bytes()
    assert separate.complete_files(tmp_path, {}) and (tmp_path / "other.flac").read_bytes() == first


def test_best_falls_back_to_four_tracks_only_when_automatic(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from stemrack import separate

    used = []

    def split(mix, quality, *a):
        used.append(quality)
        if quality == "best":
            raise RuntimeError("CUDA out of memory. Tried to allocate 2.00 GiB")
        return "stems"

    monkeypatch.setattr(separate, "split", split)
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(cuda=SimpleNamespace(empty_cache=lambda: None)))
    assert separate.split_auto(None, "auto", "cuda", tmp_path) == ("stems", "four") and used == ["best", "four"]
    with pytest.raises(RuntimeError):
        separate.split_auto(None, "best", "cuda", tmp_path)
    assert separate.split_auto(None, "auto", "cpu", tmp_path) == ("stems", "four")
    assert separate.split_auto(None, "fast", "cpu", tmp_path) == ("stems", "fast")
