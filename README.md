# Stemrack: free stem player and stem splitter for Windows, macOS and Linux

Stemrack is an open-source **stem player** that splits any song into its tracks: vocals, drums, bass and the rest, or six with guitar
and piano on their own. Paste a YouTube link or drop an MP3, then play, mute, solo and mix every stem on its own. It finds the **key
and BPM** of every part of the song, turns the stems into **MIDI** laid out like an FL Studio project, and makes **karaoke** with lyrics
timed to the word.

Everything runs on your own computer. No account, no upload, no minutes to count.

![Stemrack playing a song in its stems, then as MIDI, then as karaoke](docs/stemrack-demo.webp)

[Split a song right in your browser](https://studioludwig.de/stemrack/web), without uploading it, [try the stem player](https://studioludwig.de/stemrack) with a demo song, or
install the program:

## Install

**Windows 10 or 11.** Paste this line into PowerShell:

```powershell
irm https://github.com/ckrickie/stemrack/raw/release/install.ps1 | iex
```

**macOS 14 or newer, on a Mac with an Apple chip, and Linux.** Paste this line into the terminal:

```sh
curl -fsSL https://github.com/ckrickie/stemrack/raw/release/install.sh | sh
```

**Android, iPhone and Intel Macs.** Use [the version in the browser](https://studioludwig.de/stemrack/web). It can be installed as an
app: on Android with *Install as an app* on the page, on an iPhone with *Share > Add to Home Screen*.

The installers need no administrator rights, no git and no Python. They pick the PyTorch build that works with your graphics card,
download the sound models, put Stemrack next to your other apps and open it. With an NVIDIA card it takes about 5 GB of disk space (8 GB
while installing), without one about 1.5 GB, on Linux 2.5 GB (3 to 4 GB while installing).

**Updates come by themselves.** When Stemrack starts, it asks GitHub for a new version, installs it and opens. If one comes out while
it is open, *Update ready* shows up at the top. Settings has a switch and a button for it. The YouTube downloader is renewed once a day.

Something broken? Paste the same line again. It repairs the program and keeps your songs.

To remove it, delete the folder `stemrack` in your user folder and the shortcut or app. Songs are in `%LOCALAPPDATA%\Stemrack` on Windows,
`~/Library/Application Support/Stemrack` on a Mac and `~/.local/share/stemrack` on Linux, the models in `.unblend` and `.cache` in your
user folder.

## What it does

### Stem player and mixer

![Stem player with four stems: every track with its volume, waveform, mute and solo, and the parts of the song with key and BPM on top](docs/stem-player-mixer.png)

| | |
|---|---|
| **Add a song** | Paste a link anywhere (Ctrl+V, on a Mac Cmd+V), drop files, or *Choose file*. Several files queue up. |
| **4 or 6 tracks** | *4 tracks* is quick and accurate. *6 tracks, experimental* adds guitar and piano just as quickly, but is less accurate. *6 tracks, best quality* is the cleanest and wants an NVIDIA card. Choose in *Settings*, or for one song with *Split again* above its tracks. |
| **Mix** | The header of a track is its fader and its meter: drag it sideways. The waveform grows and shrinks with it. *M* mutes, *S* solos. |
| **Remove the vocals** | Mute *Vocals* for an instrumental, solo it for an acapella. *Export* saves what you hear as one file (WAV, FLAC or MP3), and every stem as its own. |
| **Move along the song** | Drag the bar under the tracks, or one of its round ends to zoom, as in a video editor. While it plays, the view follows. |

### Key, BPM and chords for every part

Intro, verse, chorus: every part shows its own key, BPM, length in bars and which stems play. Changes of key or tempo stand out.
Shift+click loops a part, double-click renames it. If the tempo is off by half, press ×2 or ÷2.

### Audio to MIDI, the way FL Studio shows it

![Audio to MIDI: playlist with patterns, channel rack and piano roll like in FL Studio](docs/audio-to-midi-piano-roll.png)

*Convert to MIDI* writes every stem down: playlist with patterns, channel rack and piano roll. *Stems / MIDI / Both* switches what you
hear. *Export* gives you the stems, one MIDI file with everything, one per stem, and a text sheet with keys, tempos and chords, in any
folder you like.

Into FL Studio:

1. Set the project to the BPM in the folder name.
2. *File > Import > MIDI file*, choose `... - all tracks.mid`, tick *Create one channel per track*, leave *Realign events* **off**.
3. Drag the stems into the playlist at bar 1.

Stems and MIDI start at the same bar line, with the first downbeat on a bar, so they line up without nudging.

### Karaoke maker (free add-on)

![Karaoke maker: the video with the lyrics on it, sung word by word, and the singer turned off](docs/karaoke-maker-lyrics.png)

Press **+** next to the tabs, then *Install Karaoke*. It is an extra download of about 2 GB, so Stemrack stays small for everyone else.

- Finds the lyrics on [LRCLIB](https://lrclib.net) or in the captions of the video, checks them against what is sung, or writes them
  down by ear when nobody has. You can also paste them.
- Times every word on the vocal stem and plays them on the video, with the singer off, quiet or on.
- Shows the melody, and romaji or pinyin above Japanese and Chinese lyrics.
- Saves a Full HD karaoke video, an LRC file for music players, or a song for UltraStar Deluxe, Vocaluxe and
  [Pitchlane](https://github.com/ckrickie/pitchlane).

### Keys

Space play, 1 to 6 solo, Shift+1 to 6 mute, L loop, O original, arrow keys one bar, wheel zoom, Shift+wheel scroll, F full screen
in karaoke. Press **?** for the list.

## Questions

**Is Stemrack free?** Yes. Your own computer does the work, so there are no servers to pay for.

**Do I need an NVIDIA card?** No. Without one, two processor cores split a 4-minute song into 4 tracks in about 70 seconds. *6 tracks,
best quality* sounds cleaner, but takes far longer without a card.

**Is it an alternative to LALAL.AI, Moises or Fadr?** For splitting, practising, key, BPM and MIDI at home, yes. They run on servers:
nothing to install, and more models to choose from. Stemrack costs nothing and keeps your files on your computer.

**Can I use the stems in my own music?** Splitting a song does not give you rights to it. For anything you publish, ask whoever owns it.

**Does it run on an Intel Mac?** No. PyTorch, which runs the models, has dropped them. The version in the browser works there.

## What it does well and what not

- **Tempo and key.** On songs with a known grid the tempo is exact and bar lines are within 4 ms, at 200 BPM too. A key and its
  relative (A minor and C major) are easy to mix up; hover a part to see the second guess.
- **Part names are guesses** from what plays and how loud. The borders are reliable, "Chorus" may not be.
- **Splitting.** *4 tracks* is good for vocals, drums and bass. *6 tracks, experimental* is usually less accurate: in 10 of 12 songs its
  vocals were further from the best quality, and guitar and piano often end up in each other's track. *6 tracks, best quality* is clearly
  the cleanest. Whatever a model puts into none of the tracks goes to *Other*, so they always add up to the song.
- **MIDI.** Drums, bass and vocal lines come out well. Dense chords and distorted sounds give you a sketch with wrong notes in it.
- **Lyrics timing.** In 12 songs with known timing (3,428 words in English, German, Spanish and French), 96 % of the words started within
  0.3 s of the truth and half of them within 0.04 s. The worst was a rock song whose singer is hard to understand, with 79 %.
- **Lyrics by ear** have mistakes, about every fifth word in ordinary songs, more when the singer is hard to understand. *Edit lyrics*
  corrects them and times them again in seconds.
- **YouTube** changes often. When a download fails, press *Check for updates* in Settings, which also renews the downloader.

## How it works

| Step | Tool | Licence |
|---|---|---|
| Download | [yt-dlp](https://github.com/yt-dlp/yt-dlp) with Deno | Unlicense, MIT |
| Split, 4 tracks | [SCNet](https://github.com/starrytong/SCNet) through [unblend](https://github.com/Ryan5453/unblend) | MIT, [weights included](https://github.com/starrytong/SCNet/issues/35) |
| Split, 6 tracks, experimental | HTDemucs 6s through unblend | code MIT, weights without a clear licence, [likely non-commercial](https://github.com/adefossez/demucs#license) |
| Split, 6 tracks, best quality | BS-RoFormer SW through unblend | code MIT, weights [without any licence](https://huggingface.co/Ryan5453/unblend) |
| Beats | [Beat This!](https://github.com/CPJKU/beat_this), then straight-line fits for an exact grid | MIT |
| Pitch, quick notes | [Basic Pitch](https://github.com/spotify/basic-pitch) network, own decoder | Apache-2.0 |
| Accurate notes, drums | [Dettato](https://pypi.org/project/dettato/) | Apache-2.0 |
| Key, chords, parts | own code in `tonality.py` and `sections.py` | MIT |
| Lyrics by ear (add-on) | [Qwen3-ASR 0.6B](https://huggingface.co/Qwen/Qwen3-ASR-0.6B-hf) | Apache-2.0 |
| Lyrics timing (add-on) | [wav2vec2 for speech sounds](https://huggingface.co/facebook/wav2vec2-xlsr-53-espeak-cv-ft), own aligner in `align.py` | Apache-2.0 |

The app is a small local server (`127.0.0.1` only) with a web page in its own window. Heavy work runs in a separate process, so
graphics memory is free again as soon as a song is done. A song takes about 25 MB of disk space per minute.

The weights of the two models for six tracks come without a clear licence. They are fine for playing around at home; they are not part
of this repository and nothing here gives you rights to them, least of all for a product you sell. Only download songs you may download.

The song in the pictures is ["Alive (Doing It Right)"](https://freemusicarchive.org/music/Mise/Alive_Doing_It_Right/MISE_-_Alive_Doing_It_Right_-_Single_-_01_Alive_Doing_It_Right/)
by Mise Darling, under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The night sky behind the lyrics is made for this project.

## Development

```powershell
git clone https://github.com/ckrickie/stemrack.git
cd stemrack
powershell -ExecutionPolicy Bypass -File .\install.ps1      # makes .venv in this folder
.venv\Scripts\python -m stemrack --browser      # in the normal browser
.venv\Scripts\python -m pytest tests            # without models, half a minute
.venv\Scripts\python tests\endtoend.py out      # everything on a generated song
.venv\Scripts\python tests\karaoke.py           # the karaoke add-on, in a running Stemrack
```

On macOS and Linux it is `sh install.sh`, `.venv/bin/python` and forward slashes.

Push to `main`. GitHub then installs that commit on clean Windows, Mac and Linux machines with the lines above, runs all tests and the real window,
installs the karaoke add-on, and lets Stemrack update itself to a newer version. Only when all of that has passed does the branch
`release` move to it, and only `release` reaches installed copies. A checkout with edits or commits of its own does not update by itself.

An add-on is a folder in `addons/`: `addon.json` with its name and jobs, `requirements.txt`, a Python package with `actions.py` and
`routes.py`, and `web/<name>.js` for its tab. Nothing of it is loaded before someone installs it.
