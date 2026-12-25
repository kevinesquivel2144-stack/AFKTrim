"""The setup guide: how to run a macro in its own Windows session."""

from __future__ import annotations

import tkinter as tk
import webbrowser
from collections.abc import Callable
from functools import partial

from core.guide import (
    GUIDE_LINKS, GUIDE_NOTE, GUIDE_STEPS, PYTHON_NOTE, GuideStep, python_steps)
from ui.drawing import load_picture
from ui.native import use_dark_title_bar
from ui.theme import BG, BORDER, CARD, FONT_BOLD, TEXT, TEXT_DIM, px
from ui.widgets import RoundButton, TabBar, label


class StepGuide(tk.Frame):
    """A walkthrough that shows one step and its picture at a time.

    Pictures are loaded when their step is first shown, and kept: without a
    reference, Tk would drop them. A step whose picture is missing or damaged
    simply shows its text.
    """

    def __init__(
        self, parent: tk.Misc, steps: list[GuideStep], width: int, height: int,
        note: str, on_done: Callable[[], object],
    ) -> None:
        super().__init__(parent, bg=BG)
        self.steps, self.on_done = steps, on_done
        self.images: dict[int, tk.PhotoImage | None] = {}
        self.area = (width, height)
        self.step = 0

        row = tk.Frame(self, bg=BG)
        row.pack(fill="x")
        self.buttons = []
        for index, step in enumerate(steps):
            row.grid_columnconfigure(index, weight=1, uniform="steps")
            button = RoundButton(
                row, f"{index + 1}. {step.title}", partial(self.show, index))
            button.grid(row=0, column=index, sticky="ew", padx=(px(8) if index else 0, 0))
            self.buttons.append(button)

        # Room for the longest text, so the picture stays in place.
        top = tk.Frame(self, bg=BG, height=px(66), width=width)
        top.pack(fill="x", pady=(px(12), 0))
        top.pack_propagate(False)
        self.text = label(top, font=FONT_BOLD, wraplength=width)
        self.text.pack(anchor="w")
        self.hint = label(top, color=TEXT_DIM, wraplength=width)
        self.copy = RoundButton(top, "Copy Command", self._copy, small=True)

        self.panel = tk.Frame(
            self, bg=CARD, width=width, height=height, highlightthickness=1,
            highlightbackground=BORDER)
        self.panel.pack_propagate(False)
        self.picture = tk.Label(self.panel, bg=CARD, bd=0)
        self.picture.pack(expand=True)

        self.bottom = tk.Frame(self, bg=BG)
        self.bottom.pack(fill="x", pady=(px(12), 0))
        label(self.bottom, note, TEXT_DIM).pack(side="left")
        self.next = RoundButton(self.bottom, "Next", self._next)
        self.next.pack(side="right")
        self.show(0)

    def show(self, index: int) -> None:
        self.step, step = index, self.steps[index]
        for number, button in enumerate(self.buttons):
            button.select(number == index)
        self.text.config(text=step.text)
        self.hint.pack_forget()
        self.copy.pack_forget()
        if step.hint:
            self.hint.config(text=step.hint)
            self.hint.pack(anchor="w", pady=(px(4), 0))
        if step.command:
            self.copy.set_text("Copy Command")
            self.copy.pack(anchor="w", pady=(px(6), 0))
        if index not in self.images:
            margin = px(16)
            width, height = self.area
            self.images[index] = load_picture(
                self, step.picture, width - margin, height - margin)
        image = self.images[index]
        self.picture.config(image=image or "")
        if image:
            self.panel.pack(before=self.bottom)
        else:
            self.panel.pack_forget()
        self.next.set_text("Done" if index == len(self.steps) - 1 else "Next")

    def _next(self) -> None:
        if self.step + 1 < len(self.steps):
            self.show(self.step + 1)
        else:
            self.on_done()

    def _copy(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(self.steps[self.step].command)
        self.copy.set_text("Copied")


class GuideWindow(tk.Toplevel):
    def __init__(self, master: tk.Tk) -> None:
        super().__init__(master, bg=BG)
        self.withdraw()  # until it is complete and in place
        self.title("Setup Guide")
        self.resizable(False, False)
        self.transient(master)
        self.bind("<Escape>", lambda _e: self.destroy())

        # Leave room for the title bar, the taskbar and everything around the
        # picture, so the window also fits a small RDP screen.
        screen = self.winfo_screenwidth(), self.winfo_screenheight()
        width = min(px(700), screen[0] - px(80))
        height = max(px(120), min(px(390), screen[1] - px(350)))
        self.pages: dict[str, tk.Frame] = {}
        self.tabs = TabBar(self, ("Macro RDP", "RDP Python Setup"), self.show)
        self.tabs.grid(row=0, column=0, sticky="ew")
        self.grid_columnconfigure(0, minsize=width + px(40))  # both tabs alike

        self._build_text(self._page("Macro RDP"), width)
        self.steps = StepGuide(
            self._page("RDP Python Setup"), python_steps(), width, height,
            PYTHON_NOTE, self.destroy)
        self.steps.pack(fill="both")
        self.update_idletasks()  # both pages are still shown: measure the taller
        tallest = self.tabs.winfo_reqheight() + max(
            page.winfo_reqheight() for page in self.pages.values())
        self.show("Macro RDP")

        # Over the main window, but never past the edge of the screen.
        x = master.winfo_rootx() + (
            master.winfo_width() - self.winfo_reqwidth()) // 2
        y = min(master.winfo_rooty(), screen[1] - tallest - px(80))
        x = min(x, screen[0] - self.winfo_reqwidth())
        self.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        use_dark_title_bar(self)
        self.deiconify()
        self.focus_set()

    def _page(self, name: str) -> tk.Frame:
        page = self.pages[name] = tk.Frame(self, bg=BG, padx=px(20), pady=px(16))
        page.grid(row=1, column=0, sticky="new")
        return page

    def show(self, name: str) -> None:
        for other, page in self.pages.items():
            if other == name:
                page.grid()
            else:
                page.grid_remove()
        self.tabs.select(name)

    def _build_text(self, page: tk.Frame, width: int) -> None:
        for text, color in ((GUIDE_STEPS, TEXT), (GUIDE_NOTE, TEXT_DIM)):
            label(page, text, color, wraplength=width).pack(
                fill="x", pady=(0, px(14)))
        links = tk.Frame(page, bg=BG)
        links.pack(fill="x")
        for text, url in GUIDE_LINKS:
            RoundButton(links, text, partial(webbrowser.open, url)).pack(
                side="left", padx=(0, px(8)))
        RoundButton(links, "Close", self.destroy).pack(side="right")
