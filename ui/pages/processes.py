"""Roblox, the macro, and the apps that use the most RAM."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import messagebox

from core.helpers import MB, count_text, error_text, shorten
from core.processes import Process, RunningApp, collect_processes
from core.winapi import (
    BELOW_NORMAL_PRIORITY_CLASS, PRIORITY_NAMES, in_other_session, system_ram)
from ui.canvas_bg import Backdrop
from ui.pages.base import Page
from ui.tables import Action, ProcessTable, Row
from ui.theme import FONT_BOLD, TEXT_DIM, px
from ui.widgets import GlowBar, card, label, update_text


class Processes(Page):
    NAME = "Processes"
    REFRESH_MS = 2_500

    def build_top(self) -> None:
        # Stays in place while the tables below scroll.
        box = card(self)
        top = tk.Frame(box, bg=box["bg"])
        top.pack(fill="x")
        label(top, "System RAM", font=FONT_BOLD).pack(side="left")
        self.ram_text = tk.StringVar(self, "-")
        label(top, self.ram_text, TEXT_DIM).pack(side="right")
        self.ram_bar = GlowBar(box)
        self.ram_bar.pack(fill="x", pady=(px(3), 0))

    def build(self, view: Backdrop) -> None:
        box = card(view)
        label(box, "Roblox and Revolution", font=FONT_BOLD).pack(anchor="w")
        self.tracked = ProcessTable(box, (
            ("Name", 160), ("PID", 58), ("RAM", 76), ("Priority", 96),
        ), (("", "Trim RAM"), ("", "Set Below Normal"), ("Power mode", "EcoQoS"),
            ("", "End Task")), "Not running")
        box = card(view)
        label(box, "Top RAM users", font=FONT_BOLD).pack(anchor="w")
        label(
            box, "Your other open apps, helpers included \u2022 Windows' own "
            "processes are never listed", TEXT_DIM).pack(anchor="w", pady=(px(2), 0))
        self.apps = ProcessTable(box, (
            ("Name", 170), ("PID", 64), ("RAM", 84),
        ), (("", "End Task"),), "Nothing to show")

    def refresh(self) -> None:
        try:
            total, free = system_ram()
            tracked, apps = collect_processes(self.engine.macro_exe)
        except OSError as exc:
            update_text(self.ram_text, f"Not available: {error_text(exc)}")
            return
        update_text(
            self.ram_text,
            f"{(total - free) / MB / 1024:.1f} / {total / MB / 1024:.1f} GB used"
            f"   \u2022   {free / MB:,.0f} MB free")
        self.ram_bar.show((total - free) / total)
        self.tracked.show([self._tracked_row(process) for process in tracked])
        self.apps.show([self._app_row(app) for app in apps])

    def _tracked_row(self, process: Process) -> Row:
        key = (process.pid, process.created)
        name, pid = shorten(process.name, 28), str(process.pid)
        if not process.priority:
            other = in_other_session(process.pid)
            reason = "Other session" if other else "Access denied"
            return Row(key, (name, pid, "-", reason), ())
        engine, eco = self.engine, self.engine.is_eco(process)
        low = process.priority == BELOW_NORMAL_PRIORITY_CLASS
        return Row(key, (
            name, pid, f"{process.ram / MB:,.0f} MB",
            PRIORITY_NAMES.get(process.priority, "Unknown"),
        ), (
            Action("Trim RAM", lambda: self._act(
                "Trim RAM", lambda: engine.trim_process(process))),
            Action("Set Normal" if low else "Set Below Normal", lambda: self._act(
                "Set priority", lambda: engine.flip_priority(process))),
            Action("EcoQoS" if eco else "Normal", lambda: self._act(
                "Power mode", lambda: engine.flip_eco(process)), eco),
            Action("End Task", lambda: self._confirm_end([process])),
        ))

    def _app_row(self, app: RunningApp) -> Row:
        helpers = len(app.members) - 1
        name = shorten(app.main.name, 28) + (f"  +{helpers}" if helpers else "")
        others = [member for member in app.members if member is not app.main]
        return Row(
            (app.main.pid, app.main.created),
            (name, str(app.main.pid), f"{app.private / MB:,.0f} MB"),
            (Action("End Task", lambda: self._confirm_end([app.main, *others])),))

    def _act(self, name: str, action: Callable[[], str]) -> None:
        self.engine.run(name, action)
        # Later, because this may remove the button that was just clicked.
        self.after_idle(self.refresh)

    def _confirm_end(self, processes: list[Process]) -> None:
        main, helpers = processes[0], len(processes) - 1
        extra = f" and its {count_text(helpers, 'helper', 'helpers')}"
        if messagebox.askyesno(
            "End Task",
            f"End {main.name} (PID {main.pid}){extra if helpers else ''}?\n\n"
            "Anything unsaved in it will be lost.",
            icon="warning", default="no", parent=self,
        ):
            self._act("End Task", lambda: self.engine.end_processes(processes))
