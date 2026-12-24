"""Folders Stemrack uses."""

from __future__ import annotations

import ctypes
import os
import re
import sys
from pathlib import Path

APP = "Stemrack"


def console_python() -> str:
    """python.exe even when the app itself runs under pythonw.exe (which has no stdout)."""
    p = Path(sys.executable)
    q = p.with_name("python.exe")
    return str(q if p.name.lower() == "pythonw.exe" and q.exists() else p)


def window_python() -> str:
    """pythonw.exe on Windows, so that no console pops up."""
    p = Path(sys.executable)
    q = p.with_name("pythonw.exe")
    return str(q if q.exists() else p)


def data_dir() -> Path:
    """Library, settings and logs. STEMRACK_HOME overrides it (the tests use that)."""
    if os.environ.get("STEMRACK_HOME"):
        p = Path(os.environ["STEMRACK_HOME"])
    elif sys.platform == "win32":
        p = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / APP
    elif sys.platform == "darwin":
        p = Path.home() / "Library" / "Application Support" / APP
    else:
        p = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / APP.lower()
    p.mkdir(parents=True, exist_ok=True)
    return p


def songs_dir() -> Path:
    p = data_dir() / "songs"
    p.mkdir(exist_ok=True)
    return p


def music_dir() -> Path:
    """The user's Music folder. Windows lets people move it (OneDrive, another drive), and on Linux its name depends on the language, so ask."""
    if sys.platform == "win32":
        class GUID(ctypes.Structure):
            _fields_ = [("a", ctypes.c_ulong), ("b", ctypes.c_ushort), ("c", ctypes.c_ushort), ("d", ctypes.c_ubyte * 8)]

        # FOLDERID_Music {4BD8D571-6D19-48D3-BE97-422220080E43}
        fid = GUID(0x4BD8D571, 0x6D19, 0x48D3, (ctypes.c_ubyte * 8)(0xBE, 0x97, 0x42, 0x22, 0x20, 0x08, 0x0E, 0x43))
        out = ctypes.c_wchar_p()
        try:
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(fid), 0, None, ctypes.byref(out)) == 0 and out.value:
                found = Path(out.value)
                ctypes.windll.ole32.CoTaskMemFree(out)
                return found
        except (AttributeError, OSError):
            pass
    elif sys.platform != "darwin":
        try:
            dirs = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "user-dirs.dirs"
            m = re.search(r'^XDG_MUSIC_DIR="(.+)"', dirs.read_text(encoding="utf-8"), re.M)
            if m and (found := Path(m[1].replace("$HOME", str(Path.home())))) not in (Path.home(), Path(f"{Path.home()}/")):
                return found
        except OSError:
            pass
    return Path.home() / "Music"


_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def safe_name(text: str, fallback: str = "Song", limit: int = 90) -> str:
    """A file name Windows accepts. Keeps Japanese and accents, drops what NTFS forbids."""
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', " ", text or "")
    s = re.sub(r"\s+", " ", s).strip(" .")[:limit].strip(" .")
    if not s or s.split(".")[0].upper() in _RESERVED:
        return fallback if not s else f"{s}_"
    return s
