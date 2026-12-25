"""Starting Roblox, the macro and Remote Desktop."""

from __future__ import annotations

import os
import tkinter as tk
from collections.abc import Callable
from functools import partial
from tkinter import filedialog

from core.helpers import shorten
from core.launchers import (
    LAUNCHERS, launch_macro, launcher_path, open_rdp_file)
from core.processes import check_duplicate_macro
from core.system import launch_program
from ui.canvas_bg import Backdrop
from ui.pages.base import Page
from ui.pages.optimizations import macro_fps_note
from ui.theme import AMBER, FONT_BOLD, GREEN, MARGIN, TEXT_DIM, px
from ui.widgets import RoundButton, card, label, update_label, update_text


class Launchers(Page):
    NAME = "Launchers"

    def build(self, view: Backdrop) -> None:
        self.dots: dict[str, tk.Label] = {}
        self.paths: dict[str, tk.StringVar] = {}
        self.note = tk.StringVar(self)
        starts: dict[str, tuple[str, Callable[[str], str]]] = {
            "roblox_exe": ("Launch Roblox", launch_program),
            "macro_exe": ("Launch Revolution", launch_macro),
            "rdp_file": ("Open RDP", open_rdp_file),
        }
        extras: dict[str, tuple[str, Callable[[], object]]] = {
            "macro_exe": ("Check Duplicates", self.check_duplicates),
            "rdp_file": ("Setup Guide", self.app.open_guide),
        }
        for key, (text, start) in starts.items():
            box = card(view)
            top = tk.Frame(box, bg=box["bg"])
            top.pack(fill="x")
            dot = self.dots[key] = label(top, "\u25CF", AMBER)
            dot.pack(side="left", padx=(0, px(6)))
            label(top, LAUNCHERS[key][0], font=FONT_BOLD).pack(side="left")
            self.paths[key] = tk.StringVar(self)
            label(box, self.paths[key], TEXT_DIM).pack(
                anchor="w", pady=(px(2), px(8)))
            if key == "macro_exe":
                label(box, self.note, TEXT_DIM).pack(anchor="w", pady=(0, px(8)))
            row = tk.Frame(box, bg=box["bg"])
            row.pack(fill="x")
            change = partial(self.change_path, key)
            launch = RoundButton(row, text, partial(self.launch, key, text, start))
            launch.bind("<Button-3>", partial(self._on_right_click, key))
            launch.pack(side="left")
            RoundButton(row, "Change Path", change).pack(side="left", padx=px(8))
            if key in extras:
                RoundButton(row, *extras[key]).pack(side="left")
        label(
            view, "The first click picks the file, the next one launches it. "
            "Right-click a launch button to pick another file.", TEXT_DIM,
        ).pack(anchor="w", padx=px(MARGIN), pady=(0, px(8)))
        self.numbers_changed()

    def numbers_changed(self) -> None:
        cap = self.engine.config.number("low_fps_cap")
        self.note.set(f"Using Low-FPS Mode? {macro_fps_note(cap)}")

    def show_paths(self) -> dict[str, bool]:
        """Check the three files. Returns which ones are ready."""
        ready = {}
        for key, dot in self.dots.items():
            saved = self.engine.config.file_path(key)
            found = launcher_path(key, saved)
            ready[key] = bool(found)
            update_label(dot, fg=GREEN if found else AMBER)
            if found:
                text = shorten(found)
            else:
                text = f"File missing: {shorten(saved)}" if saved else "Not set yet"
            update_text(self.paths[key], text)
        return ready

    def launch(self, key: str, name: str, start: Callable[[str], str]) -> None:
        path = launcher_path(key, self.engine.config.file_path(key))
        self.engine.run(name, lambda: start(path) if path else self.choose(key))

    def change_path(self, key: str) -> None:
        self.engine.run("Change Path", lambda: self.choose(key))

    def _on_right_click(self, key: str, _event: object) -> None:
        self.change_path(key)

    def choose(self, key: str) -> str:
        """Let the user pick a file and remember it in config.json."""
        name, title, filetypes = LAUNCHERS[key]
        folder = os.path.dirname(self.engine.config.file_path(key))
        path = filedialog.askopenfilename(
            parent=self, title=title, filetypes=filetypes,
            initialdir=folder if os.path.isdir(folder) else None)
        if not path:
            return "No file selected"
        path = os.path.normpath(path)
        self.engine.save(key, path)
        self.app.facts_changed()
        return f"{name} set to {os.path.basename(path)}. Click again to launch"

    def check_duplicates(self) -> None:
        self.engine.run(
            "Check Duplicates", lambda: check_duplicate_macro(self.engine.macro_exe))
