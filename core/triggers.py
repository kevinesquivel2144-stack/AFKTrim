"""Trims that follow what Roblox does: after it starts, and after you leave it."""

from __future__ import annotations

import time
from collections.abc import Callable, Collection
from functools import partial

from core.scheduler import Scheduler
from core.winapi import (
    PROCESS_QUERY_LIMITED_INFORMATION, created_time, focused_pid, open_process)

FOCUS_TRIM_PAUSE_S = 15
TrimPid = Callable[[str, int], None]  # (name for the message, PID)


def start_time(pid: int) -> int | None:
    """When a process started, or None if it is gone or not ours to read."""
    try:
        with open_process(pid, PROCESS_QUERY_LIMITED_INFORMATION) as handle:
            return created_time(handle)
    except OSError:
        return None


class LaunchTrims:
    """One trim for each Roblox, once its loading spike is over."""

    def __init__(
        self, scheduler: Scheduler, delay: Callable[[], int], trim: TrimPid,
    ) -> None:
        self.scheduler, self.delay, self.trim = scheduler, delay, trim
        self.since = 0.0               # when the switch was turned on
        self.seen: set[int] = set()    # had their trim, or missed it
        self.jobs: dict[int, str] = {}

    def reset(self) -> None:
        self.cancel()
        self.seen.clear()
        self.since = time.time()

    def cancel(self) -> None:
        for job in self.jobs.values():
            self.scheduler.after_cancel(job)
        self.jobs.clear()

    def watch(self, pids: Collection[int]) -> None:
        """Plan a trim for each Roblox that started since the switch went on."""
        self.seen.intersection_update(pids)
        for pid in [pid for pid in self.jobs if pid not in pids]:
            self.scheduler.after_cancel(self.jobs.pop(pid))
        delay = self.delay()
        for pid in pids:
            if pid in self.seen:
                continue
            self.seen.add(pid)
            created = start_time(pid)
            if created is None:
                continue
            started = created / 10_000_000 - 11_644_473_600  # to Unix time
            if started < self.since - delay:
                continue  # it finished loading long before the switch went on
            wait = min(max(started + delay - time.time(), 0), delay)
            self.jobs[pid] = self.scheduler.after(
                int(wait * 1000), partial(self._run, pid, created))

    def _run(self, pid: int, created: int) -> None:
        self.jobs.pop(pid, None)
        if start_time(pid) == created:  # else it closed, or the PID was reused
            self.trim("Launch trim", pid)


class FocusTrims:
    """Trims a Roblox once after its window stops being the one in front."""

    def __init__(self, trim: TrimPid) -> None:
        self.trim = trim
        self.reset()

    def reset(self) -> None:
        self.front = 0                     # the Roblox that was in front last time
        self.last: dict[int, float] = {}   # PID -> time of its last trim

    def watch(self, pids: Collection[int]) -> None:
        front = focused_pid()
        before, self.front = self.front, front if front in pids else 0
        self.last = {pid: when for pid, when in self.last.items() if pid in pids}
        if before == self.front or before not in pids:
            return
        now = time.monotonic()
        if now - self.last.get(before, -FOCUS_TRIM_PAUSE_S) >= FOCUS_TRIM_PAUSE_S:
            self.last[before] = now
            self.trim("Focus trim", before)
