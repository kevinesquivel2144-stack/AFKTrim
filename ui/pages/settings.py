"""Numbers, the link between sessions, appearance, and Restore Everything."""

from __future__ import annotations

import os
import tkinter as tk
from functools import partial
from tkinter import messagebox

from core import APP_NAME, APP_VERSION
from core.helpers import shorten
from core.link import LINK_MODES
from core.system import data_dir
from core.winapi import is_admin
from ui.canvas_bg import Backdrop
from ui.pages.base import Page
from ui.theme import AMBER, FONT_BOLD, MARGIN, TEXT_DIM, px
from ui.widgets import (
    Field, FieldNote, RoundButton, Switch, card, heading, label, setting, update_label,
    update_text)


class Settings(Page):
    NAME = "Settings"

    def build(self, view: Backdrop) -> None:
        config = self.engine.config
        heading(view, "Optimizations")
        setting(
            view, "Auto-Trim threshold",
            "Smart Auto-Trim only trims when Roblox uses more RAM than this",
            self.number("auto_trim_threshold_mb", "MB"))
        setting(
            view, "Launch trim delay",
            "How long RAM Trim on Launch waits after Roblox starts",
            self.number("launch_trim_delay_s", "seconds"))
        setting(
            view, "CPU threads for Roblox",
            f"Used by CPU Core Limit \u2022 this PC has {os.cpu_count() or 1}",
            self.number("roblox_cpus", "threads"))
        setting(
            view, "Auto-Rejoin game",
            "Private server link, roblox:// link or Place ID", self._rejoin)
        setting(
            view, "AFK Power Plan",
            "Power saver while this app is open \u2022 keeps the PC and screen "
            "awake \u2022 your own plan comes back afterwards",
            self.switch("power_plan"), self.badge("power_plan"))
        setting(
            view, "Roblox cache and logs",
            "Deletes temporary files and logs older than a day \u2022 needs Roblox "
            "closed",
            lambda box: RoundButton(box, "Clean Roblox Cache", self.app.clean_cache))

        heading(view, "Windows sessions")
        self._build_link(view)

        heading(view, "This window")
        setting(
            view, "Live dashboard",
            "Live numbers every 2 seconds \u2022 pauses while minimized", self._live)
        setting(
            view, "Starfield",
            "The moving stars \u2022 they pause whenever another window is in front",
            self._stars)
        setting(
            view, "Settings file", shorten(str(config.path)),
            lambda box: RoundButton(box, "Open Folder", partial(
                self.app.open_folder, config.path.parent)))
        setting(
            view, "Logs and backups", shorten(str(data_dir())),
            lambda box: RoundButton(box, "Open Folder", partial(
                self.app.open_folder, data_dir())))
        setting(
            view, "Restore Everything",
            "Turns every switch and the link off, and puts back Roblox's settings, "
            "the power plan\nand normal CPU use",
            lambda box: RoundButton(
                box, "Restore Everything", self.restore_everything))
        rights = "administrator" if is_admin() else "standard user, which is enough"
        label(
            view, f"{APP_NAME} v{APP_VERSION}   \u2022   Running as {rights}", TEXT_DIM,
        ).pack(anchor="w", padx=px(MARGIN), pady=(0, px(8)))

    def _live(self, parent: tk.Misc) -> Switch:
        self.live_switch = Switch(parent, self.app.toggle_live)
        return self.live_switch

    def _stars(self, parent: tk.Misc) -> Switch:
        self.star_switch = Switch(parent, self.app.toggle_starfield)
        return self.star_switch

    def _rejoin(self, parent: tk.Misc) -> tk.Frame:
        frame = tk.Frame(parent, bg=parent["bg"])
        row = tk.Frame(frame, bg=parent["bg"])
        row.pack(anchor="e")
        self.rejoin_field = Field(row, 34, self.save_rejoin)
        self.rejoin_field.show(self.engine.rejoin_link())
        self.rejoin_field.pack(side="left", padx=(0, px(8)))
        RoundButton(row, "Save", self.save_rejoin).pack(side="left")
        self.rejoin_field.note = FieldNote(frame)
        return frame

    def save_rejoin(self) -> None:
        error = self.engine.save_rejoin_link(self.rejoin_field.get())
        if error:
            self.rejoin_field.complain(error)
        else:
            self.rejoin_field.show(self.engine.rejoin_link())

    # -- link --------------------------------------------------------------
    def _build_link(self, view: Backdrop) -> None:
        box = card(view)
        label(box, "Link Mode", font=FONT_BOLD).pack(anchor="w")
        label(
            box, "See and control your other Windows sessions from one window "
            "\u2022 never leaves this PC", TEXT_DIM).pack(anchor="w", pady=(px(2), 0))
        row = tk.Frame(box, bg=box["bg"])
        row.pack(fill="x", pady=(px(8), 0))
        self.link_buttons: dict[str, RoundButton] = {}
        for column, (mode, text) in enumerate(LINK_MODES.items()):
            row.grid_columnconfigure(column, weight=1, uniform="link")
            button = RoundButton(row, text, partial(self.app.set_link_mode, mode))
            button.grid(
                row=0, column=column, sticky="ew", padx=(px(8) if column else 0, 0))
            self.link_buttons[mode] = button
        self.link_text = tk.StringVar(self)
        self.link_label = label(box, self.link_text, TEXT_DIM)
        self.link_label.pack(side="bottom", anchor="w", pady=(px(8), 0))

        # Port and token, hidden in Standalone mode.
        self.link_row = row = tk.Frame(box, bg=box["bg"])
        label(row, "Port", TEXT_DIM).pack(side="left")
        self.port_field = Field(row, 7, self.save_link)
        self.port_field.pack(side="left", padx=(px(8), px(14)))
        label(row, "Link token", TEXT_DIM).pack(side="left")
        self.token_field = Field(row, 36, self.save_link)
        self.token_field.pack(side="left", padx=px(8))
        self.port_field.note = FieldNote(box, "w")
        self.token_field.note = FieldNote(box, "w")
        self.copy_button = RoundButton(row, "Copy", self.app.copy_token)
        RoundButton(row, "Save", self.save_link).pack(side="right")

    def show_link(self) -> None:
        link = self.app.link.settings
        for mode, button in self.link_buttons.items():
            button.select(mode == link.mode)
        master = link.mode == "master"
        self.port_field.show(str(link.port))
        self.token_field.show(
            link.hub_token if master else link.worker_token, locked=master)
        if link.mode == "standalone":
            self.link_row.pack_forget()
        else:
            self.link_row.pack(fill="x", pady=(px(10), 0))
        if master:
            self.copy_button.pack(side="left")
        else:
            self.copy_button.pack_forget()

    def show_link_state(self, text: str, ok: bool) -> None:
        update_text(self.link_text, text)
        update_label(self.link_label, fg=TEXT_DIM if ok else AMBER)

    def save_link(self) -> None:
        try:
            self.app.link.save(self.port_field.get(), self.token_field.get())
        except ValueError as exc:
            field = self.port_field if "port" in str(exc) else self.token_field
            field.complain(str(exc))
            self.engine.report(str(exc), False)
            return
        self.app.show_link()
        self.engine.report(f"Link settings saved. {self.link_text.get()}")

    # -- restore -----------------------------------------------------------
    def restore_everything(self) -> None:
        if messagebox.askyesno(
            "Restore Everything",
            "Turn off every switch, Auto-Rejoin and the link, and put back "
            "Roblox's settings, the power plan and normal CPU use?",
            default="no", parent=self,
        ):
            self.app.set_link_mode("standalone")
            self.engine.restore_everything()
