"""The first tab: live numbers, presets and the most used buttons."""

from __future__ import annotations

import tkinter as tk
from functools import partial
from typing import NamedTuple

from core import APP_NAME
from core.engine import PRESETS
from core.helpers import (
    MB, count_text, cut_text, pid_text, size_text, uptime_text)
from core.processes import Snapshot, macro_text
from core.roblox_config import Status
from core.system import is_packaged
from core.telemetry import INSTALL_HINT, Sample
from core.winapi import PRIORITY_NAMES, in_other_session
from ui.canvas_bg import Backdrop
from ui.pages.base import Page
from ui.theme import (
    AMBER, FONT, FONT_BIG, FONT_BOLD, FONT_TITLE, FONT_VALUE, GAP, MARGIN, TEXT,
    TEXT_DIM, px)
from ui.widgets import (
    Card, GlowBar, RoundButton, Sparkline, label, update_label)


class Gauge(NamedTuple):
    value: tk.Label
    note: tk.Label
    bar: GlowBar
    line: Sparkline


class Dashboard(Page):
    NAME = "Dashboard"
    COLUMNS = 12

    def build(self, view: Backdrop) -> None:
        # Everything sits straight on the backdrop, so the stars show between
        # the cards. Columns 0 and 13 are the page margins.
        for column in range(1, self.COLUMNS + 1):
            view.grid_columnconfigure(
                column, weight=1, uniform="grid", minsize=px(66))
        for column in (0, self.COLUMNS + 1):
            view.grid_columnconfigure(column, minsize=px(MARGIN - GAP / 2))
        view.grid_rowconfigure(0, minsize=px(58))
        view.create_text(
            px(MARGIN), px(18), text=APP_NAME, anchor="w", font=FONT_TITLE, fill=TEXT)
        self.view = view
        self.subtitle = view.create_text(
            px(MARGIN), px(41), anchor="w", font=FONT, fill=TEXT_DIM)
        RoundButton(view, "Mini HUD", self.app.open_hud).grid(
            row=0, column=1, columnspan=self.COLUMNS, sticky="e", padx=px(GAP / 2))

        self.gauges = {
            name: self._gauge(index * 3, title) for index, (name, title) in enumerate((
                ("cpu", "CPU"), ("ram", "System RAM"),
                ("roblox_cpu", "Roblox CPU"), ("roblox_ram", "Roblox RAM")))}
        self.stats: dict[str, tk.Label] = {}
        for index, name in enumerate(
            ("Roblox", "CPU priority", "Revolution", "RAM trims")
        ):
            body = self._cell(2, index * 3, 3).body
            label(body, name, TEXT_DIM).pack(anchor="w")
            value = label(body, "-", font=FONT_VALUE, wraplength=px(160))
            value.pack(anchor="w", pady=(px(3), 0))
            self.stats[name] = value

        self.presets: dict[str, Card] = {}
        self.preset_texts: dict[str, tk.Label] = {}
        self.preset_tags: dict[str, tk.Label] = {}
        for index, (key, (name, about)) in enumerate(PRESETS.items()):
            panel = self.presets[key] = self._cell(3, index * 4, 4)
            label(panel.body, name, font=FONT_BOLD).pack(anchor="w")
            # width=1: the card decides how wide the text is, not the other way
            # round, so all cards stay equally wide.
            text = label(panel.body, about, TEXT_DIM, wraplength=px(180), width=1)
            text.pack(fill="x", pady=(px(3), 0))
            self.preset_texts[key] = text
            tag = self.preset_tags[key] = label(panel.body, "", AMBER, FONT_BOLD)
            tag.place(relx=1, y=0, anchor="ne")
            panel.body.bind("<Configure>", partial(self._wrap, text))
            panel.on_click(partial(self.engine.apply_preset, key))

        for index, (caption, command) in enumerate((
            ("Trim RAM Now", self.engine.trim_now), ("Refresh", self.engine.refresh),
        )):
            RoundButton(view, caption, command).grid(
                row=4, column=1 + 2 * index, columnspan=2, sticky="ew",
                padx=px(GAP / 2), pady=(px(4), px(GAP)))
        self.show_time(0)

    def _cell(self, row: int, column: int, span: int) -> Card:
        panel = Card(self.view)
        panel.grid(
            row=row, column=column + 1, columnspan=span, sticky="nsew",
            padx=px(GAP / 2), pady=(0, px(GAP)))
        return panel

    @staticmethod
    def _wrap(text: tk.Label, event: tk.Event[tk.Misc]) -> None:
        text.config(wraplength=event.width)

    def _gauge(self, column: int, title: str) -> Gauge:
        body = self._cell(1, column, 3).body
        top = tk.Frame(body, bg=body["bg"])
        top.pack(fill="x")
        label(top, title, TEXT_DIM).pack(side="left")
        note = label(top, "", TEXT_DIM)
        note.pack(side="right")
        value = label(body, "-", font=FONT_BIG)
        value.pack(anchor="w")
        bar = GlowBar(body)
        bar.pack(fill="x", pady=(px(2), px(4)))
        line = Sparkline(body)
        line.pack(fill="x")
        return Gauge(value, note, bar, line)

    def _show_gauge(self, name: str, percent: float, text: str, note: str) -> None:
        gauge = self.gauges[name]
        update_label(gauge.value, text=text)
        update_label(gauge.note, text=note)
        gauge.bar.show(percent / 100)
        gauge.line.add(percent)

    def show_sample(self, sample: Sample) -> None:
        hint = INSTALL_HINT if sample.cpu is None and not is_packaged() else ""
        self._show_gauge(
            "cpu", sample.cpu or 0,
            "-" if sample.cpu is None else f"{sample.cpu:.0f}%", hint)
        self._show_gauge(
            "ram", sample.ram_percent, f"{sample.ram_percent:.0f}%",
            f"{sample.ram_used / MB / 1024:.1f} / {sample.ram_total / MB / 1024:.1f} GB")
        running, count = bool(sample.roblox), len(sample.roblox)
        counted = count_text(count, "process", "processes") if running else hint
        if sample.denied:
            counted = f"{pid_text(sample.denied)} denied"
        self._show_gauge(
            "roblox_cpu", sample.roblox_cpu,
            f"{sample.roblox_cpu:.0f}%" if running else "-",
            counted)
        share = 100 * sample.roblox_ram / sample.ram_total if sample.ram_total else 0
        self._show_gauge(
            "roblox_ram", share, size_text(sample.roblox_ram / MB) if running else "-",
            f"{share:.0f}% of RAM" if running else hint)
        self.show_time(sample.app_uptime, sample.roblox_uptime)

    def show_time(self, app: float, roblox: float | None = None) -> None:
        text = f"Running for {uptime_text(app)}"
        if roblox is not None:
            text += f"   \u2022   Roblox open for {uptime_text(roblox)}"
        self.view.itemconfig(self.subtitle, text=text)

    def show_preset(self, key: str) -> None:
        for name, panel in self.presets.items():
            panel.select(name == key)

    def show_preset_status(self, key: str, status: Status | None) -> None:
        """Mark the active preset as Partial or Failed, and say why."""
        for name, (_title, about) in PRESETS.items():
            shown = status if name == key else None
            update_label(self.preset_tags[name], text=shown.label if shown else "")
            update_label(
                self.preset_texts[name], fg=AMBER if shown else TEXT_DIM,
                text=cut_text(shown.detail, 170) if shown else about)

    def show_snapshot(self, snapshot: Snapshot | None) -> None:
        roblox = priority = macro = "-"
        if snapshot is not None:
            roblox = pid_text(snapshot.pids) if snapshot.pids else "Not running"
            if snapshot.readable:
                priority = ", ".join(sorted(
                    {PRIORITY_NAMES.get(value, "Unknown")
                     for _ram, value in snapshot.readable.values()}))
            elif snapshot.pids:
                other = in_other_session(snapshot.pids[0])
                priority = "Other session" if other else "Access denied"
            if snapshot.readable and snapshot.denied:
                priority += f" ({pid_text(snapshot.denied)} denied)"
            macro = macro_text(snapshot)
        trims, peak = self.engine.trim_count, self.engine.peak_freed
        freed = f"{trims}, best {size_text(peak)}" if trims else "None yet"
        for name, text in zip(self.stats, (roblox, priority, macro, freed)):
            update_label(
                self.stats[name], text=text, fg=AMBER if "!" in text or "denied" in text else TEXT)
