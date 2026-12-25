"""The Windows API, through ctypes only.

Handles are opened with the fewest rights each call needs, used once, and
closed straight away. Nothing here reads or writes another process's memory,
loads a DLL into another process, or creates a thread in one.
"""

from __future__ import annotations

import ctypes
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from ctypes import wintypes
from typing import Any, NamedTuple

IS_WINDOWS = sys.platform == "win32"

TH32CS_SNAPPROCESS = 0x0002
PROCESS_TERMINATE = 0x0001
PROCESS_SET_QUOTA = 0x0100
PROCESS_SET_INFORMATION = 0x0200
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SYNCHRONIZE = 0x00100000
NORMAL_PRIORITY_CLASS = 0x0020
BELOW_NORMAL_PRIORITY_CLASS = 0x4000
ERROR_ACCESS_DENIED = 5
ERROR_INVALID_PARAMETER = 87  # OpenProcess: that PID no longer exists
ERROR_ALREADY_EXISTS = 183
ERROR_ELEVATION_REQUIRED = 740  # the .exe asks for administrator rights
PRIORITY_NAMES = {
    0x0040: "Low",
    0x4000: "Below normal",
    0x0020: "Normal",
    0x8000: "Above normal",
    0x0080: "High",
    0x0100: "Realtime",
}
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


class PROCESS_MEMORY_COUNTERS_EX2(ctypes.Structure):
    _fields_ = PROCESS_MEMORY_COUNTERS._fields_ + [
        ("PrivateUsage", ctypes.c_size_t),
        ("PrivateWorkingSetSize", ctypes.c_size_t),
        ("SharedCommitUsage", ctypes.c_uint64),
    ]


class PROCESS_POWER_THROTTLING_STATE(ctypes.Structure):
    _fields_ = [
        ("Version", wintypes.ULONG),
        ("ControlMask", wintypes.ULONG),
        ("StateMask", wintypes.ULONG),
    ]


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    ]


def _declare(dll: Any, name: str, restype: Any, *argtypes: Any) -> None:
    """Set a function's types so 64-bit handles are not cut to 32 bits."""
    func = getattr(dll, name)
    func.restype, func.argtypes = restype, argtypes


# Empty on other systems, so the logic can still be imported and tested there.
kernel32: Any = None
psapi: Any = None
user32: Any = None

if IS_WINDOWS:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    _HANDLE, _DWORD, _BOOL = wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL
    _ENTRY = ctypes.POINTER(PROCESSENTRY32W)
    _COUNTERS = ctypes.POINTER(PROCESS_MEMORY_COUNTERS)
    _declare(kernel32, "CreateToolhelp32Snapshot", _HANDLE, _DWORD, _DWORD)
    _declare(kernel32, "Process32FirstW", _BOOL, _HANDLE, _ENTRY)
    _declare(kernel32, "Process32NextW", _BOOL, _HANDLE, _ENTRY)
    _declare(kernel32, "OpenProcess", _HANDLE, _DWORD, _BOOL, _DWORD)
    _declare(kernel32, "CloseHandle", _BOOL, _HANDLE)
    _declare(kernel32, "SetPriorityClass", _BOOL, _HANDLE, _DWORD)
    _declare(kernel32, "GetPriorityClass", _DWORD, _HANDLE)
    _declare(
        kernel32, "ProcessIdToSessionId", _BOOL, _DWORD, ctypes.POINTER(_DWORD)
    )
    _declare(kernel32, "SetThreadExecutionState", _DWORD, _DWORD)
    _TIME = ctypes.POINTER(ctypes.c_uint64)  # same size as a FILETIME
    _declare(
        kernel32, "GetProcessTimes", _BOOL, _HANDLE, _TIME, _TIME, _TIME, _TIME
    )
    _declare(
        kernel32, "QueryFullProcessImageNameW", _BOOL, _HANDLE, _DWORD,
        wintypes.LPWSTR, ctypes.POINTER(_DWORD)
    )
    _declare(kernel32, "TerminateProcess", _BOOL, _HANDLE, wintypes.UINT)
    _declare(kernel32, "WaitForSingleObject", _DWORD, _HANDLE, _DWORD)
    _declare(
        kernel32, "GlobalMemoryStatusEx", _BOOL, ctypes.POINTER(MEMORYSTATUSEX)
    )
    for _name in ("SetProcessInformation", "GetProcessInformation"):
        if hasattr(kernel32, _name):
            _declare(
                kernel32, _name, _BOOL, _HANDLE, ctypes.c_int, ctypes.c_void_p,
                _DWORD)
    _declare(kernel32, "GetCurrentProcess", _HANDLE)
    _declare(
        kernel32, "CreateMutexW", _HANDLE, ctypes.c_void_p, _BOOL, wintypes.LPCWSTR
    )
    _declare(kernel32, "SetDllDirectoryW", _BOOL, wintypes.LPCWSTR)
    _HWND = wintypes.HWND
    _declare(user32, "GetForegroundWindow", _HWND)
    _declare(
        user32, "GetWindowThreadProcessId", _DWORD, _HWND, ctypes.POINTER(_DWORD)
    )
    _declare(user32, "IsIconic", _BOOL, _HWND)
    _declare(user32, "GetParent", _HWND, _HWND)
    _declare(user32, "FindWindowW", _HWND, wintypes.LPCWSTR, wintypes.LPCWSTR)
    _declare(user32, "ShowWindow", _BOOL, _HWND, ctypes.c_int)
    _declare(user32, "SetForegroundWindow", _BOOL, _HWND)
    _declare(user32, "GetSystemMetrics", ctypes.c_int, ctypes.c_int)
    _declare(psapi, "EmptyWorkingSet", _BOOL, _HANDLE)
    _declare(psapi, "GetProcessMemoryInfo", _BOOL, _HANDLE, _COUNTERS, _DWORD)
    _MASK = ctypes.POINTER(ctypes.c_size_t)
    _declare(kernel32, "GetProcessAffinityMask", _BOOL, _HANDLE, _MASK, _MASK)
    _declare(kernel32, "SetProcessAffinityMask", _BOOL, _HANDLE, ctypes.c_size_t)
    _declare(user32, "GetWindowLongPtrW", ctypes.c_ssize_t, _HWND, ctypes.c_int)
    _declare(
        user32, "SetWindowLongPtrW", ctypes.c_ssize_t, _HWND, ctypes.c_int,
        ctypes.c_ssize_t
    )
    _declare(user32, "IsWindowVisible", _BOOL, _HWND)
    _declare(
        user32, "SystemParametersInfoW", _BOOL, wintypes.UINT, wintypes.UINT,
        ctypes.c_void_p, wintypes.UINT
    )


class Proc(NamedTuple):
    pid: int
    parent: int
    name: str


def _check(ok: Any) -> Any:
    """Raise OSError with the Windows error code if a call failed."""
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())
    return ok


def is_admin() -> bool:
    """True if this app runs as administrator. It does not need to."""
    if not IS_WINDOWS:
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


def list_processes() -> list[Proc]:
    """Take one snapshot of every running process."""
    if not IS_WINDOWS:
        raise OSError("Windows only")
    snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    _check(snapshot != INVALID_HANDLE_VALUE)
    try:
        entry = PROCESSENTRY32W(dwSize=ctypes.sizeof(PROCESSENTRY32W))
        found = []
        more = _check(kernel32.Process32FirstW(snapshot, ctypes.byref(entry)))
        while more:
            found.append(
                Proc(entry.th32ProcessID, entry.th32ParentProcessID, entry.szExeFile)
            )
            more = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
        return found
    finally:
        kernel32.CloseHandle(snapshot)


@contextmanager
def open_process(pid: int, access: int) -> Iterator[Any]:
    handle = _check(kernel32.OpenProcess(access, False, pid))
    try:
        yield handle
    finally:
        kernel32.CloseHandle(handle)


def set_priority(pid: int, priority_class: int) -> None:
    with open_process(pid, PROCESS_SET_INFORMATION) as handle:
        _check(kernel32.SetPriorityClass(handle, priority_class))


def working_set_bytes(handle: Any) -> int:
    counters = PROCESS_MEMORY_COUNTERS(cb=ctypes.sizeof(PROCESS_MEMORY_COUNTERS))
    _check(psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb))
    return int(counters.WorkingSetSize)


def read_process(pid: int) -> tuple[int, int]:
    """Return one process's (working set in bytes, priority class)."""
    with open_process(pid, PROCESS_QUERY_LIMITED_INFORMATION) as handle:
        return working_set_bytes(handle), _check(kernel32.GetPriorityClass(handle))


def session_id(pid: int) -> int:
    """The sign-in session a process belongs to, or -1 if it is gone."""
    session = wintypes.DWORD()
    found = kernel32.ProcessIdToSessionId(pid, ctypes.byref(session))
    return session.value if found else -1


def focused_pid() -> int:
    """The process that owns the window in front, or 0 if it is minimized."""
    window = user32.GetForegroundWindow()
    if not window or user32.IsIconic(window):
        return 0
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(window, ctypes.byref(pid))
    return pid.value


def in_other_session(pid: int) -> bool:
    """True if pid belongs to another sign-in, such as an RDP session."""
    return session_id(pid) not in (-1, session_id(os.getpid()))


def trim_working_set(pid: int) -> tuple[int, int]:
    """Trim one process. Returns its working set (before, after) in bytes."""
    access = PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_SET_QUOTA
    with open_process(pid, access) as handle:
        before = working_set_bytes(handle)
        _check(psapi.EmptyWorkingSet(handle))
        return before, working_set_bytes(handle)


def created_time(handle: Any) -> int:
    created, other = ctypes.c_uint64(), ctypes.c_uint64()
    _check(kernel32.GetProcessTimes(
        handle, ctypes.byref(created), ctypes.byref(other), ctypes.byref(other),
        ctypes.byref(other)))
    return created.value


def private_bytes(handle: Any) -> int:
    """RAM that belongs to this process alone, as Task Manager shows it.

    Windows 10 before 22H2 cannot tell, so there it is the whole working set.
    """
    counters = PROCESS_MEMORY_COUNTERS_EX2(
        cb=ctypes.sizeof(PROCESS_MEMORY_COUNTERS_EX2))
    pointer = ctypes.cast(
        ctypes.pointer(counters), ctypes.POINTER(PROCESS_MEMORY_COUNTERS))
    if psapi.GetProcessMemoryInfo(handle, pointer, counters.cb):
        if counters.PrivateWorkingSetSize:
            return int(counters.PrivateWorkingSetSize)
    return working_set_bytes(handle)


def system_ram() -> tuple[int, int]:
    """Total and available physical RAM in bytes."""
    status = MEMORYSTATUSEX(dwLength=ctypes.sizeof(MEMORYSTATUSEX))
    _check(kernel32.GlobalMemoryStatusEx(ctypes.byref(status)))
    return status.ullTotalPhys, status.ullAvailPhys


# --------------------------------------------------------------------------
# CPU affinity: which logical processors a process may use
# --------------------------------------------------------------------------
def affinity(pid: int) -> tuple[int, int]:
    """Return (this process's processor mask, the PC's processor mask)."""
    mine, system = ctypes.c_size_t(), ctypes.c_size_t()
    with open_process(pid, PROCESS_QUERY_LIMITED_INFORMATION) as handle:
        _check(kernel32.GetProcessAffinityMask(
            handle, ctypes.byref(mine), ctypes.byref(system)))
    return mine.value, system.value


def set_affinity(pid: int, mask: int) -> None:
    with open_process(pid, PROCESS_SET_INFORMATION) as handle:
        _check(kernel32.SetProcessAffinityMask(handle, mask))


# --------------------------------------------------------------------------
# EcoQoS (Efficiency Mode)
# --------------------------------------------------------------------------
PROCESS_POWER_THROTTLING = 4  # ProcessPowerThrottling, an information class
THROTTLE_EXECUTION_SPEED = 0x1
# What Windows answers if it does not know this setting.
ECO_UNSUPPORTED_ERRORS = (1, 50, 87, 120)


class EcoUnsupported(OSError):
    """This version of Windows has no EcoQoS."""


def throttle(handle: Any, enabled: bool) -> None:
    """Turn EcoQoS on, or hand the decision back to Windows."""
    if not hasattr(kernel32, "SetProcessInformation"):
        raise EcoUnsupported("This version of Windows does not support EcoQoS")
    mask = THROTTLE_EXECUTION_SPEED if enabled else 0
    state = PROCESS_POWER_THROTTLING_STATE(1, mask, mask)
    if not kernel32.SetProcessInformation(
        handle, PROCESS_POWER_THROTTLING, ctypes.byref(state), ctypes.sizeof(state)
    ):
        code = ctypes.get_last_error()
        if code in ECO_UNSUPPORTED_ERRORS:
            raise EcoUnsupported("This version of Windows does not support EcoQoS")
        raise ctypes.WinError(code)


def check_eco_support() -> None:
    """Raise EcoUnsupported if needed. Leaves this app as Windows had it."""
    throttle(kernel32.GetCurrentProcess(), False)


def set_eco(pid: int, enabled: bool) -> None:
    with open_process(pid, PROCESS_SET_INFORMATION) as handle:
        throttle(handle, enabled)


def eco_state(handle: Any) -> bool | None:
    """True or False, or None if this version of Windows cannot tell."""
    state = PROCESS_POWER_THROTTLING_STATE(1, 0, 0)
    if not hasattr(kernel32, "GetProcessInformation") or not (
        kernel32.GetProcessInformation(
            handle, PROCESS_POWER_THROTTLING, ctypes.byref(state),
            ctypes.sizeof(state))
    ):
        return None
    return bool(state.ControlMask & state.StateMask & THROTTLE_EXECUTION_SPEED)
