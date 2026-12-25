"""RAM trimming, CPU priority, CPU cores, EcoQoS, and the process watchdog.

Everything here asks Windows to treat a process differently, the same way Task
Manager does. Nothing looks inside a process.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable
from typing import NamedTuple

from core.helpers import (
    MB, error_suffix, error_text, for_each_pid, pid_text)
from core.processes import Snapshot, find_macro, roblox_pids
from core.winapi import (
    BELOW_NORMAL_PRIORITY_CLASS, NORMAL_PRIORITY_CLASS, EcoUnsupported,
    affinity, check_eco_support, list_processes, read_process, set_affinity,
    set_eco, set_priority, trim_working_set)

SAVERS = {  # switch -> name in messages, program it applies to
    "cpu_saver": ("CPU Saver", "Roblox"),
    "macro_saver": ("Revolution CPU Saver", "Revolution"),
}
Emit = Callable[[str, bool], None]  # (message, True if all is well)


# --------------------------------------------------------------------------
# CPU priority and RAM
# --------------------------------------------------------------------------


class Trim(NamedTuple):
    message: str
    freed_mb: float | None = None  # None means nothing was trimmed
    pids: tuple[int, ...] = ()
    ok: bool = True                # False: at least one process could not be trimmed


def trim_targets(macro_exe: str | None) -> tuple[list[int], list[int]]:
    """Roblox PIDs and, unless macro_exe is None, Revolution PIDs."""
    procs = list_processes()
    macro = [] if macro_exe is None else find_macro(procs, macro_exe)[1]
    return roblox_pids(procs), macro


def trim_pids(pids: Iterable[int]) -> Trim:
    sizes, errors = for_each_pid(pids, trim_working_set)
    if not sizes:
        return Trim("RAM trim failed" + error_suffix(errors), ok=False)
    before = sum(size[0] for size in sizes.values()) / MB
    after = sum(size[1] for size in sizes.values()) / MB
    freed = max(before - after, 0)
    return Trim(
        f"RAM trimmed {freed:.0f} MB ({before:.0f} to {after:.0f} MB)"
        + error_suffix(errors),
        freed, tuple(sizes), not errors,
    )


def trim_both(roblox: list[int], macro: list[int]) -> Trim:
    """Trim in one go, and say so if Revolution was part of it."""
    result = trim_pids([*roblox, *macro])
    trimmed = [pid for pid in macro if pid in result.pids]
    if not trimmed:
        return result
    note = f", Revolution included ({pid_text(trimmed)})"
    return result._replace(message=result.message + note)


def trim_ram(macro_exe: str | None = None) -> Trim:
    """Trim every Roblox process once, and Revolution if macro_exe is given."""
    roblox, macro = trim_targets(macro_exe)
    if not roblox and not macro:
        return Trim("Roblox not running")
    return trim_both(roblox, macro)


def smart_trim(threshold_mb: int, macro_exe: str | None = None) -> Trim:
    """Trim only if the combined RAM is above the threshold."""
    roblox, macro = trim_targets(macro_exe)
    if not roblox and not macro:
        return Trim("Auto-Trim skipped \u2014 Roblox not running")
    info, errors = for_each_pid([*roblox, *macro], read_process)
    if not info:
        return Trim("Auto-Trim failed" + error_suffix(errors), ok=False)
    ram = sum(size for size, _priority in info.values()) / MB
    if ram <= threshold_mb:
        return Trim(f"Auto-Trim skipped \u2014 RAM already low ({ram:.0f} MB)")
    result = trim_both(roblox, macro)
    return result._replace(message=f"Auto-Trim: {result.message}")


# --------------------------------------------------------------------------
# CPU cores
# --------------------------------------------------------------------------
def core_mask(available: int, wanted: int) -> int:
    """A mask with the highest `wanted` processors out of `available`.

    Windows and most apps favor the first ones. On Intel chips with two kinds
    of cores, the highest numbers are the efficient cores.
    """
    processors = [bit for bit in range(available.bit_length()) if available >> bit & 1]
    return sum(1 << bit for bit in processors[-max(wanted, 1):])


def limit_cores(pid: int, wanted: int | None) -> None:
    """Let a process use this many processors, or all of them for None."""
    current, available = affinity(pid)
    if not available:  # more than 64 processors, spread over several groups
        raise OSError("this PC has too many processors for a core limit")
    mask = available if wanted is None else core_mask(available, wanted)
    if mask != current:
        set_affinity(pid, mask)


# --------------------------------------------------------------------------
# Process watchdog
# --------------------------------------------------------------------------
class Keeper:
    """Keeps one setting applied, including to processes that start later.

    A process that you change by hand in the Processes tab, or that Windows
    does not let this app change, is left alone from then on.
    """

    def __init__(
        self, name: str, program: str, apply: Callable[[int], None],
        undo: Callable[[int], None], emit: Emit,
    ) -> None:
        self.name, self.program = name, program
        self.apply, self.undo, self.emit = apply, undo, emit
        self.applied: set[int] = set()
        self.skipped: set[int] = set()
        self.failed: dict[int, str] = {}  # PID -> why it could not be changed
        self.current: set[int] = set()    # the PIDs it is about right now

    def forget_closed(self, alive: Collection[int]) -> None:
        """Drop closed processes, because Windows reuses their numbers."""
        for known in (self.applied, self.skipped, self.current):
            known.intersection_update(alive)
        self.failed = {pid: why for pid, why in self.failed.items() if pid in alive}

    def forget(self) -> None:
        for known in (self.applied, self.skipped, self.failed):
            known.clear()

    def switch(self, enabled: bool, pids: list[int]) -> str:
        """Apply to every PID, or undo it. Returns what happened.

        One process that Windows protects does not hold up the others.
        """
        untouched = () if enabled else tuple(self.failed)
        self.skipped.clear()
        self.current = set(pids)
        done, self.failed = for_each_pid(
            [pid for pid in pids if pid not in untouched],
            self.apply if enabled else self.undo)
        if enabled:
            self.applied.update(done)
            self.skipped.update(self.failed)
        else:
            self.applied.difference_update(pids)
        text = f"{self.name} {'ON' if enabled else 'OFF'}"
        if done:
            text += f" ({pid_text(done)})"
        elif enabled and not pids:
            text += f". Applies when {self.program} starts"
        return text + error_suffix(self.failed)

    def keep(self, pids: Iterable[int], fine: Collection[int]) -> list[int]:
        """Apply to every PID that is not fine already. Returns those done."""
        pids = list(pids)
        self.current = set(pids)
        new = [pid for pid in pids if pid not in fine and pid not in self.skipped]
        done, errors = for_each_pid(new, self.apply)
        self.applied.update(done)
        self.skipped.update(errors)
        self.failed.update(errors)
        if done:
            self.emit(f"{self.name} applied ({pid_text(done)})", True)
        for error in errors.values():
            self.emit(f"{self.name}: {error}", False)
        return list(done)


class ProcessWatchdog:
    """Notices programs that start or close, and keeps your settings on them.

    It has no timer. The engine calls observe() with each new snapshot.
    """

    def __init__(self, emit: Emit, cores: Callable[[], int]) -> None:
        self.emit, self.cores = emit, cores
        self.savers = {
            key: Keeper(
                name, program,
                lambda pid: set_priority(pid, BELOW_NORMAL_PRIORITY_CLASS),
                lambda pid: set_priority(pid, NORMAL_PRIORITY_CLASS), emit)
            for key, (name, program) in SAVERS.items()
        }
        self.eco = Keeper(
            "EcoQoS", "Roblox", lambda pid: set_eco(pid, True),
            lambda pid: set_eco(pid, False), emit)
        self.limiter = Keeper(
            "CPU Core Limit", "Roblox", lambda pid: limit_cores(pid, self.cores()),
            lambda pid: limit_cores(pid, None), emit)
        self.keepers = {
            **self.savers, "eco_qos": self.eco, "core_limit": self.limiter}
        self._known: dict[str, set[int]] = {}

    def observe(self, snapshot: Snapshot, switches: Collection[str]) -> bool:
        """Do what the given switches ask for.

        Returns False if EcoQoS turned out not to work on this PC.
        """
        self._announce("Roblox", snapshot.pids)
        self._announce("Revolution", snapshot.macro_pids)
        alive = {*snapshot.pids, *snapshot.macro_pids}
        for keeper in self.keepers.values():
            keeper.forget_closed(alive)
        if "cpu_saver" in switches:
            self._keep_low("cpu_saver", snapshot.pids, snapshot.readable)
        if "macro_saver" in switches:
            self._keep_low("macro_saver", snapshot.macro_pids, snapshot.macro_readable)
        if "core_limit" in switches:
            self.limiter.keep(snapshot.pids, self.limiter.applied)
        if "eco_qos" in switches and any(
            pid not in self.eco.applied | self.eco.skipped for pid in snapshot.pids
        ):
            try:
                check_eco_support()
            except EcoUnsupported as exc:
                self.emit(f"{error_text(exc)}, so the switch was turned off", False)
                return False
            self.eco.keep(snapshot.pids, self.eco.applied)
        return True

    def _keep_low(
        self, key: str, pids: list[int], readable: dict[int, tuple[int, int]],
    ) -> None:
        """readable comes from the snapshot and is updated to match."""
        low = {
            pid for pid, (_ram, priority) in readable.items()
            if priority == BELOW_NORMAL_PRIORITY_CLASS
        }
        for pid in self.savers[key].keep(pids, low):
            if pid in readable:
                readable[pid] = (readable[pid][0], BELOW_NORMAL_PRIORITY_CLASS)

    def _announce(self, name: str, pids: list[int]) -> None:
        now, before = set(pids), self._known.get(name)
        self._known[name] = now
        if before is None:
            return  # the first look: these did not just start
        if now - before:
            self.emit(f"{name} started ({pid_text(sorted(now - before))})", True)
        if before - now:
            self.emit(f"{name} closed ({pid_text(sorted(before - now))})", True)


def restore_processes(pids: list[int]) -> list[str]:
    """Undo every change this module can make to these processes."""
    changes: list[Callable[[int], None]] = [
        lambda pid: set_priority(pid, NORMAL_PRIORITY_CLASS),
        lambda pid: limit_cores(pid, None),
    ]
    try:
        check_eco_support()
        changes.append(lambda pid: set_eco(pid, False))
    except EcoUnsupported:
        pass  # then it was never on
    problems: dict[int, str] = {}
    for change in changes:
        problems.update(for_each_pid(pids, change)[1])
    return list(problems.values())
