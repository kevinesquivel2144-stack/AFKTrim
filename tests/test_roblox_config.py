from __future__ import annotations

import json
import unittest
from unittest import mock

from core.roblox_config import (
    ALLOWLIST, LOW_FPS_FLAGS, bootstrapper_dirs, check_flags, custom_flags,
    detect_installs, may_restore, part_state, set_custom_flags, set_graphics,
    set_low_fps, settings_files)
from core.system import BackupManager
from tests.helpers import XML, RobloxFolderCase


class FlagTests(unittest.TestCase):
    def test_values_become_what_roblox_expects(self) -> None:
        check = check_flags({
            "FFlagDebugSkyGray": True, "DFIntDebugFRMQualityLevelOverride": " 03 "})
        self.assertEqual(check.accepted, {
            "FFlagDebugSkyGray": "True", "DFIntDebugFRMQualityLevelOverride": "3"})
        self.assertEqual(check.rejected, {})

    def test_everything_else_is_refused(self) -> None:
        bad = {
            "DFIntTaskSchedulerTargetFps": 999,      # not on the allowlist
            "DFIntTextureQualityOverride": 1,        # only for Low-FPS Mode
            "FIntDebugForceMSAASamples": 3,          # 1, 2 or 4
            "FIntFRMMaxGrassDistance": -1,
            "FFlagDebugSkyGray": "maybe",
        }
        check = check_flags(bad)
        self.assertEqual(check.accepted, {})
        self.assertEqual(set(check.rejected), set(bad))

    def test_only_one_renderer(self) -> None:
        check = check_flags({
            "FFlagDebugGraphicsPreferVulkan": True,
            "FFlagDebugGraphicsPreferOpenGL": True})
        self.assertEqual(len(check.accepted), 1)

    def test_low_fps_mode_stays_on_the_allowlist(self) -> None:
        self.assertLessEqual(set(LOW_FPS_FLAGS), set(ALLOWLIST))

    def test_a_list_is_not_a_flag_list(self) -> None:
        with self.assertRaises(ValueError):
            check_flags(["FFlagDebugSkyGray"])


class FileTests(RobloxFolderCase):
    def flags(self) -> dict[str, str]:
        file = self.version / "ClientSettings" / "ClientAppSettings.json"
        data: dict[str, str] = json.loads(file.read_text())
        return data

    def test_low_fps_changes_one_number_and_puts_it_back(self) -> None:
        self.assertTrue(set_low_fps(True, self.config)[0])
        self.assertEqual(
            self.xml.read_text("utf-8"),
            XML.replace('"FramerateCap">-1', '"FramerateCap">30'))
        self.assertEqual(self.flags(), LOW_FPS_FLAGS)
        self.assertEqual(part_state("low_fps", self.config), "on")
        self.assertTrue(set_low_fps(False, self.config)[0])
        self.assertEqual(self.xml.read_text("utf-8"), XML)
        self.assertEqual(list((self.version / "ClientSettings").iterdir()), [])

    def test_nothing_is_written_while_roblox_runs(self) -> None:
        with mock.patch("core.roblox_config.roblox_pids", return_value=[1]):
            for change in (set_low_fps, set_graphics, set_custom_flags):
                self.assertFalse(change(True, self.config)[0])
        self.assertEqual(self.xml.read_text("utf-8"), XML)

    def test_damaged_xml_is_left_alone(self) -> None:
        broken = XML.replace("</roblox>", "")
        self.xml.write_text(broken, "utf-8")
        with self.assertRaises(ValueError):
            set_graphics(True, self.config)
        self.assertEqual(self.xml.read_text("utf-8"), broken)

    def test_both_flag_switches_share_one_file(self) -> None:
        self.config.set_account("custom_flags", {"FFlagDebugSkyGray": "True"})
        set_low_fps(True, self.config)
        set_custom_flags(True, self.config)
        self.assertEqual(self.flags(), {**LOW_FPS_FLAGS, "FFlagDebugSkyGray": "True"})
        set_low_fps(False, self.config)
        self.assertEqual(self.flags(), custom_flags(self.config))
        self.assertEqual(part_state("low_fps", self.config), "off")
        self.assertEqual(part_state("custom_flags", self.config), "on")

    def test_bloxstrap_keeps_its_own_flags(self) -> None:
        folder = self.root / "Bloxstrap" / "Modifications" / "ClientSettings"
        folder.mkdir(parents=True)
        own = '{"FFlagMine": "True"}'
        file = folder / "ClientAppSettings.json"
        file.write_text(own)
        self.assertEqual(list(bootstrapper_dirs()), ["Bloxstrap"])
        set_low_fps(True, self.config)
        self.assertEqual(json.loads(file.read_text())["FFlagMine"], "True")
        set_low_fps(False, self.config)
        self.assertEqual(file.read_text(), own)

    def test_state_from_version_1(self) -> None:
        """Version 1 left files and originals, but no list of flag switches."""
        folder = self.version / "ClientSettings"
        folder.mkdir()
        for name in ("ClientAppSettings.json", "ClientAppSettings.json.optimizer"):
            (folder / name).write_text(json.dumps(LOW_FPS_FLAGS, indent=2))
        self.xml.write_text(XML.replace('Cap">-1', 'Cap">30'), "utf-8")
        self.config.set_account("xml_originals", {"FramerateCap": -1})
        self.assertEqual(part_state("low_fps", self.config), "on")
        self.assertEqual(part_state("custom_flags", self.config), "off")
        self.assertTrue(set_low_fps(False, self.config)[0])
        self.assertEqual(self.xml.read_text("utf-8"), XML)
        self.assertEqual(list(folder.iterdir()), [])

    def test_a_roblox_update_is_noticed(self) -> None:
        set_low_fps(True, self.config)
        self.new_version("version-two")
        self.assertEqual(part_state("low_fps", self.config), "outdated")

    def test_flags_changed_by_someone_else_stay(self) -> None:
        set_low_fps(True, self.config)
        file = detect_installs()[0].flags / "ClientAppSettings.json"
        file.write_text('{"mine": 1}')
        self.assertIn("left as it is", set_low_fps(False, self.config)[1])
        self.assertEqual(file.read_text(), '{"mine": 1}')

    def test_backups(self) -> None:
        manager = BackupManager(self.root / "b", settings_files, may_restore)
        first = manager.create()
        assert first is not None
        self.assertIsNone(manager.create())  # nothing has changed
        set_graphics(True, self.config)
        self.assertIsNotNone(manager.create())
        self.assertEqual(len(manager.list()), 2)
        self.assertEqual(manager.list()[-1], first)
        self.assertEqual(manager.restore(first), 1)
        self.assertEqual(self.xml.read_text("utf-8"), XML)

    def test_a_backup_cannot_write_elsewhere(self) -> None:
        self.assertTrue(may_restore(self.xml))
        for path in (
            self.root / "other.txt", self.root / self.xml.name,
            self.root / "x" / "ClientSettings" / "ClientAppSettings.json",
        ):
            self.assertFalse(may_restore(path))


if __name__ == "__main__":
    unittest.main()
