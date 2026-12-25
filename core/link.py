"""The link between Windows sessions: settings and messages both sides share.

Everything stays on this PC. The hub only listens on 127.0.0.1, and every
request must carry the link token. A Worker can only do what LINK_COMMANDS
lists, whatever it is sent.
"""

from __future__ import annotations

import re
import secrets
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, NamedTuple

from core.config import Config
from core.helpers import error_text
from core.logger import log

if TYPE_CHECKING:
    from core.link_hub import Hub, HubServer
    from core.link_worker import WorkerLink

LINK_HOST = "127.0.0.1"
LINK_PORTS = range(1024, 65536)
DEFAULT_LINK_PORT = 47821
TOKEN_HEADER = "X-AFKTrim-Token"
TOKEN_PATTERN = re.compile(r"[0-9a-f]{32}")
HEARTBEAT_S = 8
STALE_S = 25
LINK_MODES = {"standalone": "Standalone", "master": "Master Hub", "worker": "Worker"}
LINK_COMMANDS = {  # the only things a Worker will ever do for the Master
    "trim_now": "Trim Now",
    "preset_afk": "AFK",
    "preset_balanced": "Balanced",
    "snap_request": "Snap",
}
MAX_REPORT_BYTES = 16 * 1024
MAX_SNAPSHOT_BYTES = 2 * 1024 * 1024
WRONG_TOKEN = "Wrong link token"


class LinkSettings(NamedTuple):
    mode: str = "standalone"
    port: int = DEFAULT_LINK_PORT
    hub_token: str = ""
    worker_token: str = ""


def load_link(config: Config) -> LinkSettings:
    """The saved link settings, with anything invalid replaced by its default."""
    saved: dict[str, Any] = config.account("link", {})
    default = LinkSettings()
    mode, port = saved.get("mode"), saved.get("port")
    tokens = [
        token if isinstance(token, str) and TOKEN_PATTERN.fullmatch(token) else ""
        for token in (saved.get("hub_token"), saved.get("worker_token"))
    ]
    return LinkSettings(
        mode if mode in LINK_MODES else default.mode,
        port if type(port) is int and port in LINK_PORTS else default.port,
        *tokens)


class LinkFacts(NamedTuple):
    """What a Worker reports that only the window knows. Never changed in place."""
    macro_exe: str = ""
    trims: int = 0
    peak_mb: float = 0.0
    preset: str = ""
    eco_pids: frozenset[int] = frozenset()


class LinkEvents(NamedTuple):
    """What the window wants to hear about. All are called on its own thread."""
    workers_changed: Callable[[], None]
    picture: Callable[[str, bytes, str], None]  # (Worker name, PNG, error)
    state: Callable[[str, bool], None]          # (text, True if all is well)
    command: Callable[[str], None]              # the Master asked for this


class LinkManager:
    """Runs the Master Hub or the Worker link, as the saved mode asks."""

    def __init__(
        self, config: Config, post: Callable[[Callable[[], None]], None],
        events: LinkEvents,
    ) -> None:
        self.config, self.post, self.events = config, post, events
        self.hub: Hub | None = None
        self.server: HubServer | None = None
        self.worker: WorkerLink | None = None
        self.state = ""

    @property
    def settings(self) -> LinkSettings:
        return load_link(self.config)

    def start(self) -> None:
        """Start what the saved mode needs."""
        self.stop()
        link = self.settings
        if link.mode == "master":
            if not link.hub_token:
                link = link._replace(hub_token=secrets.token_hex(16))
                self._save(link)
            self._start_hub(link)
        elif link.mode == "worker" and link.worker_token:
            self._start_worker(link)
        elif link.mode == "worker":
            self._show("Paste the Master Hub's link token, then click Save", False)
        else:
            self._show("Not linked")

    def stop(self, wait: float = 0.0) -> None:
        if self.worker is not None:
            self.worker.stop(wait)
        if self.server is not None:
            self.server.stop()
        self.hub = self.server = self.worker = None

    def set_mode(self, mode: str) -> None:
        link = self.settings
        if mode != link.mode or not (self.hub or self.worker):
            self._save(link._replace(mode=mode))
            self.start()
            log.info("Link Mode: %s. %s", LINK_MODES[mode], self.state)

    def save(self, port: str, token: str) -> None:
        """Use a typed port and token. Raises ValueError with the reason."""
        link = self.settings
        port, token = port.strip(), token.strip().lower()
        if not (port.isascii() and port.isdecimal() and int(port) in LINK_PORTS):
            raise ValueError(
                f"Enter a port from {LINK_PORTS.start} to {LINK_PORTS.stop - 1}")
        link = link._replace(port=int(port))
        if link.mode == "worker":
            if not TOKEN_PATTERN.fullmatch(token):
                raise ValueError(
                    "That is not a link token. Copy it from the Master Hub's Settings")
            link = link._replace(worker_token=token)
        self._save(link)
        self.start()

    def share(self, facts: LinkFacts) -> None:
        """Give the Worker thread a fresh, complete copy of what it reports."""
        if self.worker is not None:
            self.worker.facts = facts

    def _save(self, link: LinkSettings) -> None:
        try:
            self.config.set_account("link", link._asdict())
        except OSError as exc:
            log.warning("Could not save config.json: %s", error_text(exc))

    def _show(self, text: str, ok: bool = True) -> None:
        self.state = text
        self.events.state(text, ok)

    def _start_hub(self, link: LinkSettings) -> None:
        # The web server costs 8 MB of RAM and most people never use it, so
        # both sides of the link are only loaded when they are needed.
        from core.link_hub import Hub, HubServer

        post, events = self.post, self.events
        hub = Hub(
            link.hub_token, lambda: post(events.workers_changed),
            lambda name, png, error: post(lambda: events.picture(name, png, error)))
        try:
            self.server = HubServer(hub, link.port)
        except OSError:
            self._show(
                f"Port {link.port} is in use. Another Master Hub may be running, or "
                "choose another port", False)
            return
        self.hub = hub
        self._show(
            f"Listening on {LINK_HOST}:{link.port}. See the Master Panel tab")

    def _start_worker(self, link: LinkSettings) -> None:
        from core.link_worker import WorkerLink

        post, events = self.post, self.events
        self.worker = WorkerLink(
            link.port, link.worker_token,
            lambda command: post(lambda: events.command(command)),
            lambda text: post(lambda: self._show(text, text != WRONG_TOKEN)))
        self.worker.start()
        self._show("Connecting...")
