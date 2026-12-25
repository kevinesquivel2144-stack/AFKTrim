"""Every switch, grouped by what it saves."""

from __future__ import annotations

import tkinter as tk

from core.helpers import count_text
from ui.canvas_bg import Backdrop
from ui.pages.base import Page
from ui.theme import px
from ui.widgets import RoundButton, heading, setting


def macro_fps_note(cap: int) -> str:
    # Revolution applies its own FPS cap (60 by default) when Roblox opens.
    return (
        f"Set Roblox FPS to {cap} in Revolution too (Settings > Macro > Capture), "
        "or it may undo the cap")


class Optimizations(Page):
    NAME = "Optimizations"

    def build(self, view: Backdrop) -> None:
        self.auto_trim_text = tk.StringVar(self)
        self.launch_trim_text = tk.StringVar(self)
        self.cores_text = tk.StringVar(self)
        self.low_fps_text = tk.StringVar(self)
        self.graphics_text = tk.StringVar(self)

        def auto_trim(parent: tk.Misc) -> tk.Frame:
            frame = tk.Frame(parent, bg=parent["bg"])
            RoundButton(frame, "Trim Now", self.engine.trim_now).pack(
                side="left", padx=(0, px(14)))
            self.switch("auto_trim")(frame).pack(side="left")
            return frame

        heading(view, "CPU and heat")
        setting(
            view, "CPU Saver",
            "Other apps get the CPU before Roblox \u2022 re-applies when Roblox "
            "restarts", self.switch("cpu_saver"),
            self.badge("cpu_saver"))
        setting(
            view, "Revolution CPU Saver",
            "The same for the macro \u2022 turn it off if the macro reacts late",
            self.switch("macro_saver"), self.badge("macro_saver"))
        setting(
            view, "CPU Core Limit", self.cores_text, self.switch("core_limit"),
            self.badge("core_limit"))
        setting(
            view, "EcoQoS (Efficiency Mode)",
            "Runs Roblox cooler and quieter \u2022 can lower its FPS \u2022 works "
            "best on Windows 11", self.switch("eco_qos"), self.badge("eco_qos"))
        heading(view, "RAM")
        setting(view, "Smart Auto-Trim", self.auto_trim_text, auto_trim)
        setting(
            view, "RAM Trim on Launch", self.launch_trim_text,
            self.switch("trim_on_launch"))
        setting(
            view, "Trim on Focus Loss",
            "Trims Roblox after you switch away from it \u2022 checked every 10 s",
            self.switch("trim_on_focus"))
        setting(
            view, "Trim Revolution RAM",
            "Trim Now and Smart Auto-Trim include the macro \u2022 may delay it "
            "for a moment", self.switch("trim_rev_ram"))
        heading(view, "Roblox settings")
        setting(
            view, "Low-FPS Mode", self.low_fps_text, self.switch("low_fps"),
            self.badge("low_fps"))
        setting(
            view, "Low Graphics", self.graphics_text, self.switch("graphics"),
            self.badge("graphics"))
        heading(view, "Staying connected")
        setting(
            view, "Auto-Rejoin (Beta)",
            "Reopens the game after a kick, disconnect or crash \u2022 one Roblox "
            "per Windows session\nTurn it off before you close Roblox yourself, or "
            "it opens again", self.switch("auto_rejoin"), self.badge("auto_rejoin"))
        self.numbers_changed()

    def numbers_changed(self) -> None:
        number = self.engine.config.number
        cap = number("low_fps_cap")
        threads = count_text(number("roblox_cpus"), "CPU thread", "CPU threads")
        self.auto_trim_text.set(
            f"Only trims when RAM > {number('auto_trim_threshold_mb')} MB "
            "\u2022 every 3 min")
        self.launch_trim_text.set(
            "One trim after the loading spike \u2022 "
            f"{number('launch_trim_delay_s')} s after each Roblox starts")
        self.cores_text.set(
            f"Roblox may use {threads} \u2022 can lower "
            "its FPS and slow down loading \u2022 change the number in Settings")
        self.low_fps_text.set(
            f"{cap} FPS cap and low-detail FastFlags \u2022 needs Roblox closed\n"
            + macro_fps_note(cap))
        self.graphics_text.set(
            f"Sets Roblox graphics to Manual, level {number('graphics_level')} "
            "\u2022 needs Roblox closed")
