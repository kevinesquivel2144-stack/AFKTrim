"""Starting Roblox, the macro and Remote Desktop."""

from __future__ import annotations

import os

from core.helpers import pid_text
from core.processes import ROBLOX_EXE, find_macro
from core.roblox_config import detect_installs, roblox_version_dirs
from core.system import launch_program
from core.winapi import in_other_session, list_processes

LAUNCHERS = {  # config key -> name, picker title, picker file types
    "roblox_exe": ("Roblox", "Select Roblox, Bloxstrap or Fishstrap",
                   [("Programs", "*.exe")]),
    "macro_exe": ("Revolution", "Select RevolutionMacro.exe",
                  [("Programs", "*.exe")]),
    "rdp_file": ("RDP", "Select your .rdp shortcut",
                 [("Remote Desktop shortcuts", "*.rdp")]),
}


def find_roblox(saved: str) -> str:
    """The saved Roblox path, or '' if it no longer exists.

    Roblox moves RobloxPlayerBeta.exe to a new folder with every update, so a
    missing one is looked up again in the newest version folder.
    """
    if os.path.isfile(saved):
        return saved
    if os.path.basename(saved).lower() == ROBLOX_EXE:
        for folder in roblox_version_dirs():
            return str(folder / "RobloxPlayerBeta.exe")
    return ""


def launch_macro(exe_path: str) -> str:
    """Start the macro unless a copy is already running."""
    _copies, pids = find_macro(list_processes(), exe_path)
    if pids:
        where = " in another session" if in_other_session(pids[0]) else ""
        return f"Not launched: Revolution already running{where} ({pid_text(pids)})"
    return launch_program(exe_path)


def open_rdp_file(path: str) -> str:
    os.startfile(path)
    return f"Opened {os.path.basename(path)}"


def launcher_path(key: str, saved: str) -> str:
    """The file a launch button would start, or '' if it is missing.

    Roblox is found by itself until you pick a file.
    """
    if key == "roblox_exe":
        if not saved:
            found = [install.exe for install in detect_installs()]
            return next((str(exe) for exe in found if exe.is_file()), "")
        return find_roblox(saved)
    return saved if os.path.isfile(saved) else ""
