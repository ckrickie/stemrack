# Stemrack

Paste a YouTube link or drop an MP3. Stemrack splits the song into six tracks, shows key and BPM for every part of it, and
turns it into MIDI you can look at like a project in FL Studio and export to any folder. Everything runs on your own PC.

![Mixer: six stems with their volume, parts with key and BPM on top](docs/mixer.png)
![MIDI: playlist, channel rack and piano roll](docs/midi.png)

## Install (Windows 10 or 11)

Paste this line into PowerShell:

```powershell
irm https://github.com/ckrickie/stemrack/raw/release/install.ps1 | iex
```

It needs no administrator rights, no git and no Python. It picks the PyTorch build that works with your graphics card (NVIDIA or
processor), downloads the sound models, puts a shortcut on the desktop and opens Stemrack. With an NVIDIA card it takes about 5 GB of
disk space (8 GB while installing), without one about 1.5 GB (3 GB while installing).

**Updates come by themselves.** When Stemrack starts, it asks GitHub for a new version, installs it and opens. If one comes out while
it is open, *Update ready* shows up at the top. Settings has a switch and a button for it. The YouTube downloader is renewed once a day.

Something broken? Paste the same line again. It repairs the program and keeps your songs.

To remove it, delete the folder `%USERPROFILE%\stemrack` and the shortcuts. Songs are in `%LOCALAPPDATA%\Stemrack`, the models in
`.unblend` and `.cache` in your user folder.

## Use

| | |
|---|---|
| **Add a song** | Paste a link anywhere (Ctrl+V), drop files, or *Choose file*. Several files queue up. |
| **Mix** | The header of a track is its fader and its meter: drag it sideways. The waveform grows and shrinks with it. *M* mutes, *S* solos. |
| **Parts** | Every part shows its key, BPM and which stems play. Shift+click loops one, double-click renames it. Changes of key or tempo stand out. |
| **Tempo wrong by half?** | ×2 and ÷2 next to the BPM. |
| **MIDI** | *Convert to MIDI*, then playlist, channel rack and piano roll. *Stems / MIDI / Both* switches what you hear. |
| **Export** | Pick a folder. You get stems, one MIDI file with everything, one per stem, and a text sheet with keys, tempos and chords. |

Keys: Space play, 1 to 6 solo, Shift+1 to 6 mute, L loop, O original, arrow keys one bar, wheel zoom, Shift+wheel scroll.

### Into FL Studio

1. Set the project to the BPM in the folder name.
2. *File > Import > MIDI file*, choose `... - all tracks.mid`, tick *Create one channel per track*, leave *Realign events* **off**.
3. Drag the stems into the playlist at bar 1.

Stems and MIDI start at the same bar line, with the first downbeat on a bar, so they line up without nudging.

## What it does well and what not

- **Tempo and key.** On songs with a known grid the tempo is exact and bar lines are within 4 ms, at 200 BPM too. A key and its
  relative (A minor and C major) are easy to mix up; hover a part to see the second guess.
- **Part names are guesses** from what plays and how loud. The borders are reliable, "Chorus" may not be.
- **Splitting.** *Fast* is good for vocals, drums and bass, mediocre for guitar and piano. *Best* is clearly better there and
  needs an NVIDIA card to be quick.
- **MIDI.** Drums, bass and vocal lines come out well. Dense chords and distorted sounds give you a sketch with wrong notes in it.
- **YouTube** changes often. When a download fails, press *Check for updates* in Settings, which also renews the downloader.

## How it works

| Step | Tool | Licence |
|---|---|---|
| Download | [yt-dlp](https://github.com/yt-dlp/yt-dlp) with Deno | Unlicense, MIT |
| Split, fast | HTDemucs 6s through [unblend](https://github.com/Ryan5453/unblend) | code MIT, weights without a licence |
| Split, best | BS-RoFormer SW through unblend | code MIT, weights without a licence |
| Beats | [Beat This!](https://github.com/CPJKU/beat_this), then straight-line fits for an exact grid | MIT |
| Pitch, quick notes | [Basic Pitch](https://github.com/spotify/basic-pitch) network, own decoder | Apache-2.0 |
| Accurate notes, drums | [Dettato](https://pypi.org/project/dettato/) | Apache-2.0 |
| Key, chords, parts | own code in `tonality.py` and `sections.py` | MIT |

The app is a small local server (`127.0.0.1` only) with a web page in its own window. Heavy work runs in a separate process, so
graphics memory is free again as soon as a song is done. Songs live in `%LOCALAPPDATA%\Stemrack`, about 25 MB per minute of music.

The weights of the two separation models come without any licence. They are fine for playing around at home; they are not part of
this repository and nothing here gives you rights to them. Only download songs you may download.

## Development

```powershell
git clone https://github.com/ckrickie/stemrack.git
cd stemrack
powershell -ExecutionPolicy Bypass -File .\install.ps1      # makes .venv in this folder
.venv\Scripts\python -m stemrack --browser      # in the normal browser
.venv\Scripts\python -m pytest tests            # without models, half a minute
.venv\Scripts\python tests\endtoend.py out      # everything on a generated song
```

Push to `main`. GitHub then installs that commit on a clean Windows machine with the line above, runs all tests and the real window,
and lets it update itself to a newer version. Only when all of that has passed does the branch `release` move to it, and only `release`
reaches installed copies. A checkout with edits or commits of its own does not update by itself.
