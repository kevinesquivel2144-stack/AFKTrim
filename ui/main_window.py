"""The main window: tabs, status bar, Activity Log, and who may use the CPU.

It connects the parts and holds no logic of its own. The engine decides what
a switch does; the pages decide what a tab looks like.

Threads: the live numbers, the link and the cache cleaner work on threads of
their own. None of them touches a widget. Results arrive through post().
"""

from __future__ import annotations

import os
import threading
import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import messagebox
from types import TracebackType
from typing import Any, TypeVar

from core import APP_NAME, APP_VERSION
from core.cleaner import CacheCleaner
from core.config import Config
from core.engine import Engine
from core.helpers import cut_text, error_text
from core.launchers import LAUNCHERS
from core.link import LINK_COMMANDS, LinkEvents, LinkManager
from core.logger import LIVE_LINES, LiveFeed, log
from core.processes import Snapshot, roblox_pids
from core.rejoin import REJOIN_WARNING
from core.roblox_config import Status
from core.system import shipped_files
from core.telemetry import Sample, Telemetry, missing_text
from ui.canvas_bg import Backdrop, Starfield
from ui.drawing import RoundBox, bolt_icon
from ui.guide_window import GuideWindow
from ui.mini_hud import HUD_NOTE, MiniHud
from ui.native import use_dark_title_bar
from ui.pages.base import Page
from ui.pages.dashboard import Dashboard
from ui.pages.launchers import Launchers
from ui.pages.master import MasterPanel
from ui.pages.optimizations import Optimizations
from ui.pages.processes import Processes
from ui.pages.roblox import RobloxPage
from ui.pages.settings import Settings
from ui.theme import (
    ACCENT_HOVER, AMBER, BG, BORDER, CARD, FONT_CODE, GREEN, MARGIN, TEXT,
    TEXT_DIM, px, set_scale)
from ui.widgets import (
    Field, RoundButton, Switch, TabBar, label, update_label, update_text)

TITLE = f"{APP_NAME} v{APP_VERSION}"
PageType = TypeVar("PageType", bound=Page)
PAGES: tuple[type[Page], ...] = (
    Dashboard, Optimizations, RobloxPage, Processes, Launchers, Settings,
    MasterPanel)


class MainWindow(tk.Tk):
    HUD_CHECK_MS = 400

    def __init__(self, config: Config, feed: LiveFeed) -> None:
        super().__init__()
        self.withdraw()  # stay hidden until everything is drawn
        set_scale(self.winfo_fpixels("1i") / 96)
        for shared in (RoundBox, Switch):
            shared.forget_images()
        Backdrop.clouds = {}
        self.closing = False
        self.title(TITLE)
        self.configure(bg=BG)
        self._load_icon()

        self.config_file, self.feed = config, feed
        self.window_visible = True
        self.tab = ""
        self.log_open = False
        self.hud: MiniHud | None = None
        self.guide: GuideWindow | None = None
        self.switches: dict[str, Switch] = {}
        self.number_fields: dict[str, Field] = {}
        self.badges: dict[str, list[tk.Label]] = {}  # switch -> its status labels

        self.starfield = Starfield(self)
        self.telemetry = Telemetry(
            lambda sample: self.post(lambda: self._show_sample(sample)))
        self.cleaner = CacheCleaner(self, self._report)
        self.engine = Engine(self, config, self)
        self.link = LinkManager(config, self.post, LinkEvents(
            workers_changed=lambda: self.master_panel.refresh(),
            picture=lambda *picture: self.master_panel.show_picture(*picture),
            state=lambda text, ok: self.settings.show_link_state(text, ok),
            command=self._obey_master))

        self._build()
        stop_feed = feed.subscribe(self._on_log_line)
        self.bind("<Destroy>", lambda e: stop_feed() if e.widget is self else None)
        for line in feed.recent:
            self._append_log(line)
        Backdrop.enabled = config.data.get("starfield") is not False
        self.settings.star_switch.show(Backdrop.enabled)
        self.settings.live_switch.show(self.live)
        self.engine.load_state()
        self.link.start()
        self.show_link()
        self.engine.refresh()
        if missing_text():
            self.engine.report(missing_text(), False)
        self._fit_window(first=True)
        use_dark_title_bar(self)
        self.telemetry.start()
        self.deiconify()
        self.bind("<Unmap>", lambda e: self._on_visibility(e, False))
        self.bind("<Map>", lambda e: self._on_visibility(e, True))
        self.bind("<FocusIn>", lambda _e: self._check_focus())
        self.bind("<FocusOut>", lambda _e: self.after(50, self._check_focus))
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self._update_view()

    # -- window ------------------------------------------------------------
    @property
    def dashboard(self) -> Dashboard:
        return self._page(Dashboard)

    @property
    def launchers(self) -> Launchers:
        return self._page(Launchers)

    @property
    def settings(self) -> Settings:
        return self._page(Settings)

    @property
    def master_panel(self) -> MasterPanel:
        return self._page(MasterPanel)

    def _page(self, kind: type[PageType]) -> PageType:
        page = self.pages[kind.NAME]
        assert isinstance(page, kind)
        return page

    def _load_icon(self) -> None:
        """Use assets/app.ico if there is one, else draw the built-in icon."""
        for icon in shipped_files("app.ico"):
            try:
                # Tk shows a generic icon for a damaged file, so check first.
                if icon.read_bytes()[:4] == b"\x00\x00\x01\x00":
                    self.iconbitmap(default=str(icon))  # type: ignore[no-untyped-call]
                    return
            except (OSError, tk.TclError):
                pass  # not usable
        self.icons = [bolt_icon(self, size) for size in (48, 32, 24, 16)]
        self.iconphoto(True, *self.icons)

    def _fit_window(self, first: bool = False) -> None:
        """Never let the window get narrower than its widest tab needs."""
        self.update_idletasks()
        for page in self.pages.values():
            page.area.fit()
        self.update_idletasks()
        parts = (self.tab_bar, self.banner, self.bottom_bar)
        around = sum(part.winfo_reqheight() for part in parts) + px(26)
        if self.log_open:
            around += self.log_drawer.winfo_reqheight()
        pages = self.pages.values()
        width = max(w.winfo_reqwidth() for w in (*pages, *parts[:2]))
        width = min(width, self.winfo_screenwidth())
        tallest = self.winfo_screenheight() - px(80)
        height = min(max(p.winfo_reqheight() for p in pages) + around, tallest)
        self.minsize(width, height)
        if first:  # the first tab should fit without scrolling
            wanted = self.dashboard.backdrop.winfo_reqheight() + around
            size = max(px(1000), width), min(max(px(600), wanted), tallest)
            self.geometry(f"{size[0]}x{size[1]}")
        elif self.winfo_width() < width or self.winfo_height() < height:
            self.geometry(
                f"{max(self.winfo_width(), width)}x{max(self.winfo_height(), height)}")

    def destroy(self) -> None:
        if self.closing:
            return
        self.closing = True  # from here on, threads can no longer reach us
        self.withdraw()
        for page in self.pages.values():
            page.timer.stop()
        self.starfield.stop()
        self.cleaner.stop()
        self.telemetry.stop()
        self.link.stop(wait=1.0)
        self.engine.close()
        log.info("Closed")
        super().destroy()

    def post(self, action: Callable[[], object]) -> None:
        """Run action on the window's thread. Any thread may call this."""
        if not self.closing:
            try:
                self.after(0, action)
            except (RuntimeError, tk.TclError):
                pass  # the window closed a moment ago

    def _on_visibility(self, event: tk.Event[tk.Misc], visible: bool) -> None:
        if event.widget is not self or visible == self.window_visible:
            return
        self.window_visible = visible
        if visible:
            self.close_hud()
            self.engine.refresh()
        self._update_view()

    def _check_focus(self) -> None:
        if not self.closing:
            self.starfield.set_awake(self.window_visible and self._has_focus())

    def _has_focus(self) -> bool:
        try:
            return self.focus_displayof() is not None
        except (KeyError, tk.TclError):
            return True  # one of Tk's own dialogs, which has no Python widget

    @property
    def live(self) -> bool:
        return self.config_file.data.get("live_stats") is not False

    def _update_view(self) -> None:
        """Let only what is on screen use the CPU."""
        for name, page in self.pages.items():
            page.set_active(self.window_visible and name == self.tab)
        on_dashboard = self.window_visible and self.tab == Dashboard.NAME
        self.telemetry.set_watching(
            self.hud is not None or (self.live and on_dashboard))
        self.engine.set_visible(self.live and self.window_visible)
        self._check_focus()

    # -- layout ------------------------------------------------------------
    def _build(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        self.tab_bar = TabBar(self, [page.NAME for page in PAGES], self.show_tab)
        self.tab_bar.grid(row=0, column=0, sticky="ew")
        self._build_banner()

        # All tabs are built once and share one grid cell. Switching only hides
        # one and shows another, so nothing is reset.
        self.pages: dict[str, Page] = {}
        for seed, kind in enumerate(PAGES, 7):
            page = self.pages[kind.NAME] = kind(self, seed)
            page.grid(row=2, column=0, sticky="nsew")
            page.grid_remove()
        self._build_bottom()

        self.tab_bar.set_visible(MasterPanel.NAME, False)
        self.show_tab(Dashboard.NAME)
        for number, name in enumerate(self.pages, 1):
            self._bind_tab_key(number, name)
        self.bind("<Control-Tab>", lambda _e: self._next_tab())
        self.bind("<MouseWheel>", self._on_wheel)

    def _bind_tab_key(self, number: int, name: str) -> None:
        self.bind(f"<Control-Key-{number}>", lambda _e: self.show_tab(name))

    def _build_banner(self) -> None:
        self.banner = tk.Frame(self, bg=BG, padx=px(MARGIN))
        self.banner.grid(row=1, column=0, sticky="ew", pady=(px(10), px(6)))
        self.setup_text = tk.StringVar(self)
        label(self.banner, self.setup_text, TEXT_DIM).pack(side="left")
        self.dots: dict[str, tk.Label] = {}
        for key, (name, *_rest) in LAUNCHERS.items():
            dot = label(self.banner, "\u25CF", AMBER, cursor="hand2")
            text = label(self.banner, name, TEXT, cursor="hand2")
            dot.pack(side="left", padx=(px(16), px(4)))
            text.pack(side="left")
            self.dots[key] = dot
            self._link_to_launchers(dot, text)

    def _link_to_launchers(self, dot: tk.Label, text: tk.Label) -> None:
        for part in (dot, text):
            part.bind("<Button-1>", lambda _e: self.show_tab(Launchers.NAME))
            part.bind("<Enter>", lambda _e: text.config(fg=ACCENT_HOVER))
            part.bind("<Leave>", lambda _e: text.config(fg=TEXT))

    def _build_bottom(self) -> None:
        self.log_drawer = tk.Frame(self, bg=CARD, padx=px(MARGIN), pady=px(8))
        self.log_drawer.grid(row=3, column=0, sticky="ew")
        self.log_drawer.grid_remove()
        side = tk.Frame(self.log_drawer, bg=CARD)
        side.pack(side="right", fill="y", padx=(px(8), 0))
        RoundButton(side, "Clear", self.clear_log).pack(anchor="n")
        self.log_text = tk.Text(
            self.log_drawer, height=8, width=20, wrap="word", state="disabled",
            font=FONT_CODE, bg=BG, fg=TEXT, relief="flat", bd=0, padx=px(8),
            pady=px(6), highlightthickness=1, highlightbackground=BORDER,
            highlightcolor=BORDER, takefocus=0,
        )
        self.log_text.pack(side="left", fill="both", expand=True)

        self.bottom_bar = tk.Frame(self, bg=CARD, padx=px(MARGIN), pady=px(6))
        self.bottom_bar.grid(row=4, column=0, sticky="ew")
        self.bottom_bar.grid_columnconfigure(1, weight=1)
        self.log_button = RoundButton(
            self.bottom_bar, "> Activity Log", self.toggle_log)
        self.log_button.grid(row=0, column=0, sticky="n")
        self.status = tk.StringVar(self, "Ready")
        self.status_label = label(self.bottom_bar, self.status, TEXT_DIM)
        self.status_label.grid(row=0, column=1, sticky="ew", padx=(px(14), 0))
        self.status_label.bind(
            "<Configure>", lambda e: self.status_label.config(wraplength=e.width))

    # -- tabs --------------------------------------------------------------
    def is_showing(self, page: Page) -> bool:
        return self.window_visible and self.tab == page.NAME

    def show_tab(self, name: str) -> None:
        if name == self.tab or name not in self.tab_bar.visible():
            return
        self.pages[name].grid()
        if self.tab:
            self.pages[self.tab].grid_remove()
        self.tab = name
        self.tab_bar.select(name)
        self.starfield.show(self.pages[name].backdrop)
        if self.winfo_viewable():
            self.update_idletasks()  # so the new tab knows it is on screen
            self._update_view()

    def _next_tab(self) -> None:
        names = self.tab_bar.visible()
        self.show_tab(names[(names.index(self.tab) + 1) % len(names)])

    def _on_wheel(self, event: tk.Event[tk.Misc]) -> None:
        # Other windows, such as the setup guide, pass their events on too.
        widget = event.widget
        if widget is not self.log_text and widget.winfo_toplevel() is self:
            self.pages[self.tab].area.wheel(event.delta)

    # -- Activity Log ------------------------------------------------------
    def _on_log_line(self, line: str) -> None:
        if threading.current_thread() is threading.main_thread():
            self._append_log(line)
        else:
            self.post(lambda: self._append_log(line))

    def _append_log(self, line: str) -> None:
        if self.closing:
            return
        text = self.log_text
        text.config(state="normal")
        text.insert("end", line + "\n")
        extra = int(text.index("end-1c").split(".")[0]) - 1 - LIVE_LINES
        if extra > 0:
            text.delete("1.0", f"{extra + 1}.0")
        text.config(state="disabled")
        text.see("end")

    def toggle_log(self) -> None:
        self.log_open = not self.log_open
        if self.log_open:
            self.log_drawer.grid()
        else:
            self.log_drawer.grid_remove()
        self.log_button.set_text(f"{'v' if self.log_open else '>'} Activity Log")
        self._fit_window()
        self.log_text.see("end")

    def clear_log(self) -> None:
        self.log_text.config(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.config(state="disabled")

    def report_callback_exception(
        self, exc: type[BaseException], val: BaseException, tb: TracebackType | None,
    ) -> None:
        """Last resort for errors in any tkinter callback."""
        log.error("Unexpected error", exc_info=(exc, val, tb))
        text = error_text(val) if isinstance(val, Exception) else str(val)
        self.show_message(f"Unexpected error: {text}", False)

    # -- what the engine tells us ------------------------------------------
    def show_message(self, text: str, ok: bool) -> None:
        self.status.set(text)
        update_label(self.status_label, fg=TEXT_DIM if ok else AMBER)

    def show_switch(self, key: str, enabled: bool) -> None:
        self.switches[key].show(enabled)

    def show_preset(self, key: str) -> None:
        self.dashboard.show_preset(key)

    def show_status(self, key: str, status: Status | None) -> None:
        text, color = "", TEXT_DIM
        if status is not None:
            text = f"{status.label} \u2022 {status.detail}" if status.detail else (
                status.label)
            color = GREEN if status.good else AMBER
        for badge in self.badges.get(key, ()):
            update_label(badge, text=cut_text(text, 130), fg=color)

    def show_preset_status(self, key: str, status: Status | None) -> None:
        self.dashboard.show_preset_status(key, status)

    def show_snapshot(self, snapshot: Snapshot | None) -> None:
        self.dashboard.show_snapshot(snapshot)
        ready = self.launchers.show_paths()
        for key, dot in self.dots.items():
            update_label(dot, fg=GREEN if ready[key] else AMBER)
        missing = list(ready.values()).count(False)
        update_text(
            self.setup_text,
            f"Setup check: {missing} to set up" if missing else "Setup complete")

    def facts_changed(self) -> None:
        self.link.share(self.engine.facts())

    def numbers_changed(self) -> None:
        for page in self.pages.values():
            page.numbers_changed()

    def _report(self, text: str) -> None:
        self.engine.report(text)

    def _show_sample(self, sample: Sample) -> None:
        if self.closing:
            return
        if self.hud is not None:
            self.hud.show(sample)
        elif self.window_visible and self.tab == Dashboard.NAME:
            self.dashboard.show_sample(sample)

    # -- what the pages ask for --------------------------------------------
    def on_switch(self, key: str) -> None:
        if key == "auto_rejoin" and not self.engine.switches[key]:
            if not messagebox.askyesno(
                "Auto-Rejoin (Beta)", REJOIN_WARNING, icon="warning", default="no",
                parent=self,
            ):
                return
        self.engine.toggle(key)
        self.pages[self.tab].refresh()

    def toggle_live(self) -> None:
        self.engine.save("live_stats", not self.live)
        self.settings.live_switch.show(self.live)
        self._update_view()
        self.engine.report(f"Live dashboard {'ON' if self.live else 'OFF'}")

    def toggle_starfield(self) -> None:
        enabled = not Backdrop.enabled
        self.engine.save("starfield", enabled)
        self.settings.star_switch.show(enabled)
        self.starfield.set_enabled(
            enabled, [page.backdrop for page in self.pages.values()])
        self.engine.report(f"Starfield {'ON' if enabled else 'OFF'}")

    def clean_cache(self) -> None:
        try:
            if roblox_pids():
                self.engine.report("Close Roblox first, then clean its cache", False)
            elif self.cleaner.start():
                self.engine.report("Cleaning the Roblox cache and logs...")
            else:
                self.engine.report("No Roblox cache or log folder found")
        except OSError as exc:
            self.engine.report(f"Clean Roblox Cache failed: {error_text(exc)}", False)

    @staticmethod
    def as_path(text: str) -> Path:
        """A path from a file dialog, with Windows' own slashes."""
        return Path(os.path.normpath(text))

    def open_folder(self, folder: Path) -> None:
        def action() -> str:
            folder.mkdir(parents=True, exist_ok=True)
            os.startfile(folder)
            return f"Opened {folder.name}"

        self.engine.run("Open Folder", action)

    def open_guide(self) -> None:
        if self.guide is not None and self.guide.winfo_exists():
            self.guide.lift()
            self.guide.focus_set()
        else:
            self.guide = GuideWindow(self)

    # -- Mini HUD ----------------------------------------------------------
    def open_hud(self) -> None:
        """Swap the main window for the small one.

        The main window only goes once the small one is really on screen, and
        comes back by itself if anything happens to that.
        """
        if self.hud is not None:
            return
        saved: list[Any] = self.config_file.account("hud_position", [])
        valid = len(saved) == 2 and all(type(value) is int for value in saved)
        try:
            hud = MiniHud(
                self, (saved[0], saved[1]) if valid else None, self.engine.trim_now,
                self.show_main,
                lambda x, y: self.engine.save_account("hud_position", [x, y]))
            self.hud = hud
            hud.bind("<Destroy>", lambda e: self._on_hud_gone(e, hud), add="+")
            self.withdraw()
            hud.lift()  # Windows may have brought another window to the front
            self._update_view()
        except Exception as exc:
            log.debug("Mini HUD failed", exc_info=True)
            self.show_main()
            self.engine.report(f"Mini HUD could not open: {error_text(exc)}", False)
            return
        self.engine.report(HUD_NOTE)
        for wait in (self.HUD_CHECK_MS, 5 * self.HUD_CHECK_MS):
            self.after(wait, lambda: self._check_hud(hud))

    def _check_hud(self, hud: MiniHud) -> None:
        """Look twice whether the small window can really be seen."""
        if self.closing or self.hud is not hud:
            return
        try:
            visible = hud.is_visible()
        except (OSError, tk.TclError):
            visible = False
        if not visible:
            self.show_main()
            self.engine.report(
                "Mini HUD could not be shown on this screen, so the main window is "
                "back", False)

    def _on_hud_gone(self, event: tk.Event[tk.Misc], hud: MiniHud) -> None:
        if event.widget is hud and self.hud is hud and not self.closing:
            self.hud = None  # closed from outside, not by close_hud()
            self.after_idle(self.show_main)

    def show_main(self) -> None:
        """Bring the main window back, whatever state it is in."""
        self.close_hud()
        self.deiconify()
        self.lift()
        self._update_view()

    def close_hud(self) -> None:
        if self.hud is not None:
            hud, self.hud = self.hud, None
            hud.destroy()

    # -- link between sessions ---------------------------------------------
    def show_link(self) -> None:
        """Show the saved link settings, and the Master Panel if it is running."""
        self.settings.show_link()
        running = self.link.hub is not None
        if running != (MasterPanel.NAME in self.tab_bar.visible()):
            self.tab_bar.set_visible(MasterPanel.NAME, running)
        if not running:
            self.master_panel.clear()
            if self.tab == MasterPanel.NAME:
                self.show_tab(Dashboard.NAME)
        self.facts_changed()

    def set_link_mode(self, mode: str) -> None:
        self.link.set_mode(mode)
        self.show_link()

    def copy_token(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(self.link.settings.hub_token)
        self.engine.report("Link token copied. Paste it into each Worker's Settings")

    def _obey_master(self, command: str) -> None:
        """Run a command from the Master Hub. Only these few exist."""
        log.info("Master Hub asked for: %s", LINK_COMMANDS[command])
        if command == "trim_now":
            self.engine.trim_now()
        elif command == "preset_afk":
            self.engine.apply_preset("afk")
        elif command == "preset_balanced":
            self.engine.apply_preset("balanced")
