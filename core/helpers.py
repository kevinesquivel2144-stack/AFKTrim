"""Small shared helpers: readable text, safe file writes and error messages."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import TypeVar

from core.winapi import (
    ERROR_ACCESS_DENIED, ERROR_INVALID_PARAMETER, IS_WINDOWS, in_other_session,
    is_admin)

Result = TypeVar("Result")

MB = 1024 * 1024


def count_text(count: int, singular: str, plural: str) -> str:
    return f"{count} {singular if count == 1 else plural}"


def pid_text(pids: Iterable[int]) -> str:
    pids = list(pids)
    return ("PID " if len(pids) == 1 else "PIDs ") + ", ".join(map(str, pids))


def size_text(megabytes: float) -> str:
    if megabytes >= 1024:
        return f"{megabytes / 1024:.1f} GB"
    return f"{megabytes:.0f} MB"


def uptime_text(seconds: float) -> str:
    minutes = int(seconds // 60)
    days, hours, minutes = minutes // 1440, minutes // 60 % 24, minutes % 60
    if days:
        return f"{days}d {hours}h {minutes}m"
    return f"{hours}h {minutes}m" if hours else f"{minutes}m"


def shorten(text: str, limit: int = 62) -> str:
    """Cut the middle out of a long path, keeping both ends readable."""
    if len(text) <= limit:
        return text
    return f"{text[:20]}...{text[-(limit - 23):]}"


def write_bytes(path: Path, data: bytes) -> None:
    """Write through a temp file, so a crash cannot leave half a file."""
    temp = path.with_name(path.name + ".tmp")
    try:
        temp.write_bytes(data)
        temp.replace(path)
    except OSError as exc:
        temp.unlink(missing_ok=True)
        exc.filename = str(path)  # name the real file in the error message
        raise


def write_text(path: Path, text: str) -> None:
    write_bytes(path, text.encode("utf-8"))


def for_each_pid(
    pids: Iterable[int], action: Callable[[int], Result],
) -> tuple[dict[int, Result], dict[int, str]]:
    """Run action(pid) on each PID. One that fails never stops the others.

    Returns ({pid: result}, {pid: why it failed}).
    """
    done: dict[int, Result] = {}
    errors: dict[int, str] = {}
    for pid in pids:
        try:
            done[pid] = action(pid)
        except OSError as exc:  # PermissionError is one of these
            errors[pid] = describe_error(exc, pid)
    return done, errors


def describe_error(exc: OSError, pid: int) -> str:
    """Which process, what went wrong, and what may help."""
    code = getattr(exc, "winerror", None)
    if code == ERROR_ACCESS_DENIED or isinstance(exc, PermissionError):
        return denied_text(pid)
    if code == ERROR_INVALID_PARAMETER:
        return f"PID {pid}: already closed"
    return f"PID {pid}: {exc.strerror or exc}"


def denied_text(pid: int) -> str:
    if IS_WINDOWS and in_other_session(pid):
        return (
            f"PID {pid}: access denied, it is in another Windows session. Run this "
            "app inside that session")
    if is_admin():
        return f"PID {pid}: access denied by Windows, even as administrator"
    return f"PID {pid}: access denied. Try running this app as administrator"


def error_suffix(errors: dict[int, str]) -> str:
    return "; " + "; ".join(errors.values()) if errors else ""


def cut_text(text: str, limit: int) -> str:
    """Shorten a sentence at its end."""
    return text if len(text) <= limit else text[:limit - 3].rstrip() + "..."


def error_text(exc: Exception) -> str:
    """Short, readable text for the status bar and the log."""
    if not isinstance(exc, OSError):
        return str(exc) or type(exc).__name__
    name = f" ({os.path.basename(str(exc.filename))})" if exc.filename else ""
    return f"{exc.strerror or exc}{name}"
