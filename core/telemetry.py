"""Live numbers, read on a background thread.

The thread never touches the window: it hands each finished Sample to a
callback, and the window passes it on to its own thread. While nobody is
looking, the thread sleeps on an event and uses no CPU at all.
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable
from typing import NamedTuple

from core.helpers import denied_text
from core.logger import log
from core.processes import ROBLOX_EXE
from core.system import is_packaged
from core.winapi import list_processes, system_ram

try:
    import psutil
except ImportError:  # the rest of the app works without it
    psutil = None  # type: ignore[assignment]

INSTALL_HINT = "pip install psutil"


def missing_text() -> str:
    """What to do about a missing psutil, or '' if it is there."""
    if psutil is not None:
        return ""
    if is_packaged():
        return "This build is missing psutil, so the live CPU and Roblox numbers are off"
    return f"psutil is missing, so live CPU and Roblox numbers are off. Run: {INSTALL_HINT}"


class RobloxSample(NamedTuple):
    pid: int
    ram: int      # working set in bytes
    cpu: float    # percent of the whole PC, as in Task Manager


class Sample(NamedTuple):
    cpu: float | None          # None: psutil is not installed
    ram_used: int
    ram_total: int
    roblox: tuple[RobloxSample, ...]
    roblox_uptime: float | None  # seconds since the oldest Roblox started
    app_uptime: float
    denied: tuple[int, ...] = ()  # Roblox PIDs that Windows would not let us read

    @property
    def ram_percent(self) -> float:
        return 100 * self.ram_used / self.ram_total if self.ram_total else 0.0

    @property
    def roblox_ram(self) -> int:
        return sum(process.ram for process in self.roblox)

    @property
    def roblox_cpu(self) -> float:
        return sum(process.cpu for process in self.roblox)


class Telemetry:
    """Polls every interval seconds, only between resume() and pause()."""

    def __init__(
        self, on_sample: Callable[[Sample], None], interval: float = 2.0,
    ) -> None:
        self.on_sample, self.interval = on_sample, interval
        self.started = time.monotonic()
        self.latest: Sample | None = None
        self._watching = threading.Event()
        self._stopping = threading.Event()
        self._known: dict[int, psutil.Process] = {}
        self._denied: tuple[int, ...] = ()
        self._failed = ""
        self._thread = threading.Thread(
            target=self._loop, name="telemetry", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def resume(self) -> None:
        self._watching.set()

    def pause(self) -> None:
        self._watching.clear()

    def set_watching(self, watching: bool) -> None:
        if watching:
            self.resume()
        else:
            self.pause()

    def stop(self, wait: float = 1.0) -> None:
        self._stopping.set()
        self._watching.set()  # wake it, so it can end
        if self._thread.is_alive():
            self._thread.join(timeout=wait)

    def _loop(self) -> None:
        while True:
            self._watching.wait()
            if self._stopping.is_set():
                return
            try:
                self.latest = self.read()
                self.on_sample(self.latest)
                self._failed = ""
            except Exception as exc:  # keep going: the next reading may work
                if str(exc) != self._failed:
                    log.warning("Live numbers are not available: %s", exc)
                self._failed = str(exc)
            self._stopping.wait(self.interval)

    def read(self) -> Sample:
        """Take one reading. CPU is the average since the one before."""
        total, free = system_ram()
        uptime = time.monotonic() - self.started
        if psutil is None:
            return Sample(None, total - free, total, (), None, uptime)
        roblox, oldest = self._read_roblox()
        return Sample(
            psutil.cpu_percent(None), total - free, total, roblox,
            max(time.time() - oldest, 0) if oldest else None, uptime, self._denied)

    def _read_roblox(self) -> tuple[tuple[RobloxSample, ...], float | None]:
        # One quick list from Windows, because psutil would open every process
        # on the PC to learn its name.
        pids = [
            proc.pid for proc in list_processes() if proc.name.lower() == ROBLOX_EXE]
        self._known = {pid: p for pid, p in self._known.items() if pid in pids}
        samples, denied, oldest = [], [], None
        for pid in pids:
            try:
                process = self._known.get(pid)
                if process is None or not process.is_running():
                    process = self._known[pid] = psutil.Process(pid)
                    process.cpu_percent(None)  # the first call only sets a start
                    cpu = 0.0
                else:
                    cpu = process.cpu_percent(None) / (os.cpu_count() or 1)
                ram, created = process.memory_info().rss, process.create_time()
                samples.append(RobloxSample(pid, ram, cpu))
                oldest = created if oldest is None else min(oldest, created)
            except (psutil.AccessDenied, PermissionError):
                self._known.pop(pid, None)  # the others still count
                denied.append(pid)
                if pid not in self._denied:
                    log.warning("Live numbers: %s", denied_text(pid))
            except psutil.Error:
                self._known.pop(pid, None)  # it closed a moment ago
        self._denied = tuple(denied)
        return tuple(samples), oldest
