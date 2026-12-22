"""Settings -> Check for updates: newest code from GitHub, newest YouTube downloader, restart. One click.

Safe for a folder you also develop in. Uncommitted edits to tracked files are kept in a git stash, never discarded. Another
branch checked out, or local commits GitHub does not have, stop the update with a reason. Songs, settings and exports live
outside this folder and are never touched. Same rules as Clipper's updater.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = "https://github.com/ckrickie/stemrack.git"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class UpdateError(Exception):
    pass


class Updater:
    def __init__(self, root: Path = ROOT, remote: str = REPO, branch: str = "main", git: str = "git"):
        self.root, self.remote, self.branch, self.git = Path(root), remote, branch, git

    def _run(self, *args: str, timeout: int = 180) -> subprocess.CompletedProcess:
        # stdin is closed so no prompt can hang the app. Git Credential Manager still opens its own sign-in window the first
        # time, because this repository is private.
        try:
            return subprocess.run([self.git, *args], cwd=self.root, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  stdin=subprocess.DEVNULL, timeout=timeout, creationflags=NO_WINDOW)
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(args, 1, "", "GitHub did not answer in time")

    def _must(self, why: str, *args: str) -> str:
        r = self._run(*args)
        if r.returncode:
            lines = [x for x in (r.stderr or "").strip().splitlines() if x.strip()]
            raise UpdateError(f"{why}: {lines[-1].strip() if lines else 'git failed'}")
        return r.stdout.strip()

    def version(self) -> str:
        """Short commit and date of the code that runs, or an empty string."""
        if not (self.root / ".git").exists() or not shutil.which(self.git):
            return ""
        r = self._run("log", "-1", "--format=%h, %cd", "--date=format:%d.%m.%Y")
        return r.stdout.strip() if r.returncode == 0 else ""

    def check(self) -> dict:
        """Ask GitHub for main and compare. Changes nothing."""
        if shutil.which(self.git) is None:
            raise UpdateError("Git is not installed. In PowerShell: winget install Git.Git")
        if not (self.root / ".git").exists():
            if not self._must("Could not reach GitHub", "ls-remote", self.remote, f"refs/heads/{self.branch}"):
                raise UpdateError("Could not find Stemrack on GitHub")
            return {"available": True}
        here = self._must("Could not read the current branch", "rev-parse", "--abbrev-ref", "HEAD")
        if here != self.branch:
            return {"available": False, "blocked": f'Branch "{here}" is checked out. Switch to {self.branch} to update.'}
        source = "origin" if "origin" in self._run("remote").stdout.split() else self.remote
        self._must("Could not reach GitHub", "fetch", "--quiet", "--no-tags", source, f"refs/heads/{self.branch}")
        behind = int(self._must("Could not compare versions", "rev-list", "--count", "HEAD..FETCH_HEAD") or 0)
        ahead = int(self._must("Could not compare versions", "rev-list", "--count", "FETCH_HEAD..HEAD") or 0)
        if ahead:
            return {"available": False, "blocked": f"This folder has {ahead} commit{'s' if ahead > 1 else ''} that GitHub does not have. Push {'them' if ahead > 1 else 'it'} first."}
        return {"available": behind > 0, "behind": behind}

    def update(self) -> dict:
        c = self.check()
        if not c["available"]:
            return {"updated": False, **c}
        if not (self.root / ".git").exists():            # came as a ZIP: turn it into a checkout
            self._must("Could not prepare this folder", "init", "--quiet")
            self._must("Could not prepare this folder", "remote", "add", "origin", self.remote)
            self._must("Could not download the update", "fetch", "--quiet", "--no-tags", "origin", f"refs/heads/{self.branch}")
            self._must("Could not apply the update", "reset", "--quiet", "--hard", "FETCH_HEAD")
            self._must("Could not apply the update", "branch", "-M", self.branch)
            return {"updated": True, "packages": True}
        packages = self._run("diff", "--quiet", "HEAD", "FETCH_HEAD", "--", "requirements.txt").returncode != 0
        stashed = False
        if self._run("status", "--porcelain", "--untracked-files=no").stdout.strip():
            self._must("Could not set your local edits aside", "-c", "user.name=Stemrack", "-c", "user.email=updates@localhost", "stash", "push",
                       "--quiet", "-m", "stemrack: local changes before update " + time.strftime("%Y-%m-%dT%H:%M:%S"))
            stashed = True
        m = self._run("merge", "--quiet", "--ff-only", "FETCH_HEAD")
        if m.returncode:
            if stashed:
                self._run("stash", "pop", "--quiet")
            raise UpdateError("Could not apply the update: " + ((m.stderr or "merge failed").strip().splitlines() or ["merge failed"])[-1])
        return {"updated": True, "packages": packages, "stashed": stashed, "behind": c.get("behind")}


def uv(*args: str, timeout: int = 1800) -> str | None:
    """Run the uv that lives in this environment. Returns the last error line, or None when it worked."""
    from .jobs import console_python

    cache = ROOT / ".uv-cache"                           # as in install.ps1: gigabytes of downloads do not stay behind
    try:
        r = subprocess.run([console_python(), "-m", "uv", "pip", *args, "--python", console_python()], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", stdin=subprocess.DEVNULL, timeout=timeout, creationflags=NO_WINDOW, env={**os.environ, "UV_CACHE_DIR": str(cache)})
    except (OSError, subprocess.TimeoutExpired) as e:
        return str(e)
    if r.returncode == 0:
        shutil.rmtree(cache, ignore_errors=True)
        return None
    lines = [x for x in (r.stderr or r.stdout or "").strip().splitlines() if x.strip()]
    return lines[-1] if lines else "uv failed"


def install_requirements(root: Path = ROOT) -> str | None:
    """Same PyTorch build as the installer found to work."""
    try:
        build = (root / ".venv" / "torch-build.txt").read_text(encoding="ascii").strip() or "auto"
    except OSError:
        build = "auto"
    return uv("install", "-r", str(root / "requirements.txt"), f"--torch-backend={build}")


def _numbers(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:4])


def newer_downloader() -> str | None:
    """Version of yt-dlp on PyPI if it is newer than the installed one. YouTube breaks old ones every few weeks."""
    try:
        with urllib.request.urlopen("https://pypi.org/pypi/yt-dlp/json", timeout=15) as r:
            latest = json.load(r)["info"]["version"]
        return latest if _numbers(latest) > _numbers(metadata.version("yt-dlp")) else None
    except (OSError, ValueError, KeyError, metadata.PackageNotFoundError):
        return None


def run_all(updater: Updater | None = None) -> dict:
    """The button. -> {"message", "restart"}; raises UpdateError with a reason to show."""
    u = updater or Updater()
    r = u.update()
    notes = []
    if r["updated"]:
        if r.get("packages"):
            bad = install_requirements(u.root)
            if bad:
                raise UpdateError(f"The new code is here, but a package failed to install: {bad}. Run install.ps1 once.")
        notes.append("Updated to the newest version." + (" Your local edits are kept in a git stash." if r.get("stashed") else ""))
    latest = newer_downloader()
    if latest:
        bad = uv("install", "--upgrade", "yt-dlp[default]")
        notes.append(f"YouTube downloader updated to {latest}." if not bad else f"The YouTube downloader could not be updated: {bad}.")
    if r.get("blocked"):
        notes.append(r["blocked"])
    elif not r["updated"]:
        notes.insert(0, "You have the newest version.")
    return {"message": " ".join(notes), "restart": bool(r["updated"])}


def restart() -> None:
    """Start the app again, told to wait until this one is gone."""
    p = Path(sys.executable)
    w = p.with_name("pythonw.exe")
    subprocess.Popen([str(w if w.exists() else p), str(ROOT / "stemrack.pyw"), "--after-update"], cwd=str(ROOT), close_fds=True, creationflags=NO_WINDOW)
