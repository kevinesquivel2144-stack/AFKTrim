"""Settings, saved in config.json.

{
  "macro_exe": "...", "roblox_exe": "...", "rdp_file": "...",
  "auto_trim_threshold_mb": 800, "launch_trim_delay_s": 50,
  "live_stats": true, "starfield": true,
  "accounts": {"<Windows user>": {"preset": "afk", "toggles": {...},
                                  "xml_originals": {"FramerateCap": 60},
                                  "rejoin_link": "...", "link": {...}}}
}

Switch states and XML originals are kept per Windows account, because the
main desktop and a macro RDP account can share one copy of this app.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple, TypeVar

from core import APP_ID, OLD_APP_IDS
from core.helpers import error_text, write_text
from core.system import app_dir, local_app_data

Value = TypeVar("Value")


class Number(NamedTuple):
    default: int
    allowed: range


NUMBERS = {
    "auto_trim_threshold_mb": Number(800, range(100, 64001)),
    "launch_trim_delay_s": Number(50, range(5, 601)),
    "low_fps_cap": Number(30, range(10, 241)),
    "graphics_level": Number(1, range(1, 11)),
    "roblox_cpus": Number(max(1, (os.cpu_count() or 2) // 2), range(1, 65)),
}


class Config:
    def __init__(self) -> None:
        self.path = app_dir() / "config.json"
        self.notes: list[str] = []  # problems found while loading, for the log
        source = self.path
        if not self._can_write(self.path.parent):
            # For example Program Files: use the account's own folder instead.
            own = [
                local_app_data() / app_id / "config.json"
                for app_id in (APP_ID, *OLD_APP_IDS)
            ]
            self.path = own[0]
            source = next((path for path in own if path.exists()), source)
        self.user = os.environ.get("USERNAME") or "default"
        self.data: dict[str, Any] = self._read(source)

    @staticmethod
    def _can_write(folder: Path) -> bool:
        try:
            with tempfile.TemporaryFile(dir=folder):
                return True
        except OSError:
            return False

    def _read(self, path: Path) -> dict[str, Any]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except FileNotFoundError:
            return {}
        except OSError as exc:
            self.notes.append(f"Could not read config.json: {error_text(exc)}")
            return {}
        except ValueError:
            pass
        # Damaged content: keep a copy instead of overwriting it.
        self.notes.append("config.json was damaged. Old copy: config.json.bad")
        try:
            path.replace(f"{path}.bad")
        except OSError:
            pass
        return {}

    def _change(self, edit: Callable[[dict[str, Any]], None]) -> None:
        """Apply edit() in memory and to a fresh copy of the file.

        Re-reading first keeps changes made by a second copy of the app.
        """
        edit(self.data)
        # No file here yet: write everything, including settings that were
        # loaded from another folder.
        fresh = self._read(self.path) if self.path.exists() else self.data
        edit(fresh)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        write_text(self.path, json.dumps(fresh, indent=2))

    def set(self, key: str, value: object) -> None:
        self._change(lambda data: data.update({key: value}))

    def set_account(self, key: str, value: object) -> None:
        def edit(data: dict[str, Any]) -> None:
            if not isinstance(data.get("accounts"), dict):
                data["accounts"] = {}
            if not isinstance(data["accounts"].get(self.user), dict):
                data["accounts"][self.user] = {}
            data["accounts"][self.user][key] = value

        self._change(edit)

    def has_account(self, key: str) -> bool:
        accounts = self.data.get("accounts")
        section = accounts.get(self.user) if isinstance(accounts, dict) else None
        return isinstance(section, dict) and key in section

    def account(self, key: str, default: Value) -> Value:
        """A value for this Windows account, if it has the expected type."""
        accounts = self.data.get("accounts")
        section = accounts.get(self.user) if isinstance(accounts, dict) else None
        value = section.get(key) if isinstance(section, dict) else None
        return value if isinstance(value, type(default)) else default

    def file_path(self, key: str) -> str:
        path = self.data.get(key)
        return path if isinstance(path, str) else ""

    def number(self, key: str) -> int:
        """A whole number from the file, or its default if it is not valid."""
        value = self.data.get(key)
        if type(value) is int and value in NUMBERS[key].allowed:
            return int(value)
        return NUMBERS[key].default
