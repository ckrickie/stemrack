"""Keeps Stemrack up to date from GitHub.

When the program starts it asks GitHub for the newest tested version. That is the branch "release", which GitHub moves forward by
itself once all tests have passed on Windows, macOS and Linux. If there is one, the program closes before its window opens, this module runs as a
program of its own (`python -m stemrack.updates`), shows a small window, installs the version and starts Stemrack again. Nothing is
replaced while it is in use. The button in Settings does the same by hand.

A folder made by install.ps1 or install.sh is updated from a ZIP and needs no git. A git checkout is updated with git. One with edits or commits
of your own is left alone by the automatic update. Songs, settings and exports live outside this folder and are never touched.

Only the standard library is imported here, so that packages can be replaced and a broken version can still fetch a better one.
"""

from __future__ import annotations

import argparse
import io
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from importlib import metadata
from pathlib import Path

from .net import open_url
from .paths import console_python, data_dir, window_python

ROOT = Path(__file__).resolve().parent.parent
SITE = os.environ.get("STEMRACK_SOURCE") or "https://github.com/ckrickie/stemrack"      # the tests put a server of their own here
BRANCH = "release"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
EVERY = 6 * 3600
log = logging.getLogger("stemrack")


class UpdateError(Exception):
    """With a sentence that can be shown."""


# ---------------------------------------------------------------- where the program lives
class GitFolder:
    """A git checkout. Your edits are never thrown away: the button puts them in a stash, the automatic update does not start."""

    def __init__(self, root: Path = ROOT, remote: str = SITE + ".git", branch: str = BRANCH, git: str = "git"):
        self.root, self.remote, self.branch, self.git = Path(root), remote, branch, git

    def _run(self, *args: str, timeout: int = 180) -> subprocess.CompletedProcess:
        try:                                             # stdin is closed so no prompt can hang the app
            return subprocess.run([self.git, *args], cwd=self.root, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  stdin=subprocess.DEVNULL, timeout=timeout, creationflags=NO_WINDOW)
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(args, 1, "", "GitHub did not answer in time")
        except OSError as e:
            return subprocess.CompletedProcess(args, 1, "", str(e))

    def _must(self, why: str, *args: str) -> str:
        r = self._run(*args)
        if r.returncode:
            lines = [x for x in (r.stderr or "").strip().splitlines() if x.strip()]
            raise UpdateError(f"{why}: {lines[-1].strip() if lines else 'git failed'}")
        return r.stdout.strip()

    def version(self) -> tuple[str, str]:
        """Commit and date of the code in the folder, empty when unknown."""
        r = self._run("log", "-1", "--format=%H %cd", "--date=format:%d.%m.%Y")
        return tuple(r.stdout.split()) if r.returncode == 0 and len(r.stdout.split()) == 2 else ("", "")

    def check(self, auto: bool = False) -> dict:
        """Ask GitHub and compare. Changes nothing. -> {"available", "new", "blocked"}"""
        if shutil.which(self.git) is None:
            raise UpdateError("Git is not installed." + (" In PowerShell: winget install Git.Git" if sys.platform == "win32" else ""))
        here = self._must("Could not read the current branch", "rev-parse", "--abbrev-ref", "HEAD")
        if here not in ("main", self.branch):
            return {"available": False, "new": None, "blocked": f'The branch "{here}" is checked out. Switch to main to update.'}
        source = "origin" if "origin" in self._run("remote").stdout.split() else self.remote
        self._must("Could not reach GitHub", "fetch", "--quiet", "--no-tags", source, f"refs/heads/{self.branch}")
        count = lambda span: int(self._must("Could not compare the versions", "rev-list", "--count", span) or 0)
        new = self._must("Could not compare the versions", "rev-parse", "FETCH_HEAD")
        if not count("HEAD..FETCH_HEAD"):                # the same, or already further than the tested version
            return {"available": False, "new": new, "blocked": None}
        own = count("FETCH_HEAD..HEAD")
        if own:
            return {"available": False, "new": new, "blocked": f"This folder has {own} commit{'s' if own > 1 else ''} of its own, so it does not update."}
        if auto and self._edited():
            return {"available": False, "new": new, "blocked": "This folder has edits of your own, so it does not update by itself. "
                                                               "The button does it and keeps them in a git stash."}
        return {"available": True, "new": new, "blocked": None}

    def _edited(self) -> bool:
        return bool(self._run("status", "--porcelain", "--untracked-files=no").stdout.strip())

    def requirements(self) -> str:
        return self._must("Could not read the new version", "show", "FETCH_HEAD:requirements.txt")

    def apply(self) -> None:
        stashed = self._edited()
        if stashed:
            self._must("Could not set your edits aside", "-c", "user.name=Stemrack", "-c", "user.email=updates@localhost", "stash", "push",
                       "--quiet", "-m", "stemrack: edits before the update on " + time.strftime("%Y-%m-%d %H:%M"))
        r = self._run("merge", "--quiet", "--ff-only", "FETCH_HEAD")
        if r.returncode:
            if stashed:
                self._run("stash", "pop", "--quiet")
            raise UpdateError("Could not install the update: " + ((r.stderr or "").strip().splitlines() or ["merge failed"])[-1])


class ZipFolder:
    """What the installers make: the files from GitHub and .version, which says what they are."""

    def __init__(self, root: Path = ROOT, site: str = SITE, branch: str = BRANCH):
        self.root, self.site, self.branch = Path(root), site, branch
        self.new = None
        self.zip: zipfile.ZipFile | None = None

    def _get(self, url: str, timeout: int) -> bytes:
        try:
            with open_url(url, timeout, {"User-Agent": "git/2.0 (stemrack)"}) as r:
                return r.read(200_000_000)
        except (OSError, ValueError) as e:
            raise UpdateError(f"Could not reach GitHub: {getattr(e, 'reason', None) or e}") from e

    def version(self) -> tuple[str, str]:
        try:
            v = json.loads((self.root / ".version").read_text(encoding="utf-8-sig"))
            return str(v["commit"]), ".".join(reversed(str(v["date"]).split("-")))
        except (OSError, ValueError, KeyError, TypeError):
            return "", ""

    def check(self, auto: bool = False) -> dict:
        # The question git asks before a fetch. A few hundred bytes, and unlike GitHub's API without a limit per hour.
        m = re.search(rb"([0-9a-f]{40}) refs/heads/" + re.escape(self.branch.encode()) + rb"\n", self._get(f"{self.site}.git/info/refs?service=git-upload-pack", 8))
        if not m:
            raise UpdateError("Could not reach GitHub: the answer made no sense")
        self.new = m[1].decode()
        return {"available": self.new != self.version()[0], "new": self.new, "blocked": None}

    def _load(self) -> zipfile.ZipFile:
        if self.zip is None:
            try:
                z = zipfile.ZipFile(io.BytesIO(self._get(f"{self.site}/archive/{self.new}.zip", 120)))
                bad = z.testzip()
            except zipfile.BadZipFile as e:
                raise UpdateError("The download is damaged. Try again.") from e
            top = z.namelist()[0].split("/")[0] if z.namelist() else ""
            if bad or z.comment.decode("ascii", "replace") != self.new or not {f"{top}/stemrack.pyw", f"{top}/stemrack/app.py", f"{top}/requirements.txt"} <= set(z.namelist()):
                raise UpdateError("The download is not what it should be. Try again.")
            self.zip = z
        return self.zip

    def requirements(self) -> str:
        z = self._load()
        return z.read(z.namelist()[0].split("/")[0] + "/requirements.txt").decode("utf-8")

    def apply(self) -> None:
        z = self._load()
        top, tmp, files = z.namelist()[0].split("/")[0] + "/", self.root / ".update", []
        try:
            shutil.rmtree(tmp, ignore_errors=True)
            for i in z.infolist():
                rel = i.filename[len(top):]
                if i.is_dir() or not rel:
                    continue
                if not i.filename.startswith(top) or ".." in rel.split("/") or ":" in rel or rel.startswith("/"):
                    raise UpdateError("The download is not what it should be. Try again.")
                (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
                (tmp / rel).write_bytes(z.read(i))
                files.append(rel)
            for rel in files:                            # everything is on the disk, so from here on it takes a moment
                (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
                _swap(tmp / rel, self.root / rel)
            keep = {self.root / rel for rel in files}
            for p in [*(self.root / "stemrack").rglob("*"), *(self.root / "addons").rglob("*")]:
                if p.is_file() and p not in keep and "__pycache__" not in p.parts:
                    p.unlink(missing_ok=True)
            y, m, d = z.infolist()[0].date_time[:3]
            (self.root / ".version").write_text(json.dumps({"commit": self.new, "date": f"{y}-{m:02}-{d:02}"}), encoding="utf-8")
        except OSError as e:
            raise UpdateError(f"Could not write the new version: {e.strerror or e}") from e
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


def _swap(new: Path, old: Path) -> None:
    """Replace a file. Virus scanners hold fresh files for a moment."""
    for i in range(40):
        try:
            os.replace(new, old)
            return
        except PermissionError:
            if i == 39:
                raise
            time.sleep(0.1)


def folder(root: Path = ROOT) -> GitFolder | ZipFolder:
    return GitFolder(root) if (Path(root) / ".git").exists() else ZipFolder(root)


# ---------------------------------------------------------------- packages
def uv(*args: str, say=None, timeout: int = 3600) -> str | None:
    """Run the uv that lives in this environment. Returns the last error line, or None when it worked."""
    cache = ROOT / ".uv-cache"                           # as in the installers: gigabytes of downloads do not stay behind
    py = console_python()
    try:
        p = subprocess.Popen([py, "-m", "uv", "pip", *args, "--python", py], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                             text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW, env={**os.environ, "UV_CACHE_DIR": str(cache), "NO_COLOR": "1"})
    except OSError as e:
        return str(e)
    clock = threading.Timer(timeout, p.kill)
    clock.start()
    last = ""
    for line in p.stderr:
        if line.strip():
            last = line.strip()
            m = re.match(r"(Downloading|Building) (\S+)(?: \(([\d.]+)(\w+)\))?", last)
            if m and say:
                say(f"{m[1]} {m[2]}" + (f", {float(m[3]):.0f} MB" if m[3] and m[4] == "MiB" and float(m[3]) >= 20 else ""))
            elif last.startswith("Prepared") and say:
                say("Installing packages")
    code = p.wait()
    clock.cancel()
    if code == 0:
        shutil.rmtree(cache, ignore_errors=True)
        return None
    return last or "uv failed"


def _wanted(text: str) -> list[str]:
    return sorted(x for x in (line.split("#")[0].strip() for line in text.splitlines()) if x)


def packages(text: str, root: Path = ROOT, say=None) -> None:
    """Make the environment fit these requirements, with the PyTorch build the installer found to work."""
    done = root / ".venv" / "requirements.txt"
    try:
        have = (done if done.exists() else root / "requirements.txt").read_text(encoding="utf-8")
        if _wanted(have) == _wanted(text):
            return
    except OSError:
        pass
    try:
        build = (root / ".venv" / "torch-build.txt").read_text(encoding="ascii").strip() or "auto"
    except OSError:
        build = "auto"
    if say:
        say("Checking packages")
    path = data_dir() / "requirements.new.txt"
    path.write_text(text, encoding="utf-8")
    bad = uv("install", "-r", str(path), f"--torch-backend={build}", say=say)
    path.unlink(missing_ok=True)
    if bad:
        raise UpdateError(f"A package could not be installed: {bad}")
    done.write_text(text, encoding="utf-8")


def _numbers(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:4])


def renew_downloader() -> str | None:
    """Newest yt-dlp from PyPI. YouTube breaks old ones every few weeks. -> a sentence, or None when nothing changed. Needs no
    restart, every download runs in a process of its own."""
    try:
        with open_url("https://pypi.org/pypi/yt-dlp/json", 15) as r:
            latest = json.load(r)["info"]["version"]
        if _numbers(latest) <= _numbers(metadata.version("yt-dlp")):
            return None
    except (OSError, ValueError, KeyError, metadata.PackageNotFoundError):
        return None
    bad = uv("install", "--upgrade", "yt-dlp[default]")
    return f"The YouTube downloader could not be updated: {bad}." if bad else f"The YouTube downloader is now {latest}."


# ---------------------------------------------------------------- what happened last time
def notes(**changes) -> dict:
    """update.json: what is known about newer versions and how the last update went."""
    path = data_dir() / "update.json"
    try:
        n = json.loads(path.read_text(encoding="utf-8"))
        n = n if isinstance(n, dict) else {}
    except (OSError, ValueError):
        n = {}
    if changes:
        n.update(changes)
        try:
            tmp = path.with_suffix(f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps(n), encoding="utf-8")
            os.replace(tmp, path)
        except OSError:
            pass
    return n


# ---------------------------------------------------------------- inside the running program
class Watch(threading.Thread):
    """Asks GitHub right at the start, while everything else loads, and then every six hours."""

    def __init__(self, where: GitFolder | ZipFolder | None = None):
        super().__init__(daemon=True, name="updates")
        self.where = where or folder()
        self.answer: dict = {}
        self.asked = threading.Event()

    def run(self) -> None:
        while True:
            self.ask()
            time.sleep(EVERY)

    def ask(self) -> None:
        try:
            self.answer = self.where.check(auto=True)
            if self.answer["available"]:
                notes(found=self.answer["new"])
        except UpdateError as e:
            log.info("No answer about updates: %s", e)
        except Exception:  # noqa: BLE001 - never a reason not to start
            log.exception("Asking for updates failed")
        self.asked.set()

    def ready(self) -> bool:
        """At the start: install something before the window opens? Waits a moment for GitHub, a little longer when the last
        session already knew of a new version. A version that failed twice is left to the button."""
        n = notes()
        self.asked.wait(4 if n.get("found") not in (None, self.where.version()[0]) else 1.5)
        new = self.answer.get("new")
        return bool(self.answer.get("available")) and (n.get("tries") or {}).get(new, 0) < 2


def finish_later(by_hand: bool = False) -> None:
    """Start this module as a program. It waits until the one that calls this is gone."""
    again = [x for x in sys.argv[1:] if x != "--after-update"]
    _on_its_own([window_python(), "-m", "stemrack.updates", "--after", str(os.getpid()), *(["--by-hand"] if by_hand else []), "--", *again])


def _on_its_own(command: list[str]) -> None:
    """Start a program that goes on when this one, or the terminal it came from, is closed."""
    subprocess.Popen(command, cwd=str(ROOT), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True,
                     creationflags=NO_WINDOW, start_new_session=sys.platform != "win32")


def start_program(args: list[str]) -> None:
    """Start Stemrack. On a Mac as the app it was, so that the Dock knows it."""
    app = os.environ.get("STEMRACK_APP")                 # set by the app that install.sh makes
    if app and Path(app).is_dir():
        keep = [x for k, v in os.environ.items() if k.startswith("STEMRACK_") and k != "STEMRACK_APP" for x in ("--env", f"{k}={v}")]
        if subprocess.run(["open", "-n", *keep, app, "--args", *args], stdin=subprocess.DEVNULL, capture_output=True).returncode == 0:
            return
    _on_its_own([window_python(), str(ROOT / "stemrack.pyw"), *args])


def rescue() -> bool:
    """The program crashed at the start. A newer version may have it fixed."""
    try:
        if not folder().check(auto=True)["available"]:
            return False
    except UpdateError:
        return False
    finish_later()
    return True


# ---------------------------------------------------------------- while the program is closed
class Lock:
    """One update at a time. The system lets go of it even when the program crashes."""

    def __enter__(self):
        self.file = open(data_dir() / "update.lock", "a+")
        try:
            if sys.platform == "win32":
                import msvcrt

                self.file.seek(0)
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.mine = True
        except OSError:
            self.mine = False
        return self.mine

    def __exit__(self, *_):
        if self.mine and sys.platform == "win32":
            import msvcrt

            self.file.seek(0)
            msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)
        self.file.close()


def running() -> bool:
    """Is an update being installed right now?"""
    with Lock() as mine:
        return not mine


def _gone(pid: int, seconds: float) -> bool:
    """Wait for a process to end, so that none of its files is in use any more."""
    if sys.platform == "win32":
        import ctypes

        k = ctypes.windll.kernel32
        k.OpenProcess.restype = ctypes.c_void_p
        h = k.OpenProcess(0x00100000, False, pid)        # SYNCHRONIZE
        if not h:
            return True
        ended = k.WaitForSingleObject(ctypes.c_void_p(h), int(seconds * 1000)) == 0
        k.CloseHandle(ctypes.c_void_p(h))
        return ended
    end = time.time() + seconds
    while time.time() < end:
        try:
            os.kill(pid, 0)
        except OSError:
            return True
        time.sleep(0.1)
    return False


def install(say, by_hand: bool = False, where: GitFolder | ZipFolder | None = None) -> bool:
    """Packages first, then the code: when a package fails, the version that is here keeps working."""
    f = where or folder()
    old = f.version()[0]
    c = f.check(auto=not by_hand)
    if not c["available"]:
        return False
    tries = {c["new"]: (notes().get("tries") or {}).get(c["new"], 0) + 1}
    notes(tries=tries, found=c["new"])
    say("Downloading the new version")
    packages(f.requirements(), f.root, say)
    say("Installing the new version")
    f.apply()
    notes(tries={}, found=None, news={"from": old, "to": c["new"]})
    return True


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="stemrack.updates")
    ap.add_argument("--after", type=int, help="wait for this process to end")
    ap.add_argument("--by-hand", action="store_true", help="asked for with the button")
    ap.add_argument("--no-window", action="store_true")
    ap.add_argument("again", nargs="*", help="what Stemrack was started with")
    a = ap.parse_args(argv)
    from logging.handlers import RotatingFileHandler

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=[RotatingFileHandler(data_dir() / "update.log", maxBytes=300_000, backupCount=1, encoding="utf-8")])
    state = {"text": "Closing Stemrack", "over": False}

    def say(text: str) -> None:
        log.info(text)
        state["text"] = text

    def work() -> None:
        flag = data_dir() / "starting"
        if a.after and not _gone(a.after, 40):
            log.warning("Stemrack is still running, so nothing was changed")
            state["over"] = True
            return
        try:
            notes(error=None, news=None)
            say("Looking for the new version")
            if install(say, a.by_hand):
                log.info("Done")
        except UpdateError as e:
            log.warning("%s", e)
            notes(error=str(e))
        except Exception as e:  # noqa: BLE001 - whatever it was, the program has to come back
            log.exception("The update failed")
            notes(error=f"{type(e).__name__}. The details are in update.log.")
        say("Starting Stemrack")
        flag.touch()
        start_program(["--after-update", *a.again])
        for _ in range(300):                             # the program takes the flag away when its window is there
            if not flag.exists():
                break
            time.sleep(0.1)
        flag.unlink(missing_ok=True)
        state["over"] = True

    with Lock() as mine:
        if not mine:
            return 0
        t = threading.Thread(target=work, daemon=True)
        t.start()
        if not a.no_window:
            try:
                splash(state)
            except Exception:  # noqa: BLE001 - no window, but the update runs all the same
                log.info("No window for the update", exc_info=True)
        t.join()
    return 0


def splash(state: dict) -> None:
    """A small window while Stemrack itself is closed: its six bars, moving, and what is going on."""
    import math
    import tkinter as tk

    from .winui import ICON, own_taskbar_button, paint_title

    if sys.platform == "win32":
        import ctypes

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
        own_taskbar_button()
    w = tk.Tk()
    w.withdraw()
    k = max(1.0, w.winfo_fpixels("1i") / 96)
    wide, high = int(430 * k), int(128 * k)
    w.title("Stemrack")
    w.resizable(False, False)
    w.geometry(f"{wide}x{high}+{(w.winfo_screenwidth() - wide) // 2}+{(w.winfo_screenheight() - high) * 2 // 5}")
    w.protocol("WM_DELETE_WINDOW", lambda: None)         # closing it halfway would leave half a program
    c = tk.Canvas(w, width=wide, height=high, bg="#2a3339", highlightthickness=0)
    c.pack()
    colours, tall = ("#de6cbb", "#ca8f2a", "#8b7cee", "#e5644a", "#2f9fdd", "#43ab66"), (0.62, 1, 0.78, 0.46, 0.34, 0.55)
    bars = [c.create_rectangle(0, 0, 0, 0, fill=x, width=0) for x in colours]
    bold, plain = (("Segoe UI Semibold", 15), ("Segoe UI", 10)) if sys.platform == "win32" else (("Helvetica", 17, "bold"), ("Helvetica", 12)) if sys.platform == "darwin" else (("Sans", 14, "bold"), ("Sans", 10))
    c.create_text(130 * k, 50 * k, anchor="w", text="Updating Stemrack", fill="#e8eef0", font=bold)
    line = c.create_text(130 * k, 78 * k, anchor="w", text="", fill="#a3b1b8", font=plain)
    began = time.time()

    def tick() -> None:
        if state["over"]:
            w.destroy()
            return
        c.itemconfigure(line, text=state["text"])
        for i, b in enumerate(bars):
            h = 60 * k * tall[i] * (0.62 + 0.38 * math.sin((time.time() - began) * (3.1 + 0.7 * i) + i))
            c.coords(b, (28 + 14 * i) * k, 94 * k - h, (39 + 14 * i) * k, 94 * k)
        w.after(40, tick)

    if sys.platform == "win32":
        import ctypes

        w.iconbitmap(str(ICON))
        w.update_idletasks()
        paint_title(ctypes.windll.user32.GetParent(w.winfo_id()))
    tick()
    w.deiconify()
    w.mainloop()


if __name__ == "__main__":
    sys.exit(main())
