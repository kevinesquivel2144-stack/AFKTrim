"""Logging: a rotating file on disk, and a live feed for the Activity Log.

Every message goes through the standard logging module, so any module can use
logging.getLogger("afktrim") from any thread. Files are kept per Windows
account and never sent anywhere.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from logging.handlers import RotatingFileHandler
from pathlib import Path
from types import TracebackType

LOG_NAME = "afktrim"
LOG_FILE = "afktrim.log"
MAX_BYTES = 512 * 1024
OLD_FILES = 3
LIVE_LINES = 200

log = logging.getLogger(LOG_NAME)
Listener = Callable[[str], None]


class LiveFeed(logging.Handler):
    """Passes each new line to its listeners and remembers the latest ones.

    Listeners are called on whichever thread logged the message. A window has
    to hand the line over to its own thread.
    """

    def __init__(self, lines: int = LIVE_LINES) -> None:
        super().__init__(logging.INFO)
        self.recent: deque[str] = deque(maxlen=lines)
        self._listeners: list[Listener] = []

    def subscribe(self, listener: Listener) -> Callable[[], None]:
        """Start sending lines to listener. Returns a function that stops it."""
        self._listeners.append(listener)

        def stop() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return stop

    def emit(self, record: logging.LogRecord) -> None:
        clock = time.strftime("%H:%M:%S", time.localtime(record.created))
        line = f"[{clock}] {record.getMessage()}"
        self.recent.append(line)
        for listener in tuple(self._listeners):
            try:
                listener(line)
            except Exception:  # a broken listener must not stop the program
                self.handleError(record)


def start_logging(folder: Path) -> LiveFeed:
    """Set up both outputs. Without a writable folder, only the live feed."""
    logging.raiseExceptions = False  # with pythonw there is no console for them
    log.setLevel(logging.DEBUG)
    log.propagate = False
    stop_logging()
    feed = LiveFeed()
    log.addHandler(feed)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        file = RotatingFileHandler(
            folder / LOG_FILE, maxBytes=MAX_BYTES, backupCount=OLD_FILES,
            encoding="utf-8", delay=True)
        file.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)-7s [%(threadName)s] %(message)s"))
        log.addHandler(file)
    except OSError as exc:
        log.warning("Could not open the log file: %s", exc)
    return feed


def stop_logging() -> None:
    """Close the file, so it can be moved or deleted."""
    for handler in tuple(log.handlers):
        log.removeHandler(handler)
        handler.close()


def install_exception_hooks(show: Callable[[str], None]) -> None:
    """Record errors that nothing else caught, on any thread.

    show(text) is called for errors on the main thread, where a message box is
    possible. Ctrl+C keeps working as usual.
    """

    def on_error(
        kind: type[BaseException], error: BaseException,
        trace: TracebackType | None,
    ) -> None:
        if issubclass(kind, KeyboardInterrupt):
            sys.__excepthook__(kind, error, trace)
            return
        log.critical("Unexpected error", exc_info=(kind, error, trace))
        show(f"{kind.__name__}: {error}")

    def on_thread_error(args: threading.ExceptHookArgs) -> None:
        if args.exc_value is not None and args.exc_type is not SystemExit:
            name = args.thread.name if args.thread else "a thread"
            log.error(
                "Unexpected error in %s", name,
                exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    sys.excepthook = on_error
    threading.excepthook = on_thread_error
