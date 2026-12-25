"""The Mini HUD: a small see-through window that stays on top."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from typing import Any

from core.helpers import MB, size_text, uptime_text
from core.telemetry import Sample
from ui.native import is_shown, main_screen, make_overlay
from ui.theme import BORDER, CARD, FONT, FONT_BOLD, GLOW, TEXT_DIM, px
from ui.widgets import Command, GlowBar, RoundButton, label, update_label

HUD_NOTE = (
    "Keep the Mini HUD off the Roblox window: it would block the macro's view and "
    "clicks")


class MiniHud(tk.Toplevel):
    """Shows the live numbers. Drag it anywhere; it remembers its place."""

    ALPHA = 0.88

    def __init__(
        self, master: tk.Misc, position: tuple[int, int] | None, on_trim: Command,
        on_open: Command, on_moved: Callable[[int, int], None],
    ) -> None:
        super().__init__(master, bg=CARD)
        self.withdraw()
        self.on_moved = on_moved
        try:
            self._build(on_trim, on_open)
            self._reveal(position)
        except Exception:
            self.destroy()  # never leave half a window behind
            raise

    def _build(self, on_trim: Command, on_open: Command) -> None:
        self.grip = (0, 0)
        self.overrideredirect(True)
        body = tk.Frame(
            self, bg=CARD, padx=px(12), pady=px(9), highlightthickness=1,
            highlightbackground=BORDER)
        body.pack(fill="both", expand=True)

        top = tk.Frame(body, bg=CARD)
        top.pack(fill="x")
        label(top, "AFKTrim", GLOW, FONT_BOLD).pack(side="left")
        RoundButton(top, "Open", on_open, small=True).pack(side="right")
        RoundButton(top, "Trim", on_trim, small=True).pack(
            side="right", padx=px(6))

        grid = tk.Frame(body, bg=CARD)
        grid.pack(fill="x", pady=(px(6), 0))
        grid.grid_columnconfigure(1, weight=1, minsize=px(84))
        self.values: dict[str, tk.Label] = {}
        self.bars: dict[str, GlowBar] = {}
        for row, name in enumerate(("CPU", "RAM", "Roblox")):
            label(grid, name, TEXT_DIM).grid(row=row, column=0, sticky="w")
            bar = self.bars[name] = GlowBar(grid)
            bar.grid(row=row, column=1, sticky="ew", padx=px(8))
            value = self.values[name] = label(grid, "-", width=8)
            value.config(anchor="e")
            value.grid(row=row, column=2, sticky="e")
        self.session = label(body, "Waiting for numbers", TEXT_DIM, FONT)
        self.session.pack(anchor="w", pady=(px(4), 0))

        for widget in (body, top, grid, *body.winfo_children(),
                       *top.winfo_children(), *grid.winfo_children()):
            if not isinstance(widget, RoundButton):
                widget.bind("<ButtonPress-1>", self._grab)
                widget.bind("<B1-Motion>", self._drag)
                widget.bind("<ButtonRelease-1>", self._drop)

    def _reveal(self, position: tuple[int, int] | None) -> None:
        self.update_idletasks()
        self._place(*(position or (self.winfo_screenwidth(), px(40))))
        self.deiconify()
        self.update_idletasks()
        settings: Any = self
        for name, setting in (("-topmost", True), ("-alpha", self.ALPHA)):
            try:
                settings.attributes(name, setting)
            except tk.TclError:
                pass  # not available on this system
        make_overlay(self)
        self.lift()

    def is_visible(self) -> bool:
        """Is it really on the main screen, where it can be seen and clicked?"""
        left, top, right, bottom = main_screen(self)
        return (
            is_shown(self)
            and left <= self.winfo_rootx() < right and top <= self.winfo_rooty() < bottom)

    def _place(self, x: int, y: int) -> None:
        """Move there, but always completely onto the main screen.

        A saved place can be off screen later, for example without the second
        monitor or in a smaller RDP session.
        """
        left, top, right, bottom = main_screen(self)
        x = max(left, min(x, right - self.winfo_reqwidth() - px(8)))
        y = max(top, min(y, bottom - self.winfo_reqheight() - px(8)))
        self.geometry(f"+{x}+{y}")

    def _grab(self, event: tk.Event[tk.Misc]) -> None:
        self.grip = (event.x_root - self.winfo_x(), event.y_root - self.winfo_y())

    def _drag(self, event: tk.Event[tk.Misc]) -> None:
        self.geometry(
            f"+{event.x_root - self.grip[0]}+{event.y_root - self.grip[1]}")

    def _drop(self, _event: tk.Event[tk.Misc]) -> None:
        self._place(self.winfo_x(), self.winfo_y())
        self.update_idletasks()
        self.on_moved(self.winfo_x(), self.winfo_y())

    def show(self, sample: Sample) -> None:
        cpu = "-" if sample.cpu is None else f"{sample.cpu:.0f}%"
        update_label(self.values["CPU"], text=cpu)
        update_label(self.values["RAM"], text=f"{sample.ram_percent:.0f}%")
        update_label(self.values["Roblox"], text=(
            size_text(sample.roblox_ram / MB) if sample.roblox else "-"))
        self.bars["CPU"].show((sample.cpu or 0) / 100)
        self.bars["RAM"].show(sample.ram_percent / 100)
        self.bars["Roblox"].show(
            sample.roblox_ram / sample.ram_total if sample.ram_total else 0)
        if sample.roblox_uptime is None:
            text = "Roblox not running"
        else:
            text = f"In game for {uptime_text(sample.roblox_uptime)}"
        update_label(self.session, text=text)
