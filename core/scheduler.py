"""Timers for code that must not know about tkinter.

The window passes itself in as the Scheduler, so every timer runs on the
window's own thread and can be cancelled when it is no longer needed.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol


class Scheduler(Protocol):
    def after(self, ms: int, func: Callable[[], object], /) -> str: ...

    def after_cancel(self, id: str, /) -> None: ...


class Repeater:
    """Runs action() every interval, only between start() and stop()."""

    def __init__(
        self, scheduler: Scheduler, milliseconds: int, action: Callable[[], object],
    ) -> None:
        self.scheduler, self.milliseconds = scheduler, milliseconds
        self.action = action
        self.job: str | None = None

    def start(self) -> None:
        if self.job is None:
            self.job = self.scheduler.after(self.milliseconds, self._tick)

    def stop(self) -> None:
        if self.job is not None:
            self.scheduler.after_cancel(self.job)
            self.job = None

    def _tick(self) -> None:
        self.job = None
        self.start()  # book the next run first, so an error cannot end it
        self.action()
