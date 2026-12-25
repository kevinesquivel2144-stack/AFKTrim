"""Window details that tkinter cannot ask Windows for itself. All cosmetic."""

from __future__ import annotations

import ctypes
import tkinter as tk
from ctypes import wintypes

from core.winapi import IS_WINDOWS, user32

DARK_TITLE_BAR = 20        # DWMWA_USE_IMMERSIVE_DARK_MODE
CORNERS = 33               # DWMWA_WINDOW_CORNER_PREFERENCE
ROUND_CORNERS = 2
EXTENDED_STYLE = -20       # GWL_EXSTYLE
STYLE_NO_FOCUS = 0x08000000   # WS_EX_NOACTIVATE
STYLE_TOOL = 0x00000080       # WS_EX_TOOLWINDOW: not in Alt+Tab
WORK_AREA = 0x30              # SPI_GETWORKAREA: the main screen without its taskbar


def _handle(window: tk.Misc) -> int:
    """The native window that surrounds a Tk window."""
    window.update_idletasks()  # it must exist first
    return int(user32.GetParent(window.winfo_id()) or window.winfo_id())


def _set_dwm(window: tk.Misc, attribute: int, value: int) -> None:
    if not IS_WINDOWS:
        return
    try:
        number = ctypes.c_int(value)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(_handle(window)), attribute, ctypes.byref(number),
            ctypes.sizeof(number))
    except (AttributeError, OSError):
        pass  # older Windows: keep the normal look


def use_dark_title_bar(window: tk.Misc) -> None:
    _set_dwm(window, DARK_TITLE_BAR, 1)


def make_overlay(window: tk.Misc) -> None:
    """Set up the Mini HUD so that clicking it leaves the game in front.

    It is deliberately not hidden from screen captures. Windows then leaves it
    out of Remote Desktop and screen sharing as well, so nobody would see it.
    """
    if not IS_WINDOWS:
        return
    _set_dwm(window, CORNERS, ROUND_CORNERS)
    handle = _handle(window)
    style = user32.GetWindowLongPtrW(handle, EXTENDED_STYLE)
    user32.SetWindowLongPtrW(
        handle, EXTENDED_STYLE, style | STYLE_NO_FOCUS | STYLE_TOOL)


def is_shown(window: tk.Misc) -> bool:
    """Do both Tk and Windows say that this window is on screen?"""
    if not window.winfo_viewable():
        return False
    return not IS_WINDOWS or bool(user32.IsWindowVisible(_handle(window)))


def main_screen(window: tk.Misc) -> tuple[int, int, int, int]:
    """Left, top, right and bottom of the main screen, without the taskbar."""
    if IS_WINDOWS:
        area = wintypes.RECT()
        found = user32.SystemParametersInfoW(WORK_AREA, 0, ctypes.byref(area), 0)
        if found and area.right > area.left and area.bottom > area.top:
            return area.left, area.top, area.right, area.bottom
    return 0, 0, window.winfo_screenwidth(), window.winfo_screenheight()
