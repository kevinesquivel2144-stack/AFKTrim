"""The Master Panel: every linked Windows session in one place."""

from __future__ import annotations

import base64
import time
import tkinter as tk
from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING

from core.helpers import count_text, pid_text, size_text, uptime_text
from core.link import LINK_COMMANDS, STALE_S
from ui.canvas_bg import Backdrop
from ui.native import use_dark_title_bar
from ui.pages.base import Page
from ui.theme import AMBER, BG, FONT_BOLD, GAP, GREEN, MARGIN, TEXT_DIM, px
from ui.widgets import Card, RoundButton, button_row, label, update_label

if TYPE_CHECKING:  # the hub is only loaded when it is used
    from core.link_hub import LinkedWorker

DOT = "   \u2022   "


class WorkerCard:
    """One Worker."""

    def __init__(self, parent: tk.Misc, send: Callable[[str], None]) -> None:
        self.panel = Card(parent)
        self.panel.pack(fill="x", padx=px(MARGIN), pady=(0, px(GAP)))
        body = self.panel.body
        top = tk.Frame(body, bg=body["bg"])
        top.pack(fill="x")
        self.dot = label(top, "\u25CF", GREEN)
        self.dot.pack(side="left", padx=(0, px(6)))
        self.name = label(top, font=FONT_BOLD)
        self.name.pack(side="left")
        self.state = label(top, color=TEXT_DIM)
        self.state.pack(side="right")
        self.roblox = label(body, color=TEXT_DIM)
        self.roblox.pack(anchor="w", pady=(px(4), 0))
        self.other = label(body, color=TEXT_DIM)
        self.other.pack(anchor="w", pady=(px(2), px(8)))
        row = button_row(body, (
            (text, partial(send, command)) for command, text in LINK_COMMANDS.items()))
        row.pack(fill="x")
        self.note = label(row, color=TEXT_DIM)
        self.note.pack(side="left", padx=(px(6), 0))

    def show(self, worker: LinkedWorker, now: float) -> None:
        info, age = worker.info, now - worker.seen
        stale = age > STALE_S
        update_label(self.dot, fg=AMBER if stale else GREEN)
        update_label(self.name, text=worker.label)
        ago = uptime_text(age) if age >= 60 else f"{age:.0f}s"
        update_label(
            self.state, text=f"Stale \u2022 last seen {ago} ago" if stale else "Online")
        pids = info["pids"]
        roblox = "Roblox not running"
        if pids:
            roblox = DOT.join((
                f"Roblox {pid_text(pids)}", size_text(info["ram_mb"]),
                info["priority"] or "Priority unknown", f"EcoQoS {info['eco'] or '-'}"))
        update_label(self.roblox, text=roblox)
        update_label(self.other, text=DOT.join((
            f"Revolution {info['revolution'].lower() or 'unknown'}",
            count_text(int(info["trims"]), "trim", "trims"),
            f"Peak freed {size_text(info['peak_mb'])}",
            f"Preset {info['preset'] or '-'}")))
        update_label(self.note, text=worker.note)


class MasterPanel(Page):
    NAME = "Master Panel"
    REFRESH_MS = 4_000

    def build(self, view: Backdrop) -> None:
        self.workers: dict[str, WorkerCard] = {}
        self.viewers: dict[str, tk.Toplevel] = {}  # Worker name -> its screenshot
        self.empty = Card(view)
        body = self.empty.body
        label(body, "No Workers yet", font=FONT_BOLD).pack(anchor="w")
        label(
            body, "Open this app in another Windows session, choose Settings > Link "
            "Mode > Worker,\npaste the link token there and click Save. It shows up "
            "here within a few seconds.", TEXT_DIM,
        ).pack(anchor="w", pady=(px(2), px(8)))
        RoundButton(body, "Copy Link Token", self.app.copy_token).pack(anchor="w")
        self.empty.pack(fill="x", padx=px(MARGIN), pady=(0, px(GAP)))

    def refresh(self) -> None:
        hub = self.app.link.hub
        if hub is None or not self.app.is_showing(self):
            return
        now, workers = time.monotonic(), hub.view()
        for worker in workers:
            if worker.id not in self.workers:
                self.workers[worker.id] = WorkerCard(
                    self.backdrop, partial(self.send, worker.id))
            self.workers[worker.id].show(worker, now)
        if workers:
            self.empty.pack_forget()
        elif not self.empty.winfo_manager():
            self.empty.pack(fill="x", padx=px(MARGIN), pady=(0, px(GAP)))

    def clear(self) -> None:
        for shown in self.workers.values():
            shown.panel.destroy()
        self.workers.clear()

    def send(self, worker: str, command: str) -> None:
        hub = self.app.link.hub
        if hub is None:
            return
        try:
            hub.queue(worker, command)
        except ValueError as exc:
            self.engine.report(f"Master Panel: {exc}", False)
        self.refresh()

    def show_picture(self, name: str, png: bytes, error: str) -> None:
        """Show a screenshot that a Worker sent, one window per Worker."""
        if error:
            self.engine.report(f"Screenshot from {name} failed: {error}", False)
            return
        old = self.viewers.pop(name, None)
        if old is not None and old.winfo_exists():
            old.destroy()
        viewer = self.viewers[name] = tk.Toplevel(self.app, bg=BG)
        viewer.title(f"{name} at {time.strftime('%H:%M:%S')}")
        viewer.resizable(False, False)
        viewer.transient(self.app)
        viewer.bind("<Escape>", lambda _e: viewer.destroy())
        image = tk.PhotoImage(master=viewer, data=base64.b64encode(png))
        picture = tk.Label(viewer, image=image, bd=0, bg=BG)
        picture.pack(padx=px(12), pady=px(12))
        # Tk drops an image that nothing refers to, so the window keeps it.
        viewer.bind("<Destroy>", lambda _e, kept=image: None)  # type: ignore[misc]
        RoundButton(viewer, "Close", viewer.destroy).pack(
            anchor="e", padx=px(12), pady=(0, px(12)))
        use_dark_title_bar(viewer)
        self.engine.report(f"Screenshot received from {name}")
