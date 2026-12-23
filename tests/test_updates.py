"""Updates against a real git remote on disk and against a stand-in for GitHub."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import fakehub  # noqa: E402

from stemrack import updates  # noqa: E402
from stemrack.updates import GitFolder, UpdateError, Watch, ZipFolder, install, notes  # noqa: E402

REAL = Path(__file__).resolve().parent.parent


def git(cwd, *a):
    return fakehub.git(*a, cwd=cwd)


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("STEMRACK_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


@pytest.fixture
def pip(monkeypatch):
    """Instead of installing packages, remember what was asked for."""
    calls = []
    monkeypatch.setattr(updates, "uv", lambda *a, say=None: calls.append(Path(a[a.index("-r") + 1]).read_text(encoding="utf-8")))
    return calls


# ---------------------------------------------------------------- git checkout
@pytest.fixture
def world(tmp_path):
    remote, dev, user = tmp_path / "remote.git", tmp_path / "dev", tmp_path / "user"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))
    git(tmp_path, "clone", "-q", str(remote), str(dev))
    git(dev, "checkout", "-q", "-B", "main")
    (dev / "app.py").write_text("one\n")
    (dev / "requirements.txt").write_text("a\n")
    git(dev, "add", "."), git(dev, "commit", "-qm", "one"), git(dev, "push", "-q", "origin", "main", "main:release")
    git(tmp_path, "clone", "-q", str(remote), str(user))
    (user / ".venv").mkdir()

    def push(text="two\n", req=None, tested=True):
        (dev / "app.py").write_text(text)
        if req:
            (dev / "requirements.txt").write_text(req)
        git(dev, "commit", "-qam", text.strip()), git(dev, "push", "-q", "origin", "main", *(["main:release"] if tested else []))

    return user, GitFolder(user, str(remote)), push


def test_git_nothing_new(world):
    _, f, _ = world
    assert f.check()["available"] is False and len(f.version()[0]) == 40 and f.version()[1].count(".") == 2


def test_git_only_tested_versions_arrive(world, pip):
    user, f, push = world
    push("two\n", tested=False)
    assert f.check()["available"] is False
    push("three\n")
    assert install(print, where=f) and (user / "app.py").read_text() == "three\n"
    assert pip == [] and notes()["news"]["to"] == f.version()[0]


def test_git_further_than_the_tested_version_is_fine(world):
    user, f, push = world
    push("two\n", tested=False)
    git(user, "pull", "-q", "origin", "main")
    assert f.check() == {"available": False, "new": f.check()["new"], "blocked": None}


def test_git_edits_stop_the_automatic_update_and_survive_the_button(world, pip):
    user, f, push = world
    (user / "app.py").write_text("mine\n")
    push()
    assert "edits of your own" in f.check(auto=True)["blocked"]
    assert install(print, where=f) is False and (user / "app.py").read_text() == "mine\n"
    assert install(print, by_hand=True, where=f) and (user / "app.py").read_text() == "two\n"
    assert "mine" in git(user, "stash", "show", "-p")


def test_git_own_commits_and_branches_block(world):
    user, f, push = world
    push()
    git(user, "checkout", "-q", "-b", "idea")
    assert "idea" in f.check()["blocked"]
    git(user, "checkout", "-q", "main")
    (user / "app.py").write_text("mine\n")
    git(user, "commit", "-qam", "mine")
    assert "1 commit of its own" in f.check()["blocked"]


def test_git_offline(world):
    user, f, _ = world
    git(user, "remote", "set-url", "origin", str(user / "gone.git"))
    with pytest.raises(UpdateError, match="GitHub"):
        f.check()


# ---------------------------------------------------------------- folder made by install.ps1
@pytest.fixture
def hub(tmp_path):
    """A small program on the stand-in for GitHub, and its installed copy."""
    repo = tmp_path / "repo"
    (repo / "stemrack" / "web").mkdir(parents=True)
    for f in ("updates.py", "net.py", "paths.py", "winui.py", "__init__.py"):
        shutil.copy(REAL / "stemrack" / f, repo / "stemrack" / f)
    (repo / "stemrack" / "app.py").write_text("")
    (repo / "stemrack" / "web" / "old.js").write_text("old")
    (repo / "requirements.txt").write_text("a>=1   # comment\n\nb\n")
    (repo / "stemrack.pyw").write_text("import json, os, sys\nfrom pathlib import Path\nfrom stemrack import __version__\nh = Path(os.environ['STEMRACK_HOME'])\n"
                                       "(h / 'started.json').write_text(json.dumps([__version__, sys.argv[1:]]))\n(h / 'starting').unlink()\n")
    git(repo, "init", "-q", "-b", "main"), git(repo, "add", "-A"), git(repo, "commit", "-qm", "first")
    h = fakehub.Hub(repo)
    server = h.serve()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    h.site = f"http://127.0.0.1:{server.server_port}{fakehub.NAME}"
    h.user = tmp_path / "user"
    subprocess.run(["git", "clone", "-q", str(repo), str(h.user)], check=True)
    shutil.rmtree(h.user / ".git", ignore_errors=True)
    if (h.user / ".git").exists():                       # git makes read-only files, which Windows does not delete
        subprocess.run(["cmd", "/c", "rmdir", "/s", "/q", str(h.user / ".git")], check=True)
    (h.user / ".version").write_text(json.dumps({"commit": h.release, "date": "2026-12-23"}), encoding="utf-8")
    (h.user / ".venv").mkdir()
    yield h
    server.shutdown()


def test_zip_update(hub, pip):
    f = ZipFolder(hub.user, hub.site)
    assert f.check()["available"] is False and f.version() == (hub.release, "23.12.2026")
    git(hub.repo, "rm", "-q", "stemrack/web/old.js"), git(hub.repo, "commit", "-qm", "gone"), setattr(hub, "release", git(hub.repo, "rev-parse", "HEAD"))
    new = hub.new_version("2.0.0")
    (hub.user / "stemrack" / "__pycache__").mkdir()
    (hub.user / "stemrack" / "__pycache__" / "x.pyc").write_text("")
    assert install(print, where=f)
    assert '"2.0.0"' in (hub.user / "stemrack" / "__init__.py").read_text() and (hub.user / "stemrack" / "new_file.py").exists()
    assert not (hub.user / "stemrack" / "web" / "old.js").exists() and (hub.user / "stemrack" / "__pycache__" / "x.pyc").exists()
    assert f.version()[0] == new and not (hub.user / ".update").exists() and pip == []
    assert f.check()["available"] is False


def test_zip_packages_come_first(hub, pip):
    f = ZipFolder(hub.user, hub.site)
    hub.new_version("2.0.0", "six")
    assert install(print, where=f) and len(pip) == 1 and "six" in pip[0]
    assert "six" in (hub.user / ".venv" / "requirements.txt").read_text()


def test_a_failed_package_changes_nothing_and_is_not_tried_forever(hub, monkeypatch):
    f = ZipFolder(hub.user, hub.site)
    hub.new_version("2.0.0", "six")
    monkeypatch.setattr(updates, "uv", lambda *a, **k: "No matching distribution")
    before = (hub.user / "stemrack" / "__init__.py").read_text()
    for n in (1, 2):
        w = Watch(ZipFolder(hub.user, hub.site))
        w.ask()
        assert w.ready()
        with pytest.raises(UpdateError, match="No matching"):
            install(print, where=f)
        assert notes()["tries"] == {hub.release: n} and (hub.user / "stemrack" / "__init__.py").read_text() == before
    w = Watch(ZipFolder(hub.user, hub.site))
    w.ask()
    assert w.answer["available"] and not w.ready()       # from now on only the button
    hub.new_version("3.0.0")
    w.ask()
    assert w.ready()                                     # a newer one gets its own chance


def test_zip_refuses_other_files(hub, pip, monkeypatch):
    f = ZipFolder(hub.user, hub.site)
    hub.new_version("2.0.0")
    monkeypatch.setattr(hub, "zip", lambda what: b"<html>Sign in to the hotel</html>")
    with pytest.raises(UpdateError, match="damaged"):
        install(print, where=f)
    monkeypatch.setattr(hub, "zip", lambda what: fakehub.git("archive", "--format=zip", "--prefix=x/", "HEAD~1", cwd=hub.repo, text=False))
    with pytest.raises(UpdateError, match="not what it should be"):
        install(print, where=f)
    assert f.version()[0] != hub.release


def test_no_internet_is_no_reason_not_to_start(hub):
    w = Watch(ZipFolder(hub.user, "http://127.0.0.1:9/nobody/here"))
    t = time.time()
    w.start()
    assert w.ready() is False and time.time() - t < 4
    with pytest.raises(UpdateError, match="Could not reach GitHub"):
        w.where.check()


def test_whole_update_as_a_program(hub, home):
    """Stemrack closes, the update runs in a process of its own, and the new version starts with the old arguments."""
    hub.new_version("2.0.0")
    env = {**os.environ, "STEMRACK_SOURCE": hub.site, "STEMRACK_HOME": str(home)}
    closing = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1.5)"])
    threading.Thread(target=closing.wait, daemon=True).start()      # on Linux a finished child counts as alive until someone asks
    t = time.time()
    r = subprocess.run([sys.executable, "-m", "stemrack.updates", "--after", str(closing.pid), "--no-window", "--", "--browser", "--port", "5"], cwd=hub.user, env=env, timeout=60)
    assert r.returncode == 0 and time.time() - t > 1.2, (home / "update.log").read_text()
    assert json.loads((home / "started.json").read_text()) == ["2.0.0", ["--after-update", "--browser", "--port", "5"]]
    n = json.loads((home / "update.json").read_text())
    assert n["error"] is None and n["news"]["to"] == hub.release and n["tries"] == {}


def test_one_update_at_a_time(home):
    home.mkdir(exist_ok=True)
    assert updates.running() is False
    with updates.Lock() as mine:
        assert mine
        code = "import sys; sys.path.insert(0, sys.argv[1]); from stemrack import updates; print(updates.running())"
        assert subprocess.run([sys.executable, "-c", code, str(REAL)], capture_output=True, text=True).stdout.strip() == "True"
    assert updates.running() is False


def test_version_order():
    assert updates._numbers("2026.12.12") > updates._numbers("2026.9.30")
