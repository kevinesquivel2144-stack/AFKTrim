"""What every tab has in common."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from typing import TYPE_CHECKING

from core.scheduler import Repeater
from ui.canvas_bg import Backdrop
from ui.theme import AMBER, BG, TEXT_DIM, px
from ui.widgets import Control, Field, RoundButton, ScrollArea, Switch, label

if TYPE_CHECKING:
    from ui.main_window import MainWindow


class Page(tk.Frame):
    """One tab. Subclasses set NAME and fill the page in build().

    With REFRESH_MS, refresh() runs on a timer, only while the tab is on screen.
    """

    NAME = ""
    REFRESH_MS = 0

    def __init__(self, app: MainWindow, seed: int) -> None:
        super().__init__(app, bg=BG)
        self.app, self.engine = app, app.engine
        self.timer = Repeater(app, self.REFRESH_MS, self.refresh)
        self.build_top()
        self.area = ScrollArea(self, seed)
        self.area.pack(fill="both", expand=True)
        self.build(self.area.inner)

    @property
    def backdrop(self) -> Backdrop:
        return self.area.inner

    def build_top(self) -> None:
        """Content above the part that scrolls."""

    def build(self, view: Backdrop) -> None:
        raise NotImplementedError

    def refresh(self) -> None:
        """Read again what this tab shows."""

    def set_active(self, active: bool) -> None:
        """Called when the tab comes on screen and when it leaves it."""
        if active:
            self.refresh()
            if self.REFRESH_MS:
                self.timer.start()
        else:
            self.timer.stop()

    # -- controls that several tabs use ------------------------------------
    def switch(self, key: str) -> Control:
        """A switch that the engine knows under this key."""
        def make(parent: tk.Misc) -> Switch:
            made = Switch(parent, lambda: self.app.on_switch(key))
            self.app.switches[key] = made
            return made
        return make

    def badge(self, key: str) -> Callable[[tk.Misc], tk.Label]:
        """A label that shows how far a switch really got, such as 'Partial'."""
        def make(parent: tk.Misc) -> tk.Label:
            # width=1: a long reason must never make the window wider.
            made = label(parent, "", TEXT_DIM, width=1)
            self.app.badges.setdefault(key, []).append(made)
            return made
        return make

    def number(self, key: str, unit: str = "") -> Control:
        """A field with a Save button for one of the config's NUMBERS."""
        def make(parent: tk.Misc) -> tk.Frame:
            frame = tk.Frame(parent, bg=parent["bg"])
            field = Field(frame, 6, lambda: save(), "right")
            field.show(str(self.engine.config.number(key)))

            def save() -> None:
                error = self.engine.save_number(key, field.get())
                field.complain(error)
                if not error:
                    self.app.numbers_changed()

            field.note = label(frame, "", AMBER)
            field.note.pack(side="left", padx=(0, px(8)))
            field.pack(side="left")
            if unit:
                label(frame, unit, TEXT_DIM).pack(side="left", padx=(px(8), 0))
            RoundButton(frame, "Save", save).pack(side="left", padx=(px(8), 0))
            self.app.number_fields[key] = field
            return frame
        return make

    def numbers_changed(self) -> None:
        """A saved number changed, so texts that mention it must follow."""
