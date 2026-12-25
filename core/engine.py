"""The engine: what every switch, preset and button does.

It knows nothing about the window. The window calls its methods and implements
EngineView to be told what changed. Everything here runs on the window's
thread. Timers come from the window too, through the Scheduler.

Idle cost: each timer runs only while something needs it.
    every 10 s    process check: while the window is visible, or while a switch
                  from WATCHING_SWITCHES is on
    every 3 min   Smart Auto-Trim, while on
    every 8 s     Auto-Rejoin, while on
    once          each launch trim
"""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from core.config import NUMBERS, Config
from core.helpers import error_text
from core.link import LinkFacts
from core.logger import log
from core.optimizer import (
    SAVERS, ProcessWatchdog, Trim, restore_processes, smart_trim, trim_pids,
    trim_ram, trim_targets)
from core.processes import (
    ROBLOX_EXE, Process, Snapshot, end_all, find_macro, roblox_pids,
    take_snapshot)
from core.rejoin import DEFAULT_REJOIN_LINK, AutoRejoin, rejoin_uri
from core.roblox_config import (
    PENDING, QUALITY, RobloxSettingsFile, Status, custom_flags, file_status,
    may_restore, part_state,    set_custom_flags, set_graphics, set_low_fps, settings_files)
from core.scheduler import Repeater, Scheduler
from core.system import BackupManager, data_dir, saved_power_plan, set_power_plan
from core.triggers import FocusTrims, LaunchTrims
from core.winapi import (
    BELOW_NORMAL_PRIORITY_CLASS, NORMAL_PRIORITY_CLASS, PRIORITY_NAMES,
    check_eco_support, in_other_session, list_processes, set_eco, set_priority)

PRESETS = {
    "afk": ("AFK Overnight",
            "Auto-Trim, CPU Saver, FPS cap and low graphics"),
    "balanced": ("Balanced", "Everything off, your own Roblox settings back"),
    "custom": ("Custom", "Your own mix from the other tabs"),
}
FILE_SWITCHES = ("low_fps", "graphics", "custom_flags")  # need Roblox closed
LIVE_SWITCHES = (  # restored at the next start, in this order
    "cpu_saver", "macro_saver", "core_limit", "eco_qos", "trim_rev_ram",
    "auto_trim", "trim_on_launch", "trim_on_focus", "auto_rejoin", "power_plan",
)
PRESET_LIVE = {  # what each preset sets right away
    "afk": ("auto_trim", "cpu_saver", "trim_on_launch"),
    "balanced": LIVE_SWITCHES,
}
PRESET_FILES = {"afk": ("low_fps", "graphics"), "balanced": FILE_SWITCHES}
# These act on what the process check finds, so it also runs while minimized.
WATCHING_SWITCHES = (
    *SAVERS, "core_limit", "eco_qos", "trim_on_launch", "trim_on_focus")
CLOSE_ROBLOX = "Close Roblox first so graphics settings save."
SWITCH_NAMES = {
    "cpu_saver": "CPU Saver", "macro_saver": "Revolution CPU Saver",
    "core_limit": "CPU Core Limit", "eco_qos": "EcoQoS",
    "trim_rev_ram": "Trim Revolution RAM", "auto_trim": "Smart Auto-Trim",
    "trim_on_launch": "RAM Trim on Launch", "trim_on_focus": "Trim on Focus Loss",
    "auto_rejoin": "Auto-Rejoin", "power_plan": "AFK Power Plan",
    "low_fps": "Low-FPS Mode", "graphics": "Low Graphics",
    "custom_flags": "Custom FastFlags",
}

Outcome = tuple[bool, str]  # (did it work, message)


class EngineView(Protocol):
    """What the engine needs from a window."""

    def show_message(self, text: str, ok: bool) -> None: ...
    def show_switch(self, key: str, enabled: bool) -> None: ...
    def show_preset(self, key: str) -> None: ...
    def show_status(self, key: str, status: Status | None) -> None: ...
    def show_preset_status(self, key: str, status: Status | None) -> None: ...
    def show_snapshot(self, snapshot: Snapshot | None) -> None: ...
    def facts_changed(self) -> None: ...


class Engine:
    AUTO_TRIM_MS = 180_000
    REFRESH_MS = 10_000

    def __init__(self, scheduler: Scheduler, config: Config, view: EngineView) -> None:
        self.config, self.view = config, view
        self.started = time.monotonic()
        self.trim_count = 0
        self.peak_freed = 0.0
        self.preset = "custom"
        self.flags_outdated: set[str] = set()
        self.refused: dict[str, str] = {}         # switch -> why it did not change
        self.file_states: dict[str, Status] = {}  # file switches that are ON
        self._saved_again: set[str] = set()       # tried since Roblox last ran
        self.visible = True   # is anybody looking at the numbers?
        self._last_auto_message = self._last_refresh_error = ""

        self.handlers: dict[str, Callable[[bool], Outcome]] = {
            "cpu_saver": lambda on: self._set_saver("cpu_saver", on),
            "macro_saver": lambda on: self._set_saver("macro_saver", on),
            "core_limit": self._set_core_limit,
            "eco_qos": self._set_eco,
            "trim_rev_ram": lambda on: (
                True, f"Trim Revolution RAM {'ON' if on else 'OFF'}"),
            "auto_trim": self._set_auto_trim,
            "trim_on_launch": self._set_trim_on_launch,
            "trim_on_focus": self._set_trim_on_focus,
            "auto_rejoin": self._set_auto_rejoin,
            "power_plan": lambda on: set_power_plan(on, config),
            "low_fps": lambda on: self._set_flags("low_fps", set_low_fps, on),
            "custom_flags": lambda on: self._set_flags(
                "custom_flags", set_custom_flags, on),
            "graphics": lambda on: self._set_file(set_graphics, on),
        }
        self.switches = dict.fromkeys(self.handlers, False)

        self.watchdog = ProcessWatchdog(
            self.report, lambda: config.number("roblox_cpus"))
        self.launch_trims = LaunchTrims(
            scheduler, lambda: config.number("launch_trim_delay_s"), self._trim_one)
        self.focus_trims = FocusTrims(self._trim_one)
        self.rejoin = AutoRejoin(scheduler, self.report, self.rejoin_link)
        self.auto_trim = Repeater(scheduler, self.AUTO_TRIM_MS, self._auto_trim_tick)
        self.refresher = Repeater(scheduler, self.REFRESH_MS, self.refresh)
        self.backups = BackupManager(
            data_dir() / "backups", settings_files, may_restore)

    # -- messages ----------------------------------------------------------
    def report(self, message: str, ok: bool = True) -> None:
        """Show a result in the window and write it to the log."""
        (log.info if ok else log.warning)("%s", message)
        self.view.show_message(message, ok)

    def run(self, name: str, action: Callable[[], str]) -> None:
        """Run a button's action. Any error becomes a message."""
        try:
            self.report(action())
        except Exception as exc:
            log.debug("%s failed", name, exc_info=True)
            self.report(f"{name} failed: {error_text(exc)}", False)
        self.refresh()

    def _save(
        self, setter: Callable[[str, object], None], key: str, value: object,
    ) -> None:
        try:
            setter(key, value)
        except OSError as exc:
            log.warning("Could not save config.json: %s", error_text(exc))

    def save(self, key: str, value: object) -> None:
        self._save(self.config.set, key, value)

    def save_account(self, key: str, value: object) -> None:
        self._save(self.config.set_account, key, value)

    # -- start and stop ----------------------------------------------------
    def load_state(self) -> None:
        """Bring back the switches from the last run."""
        for note in self.config.notes:
            log.warning("%s", note)
        saved: dict[str, object] = self.config.account("toggles", {})
        for key in LIVE_SWITCHES:
            if saved.get(key) is True:
                self.switch(key, True, save=False)
        self.read_file_switches(first=True)
        preset = self.config.account("preset", "")
        if preset not in PRESETS:
            preset = "custom" if any(self.switches.values()) else "balanced"
        self._show_preset(preset)
        self.update_refresher()
        self.report("Ready")
        if self.flags_outdated:
            self.report(
                "Roblox updated and dropped the FastFlags. Close Roblox, then switch "
                "Low-FPS Mode or Custom FastFlags off and on", False)

    def read_file_switches(self, first: bool = False) -> None:
        """These switches show what is really on disk, not what was saved."""
        states = dict.fromkeys(FILE_SWITCHES, "off")
        try:
            settings = RobloxSettingsFile(self.config)
            if first:
                settings.import_old_record()
            if settings.is_applied((QUALITY,)):
                states["graphics"] = "on"
            for part in ("low_fps", "custom_flags"):
                states[part] = part_state(part, self.config)
        except OSError as exc:
            log.warning("Could not read Roblox settings: %s", error_text(exc))
        for key, state in states.items():
            self._show_switch(key, state != "off")
        self.flags_outdated = {k for k, state in states.items() if state == "outdated"}

    def close(self) -> None:
        """Stop every timer, and do not leave the PC on Power saver."""
        for timer in (self.auto_trim, self.refresher):
            timer.stop()
        self.rejoin.stop()
        self.launch_trims.cancel()
        if self.switches["power_plan"]:
            # The switch stays saved as ON, so the next start turns it on again.
            try:
                log.info("%s", set_power_plan(False, self.config)[1])
            except Exception as exc:
                log.warning("Power plan not restored: %s", error_text(exc))

    def set_visible(self, visible: bool) -> None:
        self.visible = visible
        self.update_refresher()

    def update_refresher(self) -> None:
        """Check processes only while someone looks or a switch needs it.

        A setting that waits for Roblox to close needs it too.
        """
        waiting = any(state.label == PENDING for state in self.file_states.values())
        if self.visible or waiting or any(
            self.switches[key] for key in WATCHING_SWITCHES
        ):
            self.refresher.start()
        else:
            self.refresher.stop()

    # -- switches ----------------------------------------------------------
    def _show_switch(self, key: str, enabled: bool) -> None:
        self.switches[key] = enabled
        self.view.show_switch(key, enabled)

    def switch(self, key: str, enabled: bool, save: bool = True) -> bool:
        """Set one switch through its handler. Returns True if it worked."""
        try:
            applied, message = self.handlers[key](enabled)
        except Exception as exc:  # a handler must never take down the window
            log.debug("%s failed", key, exc_info=True)
            applied, message = False, f"Could not change it: {error_text(exc)}"
        if applied:
            self._show_switch(key, enabled)
            self.refused.pop(key, None)
        else:
            self.refused[key] = message
        keeper = self.watchdog.keepers.get(key)
        self.report(message, applied and not (keeper and keeper.failed))
        if applied and save:
            self.save_account("toggles", dict(self.switches))
        self.update_refresher()
        return applied

    def toggle(self, key: str) -> None:
        """The user clicked a switch, so this is now a custom setup."""
        if self.switch(key, not self.switches[key]):
            self._select_preset("custom")
        self.refresh()

    def _set_saver(self, key: str, enabled: bool) -> Outcome:
        if key == "cpu_saver":
            pids = roblox_pids()
        else:
            pids = find_macro(list_processes(), self.macro_exe)[1]
        return True, self.watchdog.savers[key].switch(enabled, pids)

    def _set_eco(self, enabled: bool) -> Outcome:
        if enabled:
            check_eco_support()  # raises a clear message on older Windows
        message = self.watchdog.eco.switch(enabled, roblox_pids())
        self.view.facts_changed()
        return True, message

    def _set_core_limit(self, enabled: bool) -> Outcome:
        return True, self.watchdog.limiter.switch(enabled, roblox_pids())

    def _set_auto_trim(self, enabled: bool) -> Outcome:
        self._last_auto_message = ""
        if enabled:
            self.auto_trim.start()
            return True, "Smart Auto-Trim ON. First check in 3 minutes"
        self.auto_trim.stop()
        return True, "Smart Auto-Trim OFF"

    def _set_trim_on_launch(self, enabled: bool) -> Outcome:
        self.launch_trims.reset()
        if not enabled:
            return True, "RAM Trim on Launch OFF"
        delay = self.config.number("launch_trim_delay_s")
        return True, f"RAM Trim on Launch ON. Trims {delay} s after Roblox starts"

    def _set_trim_on_focus(self, enabled: bool) -> Outcome:
        self.focus_trims.reset()
        return True, f"Trim on Focus Loss {'ON' if enabled else 'OFF'}"

    def _set_auto_rejoin(self, enabled: bool) -> Outcome:
        if not enabled:
            self.rejoin.stop()
            return True, "Auto-Rejoin OFF"
        rejoin_uri(self.rejoin_link())  # raises a clear message if unusable
        self.rejoin.start()
        return True, "Auto-Rejoin ON. Watching for kicks, disconnects and crashes"

    def _set_file(
        self, change: Callable[[bool, Config], Outcome], enabled: bool,
    ) -> Outcome:
        """Change one of Roblox's files, with a backup of it from before."""
        if enabled and not roblox_pids():
            self.backups.create()
        return change(enabled, self.config)

    def _set_flags(
        self, key: str, change: Callable[[bool, Config], Outcome], enabled: bool,
    ) -> Outcome:
        applied, message = self._set_file(change, enabled)
        if applied:
            self.flags_outdated.discard(key)
        return applied, message

    # -- presets -----------------------------------------------------------
    def _show_preset(self, key: str) -> None:
        self.preset = key
        self.view.show_preset(key)
        self.view.facts_changed()

    def _select_preset(self, key: str) -> None:
        if key != self.preset:
            self._show_preset(key)
            log.info("Preset: %s", PRESETS[key][0])
        self.save_account("preset", key)

    def apply_preset(self, key: str) -> None:
        name = PRESETS[key][0]
        self._select_preset(key)
        if key == "custom":
            self.report("Custom: your current settings stay as they are")
            self.refresh()
            return

        enable = key == "afk"
        for k in PRESET_LIVE[key]:
            if self.switches[k] != enable:
                self.switch(k, enable)
        pending = [
            k for k in PRESET_FILES[key]
            if self.switches[k] != enable or (enable and k in self.flags_outdated)
        ]
        try:
            blocked = bool(pending and roblox_pids())
        except OSError as exc:
            self.report(f"{name}: {error_text(exc)}", False)
            return
        for k in pending:
            if blocked:
                self.refused[k] = CLOSE_ROBLOX.rstrip(".")
            else:
                self.switch(k, enable)
        self.refresh()
        status = self.preset_status()
        if status is None:
            self.report(f"{name} is active")
        else:
            again = f". Then click {name} again" if blocked else ""
            self.report(f"{name}: {status.label}. {status.detail}{again}", False)

    # -- how much really worked --------------------------------------------
    def status(self, key: str) -> Status | None:
        """The label for one switch, or None if there is nothing to add."""
        keeper = self.watchdog.keepers.get(key)
        if keeper is not None and keeper.failed:
            some = self.switches[key] and keeper.current - set(keeper.failed)
            return Status(
                "Partial" if some else "Failed", "; ".join(keeper.failed.values()),
                False)
        if self.switches[key] and key in self.file_states:
            return self.file_states[key]
        if key in self.refused:
            return Status("Failed", self.refused[key], False)
        return None

    def preset_status(self) -> Status | None:
        """'Partial' or 'Failed' with the reasons, or None if all of it is in place."""
        if self.preset not in PRESET_LIVE:
            return None
        wanted = self.preset == "afk"
        keys = (*PRESET_LIVE[self.preset], *PRESET_FILES[self.preset])
        reasons: dict[str, list[str]] = {}  # reason -> the switches it stopped
        for key in keys:
            status = self.status(key)
            if self.switches[key] == wanted and (status is None or status.good):
                continue
            if status is None or status.good:
                reason = f"still {'off' if wanted else 'on'}, click the preset again"
            elif status.label == PENDING:
                reason = f"{status.label}, {status.detail}"
            else:
                reason = status.detail
            reasons.setdefault(reason, []).append(SWITCH_NAMES[key])
        if not reasons:
            return None
        failed = sum(map(len, reasons.values()))
        return Status(
            "Failed" if failed == len(keys) else "Partial",
            "; ".join(f"{', '.join(names)}: {why}" for why, names in reasons.items()),
            False)

    def _check_files(self, running: bool) -> None:
        """Compare Roblox's files with what the switches promise.

        If they differ and Roblox is closed, the setting is saved again. That
        happens once for each time Roblox was open, so nothing can loop.
        """
        if running:
            self._saved_again.clear()
        else:  # "Close Roblox first" is no longer the reason
            for key in FILE_SWITCHES:
                if self.refused.get(key, "").startswith("Close Roblox first"):
                    del self.refused[key]
        self.file_states = {}
        for key in FILE_SWITCHES:
            if not self.switches[key]:
                continue
            state = file_status(key, self.config, running)
            if state.label == PENDING and not running and key not in self._saved_again:
                self._saved_again.add(key)
                log.info("%s: %s", SWITCH_NAMES[key], state.detail)
                keep = key != "custom_flags" or bool(custom_flags(self.config))
                if not self.switch(key, keep) or not keep:
                    continue
                state = file_status(key, self.config, running)
            self.file_states[key] = state

    def _show_statuses(self) -> None:
        for key in self.switches:
            self.view.show_status(key, self.status(key))
        self.view.show_preset_status(self.preset, self.preset_status())

    # -- RAM ---------------------------------------------------------------
    def _count_trim(self, result: Trim) -> str:
        if result.freed_mb is not None:
            self.trim_count += 1
            self.peak_freed = max(self.peak_freed, result.freed_mb)
            self.view.facts_changed()
        return result.message

    @property
    def macro_exe(self) -> str:
        return self.config.file_path("macro_exe")

    def _trim_macro_exe(self) -> str | None:
        """What trims need to include Revolution, or None to leave it out."""
        return self.macro_exe if self.switches["trim_rev_ram"] else None

    def trim_now(self) -> None:
        try:
            result = trim_ram(self._trim_macro_exe())
        except OSError as exc:
            result = Trim(f"RAM trim failed: {error_text(exc)}", ok=False)
        self.report(self._count_trim(result), result.ok)
        self.refresh()

    def _trim_one(self, name: str, pid: int) -> None:
        result = trim_pids([pid])
        self.report(f"{name} (PID {pid}): {self._count_trim(result)}", result.ok)

    def _auto_trim_tick(self) -> None:
        try:
            result = smart_trim(
                self.config.number("auto_trim_threshold_mb"), self._trim_macro_exe())
        except OSError as exc:
            result = Trim(f"Auto-Trim failed: {error_text(exc)}", ok=False)
        message = self._count_trim(result)
        # "Not running" would fill the log overnight, so note it only once.
        if message != self._last_auto_message or "not running" not in message:
            self.report(message, result.ok)
        self._last_auto_message = message
        self.refresh()

    # -- values that belong to a switch ------------------------------------
    def save_number(self, key: str, text: str) -> str:
        """Save a typed number. Returns what is wrong with it, or ''.

        If its switch is on, the number is applied right away.
        """
        text, allowed = text.strip(), NUMBERS[key].allowed
        if not (text.isascii() and text.isdecimal() and int(text) in allowed):
            error = f"Enter a whole number from {allowed.start} to {allowed.stop - 1}"
            self.report(error, False)
            return error
        self.save(key, int(text))
        switch = {"low_fps_cap": "low_fps", "graphics_level": "graphics",
                  "roblox_cpus": "core_limit"}.get(key)
        if switch is None or not self.switches[switch]:
            self.report(f"Saved: {int(text)}")
        elif switch in FILE_SWITCHES:
            self._apply_file_value(f"Saved: {int(text)}", switch)
        else:
            self.report(f"Saved: {int(text)}")
            self.switch(switch, True)
            self.refresh()
        return ""

    def _apply_file_value(self, saved: str, key: str, enabled: bool = True) -> None:
        """Bring a new value into Roblox's files, now or once Roblox is closed."""
        try:
            running = bool(roblox_pids())
        except OSError as exc:
            self.report(f"{saved}, but not applied: {error_text(exc)}", False)
            return
        if running:
            self.refresh()
            self.report(f"{saved}. {PENDING}: {CLOSE_ROBLOX}", False)
        else:
            self.switch(key, enabled)
            self.refresh()

    def rejoin_link(self) -> str:
        return self.config.account("rejoin_link", "") or DEFAULT_REJOIN_LINK

    def save_rejoin_link(self, text: str) -> str:
        """Save the game to rejoin. Returns what is wrong with it, or ''."""
        try:
            link = rejoin_uri(text or DEFAULT_REJOIN_LINK)
        except ValueError as exc:
            self.report(str(exc), False)
            return str(exc)
        self.save_account("rejoin_link", link)
        self.report("Auto-Rejoin game saved")
        return ""

    def save_custom_flags(self, flags: dict[str, str]) -> None:
        """Save the flags from the Roblox tab, and apply them if they are on."""
        self.save_account("custom_flags", flags)
        if self.switches["custom_flags"]:
            self._apply_file_value(
                "FastFlags saved", "custom_flags", bool(custom_flags(self.config)))
        else:
            self.report("FastFlags saved. Turn on Custom FastFlags to use them")

    # -- process check -----------------------------------------------------
    def refresh(self) -> None:
        try:
            snapshot = take_snapshot(self.macro_exe, self.switches["macro_saver"])
            on = {key for key, enabled in self.switches.items() if enabled}
            if not self.watchdog.observe(snapshot, on):
                self._show_switch("eco_qos", False)
                self.save_account("toggles", dict(self.switches))
                self.update_refresher()
            if "trim_on_launch" in on:
                self.launch_trims.watch(snapshot.pids)
            if "trim_on_focus" in on:
                self.focus_trims.watch(snapshot.pids)
            self._check_files(bool(snapshot.pids))
            error = ""
        except OSError as exc:
            snapshot, error = None, error_text(exc)
        if error and error != self._last_refresh_error:
            log.warning("Could not read processes: %s", error)
        self._last_refresh_error = error
        self.update_refresher()
        self.view.show_snapshot(snapshot)
        self._show_statuses()

    # -- Processes tab -----------------------------------------------------
    def trim_process(self, process: Process) -> str:
        return self._count_trim(trim_pids([process.pid]))

    def flip_priority(self, process: Process) -> str:
        low = process.priority == BELOW_NORMAL_PRIORITY_CLASS
        target = NORMAL_PRIORITY_CLASS if low else BELOW_NORMAL_PRIORITY_CLASS
        set_priority(process.pid, target)
        # A manual choice wins: the CPU savers would undo it at the next check.
        for saver in self.watchdog.savers.values():
            saver.skipped.add(process.pid)
        return f"{process.name} (PID {process.pid}) set to {PRIORITY_NAMES[target]}"

    def is_eco(self, process: Process) -> bool:
        if process.eco is None:  # Windows cannot tell, so go by what we set
            return process.pid in self.watchdog.eco.applied
        return process.eco

    def flip_eco(self, process: Process) -> str:
        enabled, eco = not self.is_eco(process), self.watchdog.eco
        set_eco(process.pid, enabled)
        if enabled:
            eco.applied.add(process.pid)
            eco.skipped.discard(process.pid)
        else:
            eco.applied.discard(process.pid)
            eco.skipped.add(process.pid)  # a manual choice wins here too
        self.view.facts_changed()
        mode = "EcoQoS" if enabled else "Normal"
        return f"{process.name} (PID {process.pid}) set to {mode} power mode"

    def end_processes(self, processes: list[Process]) -> str:
        if processes[0].name.lower() == ROBLOX_EXE:
            self.rejoin.forget()  # closed on purpose, so do not reopen it
        return end_all(processes)

    # -- link --------------------------------------------------------------
    def facts(self) -> LinkFacts:
        """What a Worker reports to the Master Hub besides process data."""
        return LinkFacts(
            self.macro_exe, self.trim_count, self.peak_freed,
            PRESETS[self.preset][0], frozenset(self.watchdog.eco.applied))

    # -- backup and restore ------------------------------------------------
    def back_up(self) -> str:
        backup = self.backups.create()
        if backup is not None:
            return f"Backup saved: {backup.name}"
        if self.backups.list():
            return "Nothing has changed since the newest backup"
        return "Nothing to back up yet. Open and close Roblox once"

    def restore_backup(self, backup: Path) -> None:
        """Put Roblox's files back the way they were in a backup."""
        try:
            if roblox_pids():
                self.report(CLOSE_ROBLOX, False)
                return
            self.backups.read(backup)  # raises before anything has changed
            # Our own changes go first, so no switch claims to be on afterwards.
            worked = [
                self.switch(key, False) for key in FILE_SWITCHES if self.switches[key]]
            if not all(worked):
                self.report("The backup was not restored: see the Activity Log", False)
                return
            count = self.backups.restore(backup)
        except (OSError, ValueError) as exc:
            self.report(f"The backup was not restored: {error_text(exc)}", False)
            return
        self.read_file_switches()
        self._select_preset("custom")
        self.report(f"Restored {count} of Roblox's settings files from {backup.name}")
        self.refresh()

    def restore_everything(self) -> None:
        """Turn everything off, and also undo what was set by hand."""
        self.apply_preset("balanced")
        problems: list[str] = []
        try:
            roblox, macro = trim_targets(self.macro_exe)
            pids = [pid for pid in (*roblox, *macro) if not in_other_session(pid)]
            problems += restore_processes(pids)
            for keeper in self.watchdog.keepers.values():
                keeper.forget()
            if saved_power_plan(self.config) is not None:
                self.switch("power_plan", False)
            if roblox:
                problems.append(
                    "close Roblox and click Restore Everything again to put back "
                    "its FPS and graphics settings")
            else:
                for key in FILE_SWITCHES:  # even if the switch already says OFF
                    self.switch(key, False)
        except OSError as exc:
            problems.append(error_text(exc))
        if any(self.switches[key] for key in LIVE_SWITCHES):
            problems.append("some switches could not be turned off")
        if problems:
            self.report(
                "Restore Everything: almost done, but " + "; ".join(problems), False)
        else:
            self.report("Everything is restored")
        self.refresh()
