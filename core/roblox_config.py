"""Roblox's own settings: its settings file, its FastFlags and its launchers.

Two official files are edited, and only while Roblox is closed:
    GlobalBasicSettings_13.xml   FPS cap and graphics level
    ClientAppSettings.json       FastFlags from Roblox's allowlist
Every original value is saved first and put back when the switch goes off.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, NamedTuple

from core.config import Config
from core.helpers import error_text, write_bytes, write_text
from core.processes import roblox_pids
from core.system import roblox_dir

XML_FILE = "GlobalBasicSettings_13.xml"
FLAGS_FILE = "ClientAppSettings.json"

# --------------------------------------------------------------------------
# Settings file: FPS cap and graphics level
# --------------------------------------------------------------------------
FPS_CAP = "FramerateCap"
# SavedQualityLevel: 0 is Automatic, 1 to 10 are the manual levels, so 1 means
# both "manual" and "level 1". GraphicsQualityLevel is the matching level.
QUALITY = "SavedQualityLevel"
QUALITY_LEVEL = "GraphicsQualityLevel"


def cap_values(config: Config) -> dict[str, int]:
    return {FPS_CAP: config.number("low_fps_cap")}


def graphics_values(config: Config) -> dict[str, int]:
    level = config.number("graphics_level")
    return {QUALITY: level, QUALITY_LEVEL: level}


class RobloxSettingsFile:
    """Edits single numbers in this account's GlobalBasicSettings_13.xml.

    Everything else in the file stays byte for byte the same, so other Roblox
    settings are never rolled back. Roblox must be closed, because it rewrites
    this file. Original values are stored in config.json before any edit.
    """

    def __init__(self, config: Config) -> None:
        self.config = config
        self.live = roblox_dir() / XML_FILE
        # A full safety copy, made once and never overwritten or deleted.
        self.backup = self.live.with_name(self.live.name + ".bak")

    @staticmethod
    def _pattern(name: str) -> re.Pattern[bytes]:
        return re.compile(
            rb'(<(int|token)\s+name="%s"\s*>\s*)(-?\d+)(?=\s*</\2>)' % name.encode()
        )

    def read(self, names: Iterable[str]) -> dict[str, int]:
        """The current value of each name, as far as the file has it."""
        return self._values(self.live, names)

    def _values(self, path: Path, names: Iterable[str]) -> dict[str, int]:
        """The current value of each name that exists in the file."""
        if not path.is_file():
            return {}
        data = path.read_bytes()
        matches = {name: self._pattern(name).search(data) for name in names}
        return {name: int(m[3]) for name, m in matches.items() if m}

    def _write(self, values: dict[str, int]) -> None:
        from xml.etree import ElementTree  # only needed here, so load it late

        data = self.live.read_bytes()
        try:
            ElementTree.fromstring(data)
        except ElementTree.ParseError:
            raise ValueError(
                f"{self.live.name} is not valid XML, so it was left unchanged"
            ) from None
        for name, value in values.items():
            data = self._pattern(name).sub(rb"\g<1>%d" % value, data, count=1)
        write_bytes(self.live, data)

    def originals(self) -> dict[str, int]:
        saved: dict[str, Any] = self.config.account("xml_originals", {})
        return {k: v for k, v in saved.items() if type(v) is int}

    def is_applied(self, changes: Iterable[str]) -> bool:
        return any(name in self.originals() for name in changes)

    def apply(self, changes: dict[str, int]) -> None:
        current = self._values(self.live, changes)
        if next(iter(changes)) not in current:  # the first name is required
            raise ValueError(
                "Roblox's settings file is not ready. Open and close Roblox "
                "once, then try again"
            )
        if not self.backup.exists():
            write_bytes(self.backup, self.live.read_bytes())

        originals = self.originals()
        first_copy = self._values(self.backup, changes)
        for name, value in current.items():
            if name in originals:
                continue  # never record our own value as the original
            if value == changes[name] and name in first_copy:
                # Already at our value with no record, so config.json was
                # probably deleted. The safety copy has the real original.
                value = first_copy[name]
            originals[name] = value
        # Save the originals first. If that fails, the XML is not touched.
        self.config.set_account("xml_originals", originals)

        wanted = {name: changes[name] for name in current}
        if wanted != current:
            self._write(wanted)

    def restore(self, changes: dict[str, int]) -> dict[str, int]:
        """Put the originals back. Returns the restored {name: value}."""
        originals = self.originals()
        mine = {name: originals.pop(name) for name in changes if name in originals}
        current = self._values(self.live, mine)
        mine = {name: value for name, value in mine.items() if name in current}
        if mine != current:
            self._write(mine)
        self.config.set_account("xml_originals", originals)
        return mine

    def import_old_record(self) -> None:
        """Take over the FPS value saved by versions before 1.0."""
        old = self.live.with_name(self.live.name + ".optimizer")
        if not old.is_file():
            return
        originals = self.originals()
        try:
            originals.setdefault(FPS_CAP, int(old.read_text("utf-8")))
        except ValueError:
            pass  # unreadable: the .bak copy still has the value
        self.config.set_account("xml_originals", originals)
        old.unlink()


def quality_text(level: int) -> str:
    return "Automatic" if level == 0 else f"Manual, level {level}"


def cap_text(cap: int) -> str:
    return str(cap) if cap > 0 else "Roblox default"


def current_settings(config: Config) -> str:
    """What Roblox's settings file says right now, for the window."""
    values = RobloxSettingsFile(config).read((FPS_CAP, QUALITY))
    if FPS_CAP not in values:
        return "Settings file not found yet. Open and close Roblox once"
    text = f"In the file now: FPS cap {cap_text(values[FPS_CAP])}"
    if QUALITY in values:
        text += f" \u2022 graphics {quality_text(values[QUALITY])}"
    return text


def set_graphics(enabled: bool, config: Config) -> tuple[bool, str]:
    if roblox_pids():
        return False, "Close Roblox first so graphics settings save."
    settings = RobloxSettingsFile(config)
    values = graphics_values(config)
    if enabled:
        settings.apply(values)
        return True, (
            f"Graphics saved as {quality_text(values[QUALITY])}, used the next time "
            "Roblox starts")
    level = settings.restore(values).get(QUALITY)
    if level is None:
        return True, "Graphics level OFF (nothing to restore)"
    return True, f"Graphics restored to {quality_text(level)}"


# --------------------------------------------------------------------------
# FastFlag allowlist
#
# Roblox ignores every local FastFlag that is not on its allowlist, so a longer
# list would do nothing. It holds no FPS cap flag, which is why the cap uses
# the settings file. Roblox can change the list at any time.
# --------------------------------------------------------------------------
class Flag(NamedTuple):
    about: str
    values: range | tuple[int, ...] | None = None  # None: True or False
    looks: bool = False     # changes what the macro sees on screen
    editable: bool = True   # False: only Low-FPS Mode may set it


ALLOWLIST: dict[str, Flag] = {
    "DFIntDebugFRMQualityLevelOverride": Flag(
        "Graphics quality, 1 lowest", range(0, 22)),
    "FIntDebugForceMSAASamples": Flag("Anti-aliasing, 1 is off", (1, 2, 4)),
    "FIntFRMMinGrassDistance": Flag("Grass starts at this distance", range(0, 1001)),
    "FIntFRMMaxGrassDistance": Flag("Grass ends here, 0 is no grass", range(0, 1001)),
    "FIntGrassMovementReducedMotionFactor": Flag("Less grass movement"),
    "DFIntCSGLevelOfDetailSwitchingDistance": Flag(
        "Distance for simpler 3D parts", range(0, 1001)),
    "DFIntCSGLevelOfDetailSwitchingDistanceL12": Flag(
        "The same, detail step 1 to 2", range(0, 1001)),
    "DFIntCSGLevelOfDetailSwitchingDistanceL23": Flag(
        "The same, detail step 2 to 3", range(0, 1001)),
    "DFIntCSGLevelOfDetailSwitchingDistanceL34": Flag(
        "The same, detail step 3 to 4", range(0, 1001)),
    "FFlagDebugGraphicsPreferVulkan": Flag("Use Vulkan"),
    "FFlagDebugGraphicsPreferOpenGL": Flag("Use OpenGL"),
    "FFlagDebugSkyGray": Flag("Plain gray sky", looks=True),
    "DFFlagDebugPauseVoxelizer": Flag("Stops light updates", looks=True),
    "DFFlagTextureQualityOverrideEnabled": Flag(
        "Texture override (Low-FPS Mode only)", editable=False),
    "DFIntTextureQualityOverride": Flag(
        "Texture quality (Low-FPS Mode only)", range(0, 4), editable=False),
}
RENDERERS = ("FFlagDebugGraphicsPreferVulkan", "FFlagDebugGraphicsPreferOpenGL")

LOW_FPS_FLAGS = {
    "DFIntDebugFRMQualityLevelOverride": "1",       # lowest graphics level
    "DFFlagTextureQualityOverrideEnabled": "True",
    "DFIntTextureQualityOverride": "1",             # 0 lowest .. 3 highest
    "FIntDebugForceMSAASamples": "1",               # no anti-aliasing
    "FIntFRMMinGrassDistance": "0",                 # no terrain grass
    "FIntFRMMaxGrassDistance": "0",
}


class FlagCheck(NamedTuple):
    accepted: dict[str, str]
    rejected: dict[str, str]  # name -> reason


def clean_flag(name: str, value: object) -> str:
    """The value as Roblox expects it. Raises ValueError with the reason."""
    flag = ALLOWLIST.get(name)
    if flag is None:
        raise ValueError("not on Roblox's allowlist, so it would do nothing")
    if not flag.editable:
        raise ValueError("only Low-FPS Mode may set it")
    text = str(value).strip()
    if flag.values is None:
        if text.lower() not in ("true", "false"):
            raise ValueError("must be True or False")
        return text.capitalize()
    if not (text.isascii() and text.isdecimal() and int(text) in flag.values):
        if isinstance(flag.values, range):
            allowed = f"a whole number from {flag.values[0]} to {flag.values[-1]}"
        else:
            allowed = "one of " + ", ".join(map(str, flag.values))
        raise ValueError(f"must be {allowed}")
    return str(int(text))


def check_flags(flags: object) -> FlagCheck:
    """Sort flags into those Roblox accepts and those it would ignore."""
    if not isinstance(flags, Mapping):
        raise ValueError("This is not a list of FastFlags")
    accepted: dict[str, str] = {}
    rejected: dict[str, str] = {}
    for name, value in flags.items():
        try:
            accepted[str(name)] = clean_flag(str(name), value)
        except ValueError as exc:
            rejected[str(name)] = str(exc)
    if all(accepted.get(name) == "True" for name in RENDERERS):
        del accepted[RENDERERS[1]]
        rejected[RENDERERS[1]] = "Vulkan and OpenGL cannot both be on"
    return FlagCheck(accepted, rejected)


def read_flags_file(path: Path) -> FlagCheck:
    """Check a .json file that the user picked."""
    if path.stat().st_size > 1024 * 1024:
        raise ValueError("That file is too large to be a FastFlag list")
    try:
        return check_flags(json.loads(path.read_text("utf-8-sig")))
    except ValueError as exc:  # also covers JSON and text encoding errors
        raise ValueError(f"{path.name} is not a FastFlag list") from exc


def flags_json(flags: Mapping[str, object]) -> str:
    """The text of a ClientAppSettings.json."""
    return json.dumps(dict(flags), indent=2)


def custom_flags(config: Config) -> dict[str, str]:
    """The flags chosen on the Roblox tab. Anything invalid is dropped."""
    saved: dict[str, object] = config.account("custom_flags", {})
    return check_flags(saved).accepted


# --------------------------------------------------------------------------
# Launchers: plain Roblox, Bloxstrap and Fishstrap
# --------------------------------------------------------------------------
class RobloxInstall(NamedTuple):
    name: str
    folder: Path
    flags: Path    # its ClientSettings folder
    active: bool   # Windows opens Roblox links with this one

    @property
    def exe(self) -> Path:
        """What starts Roblox this way."""
        name = "RobloxPlayerBeta" if self.name == "Roblox" else self.name
        return self.folder / f"{name}.exe"


def _registry_text(key: str, value: str) -> str:
    """One text value from this account's registry, or ''. Only reads."""
    if sys.platform != "win32":
        return ""
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
            found, _kind = winreg.QueryValueEx(handle, value)
            return found if isinstance(found, str) else ""
    except OSError:
        return ""


def bootstrapper_dirs() -> dict[str, Path]:
    """Where Bloxstrap and Fishstrap are installed.

    Both record their folder for Windows' uninstall list. Without that record,
    the default folder is used.
    """
    found = {}
    for name in ("Bloxstrap", "Fishstrap"):
        recorded = _registry_text(
            rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{name}",
            "InstallLocation")
        folder = Path(recorded) if recorded else roblox_dir().with_name(name)
        if (folder / f"{name}.exe").is_file() or (folder / "Modifications").is_dir():
            found[name] = folder
    return found


def roblox_version_dirs() -> list[Path]:
    """Folders that hold RobloxPlayerBeta.exe, newest install first."""
    found = []
    roots = [roblox_dir()]
    programs = os.environ.get("ProgramFiles(x86)")
    if programs:  # installed for all users: rare, and needs administrator rights
        roots.append(Path(programs, "Roblox"))
    for order, root in enumerate(roots):
        for folder in (root / "Versions").glob("version-*"):
            exe = folder / "RobloxPlayerBeta.exe"
            if exe.is_file():
                info = exe.stat()
                installed = getattr(info, "st_birthtime", info.st_ctime)
                found.append((-order, installed, folder))
    return [folder for _order, _time, folder in sorted(found, reverse=True)]


def detect_installs() -> list[RobloxInstall]:
    """Every way to start Roblox on this account, the active one first."""
    opener = _registry_text(
        r"Software\Classes\roblox-player\shell\open\command", "").lower()
    installs = []
    for name, folder in bootstrapper_dirs().items():
        # Its Modifications folder is copied over Roblox at every start, so
        # flags in there also survive Roblox updates.
        flags = folder / "Modifications" / "ClientSettings"
        active = str(folder).lower() in opener
        installs.append(RobloxInstall(name, folder, flags, active))
    versions = roblox_version_dirs()[:1]
    for folder in versions:
        active = not any(install.active for install in installs)
        installs.append(
            RobloxInstall("Roblox", folder, folder / "ClientSettings", active))
    return sorted(installs, key=lambda install: not install.active)


# --------------------------------------------------------------------------
# FastFlag files
#
# Two switches can want flags: Low-FPS Mode and Custom FastFlags. The names of
# those that are on are saved as "flag_parts", and one file serves both.
# --------------------------------------------------------------------------
class FlagFiles:
    """The files this app uses inside one ClientSettings folder."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.live = folder / FLAGS_FILE
        self.backup = folder / f"{FLAGS_FILE}.bak"
        # An exact copy of what this app wrote. It tells our file apart from
        # the user's own, even after the app or the PC restarts.
        self.marker = folder / f"{FLAGS_FILE}.optimizer"

    def is_ours(self) -> bool:
        return (
            self.marker.is_file()
            and self.live.is_file()
            and self.live.read_bytes() == self.marker.read_bytes()
        )

    def apply(self, flags: Mapping[str, str]) -> None:
        """Add flags to the user's own ones. Ours win where both set one."""
        self.folder.mkdir(parents=True, exist_ok=True)
        if not self.is_ours():
            if self.backup.exists():  # an older backup: keep it, renamed
                stamp = time.strftime("%Y%m%d-%H%M%S")
                self.backup.replace(f"{self.backup}.{stamp}")
            if self.live.exists():
                self.backup.write_bytes(self.live.read_bytes())
        text = flags_json({**self._own_flags(), **flags})
        write_text(self.marker, text)
        write_text(self.live, text)

    def _own_flags(self) -> dict[str, object]:
        try:
            data = json.loads(self.backup.read_text("utf-8-sig"))
        except (OSError, ValueError):
            return {}  # none, or not readable: the backup still keeps it
        return data if isinstance(data, dict) else {}

    def holds(self, flags: Mapping[str, str]) -> bool:
        """Is the file exactly what apply(flags) would write?"""
        try:
            live = self.live.read_text("utf-8")
        except (OSError, ValueError):
            return False
        return live == flags_json({**self._own_flags(), **flags})

    def restore(self) -> str:
        """Undo apply(). Returns 'restored', 'removed' or 'edited'."""
        if not self.is_ours():
            # Someone changed or deleted the file since. Leave it alone.
            self.marker.unlink(missing_ok=True)
            return "edited"
        if self.backup.exists():
            self.backup.replace(self.live)
            result = "restored"
        else:
            self.live.unlink()
            result = "removed"
        self.marker.unlink()
        return result


def all_flag_files() -> list[FlagFiles]:
    """Every place that may hold our flags, old Roblox versions included."""
    folders = [install.flags for install in detect_installs()]
    folders += [folder / "ClientSettings" for folder in roblox_version_dirs()]
    return [FlagFiles(folder) for folder in dict.fromkeys(folders)]


def _parts(config: Config) -> set[str]:
    """Which switches have flags in place."""
    saved: list[object] = config.account("flag_parts", [])
    if saved or config.has_account("flag_parts"):
        return {part for part in saved if isinstance(part, str)}
    # Version 1 only had Low-FPS Mode and did not write this down.
    ours = any(files.is_ours() for files in all_flag_files())
    capped = RobloxSettingsFile(config).is_applied((FPS_CAP,))
    return {"low_fps"} if ours or capped else set()


def _wanted_flags(parts: set[str], config: Config) -> dict[str, str]:
    flags = dict(LOW_FPS_FLAGS) if "low_fps" in parts else {}
    if "custom_flags" in parts:
        flags.update(custom_flags(config))
    return flags


def _set_part(part: str, enabled: bool, config: Config) -> list[str]:
    """Add or remove one switch's flags. Returns restore() results."""
    parts = _parts(config)
    if enabled:
        parts.add(part)
    else:
        parts.discard(part)
    results: list[str] = []
    if parts:
        flags = _wanted_flags(parts, config)
        # Saved first: if writing stops halfway, the next start notices.
        config.set_account("flag_parts", sorted(parts))
        for install in detect_installs():
            FlagFiles(install.flags).apply(flags)
    else:
        # Every folder, in case Roblox updated while this was on.
        results = [
            files.restore() for files in all_flag_files() if files.marker.exists()]
        config.set_account("flag_parts", [])
    return results


def part_state(part: str, config: Config) -> str:
    """Read one switch from disk: 'on', 'outdated' or 'off'.

    'outdated' means a Roblox update dropped the flags.
    """
    if part not in _parts(config):
        return "off"
    installs = detect_installs()
    return "on" if installs and FlagFiles(installs[0].flags).is_ours() else "outdated"


class Status(NamedTuple):
    """A short label for one switch, and what is behind it."""
    label: str
    detail: str
    good: bool


PENDING = "Pending restart"


def file_status(key: str, config: Config, running: bool) -> Status:
    """How much of a file switch that is ON has really reached Roblox.

    It goes by what Roblox's files say now, never by what was asked for.
    Roblox reads them when it starts, and other programs can change them too.
    """
    if key != "graphics" and part_state(key, config) == "outdated":
        return Status(
            "Not active", "the FastFlags are gone from Roblox's folder, usually after "
            "an update. Close Roblox, then switch this off and on", False)
    detail = ""
    if key != "custom_flags":
        wanted = cap_values(config) if key == "low_fps" else graphics_values(config)
        name = next(iter(wanted))
        now = RobloxSettingsFile(config).read((name,)).get(name)
        show = cap_text if key == "low_fps" else quality_text
        if now is None:
            return Status(
                "Not active", "Roblox's settings file is not ready. Open and close "
                "Roblox once", False)
        if now != wanted[name]:
            unit = "FPS cap" if key == "low_fps" else "graphics"
            detail = f"Roblox's file says {unit} {show(now)}, not {show(wanted[name])}"
    if not detail and key != "graphics":
        files = FlagFiles(detect_installs()[0].flags)
        if not files.holds(_wanted_flags(_parts(config), config)):
            detail = "the new FastFlags are not in Roblox's file yet"
    if detail:
        return Status(PENDING, f"{detail}. Close Roblox, then start it again", False)
    if running:
        return Status("Applied", "", True)
    return Status("Saved", "used the next time Roblox starts", True)


NO_INSTALL = "no Roblox install found for this account"
FLAGS_EDITED = (
    f". {FLAGS_FILE} was changed by something else, so it was left as it is")


def set_low_fps(enabled: bool, config: Config) -> tuple[bool, str]:
    if roblox_pids():
        return False, "Close Roblox first so the FPS cap saves."
    settings = RobloxSettingsFile(config)
    values = cap_values(config)
    if enabled:
        if not detect_installs():
            return False, f"Low-FPS Mode: {NO_INSTALL}"
        _set_part("low_fps", True, config)
        try:
            settings.apply(values)
        except (OSError, ValueError) as exc:  # the flags are in, so stay ON
            return True, f"Low-FPS Mode ON, but FPS cap not set: {error_text(exc)}"
        return True, (
            f"Low-FPS Mode ON. FPS cap saved as {values[FPS_CAP]}, used the next time "
            "Roblox starts")

    results = _set_part("low_fps", False, config)
    message = "Low-FPS Mode OFF"
    cap = settings.restore(values).get(FPS_CAP)
    if cap is not None:
        message += f". FPS cap restored to {cap_text(cap)}"
    return True, message + (FLAGS_EDITED if "edited" in results else "")


def set_custom_flags(enabled: bool, config: Config) -> tuple[bool, str]:
    if roblox_pids():
        return False, "Close Roblox first so the FastFlags save."
    if not enabled:
        results = _set_part("custom_flags", False, config)
        return True, "Custom FastFlags OFF" + (
            FLAGS_EDITED if "edited" in results else "")
    flags = custom_flags(config)
    if not flags:
        return False, "Set at least one FastFlag first"
    installs = detect_installs()
    if not installs:
        return False, f"Custom FastFlags: {NO_INSTALL}"
    _set_part("custom_flags", True, config)
    names = ", ".join(install.name for install in installs)
    return True, f"Custom FastFlags ON ({len(flags)} set, saved for {names})"


# --------------------------------------------------------------------------
# Backups
# --------------------------------------------------------------------------
def settings_files() -> list[Path]:
    """The files a backup should hold."""
    return [
        roblox_dir() / XML_FILE, *(files.live for files in all_flag_files())]


def may_restore(path: Path) -> bool:
    """True only for Roblox's two settings files in their normal places."""
    if path.name == XML_FILE:
        return path.parent == roblox_dir()
    if path.name != FLAGS_FILE or path.parent.name != "ClientSettings":
        return False
    return any(path == files.live for files in all_flag_files())
