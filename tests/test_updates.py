"""The update button against a real git remote on disk."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from stemrack.updates import UpdateError, Updater, _numbers  # noqa: E402


def git(cwd, *a):
    r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *a], cwd=cwd, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture
def world(tmp_path):
    remote, dev, user = tmp_path / "remote.git", tmp_path / "dev", tmp_path / "user"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))
    git(tmp_path, "clone", "-q", str(remote), str(dev))
    git(dev, "checkout", "-q", "-B", "main")
    (dev / "app.py").write_text("one\n")
    (dev / "requirements.txt").write_text("a\n")
    git(dev, "add", "."), git(dev, "commit", "-qm", "one"), git(dev, "push", "-q", "origin", "main")
    git(tmp_path, "clone", "-q", str(remote), str(user))

    def release(text="two\n", req=None):
        (dev / "app.py").write_text(text)
        if req:
            (dev / "requirements.txt").write_text(req)
        git(dev, "commit", "-qam", text.strip()), git(dev, "push", "-q", "origin", "main")

    return user, Updater(user, str(remote)), release


def test_nothing_new(world):
    _, u, _ = world
    assert u.update() == {"updated": False, "available": False, "behind": 0}
    assert u.version()


def test_update_and_package_flag(world):
    user, u, release = world
    release()
    r = u.update()
    assert r["updated"] and not r["packages"] and (user / "app.py").read_text() == "two\n"
    release("three\n", "a\nb\n")
    assert u.update()["packages"]


def test_local_edits_are_kept(world):
    user, u, release = world
    (user / "app.py").write_text("mine\n")
    release()
    assert u.update()["stashed"] and (user / "app.py").read_text() == "two\n"
    assert "mine" in git(user, "stash", "show", "-p")


def test_own_commits_and_branches_block(world):
    user, u, release = world
    release()
    git(user, "checkout", "-q", "-b", "idea")
    assert "idea" in u.update()["blocked"]
    git(user, "checkout", "-q", "main")
    (user / "app.py").write_text("mine\n")
    git(user, "commit", "-qam", "mine")
    assert "1 commit " in u.update()["blocked"]


def test_zip_folder_becomes_a_checkout(world, tmp_path):
    _, u, _ = world
    z = tmp_path / "zip"
    z.mkdir()
    (z / "app.py").write_text("old\n")
    r = Updater(z, u.remote).update()
    assert r["updated"] and (z / "app.py").read_text() == "one\n" and (z / ".git").exists()


def test_offline(world):
    user, _, _ = world
    git(user, "remote", "set-url", "origin", str(user / "gone.git"))
    with pytest.raises(UpdateError, match="GitHub"):
        Updater(user, "x").check()


def test_version_order():
    assert _numbers("2026.12.12") > _numbers("2026.9.30")
