"""Downloads that also work on computers with old certificates.

Windows keeps root certificates that ran out years ago and gets new ones only when a program of its own asks for them. Python takes that
list as it is. For a server with a Let's Encrypt certificate it can then end at an expired root and call the server expired. Mozilla's
list, which comes with the package certifi, is current. The list of Windows stays as the second try, for networks and virus scanners
that put a certificate of their own there.
"""

from __future__ import annotations

import hashlib
import http.client
import logging
import os
import ssl
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

log = logging.getLogger("stemrack")


class DownloadError(OSError):
    """None of the addresses worked. The text says why for each."""

    def __init__(self, why: list[tuple[str, str]]):
        super().__init__("; ".join(f"{host}: {reason}" for host, reason in why))
        self.hosts = list(dict.fromkeys(host for host, _ in why))


def _trust():
    try:
        import certifi

        yield ssl.create_default_context(cafile=certifi.where())
    except (ImportError, OSError):
        pass
    yield ssl.create_default_context()


def open_url(url: str, timeout: float = 20, headers: dict | None = None):
    """urlopen that is right about certificates."""
    request, last = urllib.request.Request(url, headers=headers or {"User-Agent": "Mozilla/5.0 (Stemrack)"}), None
    for context in _trust():
        try:
            return urllib.request.urlopen(request, timeout=timeout, context=context)
        except urllib.error.URLError as e:
            if not isinstance(e.reason, ssl.SSLError):
                raise
            last = e
    raise last


def fetch(urls: list[str], path: Path, sha256: str, on_progress=lambda p: None) -> None:
    """Save the first of these addresses that gives exactly this file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part, why = path.with_name(path.name + ".part"), []
    for url in urls:
        try:
            seen, done = hashlib.sha256(), 0
            with open_url(url) as r, open(part, "wb") as f:
                size = int(r.headers.get("Content-Length") or 0)
                while block := r.read(1 << 20):
                    f.write(block)
                    seen.update(block)
                    done += len(block)
                    if size:
                        on_progress(min(1.0, done / size))
            if seen.hexdigest() != sha256:
                raise OSError("sent a different file")
            os.replace(part, path)
            return
        except (OSError, http.client.HTTPException, ValueError) as e:
            why.append((urlsplit(url).hostname or url, str(getattr(e, "reason", None) or e)))
            log.warning("Download failed. %s: %s", *why[-1])
        finally:
            part.unlink(missing_ok=True)
    raise DownloadError(why)
