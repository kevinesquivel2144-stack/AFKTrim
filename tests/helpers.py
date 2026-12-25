"""A throw-away Roblox folder, so no test touches the real one."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core.config import Config

XML = """<roblox>
<Item><Properties>
<int name="FramerateCap">-1</int>
<token name="SavedQualityLevel">0</token>
<int name="GraphicsQualityLevel">5</int>
<float name="MasterVolume">0.5</float>
</Properties></Item></roblox>
"""


class RobloxFolderCase(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.roblox = self.root / "Roblox"
        self.version = self.roblox / "Versions" / "version-one"
        self.version.mkdir(parents=True)
        (self.version / "RobloxPlayerBeta.exe").write_bytes(b"")
        self.xml = self.roblox / "GlobalBasicSettings_13.xml"
        self.xml.write_text(XML, "utf-8")
        for patch in (
            mock.patch.dict(os.environ, {
                "LOCALAPPDATA": str(self.root), "USERNAME": "tester",
                "ProgramFiles(x86)": str(self.root / "none")}),
            mock.patch("core.config.app_dir", return_value=self.root),
            mock.patch("core.system.local_app_data", return_value=self.root),
            mock.patch("core.roblox_config.roblox_pids", return_value=[]),
            mock.patch("core.roblox_config._registry_text", return_value=""),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.config = Config()

    def new_version(self, name: str) -> Path:
        """What a Roblox update does: a new folder, without our flags."""
        folder = self.roblox / "Versions" / name
        folder.mkdir()
        (folder / "RobloxPlayerBeta.exe").write_bytes(b"")
        self.version.joinpath("RobloxPlayerBeta.exe").unlink()
        return folder
