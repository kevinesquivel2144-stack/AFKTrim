"""Deletes Roblox's old temporary files and logs."""

from __future__ import annotations

import os
import stat
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

from core.helpers import MB, count_text, size_text
from core.scheduler import Repeater, Scheduler
from core.system import roblox_dir

CACHE_MAX_AGE = 24 * 60 * 60  # seconds: anything newer is kept


class Cleaned(NamedTuple):
    size: int     # bytes
    files: int
    skipped: int  # files Windows would not delete, usually because of use


def roblox_cache_dir() -> Path | None:
    temp = os.environ.get("TEMP")
    folder = Path(temp, "Roblox") if temp else None
    return folder if folder and folder.is_dir() and not is_link(folder) else None


def is_link(path: str | Path) -> bool:
    """True for symbolic links and Windows junctions, which are never followed."""
    info = os.lstat(path)
    attributes = getattr(info, "st_file_attributes", 0)
    return stat.S_ISLNK(info.st_mode) or bool(
        attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def roblox_log_dir() -> Path | None:
    folder = roblox_dir() / "logs"
    return folder if folder.is_dir() and not is_link(folder) else None


def delete_old_files(folder: Path, before: float, suffix: str = "") -> Cleaned:
    """Delete files last changed before a time, then any folder left empty.

    With a suffix, only matching files go and folders always stay.
    """
    size = files = skipped = 0
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return Cleaned(0, 0, 1)
    for entry in entries:
        try:
            if is_link(entry.path):
                continue
            if entry.is_dir(follow_symlinks=False):
                inner = delete_old_files(Path(entry.path), before, suffix)
                size += inner.size
                files += inner.files
                skipped += inner.skipped
                if inner.files and not suffix and not any(os.scandir(entry.path)):
                    os.rmdir(entry.path)
                continue
            info = os.lstat(entry.path)
            if info.st_mtime < before and entry.name.lower().endswith(suffix):
                os.unlink(entry.path)
                size += info.st_size
                files += 1
        except OSError:
            skipped += 1
    return Cleaned(size, files, skipped)


def cleaned_text(result: Cleaned) -> str:
    kept = f"; {count_text(result.skipped, 'item', 'items')} in use, skipped"
    kept = kept if result.skipped else ""
    if not result.files:
        return f"Roblox cache and logs: nothing older than a day to delete{kept}"
    files = count_text(result.files, "file", "files")
    return (
        f"Roblox cache and logs cleaned: {size_text(result.size / MB)} freed "
        f"({files}){kept}"
    )


class CacheCleaner:
    """Cleans on a thread, because thousands of files can take a while.

    A timer checks on the thread five times a second, only until it is done.
    """

    CHECK_MS = 200

    def __init__(self, scheduler: Scheduler, done: Callable[[str], None]) -> None:
        self.done = done
        self.result = Cleaned(0, 0, 0)
        self.thread: threading.Thread | None = None
        self.timer = Repeater(scheduler, self.CHECK_MS, self._check)

    def start(self) -> bool:
        """Begin. Returns False if there is nothing to clean."""
        if self.thread is not None:
            return True  # already working
        cache, logs = roblox_cache_dir(), roblox_log_dir()
        if cache is None and logs is None:
            return False
        self.result = Cleaned(0, 0, 0)
        self.thread = threading.Thread(
            target=self._work, args=(cache, logs), name="cleaner", daemon=True)
        self.thread.start()
        self.timer.start()
        return True

    def stop(self) -> None:
        self.timer.stop()

    def _work(self, cache: Path | None, logs: Path | None) -> None:
        before = time.time() - CACHE_MAX_AGE
        parts = []
        if cache is not None:
            parts.append(delete_old_files(cache, before))
        if logs is not None:
            parts.append(delete_old_files(logs, before, ".log"))
        self.result = Cleaned(*(sum(values) for values in zip(*parts)))

    def _check(self) -> None:
        if self.thread is not None and not self.thread.is_alive():
            self.timer.stop()
            self.thread = None
            self.done(cleaned_text(self.result))
