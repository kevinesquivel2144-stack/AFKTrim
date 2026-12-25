"""AFKTrim Command Center: start here.

    python main.py       or pythonw main.py, which opens no console

Needs Windows 10 or 11 and Python 3.10 or newer.
"""

from __future__ import annotations

import ctypes
import os
import platform
import re
import sys
from tkinter import messagebox

from core import APP_ID, APP_NAME, APP_VERSION
from core.config import Config
from core.helpers import error_text
from core.logger import install_exception_hooks, log, start_logging
from core.system import data_dir, is_packaged
from core.winapi import (
    ERROR_ACCESS_DENIED, ERROR_ALREADY_EXISTS, IS_WINDOWS, is_admin, kernel32,
    user32)
from ui.main_window import TITLE, MainWindow


def prepare_windows() -> None:
    """Ask for sharp text on scaled displays, and our own taskbar icon."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            ctypes.c_wchar_p(f"{APP_ID}.App"))
    except (AttributeError, OSError):
        pass  # cosmetic only


def claim_single_instance() -> bool:
    """True if this is the only copy in this Windows session.

    The name is local to the session, so each RDP session can have its own
    copy. Windows frees it when the app ends, even after a crash.
    """
    user = re.sub(r"\W", "_", os.environ.get("USERNAME") or "user")
    ctypes.set_last_error(0)
    # Never closed on purpose: it has to last as long as the app.
    handle = kernel32.CreateMutexW(
        None, False, f"Local\\{APP_ID}_SingleInstance_{user}")
    code = ctypes.get_last_error()
    # Access denied means the other copy runs as administrator.
    return code != ERROR_ALREADY_EXISTS and (
        bool(handle) or code != ERROR_ACCESS_DENIED)


def show_running_copy() -> None:
    """Bring the copy that is already open to the front."""
    window = user32.FindWindowW("TkTopLevel", TITLE)
    if window:
        user32.ShowWindow(window, 9)  # 9 = SW_RESTORE
        user32.SetForegroundWindow(window)
    else:
        messagebox.showinfo(APP_NAME, f"{APP_NAME} is already running.")


def show_error(text: str) -> None:
    # With pythonw there is no console, so an error needs a box to be seen.
    messagebox.showerror(APP_NAME, f"Something went wrong:\n\n{text}")


def main() -> int:
    if not IS_WINDOWS:
        print(f"{APP_NAME} only works on Windows.", file=sys.stderr)
        return 1
    prepare_windows()
    if not claim_single_instance():
        show_running_copy()
        return 0
    feed = start_logging(data_dir() / "logs")
    install_exception_hooks(show_error)
    log.info("%s v%s", APP_NAME, APP_VERSION)
    log.debug(
        "Python %s, Windows %s, packaged: %s, administrator: %s",
        platform.python_version(), platform.version(), is_packaged(), is_admin())
    try:
        window = MainWindow(Config(), feed)
    except Exception as exc:
        log.critical("Could not start", exc_info=True)
        show_error(error_text(exc))
        return 1
    window.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
