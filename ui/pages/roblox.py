"""Roblox's own settings: launchers, FPS cap, FastFlags and backups."""

from __future__ import annotations

import os
import tkinter as tk
from tkinter import filedialog, messagebox

from core.helpers import count_text, error_text, shorten
from core.roblox_config import (
    ALLOWLIST, Flag, check_flags, current_settings, custom_flags,
    detect_installs, flags_json, read_flags_file)
from ui.canvas_bg import Backdrop
from ui.pages.base import Page
from ui.theme import AMBER, FONT_BOLD, FONT_CODE, GREEN, TEXT, TEXT_DIM, px
from ui.widgets import (
    ChoiceButton, Field, button_row, card, heading, label, setting, title_row,
    update_label, update_text)


class FlagRow:
    """One FastFlag: its name, what it does, and a control for its value."""

    def __init__(self, parent: tk.Frame, row: int, name: str, flag: Flag) -> None:
        self.name = name
        label(parent, name, TEXT, FONT_CODE).grid(row=row, column=0, sticky="w")
        label(parent, flag.about, TEXT_DIM).grid(
            row=row, column=1, sticky="w", padx=px(14))
        self.hint = "May confuse the macro" if flag.looks else ""
        self.note = label(parent, self.hint, AMBER)
        self.note.grid(row=row, column=2, sticky="w")
        self.control: Field | ChoiceButton
        if isinstance(flag.values, range):
            self.control = Field(parent, 9, lambda: None, "right", small=True)
            self.control.entry.bind("<Key>", lambda _e: self.complain(""), add="+")
        else:
            values = ("True", "False") if flag.values is None else tuple(
                map(str, flag.values))
            self.control = ChoiceButton(
                parent, {"": "Not set", **{value: value for value in values}})
        self.control.grid(row=row, column=3, sticky="ew", pady=px(3))

    def get(self) -> str:
        if isinstance(self.control, Field):
            return self.control.get().strip()
        return self.control.value

    def show(self, value: str) -> None:
        self.complain("")
        self.control.show(value)

    def complain(self, error: str) -> None:
        """Show what is wrong right beside the value, or clear that with ''."""
        update_label(self.note, text=error[:1].upper() + error[1:] or self.hint)
        if isinstance(self.control, Field):
            self.control.complain(error)


class RobloxPage(Page):
    NAME = "Roblox"

    def build(self, view: Backdrop) -> None:
        box = card(view)
        label(box, "Launchers found", font=FONT_BOLD).pack(anchor="w")
        self.installs = tk.Frame(box, bg=box["bg"])
        self.installs.pack(fill="x", pady=(px(4), 0))
        self.shown_installs: object = None

        heading(view, "FPS and graphics")
        self.current = tk.StringVar(self)
        setting(
            view, "FPS cap", self.current, self.number("low_fps_cap", "FPS"),
            self.badge("low_fps"))
        setting(
            view, "Graphics level",
            "1 is the lowest \u2022 used by the Low Graphics switch",
            self.number("graphics_level"), self.badge("graphics"))

        heading(view, "FastFlags")
        box = card(view)
        top = tk.Frame(box, bg=box["bg"])
        top.pack(fill="x")
        self.switch("custom_flags")(top).pack(side="right")
        title_row(top, "Custom FastFlags", self.badge("custom_flags")).pack(fill="x")
        label(
            top, "Only flags from Roblox's own allowlist \u2022 Roblox ignores all "
            "others \u2022 needs Roblox closed", TEXT_DIM).pack(
                anchor="w", pady=(px(2), 0))
        grid = tk.Frame(box, bg=box["bg"])
        grid.pack(fill="x", pady=px(8))
        grid.grid_columnconfigure(2, weight=1)
        editable = {name: flag for name, flag in ALLOWLIST.items() if flag.editable}
        self.flags = {
            name: FlagRow(grid, row, name, flag)
            for row, (name, flag) in enumerate(editable.items())}
        button_row(box, (
            ("Save Flags", self.save_flags), ("Import .json", self.import_flags),
            ("Copy as JSON", self.copy_flags), ("Clear", self.clear_flags),
        )).pack(anchor="w")
        self._show_flags(custom_flags(self.engine.config))

        heading(view, "Backups")
        box = card(view)
        label(box, "Roblox settings backups", font=FONT_BOLD).pack(anchor="w")
        self.backup_text = tk.StringVar(self)
        label(box, self.backup_text, TEXT_DIM).pack(anchor="w", pady=(px(2), px(8)))
        button_row(box, (
            ("Back Up Now", self.back_up), ("Restore Backup", self.restore),
            ("Open Folder", self.open_folder),
        )).pack(anchor="w")

    def refresh(self) -> None:
        try:
            installs = detect_installs()
            update_text(
                self.current,
                current_settings(self.engine.config)
                + " \u2022 used by Low-FPS Mode")
            backups = self.engine.backups.list()
        except OSError as exc:
            update_text(self.current, f"Could not read it: {error_text(exc)}")
            return
        if installs != self.shown_installs:
            self.shown_installs = installs
            for old in self.installs.winfo_children():
                old.destroy()
            for row, install in enumerate(installs):
                note = "opens Roblox links" if install.active else ""
                for column, (text, color) in enumerate((
                    ("\u25CF", GREEN if install.active else TEXT_DIM),
                    (install.name, TEXT), (shorten(str(install.folder)), TEXT_DIM),
                    (note, TEXT_DIM),
                )):
                    label(self.installs, text, color).grid(
                        row=row, column=column, sticky="w", padx=(0, px(10)))
            if not installs:
                label(
                    self.installs, "None yet. Install Roblox on this Windows account "
                    "first", AMBER).pack(anchor="w")
        kept = count_text(len(backups), "backup", "backups")
        newest = f" \u2022 newest: {backups[0].stem[16:31]}" if backups else ""
        update_text(
            self.backup_text,
            f"One is made before each change to Roblox's files \u2022 {kept}{newest}")

    # -- FastFlags ---------------------------------------------------------
    def _show_flags(self, flags: dict[str, str]) -> None:
        for name, row in self.flags.items():
            row.show(flags.get(name, ""))

    def _typed_flags(self) -> dict[str, str] | None:
        """The flags on screen, or None after reporting what is wrong."""
        check = check_flags({
            name: row.get() for name, row in self.flags.items() if row.get()})
        for name, row in self.flags.items():
            row.complain(check.rejected.get(name, ""))
        for name, reason in check.rejected.items():
            self.engine.report(f"{name}: {reason}", False)
        return None if check.rejected else check.accepted

    def save_flags(self) -> None:
        flags = self._typed_flags()
        if flags is not None:
            self.engine.save_custom_flags(flags)

    def clear_flags(self) -> None:
        self._show_flags({})
        self.engine.report("Cleared. Click Save Flags to keep it that way")

    def copy_flags(self) -> None:
        flags = self._typed_flags()
        if flags is not None:
            self.clipboard_clear()
            self.clipboard_append(flags_json(flags))
            self.engine.report(
                f"Copied {count_text(len(flags), 'FastFlag', 'FastFlags')} as JSON")

    def import_flags(self) -> None:
        path = filedialog.askopenfilename(
            parent=self, title="Select a FastFlag list",
            filetypes=[("FastFlag lists", "*.json")])
        if not path:
            return
        try:
            check = read_flags_file(self.app.as_path(path))
        except (OSError, ValueError) as exc:
            self.engine.report(f"Import failed: {error_text(exc)}", False)
            return
        self._show_flags(check.accepted)
        message = (
            f"Imported {count_text(len(check.accepted), 'FastFlag', 'FastFlags')}. "
            "Click Save Flags to keep them")
        if check.rejected:
            message += (
                f". Left out {len(check.rejected)} that Roblox would ignore or that "
                "are not allowed here")
        self.engine.report(message, not check.rejected)

    # -- backups -----------------------------------------------------------
    def back_up(self) -> None:
        self.engine.run("Back Up Now", self.engine.back_up)
        self.refresh()

    def restore(self) -> None:
        folder = self.engine.backups.folder
        path = filedialog.askopenfilename(
            parent=self, title="Select a backup",
            initialdir=folder if folder.is_dir() else None,
            filetypes=[("Backups", "roblox-settings-*.zip")])
        if path and messagebox.askyesno(
            "Restore Backup",
            f"Put Roblox's settings files back from {os.path.basename(path)}?\n\n"
            "Low-FPS Mode, Low Graphics and Custom FastFlags are turned off first.",
            default="no", parent=self,
        ):
            self.engine.restore_backup(self.app.as_path(path))
            self.refresh()

    def open_folder(self) -> None:
        self.app.open_folder(self.engine.backups.folder)
