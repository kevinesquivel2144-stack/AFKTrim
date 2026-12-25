"""This PC: folders, administrator rights, power plans, and backups."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from core import APP_ID
from core.helpers import error_text, write_bytes
from core.winapi import ERROR_ELEVATION_REQUIRED, IS_WINDOWS, kernel32

if TYPE_CHECKING:
    from core.config import Config


# --------------------------------------------------------------------------
# Folders
# --------------------------------------------------------------------------
def is_packaged() -> bool:
    """True inside an .exe made with PyInstaller or Nuitka."""
    return bool(getattr(sys, "frozen", False)) or "__compiled__" in globals()


def app_dir() -> Path:
    """The folder of main.py, or of the .exe once packaged."""
    compiled = globals().get("__compiled__")  # Nuitka puts this in every module
    if compiled is not None:
        return Path(compiled.containing_dir).resolve()
    if getattr(sys, "frozen", False):  # PyInstaller
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def shipped_files(name: str) -> list[Path]:
    """Where a file from the assets folder can be found, best place first.

    A one-file .exe unpacks its own copy to a temporary folder. Otherwise, or
    if that copy is unusable, the file can sit next to the app.
    """
    folders = dict.fromkeys((Path(__file__).resolve().parents[1], app_dir()))
    paths = [folder / "assets" / name for folder in folders]
    return [path for path in paths if path.is_file()]


def local_app_data() -> Path:
    return Path(os.path.expandvars(r"%LOCALAPPDATA%"))


def data_dir() -> Path:
    """This account's folder for logs and backups."""
    return local_app_data() / APP_ID


def roblox_dir() -> Path:
    """This account's Roblox data folder."""
    return local_app_data() / "Roblox"


# --------------------------------------------------------------------------
# Power plan
# --------------------------------------------------------------------------
POWER_SAVER = "a1841308-3541-4fab-bc81-f71556f20b4a"
POWER_PLAN_NAMES = {
    POWER_SAVER: "Power saver",
    "381b4222-f694-41f0-9685-ff5bb260df2e": "Balanced",
    "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c": "High performance",
    "e9a42b02-d5df-448d-aa00-03f14749eb61": "Ultimate performance",
}
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002
ES_CONTINUOUS = 0x80000000


def powercfg(*arguments: str) -> str:
    """Run Windows' powercfg without a console window. Returns its output."""
    if not IS_WINDOWS:
        raise OSError("Windows only")
    tool = Path(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "powercfg.exe")
    try:
        result = subprocess.run(
            [str(tool), *arguments], capture_output=True, encoding="oem",
            errors="replace", stdin=subprocess.DEVNULL, timeout=10,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        raise OSError("powercfg did not answer") from None
    if result.returncode:
        detail = (result.stderr or result.stdout).strip().splitlines()
        raise OSError(detail[0] if detail else f"powercfg error {result.returncode}")
    return result.stdout


GUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


class PowerPlan(NamedTuple):
    guid: str
    name: str  # as Windows shows it on this PC


def active_power_plan() -> PowerPlan:
    # The text is translated on non-English Windows. Only the GUID and the name
    # in brackets at the end look the same everywhere.
    text = powercfg("/getactivescheme").strip()
    guid = GUID.search(text.lower())
    if not guid:
        raise OSError("could not read the current power plan")
    name = re.search(r"\((.+)\)[\s*]*$", text)
    return PowerPlan(
        guid[0], name[1] if name else POWER_PLAN_NAMES.get(guid[0], guid[0]))


def saved_power_plan(config: Config) -> PowerPlan | None:
    """The plan that was active before AFK Power Plan was switched on."""
    saved: dict[str, object] = config.account("power_plan_saved", {})
    guid, name = str(saved.get("guid", "")), str(saved.get("name", ""))
    if not saved:  # written by versions before 2.0.1, without a name
        guid = config.account("power_plan_before", "")
    if not GUID.fullmatch(guid):
        return None
    return PowerPlan(guid, name or POWER_PLAN_NAMES.get(guid, guid))


def _forget_power_plan(config: Config) -> None:
    config.set_account("power_plan_saved", {})
    if config.has_account("power_plan_before"):
        config.set_account("power_plan_before", "")


def keep_awake(enabled: bool) -> None:
    """Stop Windows from sleeping or turning the screen off on its own.

    Ends by itself when this app closes. It needs no timer.
    """
    flags = ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED if enabled else 0
    kernel32.SetThreadExecutionState(ES_CONTINUOUS | flags)


def set_power_plan(enabled: bool, config: Config) -> tuple[bool, str]:
    """Switch to Power saver, or back to exactly the plan that was active before.

    Power saver normally puts an unattended PC to sleep after a few minutes,
    which would end an AFK session, so the PC is kept awake while this is ON.
    """
    saved = saved_power_plan(config)
    if enabled:
        now = active_power_plan()
        # Already on Power saver with a saved plan: this app ended without
        # putting it back, for example in a power cut. Then the saved one counts.
        if saved is None or now.guid != POWER_SAVER:
            saved = now
            # Saved before anything changes. If this fails, nothing is switched.
            config.set_account("power_plan_saved", saved._asdict())
        try:
            powercfg("/setactive", POWER_SAVER)
        except OSError as exc:
            _forget_power_plan(config)
            return False, (
                f"Could not switch to Power saver, so {saved.name} stays active. Many "
                f"newer PCs do not have that plan ({error_text(exc)})")
        keep_awake(True)
        return True, (
            "AFK Power Plan ON. Power saver active, PC stays awake. "
            f"{saved.name} comes back when you switch it off")

    if saved is None:
        keep_awake(False)
        return True, (
            "AFK Power Plan OFF. No earlier plan was saved, so "
            f"{active_power_plan().name} stays active")
    try:
        powercfg("/setactive", saved.guid)
    except OSError:
        if saved.guid in powercfg("/list").lower():
            raise  # the plan is there, so this can be tried again
        now = active_power_plan()
        keep_awake(False)
        _forget_power_plan(config)
        return True, (
            f"AFK Power Plan OFF, but {saved.name} no longer exists on this PC, so "
            f"{now.name} stays active. Choose a plan in Windows' power options")
    now = active_power_plan()  # check, instead of assuming that it worked
    if now.guid != saved.guid:
        raise OSError(f"Windows kept {now.name} instead of going back to {saved.name}")
    keep_awake(False)
    _forget_power_plan(config)
    return True, f"AFK Power Plan OFF. Back to {now.name}"


# --------------------------------------------------------------------------
# Starting programs
# --------------------------------------------------------------------------


def launch_program(path: str) -> str:
    """Start an .exe from its own folder."""
    name, folder = os.path.basename(path), os.path.dirname(path)
    if getattr(sys, "frozen", False) and IS_WINDOWS:
        # Stop programs we start from loading DLLs out of our PyInstaller folder.
        kernel32.SetDllDirectoryW(None)
    try:
        # A console program gets its own window, so it outlives this app's.
        proc = subprocess.Popen(
            [path], cwd=folder, creationflags=subprocess.CREATE_NEW_CONSOLE
        )
    except OSError as exc:
        if getattr(exc, "winerror", None) != ERROR_ELEVATION_REQUIRED:
            raise
        os.startfile(path, cwd=folder)  # shows the Windows admin prompt
        return f"Launched {name} as administrator"
    return f"Launched {name} (PID {proc.pid})"


# --------------------------------------------------------------------------
# Backups
# --------------------------------------------------------------------------
class BackupManager:
    """Keeps zip copies of Roblox's settings files.

    sources() lists the files to copy. allowed(path) decides which paths a
    backup may be written back to, so an edited zip cannot overwrite anything
    else on the PC.
    """

    KEEP = 10  # the oldest backup is always kept as well
    MAX_FILE = 8 * 1024 * 1024
    MANIFEST = "manifest.json"

    def __init__(
        self, folder: Path, sources: Callable[[], list[Path]],
        allowed: Callable[[Path], bool],
    ) -> None:
        self.folder, self.sources, self.allowed = folder, sources, allowed

    def list(self) -> list[Path]:
        """Every backup, newest first."""
        return sorted(self.folder.glob("roblox-settings-*.zip"), reverse=True)

    def create(self) -> Path | None:
        """Save a new backup. Returns None if there is nothing new to save."""
        files = {
            str(path): path.read_bytes() for path in self.sources() if path.is_file()}
        if not files or files == self._newest():
            return None
        self.folder.mkdir(parents=True, exist_ok=True)
        stamp, number = time.strftime("%Y%m%d-%H%M%S"), 1
        while True:  # two backups in one second still sort in the right order
            target = self.folder / f"roblox-settings-{stamp}-{number:02}.zip"
            if not target.exists():
                break
            number += 1
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
            names = {f"file{index}": path for index, path in enumerate(files)}
            archive.writestr(self.MANIFEST, json.dumps(names, indent=2))
            for name, path in names.items():
                archive.writestr(name, files[path])
        for old in self.list()[self.KEEP:-1]:
            old.unlink(missing_ok=True)
        return target

    def read(self, backup: Path) -> dict[str, bytes]:
        """The {path: content} in a backup. Raises ValueError if it is damaged."""
        try:
            with zipfile.ZipFile(backup) as archive:
                names = json.loads(archive.read(self.MANIFEST))
                if not isinstance(names, dict):
                    raise ValueError
                files = {}
                for name, path in names.items():
                    if archive.getinfo(name).file_size > self.MAX_FILE:
                        raise ValueError
                    files[str(path)] = archive.read(name)
                return files
        except (KeyError, ValueError, zipfile.BadZipFile):
            raise ValueError(f"{backup.name} is damaged") from None

    def restore(self, backup: Path) -> int:
        """Put the files back. Returns how many were written.

        Files whose folder is gone, such as an old Roblox version, are left out.
        """
        count = 0
        for path, content in self.read(backup).items():
            target = Path(path)
            if self.allowed(target) and target.parent.is_dir():
                write_bytes(target, content)
                count += 1
        return count

    def _newest(self) -> dict[str, bytes]:
        for backup in self.list()[:1]:
            try:
                return self.read(backup)
            except (OSError, ValueError):
                pass
        return {}
