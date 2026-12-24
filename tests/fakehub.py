"""A stand-in for github.com that serves this checkout, so that installing and updating can be tested before anything is public.

    python tests/fakehub.py 8123            serves the last commit as branch "release"
    GET /next?version=9.9.9&package=six     from now on there is a newer version, which also needs one more package

The addresses are the ones the installers and updates.py use: <site>.git/info/refs, <site>/archive/..., <site>/raw/release/install.ps1
and install.sh.
"""
from __future__ import annotations

import io
import subprocess
import sys
import tempfile
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent.parent
NAME = "/ckrickie/stemrack"


def git(*a: str, cwd: Path = ROOT, text: bool = True):
    r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "-c", "safe.directory=*", *a], cwd=cwd, capture_output=True, text=text)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip() if text else r.stdout


class Hub:
    def __init__(self, repo: Path = ROOT):
        self.repo = repo
        self.release = git("rev-parse", "HEAD", cwd=repo)
        self.asked: list[str] = []

    def new_version(self, version: str, package: str | None = None) -> str:
        """Commit a newer version on a copy and make it the release."""
        copy = Path(tempfile.mkdtemp()) / "repo"
        git("clone", "-q", "--no-hardlinks", str(self.repo), str(copy))
        git("checkout", "-q", "--detach", self.release, cwd=copy)
        f = copy / "stemrack" / "__init__.py"
        f.write_text("\n".join(f'__version__ = "{version}"' if x.startswith("__version__") else x for x in f.read_text(encoding="utf-8").splitlines()) + "\n", encoding="utf-8")
        (copy / "stemrack" / "new_file.py").write_text("NEW = True\n")
        if package:
            with open(copy / "requirements.txt", "a", encoding="utf-8") as r:
                r.write(package + "\n")
        git("add", "-A", cwd=copy), git("commit", "-qm", version, cwd=copy)
        self.repo, self.release = copy, git("rev-parse", "HEAD", cwd=copy)
        return self.release

    def zip(self, what: str) -> bytes:
        return git("archive", "--format=zip", f"--prefix=stemrack-{what}/", self.release, cwd=self.repo, text=False)

    def answer(self, path: str) -> tuple[int, bytes]:
        u = urlsplit(path)
        self.asked.append(u.path)
        if u.path == "/next":
            q = parse_qs(u.query)
            return 200, self.new_version(q["version"][0], q.get("package", [None])[0]).encode()
        if u.path == f"{NAME}.git/info/refs":
            line = lambda s: f"{len(s) + 4:04x}{s}".encode()
            return 200, line("# service=git-upload-pack\n") + b"0000" + line(f"{'1' * 40} HEAD\0symref=HEAD:refs/heads/main\n") + line(f"{'1' * 40} refs/heads/main\n") + line(f"{self.release} refs/heads/release\n") + b"0000"
        if u.path in (f"{NAME}/archive/{self.release}.zip", f"{NAME}/archive/refs/heads/release.zip"):
            return 200, self.zip(self.release if self.release in u.path else "release")
        if u.path == f"{NAME}/archive/refs/heads/release.tar.gz":
            return 200, git("archive", "--format=tar.gz", "--prefix=stemrack-release/", self.release, cwd=self.repo, text=False)
        if u.path in (f"{NAME}/raw/release/install.ps1", f"{NAME}/raw/release/install.sh"):
            z = zipfile.ZipFile(io.BytesIO(self.zip("x")))
            return 200, z.read("stemrack-x/" + u.path.rsplit("/", 1)[1])
        return 404, b"Not found"

    def serve(self, port: int = 0) -> ThreadingHTTPServer:
        hub = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                code, body = hub.answer(self.path)
                self.send_response(code)
                self.send_header("Content-Type", "text/plain; charset=utf-8" if self.path.endswith(("ps1", "sh")) else "application/octet-stream")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    s = Hub().serve(int(sys.argv[1]))
    print(f"http://127.0.0.1:{s.server_port}{NAME}", flush=True)
    s.serve_forever()
