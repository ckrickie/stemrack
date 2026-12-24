"""Starts the server and opens the window."""

from __future__ import annotations

import argparse
import json
import logging
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from logging.handlers import RotatingFileHandler

from . import settings, updates
from .paths import data_dir
from .winui import ICON, blend_title, own_taskbar_button, paint_title, place, prepare

PORT = 47630
log = logging.getLogger("stemrack")


def _take(s: socket.socket, port: int) -> bool:
    """Is this port free? macOS and Linux call it taken for a minute after a program closed, unless asked this way. On Windows the same
    option would allow two programs on one port."""
    if sys.platform != "win32":
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False


def _is_ours(port: int) -> bool:
    with socket.socket() as s:                           # a free port is told apart at once, while Windows needs two seconds to refuse a connection
        if _take(s, port):
            return False
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=1.5) as r:
            return json.load(r).get("app") == "stemrack"
    except (OSError, ValueError):
        return False


def _free(port: int) -> int:
    for p in (port, 0):
        with socket.socket() as s:
            if _take(s, p):
                return s.getsockname()[1]
    raise RuntimeError("No free port")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="stemrack")
    ap.add_argument("--browser", action="store_true", help="use the normal browser instead of a window")
    ap.add_argument("--headless", action="store_true", help="only run the server")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--after-update", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--selftest", metavar="FILE", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)

    handler = RotatingFileHandler(data_dir() / "stemrack.log", maxBytes=1_000_000, backupCount=1, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[handler], format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if a.headless and sys.stderr:
        logging.getLogger().addHandler(logging.StreamHandler())

    if a.after_update:                                   # the old window needs a moment to let go of the port
        for _ in range(60):
            if not _is_ours(a.port):
                break
            time.sleep(0.25)
    elif _is_ours(a.port) and not a.headless:            # started twice: show the one that runs
        try:
            urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{a.port}/api/focus", method="POST"), timeout=3)
        except OSError:
            webbrowser.open(f"http://127.0.0.1:{a.port}/")
        return 0
    elif updates.running():                              # started again while an update is being installed: it opens Stemrack itself
        return 0

    watch = None
    if not a.headless and not a.selftest:                # asks GitHub while everything below loads
        watch = updates.Watch()
        watch.start()

    import uvicorn

    from . import server

    if watch and settings.load()["auto_update"] and not a.after_update and watch.ready():
        log.info("Installing a new version first")
        updates.finish_later()
        return 0
    n = updates.notes()
    server.bridge.watch = watch
    server.bridge.news = {"done": n.get("news"), "error": n.get("error")} if a.after_update else None

    port = _free(a.port)
    srv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=port, log_config=None, access_log=False, timeout_graceful_shutdown=1))
    server.start_background()
    url = f"http://127.0.0.1:{port}/"
    log.info("Stemrack on %s", url)
    server.bridge.quit = lambda: setattr(srv, "should_exit", True)
    if a.headless:
        print(url, flush=True)
        _here()
        try:
            srv.run()
        finally:
            server.jobs.stop()
        return 0

    t = threading.Thread(target=srv.run, daemon=True, name="server")
    t.start()
    for _ in range(200):
        if srv.started:
            break
        time.sleep(0.05)
    code = 0
    try:
        if a.browser:
            raise ImportError("asked for the browser")
        code = _window(url, server, a.selftest)
    except Exception as e:  # noqa: BLE001 - nothing that draws a window, or no display: the normal browser does the job as well
        log.warning("No native window (%s), using the browser", e)
        server.bridge.window = None
        server.bridge.quit = lambda: setattr(srv, "should_exit", True)
        webbrowser.open(url)
        _here()
        t.join()
    server.jobs.stop()
    srv.should_exit = True
    t.join(3)
    return code


def _here() -> None:
    """Tell the update's window that it can go."""
    try:
        (data_dir() / "starting").unlink(missing_ok=True)
    except OSError:
        pass


def _window(url: str, server, selftest: str | None) -> int:
    os.environ.setdefault("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "--autoplay-policy=no-user-gesture-required")
    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--autoplay-policy=no-user-gesture-required")
    more = prepare()
    import webview

    own_taskbar_button()
    w = webview.create_window("Stemrack", url + ("?selftest=1" if selftest else ""), width=1440, height=900, min_size=(1040, 640), background_color="#2a3238",
                              text_select=False, **place(1440, 900))
    server.bridge.window = w
    server.bridge.selftest = selftest
    server.bridge.quit = w.destroy
    w.events.closed += lambda: server.jobs.stop()
    w.events.shown += _here
    if sys.platform == "win32":
        w.events.before_show += lambda: paint_title(w.native.Handle.ToInt64())
    elif sys.platform == "darwin":
        w.events.before_show += lambda: blend_title(w.native)
    webview.start(private_mode=False, storage_path=str(data_dir() / "window"), icon=str(ICON) if ICON.exists() else None, **more)
    return 0


if __name__ == "__main__":
    sys.exit(main())
