"""Auto-Rejoin: finds disconnects in Roblox's text logs and opens the game again.

It only reads the log files that Roblox writes for itself.
"""

from __future__ import annotations

import os
import re
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from core.helpers import describe_error, error_text
from core.processes import end_process, process_details, session_roblox
from core.scheduler import Repeater, Scheduler
from core.system import roblox_dir
from core.winapi import Proc

DEFAULT_REJOIN_LINK = "roblox://placeId=1537690962"  # Bee Swarm Simulator
REJOIN_WARNING = (
    "Auto-Rejoin reads Roblox's text log files to detect kicks/disconnects and "
    "relaunches your game. Turn OFF Revolution Macro's built-in auto-reconnect "
    "first so the two don't fight or open duplicate Roblox windows. Enable "
    "Auto-Rejoin?"
)
# On screen it says "Error Code: 277". In the log it is "reason: 277".
ERROR_CODE = re.compile(r"Error Code:\s*(\d{3})\b", re.IGNORECASE)
NETWORK_REASON = re.compile(r"reason(?: received)?\s*:\s*(\d{3})\b", re.IGNORECASE)
DISCONNECT_TEXTS = ("Connection lost", "Lost connection with reason", "Disconnected")
JOIN_TEXTS = ("! Joining game", "Connection accepted", "Replicator created")
# 285: the player left, or the game moved them to another server. The log says
# "Connection lost" then too. 273: the account joined from another device.
LEAVE_CODES = (273, 285)


def rejoin_uri(text: str) -> str:
    """Turn a Place ID or a Roblox link into the link that starts the app.

    Anything else is refused, because the result is handed to Windows to open.
    """
    text = text.strip()
    if re.fullmatch(r"\d{1,20}", text, re.ASCII):
        return f"roblox://placeId={text}"
    if re.fullmatch(r"roblox://[\w./?=&%+-]{1,500}", text, re.ASCII):
        return text
    try:
        url = urlsplit(text)
        host, query = url.hostname or "", parse_qs(url.query)
    except ValueError:
        host, query = "", {}
    if url_is_roblox(host) and url.scheme in ("http", "https"):
        share, private = (
            query.get(name, [""])[0] for name in ("code", "privateServerLinkCode"))
        if url.path.startswith("/share") and re.fullmatch(r"\w{8,128}", share, re.A):
            return f"roblox://navigation/share_links?code={share}&type=Server"
        place = re.match(r"(?:/[a-z-]{2,8})?/games/(\d{1,20})(?:/|$)", url.path)
        if place and re.fullmatch(r"[\w-]{4,128}", private, re.A):
            return f"roblox://placeId={place[1]}&linkCode={private}"
        if place and not private:
            return f"roblox://placeId={place[1]}"
    raise ValueError(
        "Enter a Place ID, a Roblox private server link or a roblox:// link")


def url_is_roblox(host: str) -> bool:
    return host == "roblox.com" or host.endswith(".roblox.com")


class LogTail:
    """Reads what Roblox adds to its newest log and spots a lost connection.

    Old lines never count. Reading starts at the end of the log that exists
    when watching begins, and only a log created after that is read in full.
    """

    FIRST_READ = 16 * 1024   # bytes at the end of a new log
    LATER_READ = 256 * 1024  # bytes of new lines per check

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.skip_to_end()

    def skip_to_end(self) -> None:
        self.leaving = False  # the player left on purpose
        self.suspect = ""     # why the connection seems lost
        self.created, self.path = self._newest() or (time.time(), "")
        self.offset = 0
        if self.path:
            try:
                with open(self.path, "rb") as file:
                    self.offset = file.seek(0, os.SEEK_END)
            except OSError:
                self.path = ""

    def check(self) -> str:
        """Why the connection was lost, or ''.

        A loss must still stand one check later. Moving to another server looks
        the same for a moment, but a join line follows and clears it.
        """
        before = self.suspect
        for line in self._new_lines():
            self._read_line(line)
        return self.suspect if before else ""

    def _newest(self) -> tuple[float, str] | None:
        found = []
        try:
            with os.scandir(self.folder) as entries:
                for entry in entries:
                    name = entry.name.lower()
                    if (name.endswith(".log") and "studio" not in name
                            and "installer" not in name):
                        info = entry.stat()
                        created = getattr(info, "st_birthtime", info.st_ctime)
                        found.append((created, entry.path))
        except OSError:
            pass  # no folder yet, or a file was deleted while reading
        return max(found, default=None)

    def _new_lines(self) -> list[str]:
        newest = self._newest()
        if newest is None:
            return []
        limit = self.LATER_READ
        if newest[1] != self.path:
            if newest[0] < self.created:
                self.skip_to_end()  # the newer log was deleted: not a new one
                return []
            self.created, self.path = newest
            self.offset, limit = 0, self.FIRST_READ
            self.leaving, self.suspect = False, ""
        try:
            with open(self.path, "rb") as file:
                size = file.seek(0, os.SEEK_END)
                start = max(min(self.offset, size), size - limit)
                file.seek(start)
                data = file.read(size - start)
        except OSError:
            return []
        complete = data.rfind(b"\n") + 1  # keep a half-written line for later
        self.offset = start + complete
        return data[:complete].decode("utf-8", "replace").splitlines()

    def _read_line(self, line: str) -> None:
        if any(text in line for text in JOIN_TEXTS):
            self.leaving, self.suspect = False, ""
            return
        if "[FLog::Output]" in line:
            return  # printed by the game's own scripts, so it can say anything
        network = "[FLog::Network]" in line
        match = ERROR_CODE.search(line) or (network and NETWORK_REASON.search(line))
        if match:
            code = int(match[1])
            self.leaving = code in LEAVE_CODES
            self.suspect = "" if self.leaving else f"disconnected (error {code})"
        elif network and not self.leaving and not self.suspect:
            if any(text in line for text in DISCONNECT_TEXTS):
                self.suspect = "connection lost"


class AutoRejoin:
    """Closes a disconnected Roblox and opens the game again.

    Runs on the window's own timer. It only acts while this Windows session has
    one Roblox window: with several, the new one could open on the wrong
    account or replace a window that is fine.
    """

    CHECK_MS = 8_000
    WAIT_MS = 3_000
    COOLDOWN_S = 25
    MAX_TRIES = 5
    WINDOW_S = 600
    START_LIMIT_S = 120  # Roblox may update itself first

    def __init__(
        self, scheduler: Scheduler, report: Callable[[str, bool], None],
        get_link: Callable[[], str],
    ) -> None:
        self.scheduler, self.report, self.get_link = scheduler, report, get_link
        self.timer = Repeater(scheduler, self.CHECK_MS, self.check)
        self.launch_job: str | None = None
        self.tries: deque[float] = deque()  # when each rejoin of the last ten minutes began
        self.tail: LogTail | None = None
        self.forget()

    def start(self) -> None:
        self.tail = LogTail(roblox_dir() / "logs")
        self.tries.clear()
        self.forget()
        self.timer.start()

    def stop(self) -> None:
        self.timer.stop()
        if self.launch_job is not None:
            self.scheduler.after_cancel(self.launch_job)
            self.launch_job = None

    def forget(self) -> None:
        """Start over, so a Roblox that you close yourself is not reopened."""
        self.seen = self.crowded = self.paused = False
        self.missing = 0          # checks in a row without Roblox
        self.launched_at: float | None = None   # when a rejoin opened Roblox
        self.quiet_until = 0.0
        self.last_error = ""
        if self.tail is not None:
            self.tail.skip_to_end()

    def check(self) -> None:
        try:
            self._check()
            self.last_error = ""
        except OSError as exc:
            message = f"Auto-Rejoin could not check: {error_text(exc)}"
            if message != self.last_error:
                self.report(message, False)
            self.last_error = message

    def _check(self) -> None:
        now = time.monotonic()
        if self.tail is None or self.launch_job is not None or now < self.quiet_until:
            return
        running = session_roblox()
        # A process that another Roblox started belongs to the same window.
        pids = {proc.pid for proc in running}
        windows = sum(proc.parent not in pids for proc in running)
        if windows > 1:
            self.tail.skip_to_end()
            self.missing = 0
            if not self.crowded:
                self.report(
                    "Auto-Rejoin is waiting: it needs a session with only one "
                    f"Roblox window, and {windows} are open", False)
            self.crowded = True
            return
        self.crowded = False
        reason = ""
        if running:
            self.seen, self.missing, self.launched_at = True, 0, None
            reason = self.tail.check()
        elif self.seen:
            self.missing += 1
            if self.missing >= 2:  # once can be Roblox restarting itself
                reason = "Roblox closed or crashed"
        elif self.launched_at is not None:
            if now - self.launched_at > self.START_LIMIT_S:
                reason = "Roblox did not start"
        if reason:
            self._rejoin(reason, running, now)
        else:
            self.paused = False

    def _rejoin(self, reason: str, running: list[Proc], now: float) -> None:
        while self.tries and now - self.tries[0] > self.WINDOW_S:
            self.tries.popleft()
        if len(self.tries) >= self.MAX_TRIES:
            if not self.paused:
                wait = int((self.WINDOW_S - (now - self.tries[0])) // 60) + 1
                self.report(
                    f"Auto-Rejoin paused: {self.MAX_TRIES} rejoins in 10 minutes. "
                    f"Tries again in about {wait} min", False)
            self.paused = True
            return
        self.paused = False
        self.tries.append(now)
        self.report(f"Auto-Rejoin: {reason}. Rejoining in 3 seconds", False)
        for proc in running:
            try:
                end_process(process_details(proc))
            except OSError as exc:
                self.report(
                    "Auto-Rejoin could not close Roblox: "
                    + describe_error(exc, proc.pid), False)
                self.quiet_until = now + self.COOLDOWN_S
                return
        self.launch_job = self.scheduler.after(self.WAIT_MS, self._launch)

    def _launch(self) -> None:
        self.launch_job = None
        tries = len(self.tries)
        self.forget()  # also skips every line the old window wrote
        self.launched_at = time.monotonic()
        self.quiet_until = self.launched_at + self.COOLDOWN_S
        try:
            os.startfile(rejoin_uri(self.get_link()))
        except (OSError, ValueError) as exc:
            self.report(
                f"Auto-Rejoin could not open Roblox: {error_text(exc)}", False)
        else:
            self.report(
                f"Auto-Rejoin: opening Roblox ({tries} of {self.MAX_TRIES} in 10 "
                "minutes)", True)
