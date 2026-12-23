"""Add-ons: bigger extras that not everybody needs. Their code is a small folder in addons/ next to the program and stays unloaded.
What is heavy, packages and models, only comes when someone presses Install, into a folder of its own, and goes again with Remove.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import logging
import re
import shutil
import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from .paths import data_dir

log = logging.getLogger("stemrack")
ROOT = Path(__file__).resolve().parent.parent / "addons"
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)      # server.py mounts it at /addons
_loaded: set[str] = set()


def _home(name: str) -> Path:
    if not re.fullmatch(r"[a-z][a-z0-9-]{1,30}", name) or not (ROOT / name / "addon.json").exists():
        raise ValueError("There is no such add-on.")
    return data_dir() / "addons" / name


def _stamp(name: str) -> str:
    """Changes when a new version needs other packages or models."""
    folder = ROOT / name
    return hashlib.sha256(b"".join((folder / f).read_bytes() for f in ("requirements.txt", f"{name}/models.py") if (folder / f).exists())).hexdigest()[:16]


def _installed(name: str) -> str | None:
    try:
        return json.loads((_home(name) / "installed.json").read_text(encoding="utf-8"))["stamp"]
    except (OSError, ValueError, KeyError):
        return None


def known() -> list[dict]:
    out = []
    for p in sorted(ROOT.glob("*/addon.json")):
        a = json.loads(p.read_text(encoding="utf-8"))
        got = _installed(a["id"])
        out.append({k: a.get(k) for k in ("id", "name", "version", "tab", "about", "download", "actions")} | {"installed": bool(got), "outdated": bool(got) and got != _stamp(a["id"])})
    return out


def _reach(name: str) -> None:
    """The add-on's code first, its packages last: where both have a package, Stemrack's own wins."""
    for i, p in ((0, ROOT / name), (len(sys.path), _home(name) / "lib")):
        if str(p) not in sys.path:
            sys.path.insert(i, str(p))


def load(name: str) -> None:
    """Its requests are answered under /addons/<name>/api from now on."""
    if name in _loaded:
        return
    _reach(name)
    app.include_router(importlib.import_module(f"{name}.routes").router, prefix=f"/{name}/api")
    _loaded.add(name)


def load_all() -> None:
    for a in known():
        if a["installed"]:
            try:
                load(a["id"])
            except Exception:  # noqa: BLE001 - a broken extra must not keep the program from starting
                log.exception("Add-on %s", a["id"])


def web() -> None:
    """The pages of the add-ons. They are only asked for once an add-on is installed."""
    for a in known():
        app.mount(f"/{a['id']}/web", StaticFiles(directory=ROOT / a["id"] / "web"))


def owner(action: str) -> str:
    """Which add-on does this job."""
    for p in ROOT.glob("*/addon.json"):
        if action in json.loads(p.read_text(encoding="utf-8")).get("actions", []):
            return p.parent.name
    raise KeyError(action)


# ---------------------------------------------------------------- in the worker process
def run(action: str, song: dict, folder: Path, opts: dict, stage) -> None:
    name = owner(action)
    _reach(name)
    importlib.import_module(f"{name}.actions").run(action, song, folder, opts, stage)


def install(name: str, stage) -> None:
    from . import updates
    from .media import MediaError

    home = _home(name)
    home.mkdir(parents=True, exist_ok=True)
    stage(0.0, 0.08, "Installing packages")
    new, lib = home / "lib.new", home / "lib"
    shutil.rmtree(new, ignore_errors=True)
    bad = updates.uv("install", "--target", str(new), "-r", str(ROOT / name / "requirements.txt"))
    if bad:
        shutil.rmtree(new, ignore_errors=True)
        raise MediaError(f"The packages could not be installed: {bad}")
    shutil.rmtree(lib, ignore_errors=True)
    new.replace(lib)
    _reach(name)
    s = stage(0.08, 1.0, "Downloading models")
    importlib.import_module(f"{name}.actions").install(s)
    (home / "installed.json").write_text(json.dumps({"stamp": _stamp(name)}), encoding="utf-8")


def remove(name: str) -> None:
    home = _home(name)
    (home / "installed.json").unlink(missing_ok=True)
    shutil.rmtree(home, ignore_errors=True)
