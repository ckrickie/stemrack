"""Downloads: old certificates, servers that are down, and what the window says about it."""
from __future__ import annotations

import hashlib
import json
import ssl
import sys
import threading
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from stemrack import SR, STEMS, net, worker  # noqa: E402

GOOD = b"model" * 1000


@pytest.fixture
def server():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            code, body = {"/good": (200, GOOD), "/other": (200, b"<html>maintenance</html>")}.get(self.path, (503, b""))
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    s = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}"
    s.shutdown()


def test_the_next_address_is_tried_until_the_file_is_right(server, tmp_path):
    seen, to = [], tmp_path / "new" / "model.ckpt"
    net.fetch(["http://127.0.0.1:9/down", f"{server}/gone", f"{server}/other", f"{server}/good"], to, hashlib.sha256(GOOD).hexdigest(), seen.append)
    assert to.read_bytes() == GOOD and seen[-1] == 1.0 and [p.name for p in to.parent.iterdir()] == ["model.ckpt"]
    with pytest.raises(net.DownloadError) as e:
        net.fetch([f"{server}/gone", f"{server}/other"], tmp_path / "x", hashlib.sha256(GOOD).hexdigest())
    assert "sent a different file" in str(e.value) and e.value.hosts == ["127.0.0.1"] and not (tmp_path / "x").exists()


def test_certificates_come_from_mozilla_first():
    """Windows hands Python roots that expired years ago. With one of those a good server counts as expired."""
    certifi = pytest.importorskip("certifi")
    first = next(net._trust())
    assert len(first.get_ca_certs()) == Path(certifi.where()).read_text(encoding="utf-8").count("BEGIN CERTIFICATE")


def test_a_certificate_only_windows_knows_still_works(monkeypatch):
    """A virus scanner or a company that looks into the traffic has its own root, which Mozilla does not know."""
    asked = []

    def urlopen(request, timeout, context):
        asked.append(context)
        if len(asked) == 1:
            raise urllib.error.URLError(ssl.SSLCertVerificationError(1, "unable to get local issuer certificate"))
        return "page"

    monkeypatch.setattr(net.urllib.request, "urlopen", urlopen)
    assert net.open_url("https://example.org") == "page" and len(asked) == 2 and asked[0] is not asked[1]


def test_wrapped_errors_are_explained():
    try:
        try:
            try:
                raise ssl.SSLCertVerificationError(1, "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: certificate has expired")
            except ssl.SSLError as e:
                raise urllib.error.URLError(e)
        except urllib.error.URLError:
            raise ValueError("Could not load the checkpoint given the provided name", "final0")      # what beat_this makes of it
    except ValueError as e:
        assert "does not trust the server's certificate" in worker.explain(e)
    assert "from a.org or b.org" in worker.explain(net.DownloadError([("a.org", "down"), ("b.org", "down"), ("a.org", "slow")]))
    assert "TypeError" in worker.explain(TypeError("x"))


def test_finished_stems_are_kept_for_the_next_try(tmp_path):
    assert worker._split_before(tmp_path) is None
    x = np.linspace(-0.5, 0.5, SR, dtype=np.float32)[:, None].repeat(2, 1)
    for s in (*STEMS, "mix"):
        sf.write(tmp_path / f"{s}.flac", x, SR, subtype="PCM_16")
    (tmp_path / "peaks.bin").write_bytes(b"x")
    assert worker._split_before(tmp_path) is None                    # stopped while the stems were being written
    (tmp_path / "split.json").write_text(json.dumps({"quality": "best", "gain": 0.5}))
    assert worker._split_before(tmp_path) == {"quality": "best", "gain": 0.5, "whole": False}      # from before 1.3.1
    y = worker._read_stems(tmp_path, SR - 10, 0.5, lambda p: None)
    assert y.shape == (6, SR - 10, 2) and abs(float(y[3, 0, 0]) + 1.0) < 1e-3
    del y
    (tmp_path / "bass.flac").unlink()
    assert worker._split_before(tmp_path) is None
