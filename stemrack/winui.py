"""Where a window goes and what colour its title bar has. Only Windows needs help with either."""

from __future__ import annotations

import sys
from pathlib import Path

ICON = Path(__file__).parent / "web" / "icon.ico"


def place(width: int, height: int) -> dict:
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
