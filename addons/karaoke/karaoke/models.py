"""What the add-on downloads once, and where it puts it. Every file has a fixed version."""

from __future__ import annotations

import json
import os
from pathlib import Path

HUB = "https://huggingface.co/{}/resolve/{}/{}"
_A = ("msfmsf777/khelper-lyrics-aligner", "7568055e33ca35653b4897b45c1b4af8a64a7ccd")
_C = "https://raw.githubusercontent.com/cmusphinx/cmudict/master/cmudict.dict"

# name: (addresses, SHA-256, bytes)
FILES = {
    "sounds.onnx": ([HUB.format(*_A, "model.int8.onnx")], "eeee4c28aaf02cee188e1864ed3be21256bf695fd8fc610cfb94fdb0bd94a8fb", 355_393_426),
    "sounds.json": ([HUB.format(*_A, "vocab.json"), HUB.format("facebook/wav2vec2-xlsr-53-espeak-cv-ft", "main", "vocab.json")], "d732ab2456c0c017930001dc9af0b41b3b93d25b2eb9740bf9d925508d7d87d0", 4_637),
    "cmudict.dict": ([HUB.format(*_A, "cmudict.dict"), _C], "81917843c7f44ce2b094ac63873c2c7a4cf802040792c455ba3ca406891c3d22", 3_618_488),
}
LISTENER = ("Qwen/Qwen3-ASR-0.6B-hf", "7f1569a48a89f3e3f4dc3a5c9d28bddd903bc76c", 1_576_000_000)


def folder() -> Path:
    from stemrack.paths import data_dir

    p = data_dir() / "addons" / "karaoke" / "models"
    p.mkdir(parents=True, exist_ok=True)
    return p


def get(name: str, on_progress=lambda p: None) -> Path:
    from stemrack.net import fetch

    path = folder() / name
    urls, digest, size = FILES[name]
    if not path.exists() or path.stat().st_size != size:
        fetch(urls, path, digest, on_progress)
    return path


def listener(on_progress=lambda p: None) -> Path:
    """The folder with the transcription model."""
    repo, revision, size = LISTENER
    here = folder() / "listener"
    done = here / "complete.json"
    try:
        if json.loads(done.read_text())["revision"] == revision:
            return here
    except (OSError, ValueError, KeyError):
        pass
    import threading

    from huggingface_hub import snapshot_download

    stop = threading.Event()

    def watch():
        while not stop.wait(0.5):
            got = sum(p.stat().st_size for p in here.rglob("*") if p.is_file()) if here.exists() else 0
            on_progress(min(0.99, got / size))

    threading.Thread(target=watch, daemon=True).start()
    try:
        snapshot_download(repo, revision=revision, local_dir=here, allow_patterns=["*.json", "*.jinja", "*.safetensors"])
    finally:
        stop.set()
    done.write_text(json.dumps({"repo": repo, "revision": revision}))
    return here


def install(say) -> None:
    """Everything at once, for the Install button. say(share of all, text)."""
    total = sum(f[2] for f in FILES.values()) + LISTENER[2]
    done = 0
    for name, (_, _, size) in FILES.items():
        get(name, lambda p, d=done, s=size: say((d + p * s) / total, "Downloading the model that times the words"))
        done += size
    listener(lambda p: say((done + p * LISTENER[2]) / total, "Downloading the model that writes lyrics down"))


def size() -> int:
    return sum(p.stat().st_size for p in folder().rglob("*") if p.is_file())


def link_sounds() -> None:
    from . import sounds

    sounds.cmudict_path = get("cmudict.dict")


os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
