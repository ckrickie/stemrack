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
from pathlib import Path

from .paths import data_dir

PORT = 47630
log = logging.getLogger("stemrack")
ICON = Path(__file__).parent / "web" / "icon.ico"


def _is_ours(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=1.5) as r:
            return json.load(r).get("app") == "stemrack"
    except (OSError, ValueError):
        return False


def _free(port: int) -> int:
    for p in (port, 0):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", p))
                return s.getsockname()[1]
            except OSError:
                continue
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

    import uvicorn

    from . import server

    port = _free(a.port)
    srv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=port, log_config=None, access_log=False, timeout_graceful_shutdown=1))
    server.start_background()
    url = f"http://127.0.0.1:{port}/"
    log.info("Stemrack on %s", url)
    if a.headless:
        print(url, flush=True)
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
    except Exception as e:  # noqa: BLE001 - no WebView2 or no display: the normal browser does the job as well
        log.warning("No native window (%s), using the browser", e)
        server.bridge.window = None
        server.bridge.quit = lambda: setattr(srv, "should_exit", True)
        webbrowser.open(url)
        t.join()
    server.jobs.stop()
    srv.should_exit = True
    t.join(3)
    return code


def _place(width: int, height: int) -> dict:
    """Centred on the main screen without the taskbar, or filling it where it is too small. Left alone, Windows puts every new
    window a bit lower, until the play button is behind the taskbar."""
    if sys.platform != "win32":
        return {}
    import ctypes
    from ctypes import wintypes

    area, user = wintypes.RECT(), ctypes.windll.user32
    if not user.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0):          # SPI_GETWORKAREA
        return {}
    scale = user.GetDpiForSystem() / 96                  # sizes as Windows shows them, so after its 125% or 150%
    free_w, free_h = (area.right - area.left) / scale - width, (area.bottom - area.top) / scale - height
    if free_w < 0 or free_h < 0:
        return {"maximized": True}
    return {"x": int(area.left / scale + free_w / 2), "y": int(area.top / scale + free_h / 2)}


def _paint_title(w) -> None:
    """Title bar in the colour of the app, whatever Windows is set to. Colours are 0xBBGGRR and need Windows 11, on 10 it is black."""
    import ctypes

    handle = ctypes.c_void_p(w.native.Handle.ToInt64())
    for what, value in ((20, 1), (35, 0x463F34), (36, 0xF0EEE8)):               # light buttons, background, text
        ctypes.windll.dwmapi.DwmSetWindowAttribute(handle, what, ctypes.byref(ctypes.c_int(value)), 4)


def _window(url: str, server, selftest: str | None) -> int:
    import webview

    if sys.platform == "win32":
        import ctypes

        os.environ.setdefault("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "--autoplay-policy=no-user-gesture-required")
        try:                                             # own taskbar button instead of Python's
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ckrickie.Stemrack")
        except (AttributeError, OSError):
            pass
    w = webview.create_window("Stemrack", url + ("?selftest=1" if selftest else ""), width=1440, height=900, min_size=(1040, 640), background_color="#2a3238",
                              text_select=False, **_place(1440, 900))
    server.bridge.window = w
    server.bridge.selftest = selftest
    server.bridge.quit = w.destroy
    w.events.closed += lambda: server.jobs.stop()
    if sys.platform == "win32":
        w.events.before_show += lambda: _paint_title(w)
    webview.start(private_mode=False, storage_path=str(data_dir() / "window"), icon=str(ICON) if ICON.exists() else None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
