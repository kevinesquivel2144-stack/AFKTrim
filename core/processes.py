"""Finding processes: Roblox, the macro, and the largest other apps."""

from __future__ import annotations

import ctypes
import os
import sys
from collections.abc import Iterable
from ctypes import wintypes
from typing import NamedTuple

from core.helpers import count_text, describe_error, for_each_pid, pid_text
from core.winapi import (
    ERROR_INVALID_PARAMETER, PROCESS_QUERY_LIMITED_INFORMATION,
    PROCESS_TERMINATE, SYNCHRONIZE, Proc, _check, created_time, eco_state,
    kernel32, list_processes, open_process, private_bytes, read_process,
    session_id, working_set_bytes)

ROBLOX_EXE = "robloxplayerbeta.exe"  # compared in lower case
MACRO_KEYWORD = "revolution"
TOP_APPS = 5
# Never listed and never ended. Anything inside the Windows folder and any
# process of another account is left out as well, so this is a second guard.
PROTECTED = frozenset("""
    [system process] system registry memcompression smss csrss wininit winlogon
    services lsass lsaiso svchost fontdrvhost dwm explorer sihost taskhostw
    ctfmon conhost dllhost runtimebroker applicationframehost searchhost
    searchapp startmenuexperiencehost shellexperiencehost textinputhost
    systemsettings securityhealthsystray securityhealthservice msmpeng nissrv
    audiodg spoolsv wudfhost taskmgr rdpclip mstsc
""".split()) | {"memory compression", "secure system", "system idle process"}


def roblox_pids(procs: list[Proc] | None = None) -> list[int]:
    procs = list_processes() if procs is None else procs
    return [p.pid for p in procs if p.name.lower() == ROBLOX_EXE]


def session_roblox() -> list[Proc]:
    """Roblox processes in this Windows session."""
    session = session_id(os.getpid())
    return [
        proc for proc in list_processes()
        if proc.name.lower() == ROBLOX_EXE and session_id(proc.pid) == session
    ]


def find_macro(procs: Iterable[Proc], exe_path: str = "") -> tuple[int, list[int]]:
    """Return (copies, PIDs) of the macro.

    Matches any name containing "revolution", plus the chosen .exe's name.
    One copy of an app can own several processes. A process started by another
    match belongs to that copy, so only top-level ones count as copies.
    """
    chosen = os.path.basename(exe_path).lower()
    matches = [
        p for p in procs
        if MACRO_KEYWORD in p.name.lower() or (chosen and p.name.lower() == chosen)
    ]
    pids = [p.pid for p in matches]
    return sum(p.parent not in pids for p in matches), pids


def check_duplicate_macro(exe_path: str = "") -> str:
    copies, pids = find_macro(list_processes(), exe_path)
    if not pids:
        return "Revolution not running"
    detail = f"{count_text(len(pids), 'process', 'processes')}, {pid_text(pids)}"
    if copies > 1:
        return f"DUPLICATE: {copies} Revolution copies ({detail})"
    return f"1 Revolution copy, no duplicate ({detail})"


# --------------------------------------------------------------------------
# Dashboard data
# --------------------------------------------------------------------------


class Snapshot(NamedTuple):
    pids: list[int]                       # every Roblox process
    readable: dict[int, tuple[int, int]]  # pid -> (RAM in bytes, priority)
    macro_copies: int
    macro_pids: list[int]
    macro_readable: dict[int, tuple[int, int]]
    denied: dict[int, str]                # Roblox pid -> why it cannot be read


def take_snapshot(macro_exe: str, read_macro: bool = False) -> Snapshot:
    """Read everything the dashboard shows from one process list."""
    procs = list_processes()
    pids = roblox_pids(procs)
    copies, macro_pids = find_macro(procs, macro_exe)
    readable, denied = for_each_pid(pids, read_process)
    macro_readable = for_each_pid(macro_pids, read_process)[0] if read_macro else {}
    return Snapshot(pids, readable, copies, macro_pids, macro_readable, denied)


def macro_text(snapshot: Snapshot) -> str:
    if snapshot.macro_copies > 1:
        return f"{snapshot.macro_copies} copies!"
    return "Running" if snapshot.macro_pids else "Not running"


# --------------------------------------------------------------------------
# Processes tab data
# --------------------------------------------------------------------------


class Process(NamedTuple):
    pid: int
    parent: int
    name: str
    created: int = 0    # start time: tells a process from a later one that
    ram: int = 0        # was given the same PID
    private: int = 0    # RAM not shared with other processes, both in bytes
    priority: int = 0   # 0 means Windows did not let us read this process
    path: str = ""
    eco: bool | None = None  # None means Windows cannot tell


class RunningApp(NamedTuple):
    main: Process
    members: list[Process]  # main and the helper processes it started

    @property
    def private(self) -> int:
        return sum(member.private for member in self.members)


def is_protected(name: str) -> bool:
    return name.lower().removesuffix(".exe") in PROTECTED


def process_details(proc: Proc) -> Process:
    """Read one process. If Windows refuses, only its name and PID are set."""
    try:
        with open_process(proc.pid, PROCESS_QUERY_LIMITED_INFORMATION) as handle:
            size = wintypes.DWORD(1024)
            path = ctypes.create_unicode_buffer(size.value)
            kernel32.QueryFullProcessImageNameW(
                handle, 0, path, ctypes.byref(size))
            return Process(
                *proc, created_time(handle), working_set_bytes(handle),
                private_bytes(handle), _check(kernel32.GetPriorityClass(handle)),
                path.value, eco_state(handle))
    except OSError:
        return Process(*proc)


def group_apps(processes: list[Process]) -> list[RunningApp]:
    """Join helper processes with the copy of the same app that started them."""
    by_pid = {process.pid: process for process in processes}
    groups: dict[int, list[Process]] = {}
    for process in processes:
        main = process
        while True:
            parent = by_pid.get(main.parent)
            # A parent is always older. If not, its PID was simply reused.
            if (parent is None or parent.name != main.name
                    or parent.created >= main.created):
                break
            main = parent
        groups.setdefault(main.pid, []).append(process)
    return [RunningApp(by_pid[pid], members) for pid, members in groups.items()]


def collect_processes(macro_exe: str) -> tuple[list[Process], list[RunningApp]]:
    """Every Roblox and Revolution process, and the largest other apps."""
    procs = list_processes()
    _copies, macro_pids = find_macro(procs, macro_exe)
    tracked_pids = list(dict.fromkeys([*roblox_pids(procs), *macro_pids]))
    by_pid = {proc.pid: proc for proc in procs}
    tracked = [process_details(by_pid[pid]) for pid in tracked_pids]

    # This app, and the starter process of a PyInstaller build.
    me = by_pid.get(os.getpid())
    own_pids = {me.pid, me.parent} if me else set()
    session = session_id(os.getpid())
    windows = os.environ.get("SystemRoot", r"C:\Windows").lower() + "\\"
    others = []
    for proc in procs:
        if (proc.pid in tracked_pids or is_protected(proc.name)
                or session_id(proc.pid) != session):
            continue
        process = process_details(proc)
        path = process.path.lower()
        ours = proc.pid in own_pids and path == sys.executable.lower()
        if path and process.priority and not ours and not path.startswith(windows):
            others.append(process)
    apps = sorted(group_apps(others), key=lambda app: app.private, reverse=True)
    return tracked, apps[:TOP_APPS]


def end_process(process: Process) -> None:
    """End one process, after checking that it is still the same one."""
    if is_protected(process.name):
        raise OSError(f"{process.name} is part of Windows")
    access = PROCESS_TERMINATE | PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE
    with open_process(process.pid, access) as handle:
        if created_time(handle) != process.created:
            raise ctypes.WinError(ERROR_INVALID_PARAMETER)  # the PID was reused
        _check(kernel32.TerminateProcess(handle, 1))
        kernel32.WaitForSingleObject(handle, 1000)  # so the list is right after


def end_all(processes: list[Process]) -> str:
    """End a main process and then any helpers that did not close with it."""
    main = processes[0]
    try:
        end_process(main)
    except OSError as exc:
        return f"Could not end {main.name}: {describe_error(exc, main.pid)}"
    for helper in processes[1:]:
        try:
            end_process(helper)
        except OSError:
            pass  # already closed together with the main process
    return f"Ended {main.name} (PID {main.pid})"
