"""The Worker side of the link: reports to the Master and obeys a short list."""

from __future__ import annotations

import base64
import json
import os
import threading
import time
from collections.abc import Callable
from http.client import HTTPConnection, HTTPException
from typing import Any
from urllib.parse import quote

from core.helpers import MB, error_text
from core.link import (
    HEARTBEAT_S, LINK_COMMANDS, LINK_HOST, MAX_REPORT_BYTES, MAX_SNAPSHOT_BYTES,
    TOKEN_HEADER, WRONG_TOKEN, LinkFacts)
from core.logger import log
from core.pictures import take_screenshot
from core.processes import macro_text, take_snapshot
from core.winapi import (
    PRIORITY_NAMES, PROCESS_QUERY_LIMITED_INFORMATION, eco_state, open_process,
    session_id)


class WrongToken(Exception):
    pass


class WorkerLink:
    """Reports to the Master Hub every 8 seconds and picks up its commands."""

    def __init__(
        self, port: int, token: str, run_command: Callable[[str], None],
        show_state: Callable[[str], None],
    ) -> None:
        self.port, self.token = port, token
        self.run_command = run_command  # these two are called on this thread
        self.show_state = show_state
        self.facts = LinkFacts()  # the window swaps in a new one when it changes
        self.user = os.environ.get("USERNAME") or "Worker"
        self.worker = f"{self.user}-{session_id(os.getpid())}"
        self.state = ""
        self.stopping = threading.Event()
        self.thread = threading.Thread(
            target=self._loop, name="link", daemon=True)

    def start(self) -> None:
        self.thread.start()

    def stop(self, wait: float = 0.0) -> None:
        self.stopping.set()
        self.thread.join(timeout=wait)

    def _loop(self) -> None:
        while not self.stopping.is_set():
            self._cycle()
            self.stopping.wait(HEARTBEAT_S)

    def _cycle(self) -> None:
        commands = []
        try:
            self._call("POST", "/heartbeat", self._report())
            answer = self._call("GET", f"/commands?worker={quote(self.worker)}")
            commands = answer.get("commands", [])
            self._set_state("Connected to the Master Hub")
        except WrongToken:
            self._set_state(WRONG_TOKEN)
        except (OSError, ValueError, AttributeError, HTTPException):
            self._set_state("Master offline")
        for command in commands:
            if self.stopping.is_set():
                return
            if command == "snap_request":
                self._send_screenshot()
            elif command in LINK_COMMANDS:
                self.run_command(command)

    def _set_state(self, state: str) -> None:
        if state != self.state and not self.stopping.is_set():
            self.state = state
            self.show_state(state)

    def _call(
        self, method: str, path: str, data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        # Connects directly, ignoring any proxy settings.
        connection = HTTPConnection(LINK_HOST, self.port, timeout=5)
        try:
            body = None if data is None else json.dumps(data)
            connection.request(method, path, body, {TOKEN_HEADER: self.token})
            response = connection.getresponse()
            answer = response.read(MAX_REPORT_BYTES)
        finally:
            connection.close()
        if response.status == 403:
            raise WrongToken
        if response.status != 200:
            raise ValueError(f"HTTP {response.status}")
        data = json.loads(answer)
        if not isinstance(data, dict):
            raise ValueError("not a valid answer")
        return data

    def _report(self) -> dict[str, Any]:
        facts = self.facts
        report = {
            "worker": self.worker, "label": self.user, "time": time.time(),
            "trims": facts.trims, "peak_mb": facts.peak_mb, "preset": facts.preset,
        }
        snapshot = take_snapshot(facts.macro_exe)
        priorities = {
            PRIORITY_NAMES.get(priority, "Unknown")
            for _ram, priority in snapshot.readable.values()
        }
        eco = {eco_of(pid, facts.eco_pids) for pid in snapshot.readable}
        ram = sum(size for size, _priority in snapshot.readable.values())
        return {
            **report,
            "pids": snapshot.pids,
            "ram_mb": round(ram / MB),
            "priority": ", ".join(sorted(priorities)),
            "eco": "Mixed" if len(eco) > 1 else "On" if True in eco else "Off",
            "revolution": macro_text(snapshot),
        }

    def _send_screenshot(self) -> None:
        """Only ever called because the Master asked for one."""
        message: dict[str, Any] = {"worker": self.worker}
        try:
            picture = take_screenshot()
            if len(picture) > MAX_SNAPSHOT_BYTES // 2:
                raise OSError("the picture is too large")
            message["jpeg"] = base64.b64encode(picture).decode()
            log.info("Sent the Master Hub the screenshot it asked for")
        except (OSError, ValueError) as exc:
            message["error"] = error_text(exc)
            log.warning("Screenshot for the Master Hub failed: %s", error_text(exc))
        if self.stopping.is_set():
            return
        try:
            self._call("POST", "/snapshot", message)
        except Exception:
            pass  # the Master went away: the next heartbeat will show it


def eco_of(pid: int, known: frozenset[int]) -> bool:
    """Is EcoQoS on? Falls back to what this app has set itself."""
    try:
        with open_process(pid, PROCESS_QUERY_LIMITED_INFORMATION) as handle:
            state = eco_state(handle)
    except OSError:
        state = None
    return pid in known if state is None else state
