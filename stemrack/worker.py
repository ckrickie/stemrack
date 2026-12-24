"""One heavy job in its own process: python -m stemrack.worker <song id> <import|split|midi|a job of an add-on> [options as JSON].

A separate process keeps the window smooth, can be cancelled at any moment, and gives all RAM and GPU memory back when it ends
(so a game started afterwards has the whole card). It reports progress as JSON lines on stdout.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import time
import traceback
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
os.environ.setdefault("HF_HUB_VERBOSITY", "error")       # it asks everyone without an account to make one
os.environ.setdefault("TQDM_DISABLE", "1")

import numpy as np  # noqa: E402

from . import SR, STEMS, addons, library  # noqa: E402
from .media import MediaError, decode, download, looks_like_url, read_tags  # noqa: E402
from .paths import data_dir  # noqa: E402

log = logging.getLogger("stemrack")
_out = None


def say(**kw) -> None:
    print(json.dumps(kw, ensure_ascii=True), file=_out, flush=True)


class Stage:
    """Maps the progress of one step onto its share of the whole bar."""

    def __init__(self, lo: float, hi: float, text: str):
        self.lo, self.hi, self.text, self.sent = lo, hi, text, 0.0
        self(0.0)

    def __call__(self, p: float, text: str = "") -> None:
        now = time.time()
        if text and text != self.text:
            self.text = text
        elif 0 < p < 1 and now - self.sent < 0.15:
            return
        self.sent = now
        say(p=round(self.lo + (self.hi - self.lo) * min(1.0, max(0.0, p)), 4), stage=self.text)


def threads() -> None:
    """All real cores but one, so the rest of the computer stays usable. PyTorch already ignores hyper-threads."""
    import torch

    n = torch.get_num_threads()
    torch.set_num_threads(n - 1 if n > 4 else max(n, 1))


def source_file(folder: Path) -> Path | None:
    return next((p for p in sorted(folder.glob("source.*")) if p.suffix not in (".part", ".ytdl")), None)


def do_import(song: dict, folder: Path, opts: dict) -> None:
    src = song["source"]
    start = 0.02
    if src["kind"] == "url" and source_file(folder) is None:
        if not looks_like_url(src["url"]):
            raise MediaError("This is not a link.")
        got = download(src["url"], folder, Stage(0.0, 0.08, "Downloading the audio"))
        song = library.update(song["id"], title=got["title"], artist=got["artist"], cover=got["cover"], source={**src, "url": got["page"]})
        start = 0.08
    elif src["kind"] == "file":
        tags = read_tags(source_file(folder), folder, src.get("name", ""))
        song = library.update(song["id"], title=tags["title"], artist=tags["artist"], cover=tags["cover"])
    do_split(song, folder, opts, start, resume=True)


def do_split(song: dict, folder: Path, opts: dict, start: float = 0.02, resume: bool = False) -> None:
    from . import analysis, separate

    Stage(start, start + 0.02, "Reading the audio")
    mix = decode(source_file(folder) or Path("missing"))
    threads()
    analysis.beat_model(lambda: Stage(start, start + 0.02, "Downloading the beat model"))      # before the long part, not after it
    device = separate.pick_device()
    ready = _split_before(folder) if resume else None
    (folder / "split.json").unlink(missing_ok=True)
    split_to = 0.8 if device != "cuda" else 0.65
    if ready:                                            # the stems were done, only what comes after them went wrong
        quality, gain, whole = ready["quality"], ready["gain"], ready["whole"]
        stems = _read_stems(folder, len(mix), gain, Stage(start + 0.02, split_to, "Reading the finished stems"))
    else:
        stage = Stage(start + 0.02, split_to, "Loading the separation model" + ("" if opts.get("warm") else " (downloads it the first time)"))
        many = separate.tracks(separate.pick_quality(opts.get("quality", "auto"), device))
        stems, quality = separate.split_auto(mix, opts.get("quality", "auto"), device, folder, lambda p: stage(p, f"Splitting into {many} tracks"))
        Stage(split_to, split_to + 0.03, "Saving the stems")
        gain = separate.write_flac(folder, stems, mix)
        separate.write_peaks(folder, stems, gain)
        whole = True
    library.write_json(folder / "split.json", {"quality": quality, "gain": gain, "whole": whole})
    rms = read_rms(folder)
    info = analysis.analyse(mix, stems, rms, device, Stage(split_to + 0.03, 0.99, "Finding the beat"))
    info["live"] = _live(rms)
    del stems
    (folder / "stems.npy").unlink(missing_ok=True)
    (folder / "midi.json").unlink(missing_ok=True)
    library.update(song["id"], status="ready", error=None, quality=quality, gain=round(gain, 4), info=info, tempo_factor=1, strip=strip(rms))


def _split_before(folder: Path) -> dict | None:
    """{"quality", "gain", "whole"} when a split of this song finished before something else failed."""
    try:
        done = json.loads((folder / "split.json").read_text(encoding="utf-8"))
        ok = all((folder / f"{s}.flac").exists() for s in (*STEMS, "mix")) and (folder / "peaks.bin").exists()
        return {"quality": str(done["quality"]), "gain": float(done["gain"]), "whole": bool(done.get("whole"))} if ok else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _read_stems(folder: Path, n: int, gain: float, on_progress) -> np.ndarray:
    import soundfile as sf

    out = np.lib.format.open_memmap(folder / "stems.npy", mode="w+", dtype=np.float32, shape=(len(STEMS), n, 2))
    for i, s in enumerate(STEMS):
        x, _ = sf.read(folder / f"{s}.flac", dtype="float32")
        out[i, :min(n, len(x))] = x[:n] / gain
        on_progress((i + 1) / len(STEMS))
    return out


def read_rms(folder: Path) -> np.ndarray:
    raw = np.fromfile(folder / "peaks.bin", np.uint8).reshape(len(STEMS), 2, -1)
    return (raw[:, 1].astype(np.float32) / 255) ** 2


def strip(rms: np.ndarray, columns: int = 160) -> str:
    """The song at a glance for the list: level of every stem in 160 steps, base64."""
    import base64

    e = np.linspace(0, rms.shape[1], columns + 1).astype(int)
    c = np.concatenate([np.zeros((len(rms), 1)), np.cumsum(rms.astype(np.float64) ** 2, 1)], 1)
    a = np.sqrt((c[:, e[1:]] - c[:, e[:-1]]) / np.maximum(np.diff(e), 1))
    return base64.b64encode(np.round(255 * a / max(a.sum(0).max(), 1e-9)).astype(np.uint8).tobytes()).decode()


def _live(rms: np.ndarray) -> dict:
    from .transcribe import present

    return present(rms)


def do_midi(song: dict, folder: Path, opts: dict) -> None:
    import soundfile as sf

    from . import separate, transcribe

    stage = Stage(0.0, 1.0, "Loading the note model")
    threads()
    device = separate.pick_device()
    engine = opts.get("midi_engine", "auto")
    if engine == "auto":
        engine = "accurate" if device == "cuda" else "mixed"
    first, _ = sf.read(folder / f"{STEMS[0]}.flac", dtype="float32")
    stems = np.zeros((len(STEMS), len(first), 2), np.float32)
    stems[0] = first
    for i, s in enumerate(STEMS[1:], 1):
        x, _ = sf.read(folder / f"{s}.flac", dtype="float32")
        stems[i, :len(x)] = x[:len(first)]
    tracks = transcribe.transcribe(stems, read_rms(folder), engine, device, stage)
    library.write_json(folder / "midi.json", {"engine": engine, "tracks": tracks})


def fetch_models(best: bool | None = None) -> bool:
    """Download every network once, so the first song does not have to wait. Called by the installer. True when all are here."""
    from dettato.drums import DrumTranscriber

    from . import analysis
    from .separate import pick_device, separator
    from .transcribe import Dettato

    device = pick_device()
    print(f"Stemrack will run on: {device}", flush=True)
    jobs = [("beat tracker (81 MB)", analysis.beat_model), ("separation into four tracks (42 MB)", lambda: separator("four", "cpu")),
            ("drum notes", lambda: DrumTranscriber.from_pretrained("cpu")), ("vocal and bass notes", lambda: Dettato("cpu"))]
    if best if best is not None else device == "cuda":
        jobs.append(("best separation (700 MB)", lambda: separator("best", "cpu")))
    missing = 0
    for name, get in jobs:
        print(f"  {name} ...", flush=True)
        try:
            get()
        except Exception as e:  # noqa: BLE001 - one server that is down must not keep the others back
            missing += 1
            print(f"  {name} did not come: {type(e).__name__}: {e}", flush=True)
    print("All models are here." if not missing else f"{missing} of {len(jobs)} are missing.", flush=True)
    return not missing


def explain(e: BaseException) -> str:
    """One sentence for the window. Looks at what caused the error too, libraries like to wrap a lost connection in something else."""
    from .net import DownloadError

    chain, x = [], e
    while x is not None and x not in chain:
        chain.append(x)
        x = x.__cause__ or x.__context__
    text = " ".join(f"{type(x).__name__} {x}" for x in chain).lower()
    for x in chain:
        if isinstance(x, DownloadError):
            return f"A model could not be downloaded from {' or '.join(x.hosts)}. Check your internet and try again."
        if isinstance(x, OSError) and getattr(x, "errno", None) == 28:
            return "The disk is full."
    if "out of memory" in text:
        return "The graphics card ran out of memory. Close games and other programs, or choose 4 tracks in Settings."
    if "certificate" in text and "ssl" in text:
        return "A model could not be downloaded because this computer does not trust the server's certificate. Check for updates in Settings, then try again."
    if any(w in text for w in ("connection", "resolve", "timed out", "urlopen", "http error", "offline", "getaddrinfo")):
        return "A model could not be downloaded. Check your internet and try again."
    return f"Something went wrong: {type(e).__name__}. The details are in the log (Settings, Open log)."


def main(argv: list[str]) -> int:
    global _out
    if argv and argv[0] == "--fetch-models":
        return 0 if fetch_models(best=True if "--best" in argv else None) else 1
    if hasattr(os, "nice"):                              # on Windows the parent starts this process with low priority
        os.nice(10)
    _out = sys.stdout
    sys.stdout = sys.stderr                              # libraries that print must not break the protocol
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    for chatty in ("httpx", "httpx2", "httpcore", "huggingface_hub"):
        logging.getLogger(chatty).setLevel(logging.WARNING)
    song_id, action = argv[0], argv[1]
    opts = json.loads(argv[2]) if len(argv) > 2 else {}
    folder = library.folder(song_id) if song_id != "-" else data_dir()
    try:
        if action == "addon":
            addons.install(opts["name"], Stage)
        elif action in (own := {"import": do_import, "split": do_split, "midi": do_midi}):
            own[action](library.load(song_id), folder, opts)
        else:
            addons.run(action, library.load(song_id), folder, opts, Stage)
        say(done=True)
        return 0
    except MediaError as e:
        say(error=str(e))
    except MemoryError:
        say(error="Not enough memory for this song. Close other programs and try again.")
    except Exception as e:  # noqa: BLE001 - everything has to reach the window
        traceback.print_exc()
        say(error=explain(e))
    finally:
        for name in ("stems.npy",):
            try:
                (folder / name).unlink(missing_ok=True)
            except OSError:
                pass
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
