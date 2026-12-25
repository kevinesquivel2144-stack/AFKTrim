"""The Master side of the link: what it knows, and its local web server."""

from __future__ import annotations

import base64
import json
import secrets
import socket
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, NamedTuple
from urllib.parse import parse_qs, urlsplit

from core import APP_ID
from core.helpers import error_text
from core.link import (
    LINK_COMMANDS, LINK_HOST, MAX_REPORT_BYTES, MAX_SNAPSHOT_BYTES, TOKEN_HEADER)
from core.pictures import jpeg_to_png
from core.winapi import IS_WINDOWS


def clean_text(value: object, limit: int) -> str:
    """Text from another process, made safe to show."""
    if not isinstance(value, str):
        return ""
    return "".join(c for c in value[:limit] if c.isprintable()).strip()


def clean_number(value: object) -> float:
    if type(value) in (int, float) and isinstance(value, (int, float)):
        return value if 0 <= value < 1e9 else 0
    return 0


class LinkedWorker(NamedTuple):
    id: str
    label: str
    seen: float      # time.monotonic() of the last heartbeat
    info: dict[str, Any]
    note: str = ""   # what happened to the last command


class Hub:
    """What the Master knows about its Workers. Safe to use from any thread."""

    MAX_WORKERS = 32

    def __init__(
        self, token: str, on_change: Callable[[], None],
        on_picture: Callable[[str, bytes, str], None],
    ) -> None:
        self.token = token
        self.on_change = on_change    # both are called on a server thread
        self.on_picture = on_picture  # (worker label, PNG bytes, error text)
        self.lock = threading.Lock()
        self.workers: dict[str, LinkedWorker] = {}
        self.queues: dict[str, list[str]] = {}
        self.awaiting: set[str] = set()  # workers that were asked for a screenshot

    def view(self) -> list[LinkedWorker]:
        with self.lock:
            return sorted(self.workers.values(), key=lambda w: w.label.lower())

    def heartbeat(self, data: dict[str, Any]) -> None:
        worker = clean_text(data.get("worker"), 64)
        if not worker:
            raise ValueError("no worker name")
        pids = data.get("pids")
        info = {
            "pids": [
                pid for pid in (pids if isinstance(pids, list) else [])
                if type(pid) is int and pid > 0
            ][:32],
            **{key: clean_number(data.get(key))
               for key in ("ram_mb", "trims", "peak_mb")},
            **{key: clean_text(data.get(key), 40)
               for key in ("priority", "eco", "revolution", "preset")},
        }
        name = clean_text(data.get("label"), 40) or worker
        with self.lock:
            old = self.workers.get(worker)
            if old is None and len(self.workers) >= self.MAX_WORKERS:
                raise ValueError("too many workers")
            self.workers[worker] = LinkedWorker(
                worker, name, time.monotonic(), info, old.note if old else "")

    def queue(self, worker: str, command: str) -> None:
        if command not in LINK_COMMANDS:
            raise ValueError("unknown command")
        with self.lock:
            if worker not in self.workers:
                raise ValueError("unknown worker")
            waiting = self.queues.setdefault(worker, [])
            if command not in waiting:
                waiting.append(command)
            if command == "snap_request":
                self.awaiting.add(worker)
            self._note(worker, f"{LINK_COMMANDS[command]}: waiting for the Worker")

    def take_commands(self, worker: str) -> list[str]:
        with self.lock:
            commands = self.queues.pop(worker, [])
            if commands:
                names = ", ".join(LINK_COMMANDS[command] for command in commands)
                self._note(
                    worker, f"{names}: received at {time.strftime('%H:%M:%S')}")
            return commands

    def picture(self, data: dict[str, Any]) -> None:
        """Accept a screenshot, but only one that was asked for."""
        worker = data.get("worker")
        with self.lock:
            if not isinstance(worker, str) or worker not in self.awaiting:
                raise ValueError("no screenshot was requested")
            self.awaiting.discard(worker)
            name = self.workers[worker].label
        error = clean_text(data.get("error"), 200)
        png = b""
        if not error:
            try:
                jpeg = base64.b64decode(data.get("jpeg") or "", validate=True)
                png = jpeg_to_png(jpeg)
            except (OSError, ValueError) as exc:
                error = f"the picture could not be read ({error_text(exc)})"
        with self.lock:
            self._note(worker, "Snap: failed" if error else "Snap: received")
        self.on_picture(name, png, error)

    def _note(self, worker: str, note: str) -> None:
        self.workers[worker] = self.workers[worker]._replace(note=note)


class HubServer:
    """The Master's web server. Its thread sleeps until a request arrives."""

    def __init__(self, hub: Hub, port: int) -> None:
        self.closing = False
        self.server = self._make_server(hub, port)  # OSError if the port is taken
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(
            target=self._serve, name="hub", daemon=True)
        self.thread.start()

    def _serve(self) -> None:
        while not self.closing:
            try:
                self.server.handle_request()
            except (OSError, ValueError):
                return  # the socket was closed

    def stop(self) -> None:
        self.closing = True
        try:  # one last visit, to wake the thread
            socket.create_connection((LINK_HOST, self.port), timeout=1).close()
        except OSError:
            pass
        self.thread.join(timeout=2)
        self.server.server_close()

    @staticmethod
    def _make_server(hub: Hub, port: int) -> ThreadingHTTPServer:
        class Handler(BaseHTTPRequestHandler):
            timeout = 10
            server_version, sys_version = APP_ID, ""

            def log_message(self, *_args: object) -> None:
                pass  # there is no console to write to

            def answer(self, status: int, data: dict[str, Any] | None = None) -> None:
                body = json.dumps(data or {}).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def allowed(self) -> bool:
                given = self.headers.get(TOKEN_HEADER, "")
                if secrets.compare_digest(given.encode(), hub.token.encode()):
                    return True
                self.answer(403)
                return False

            def read_body(self, limit: int) -> dict[str, Any] | None:
                """The JSON object that was sent, or None if it is not one."""
                size = self.headers.get("Content-Length", "")
                if not size.isdecimal() or int(size) > limit:
                    return None
                try:
                    data = json.loads(self.rfile.read(int(size)))
                except ValueError:
                    return None
                return data if isinstance(data, dict) else None

            def do_GET(self) -> None:
                url = urlsplit(self.path)
                if not self.allowed():
                    return
                if url.path != "/commands":
                    self.answer(404)
                    return
                worker = parse_qs(url.query).get("worker", [""])[0]
                commands = hub.take_commands(worker)
                self.answer(200, {"commands": commands})
                if commands:
                    hub.on_change()

            def do_POST(self) -> None:
                actions = {
                    "/heartbeat": (MAX_REPORT_BYTES, hub.heartbeat),
                    "/snapshot": (MAX_SNAPSHOT_BYTES, hub.picture),
                    "/command": (MAX_REPORT_BYTES, lambda data: hub.queue(
                        data.get("worker"), data.get("command"))),
                }
                limit, action = actions.get(self.path, (MAX_REPORT_BYTES, None))
                data = self.read_body(limit)  # first, so the answer gets through
                if not self.allowed():
                    return
                if action is None:
                    self.answer(404)
                    return
                try:
                    if data is None:
                        raise ValueError("not a valid message")
                    action(data)
                except (TypeError, ValueError) as exc:
                    self.answer(400, {"error": str(exc)})
                    return
                self.answer(200)
                hub.on_change()

        class Server(ThreadingHTTPServer):
            daemon_threads = True
            # On Windows, "reuse" would let another program take over the port.
            allow_reuse_address = not IS_WINDOWS

            def server_bind(self) -> None:
                if IS_WINDOWS:
                    self.socket.setsockopt(
                        socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                self.socket.bind(self.server_address)
                self.server_address = self.socket.getsockname()
                self.server_name = LINK_HOST
                self.server_port = int(self.server_address[1])

            def handle_error(self, *_args: object) -> None:
                pass  # a caller hung up: nothing to do, and no console

        return Server((LINK_HOST, port), Handler)
