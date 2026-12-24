"""What the window needs from each system: its place, the colour of its title bar, its icon, and that it is called Stemrack and not Python."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ICON = Path(__file__).parent / "web" / {"win32": "icon.ico", "darwin": "icon.icns"}.get(sys.platform, "icon.png")


def place(width: int, height: int) -> dict:
    """Size and position. Centred on the main screen without the taskbar, or filling it where it is too small. Left alone, Windows puts
    every new window a bit lower, until the play button is behind the taskbar. The others centre it by themselves, but let it hang over."""
    if sys.platform != "win32":
        free = _free_screen()
        return {"width": min(width, free[0]), "height": min(height, free[1])} if free else {"width": width, "height": height}
    import ctypes
    from ctypes import wintypes

    area, user = wintypes.RECT(), ctypes.windll.user32
    size = {"width": width, "height": height}
    if not user.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0):          # SPI_GETWORKAREA
        return size
    scale = user.GetDpiForSystem() / 96                  # sizes as Windows shows them, so after its 125% or 150%
    free_w, free_h = (area.right - area.left) / scale - width, (area.bottom - area.top) / scale - height
    if free_w < 0 or free_h < 0:
        return {**size, "maximized": True}
    return {**size, "x": int(area.left / scale + free_w / 2), "y": int(area.top / scale + free_h / 2)}


def _free_screen() -> tuple[int, int] | None:
    """Room on the main screen beside menu bar, Dock and panels, without a title bar. After prepare()."""
    try:
        if sys.platform == "darwin":
            from AppKit import NSScreen

            size = NSScreen.mainScreen().visibleFrame().size
            return int(size.width), int(size.height) - 28
        area = _keep[0].primaryScreen().availableGeometry()
        return area.width(), area.height() - 36
    except Exception:  # noqa: BLE001 - then the window keeps its usual size
        return None


def paint_title(handle: int) -> None:
    """Title bar in the colour of the app, whatever Windows is set to. Colours are 0xBBGGRR and need Windows 11, on 10 it is black."""
    if sys.platform != "win32":
        return
    import ctypes

    for what, value in ((20, 1), (35, 0x463F34), (36, 0xF0EEE8)):               # light buttons, background, text
        ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(handle), what, ctypes.byref(ctypes.c_int(value)), 4)


def own_taskbar_button() -> None:
    """Its own button and icon in the taskbar instead of Python's."""
    if sys.platform != "win32":
        return
    import ctypes

    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ckrickie.Stemrack")
    except (AttributeError, OSError):
        pass


def prepare() -> dict:
    """Before the first window, on macOS and Linux. -> what webview.start() should know"""
    if sys.platform == "darwin":
        from AppKit import NSAppearance, NSApplication
        from Foundation import NSBundle

        bundle = NSBundle.mainBundle()                   # Python's own, so its name would be in the menu bar
        (bundle.localizedInfoDictionary() or bundle.infoDictionary())["CFBundleName"] = "Stemrack"
        NSApplication.sharedApplication().setAppearance_(NSAppearance.appearanceNamed_("NSAppearanceNameDarkAqua"))
    elif sys.platform.startswith("linux"):
        os.environ.setdefault("QT_API", "pyside6")
        if os.environ.get("WAYLAND_DISPLAY"):            # needs no extra package there, unlike the older X11
            os.environ.setdefault("QT_QPA_PLATFORM", "wayland;xcb")
        if _no_sandbox():
            os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
        lacks = missing()
        if lacks:                                        # Qt would end the whole program over it, not just the window
            raise ImportError(f"{lacks} is missing")
        from qtpy import QtWebEngineWidgets  # noqa: F401 - has to come before the application
        from qtpy.QtGui import QGuiApplication, QIcon
        from qtpy.QtWidgets import QApplication

        QGuiApplication.setDesktopFileName("stemrack")   # the entry in the app menu, so that its icon is shown
        _keep.append(QApplication(["stemrack"]))
        _keep[0].setWindowIcon(QIcon(str(ICON)))
        return {"gui": "qt"}
    return {}


_keep: list = []


def missing() -> str | None:
    """Linux: which system library the window lacks, if any. install.sh asks, too: python -m stemrack.winui"""
    import ctypes

    try:
        import PySide6
        from PySide6 import QtWebEngineWidgets  # noqa: F401 - loads everything that Chromium needs
    except ImportError as e:
        return str(e).split(":")[0]
    here, why = Path(PySide6.__path__[0]) / "Qt" / "plugins" / "platforms", ""
    for system in [*(["wayland"] if os.environ.get("WAYLAND_DISPLAY") else []), "xcb"]:
        for plugin in sorted(here.glob(f"libq{system}*.so")):
            try:
                ctypes.CDLL(str(plugin))
                return None
            except OSError as e:
                why = why or str(e).split(":")[0]
    return why or "the X11 plugin of Qt"


def _no_sandbox() -> bool:
    """Ubuntu only lets programs it knows build the sandbox that Chromium wants, and Chromium ends the program without it. The window
    only ever shows Stemrack's own pages, from this computer."""
    try:
        return Path("/proc/sys/kernel/apparmor_restrict_unprivileged_userns").read_text().strip() == "1" or os.geteuid() == 0
    except OSError:
        return os.geteuid() == 0


def blend_title(window) -> None:
    """macOS: the title bar in the colour of the program."""
    try:
        from AppKit import NSColor

        window.setTitlebarAppearsTransparent_(True)
        window.setBackgroundColor_(NSColor.colorWithSRGBRed_green_blue_alpha_(0x34 / 255, 0x3F / 255, 0x46 / 255, 1))
    except Exception:  # noqa: BLE001 - only looks
        pass


if __name__ == "__main__":
    print(missing() or "")
