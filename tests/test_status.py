"""Honest results: what really worked, for which process, and what comes back."""

from __future__ import annotations

import unittest
from unittest import mock

from core import system
from core.helpers import for_each_pid
from core.optimizer import Keeper
from core.roblox_config import (
    PENDING, file_status, set_custom_flags, set_graphics, set_low_fps)
from core.system import POWER_SAVER, saved_power_plan, set_power_plan
from tests.helpers import RobloxFolderCase

OWN_PLAN = "11111111-2222-3333-4444-555555555555"


def refuse_13(pid: int) -> None:
    if pid == 13:
        raise PermissionError(13, "Access is denied")


class PidTests(unittest.TestCase):
    def test_one_protected_process_does_not_stop_the_others(self) -> None:
        done, errors = for_each_pid([1, 13, 2], refuse_13)
        self.assertEqual(list(done), [1, 2])
        self.assertIn("PID 13: access denied", errors[13])
        self.assertIn("administrator", errors[13])

    def test_keeper_knows_which_ones_failed(self) -> None:
        undone: list[int] = []
        keeper = Keeper("Test", "Roblox", refuse_13, undone.append, lambda *_: None)
        self.assertIn("Test ON (PIDs 1, 2); PID 13", keeper.switch(True, [1, 13, 2]))
        self.assertEqual(list(keeper.failed), [13])
        self.assertEqual(keeper.keep([1, 13, 2], keeper.applied), [])  # not again
        self.assertEqual(keeper.switch(False, [1, 13, 2]), "Test OFF (PIDs 1, 2)")
        self.assertEqual((undone, keeper.failed), ([1, 2], {}))
        keeper.switch(True, [13])
        keeper.forget_closed([1])
        self.assertEqual(keeper.failed, {})


class FileStatusTests(RobloxFolderCase):
    def set_cap(self, old: int, new: int) -> None:
        text = self.xml.read_text("utf-8")
        changed = text.replace(f'Cap">{old}<', f'Cap">{new}<')
        self.assertNotEqual(text, changed)
        self.xml.write_text(changed, "utf-8")

    def test_low_fps(self) -> None:
        set_low_fps(True, self.config)
        self.assertEqual(file_status("low_fps", self.config, True).label, "Applied")
        self.assertEqual(file_status("low_fps", self.config, False).label, "Saved")
        self.set_cap(30, 60)  # as when Roblox or a macro writes its own value
        status = file_status("low_fps", self.config, True)
        self.assertEqual((status.label, status.good), (PENDING, False))
        self.assertIn("says FPS cap 60, not 30", status.detail)
        set_low_fps(True, self.config)  # saving again must not forget the original
        self.assertEqual(file_status("low_fps", self.config, True).label, "Applied")
        set_low_fps(False, self.config)
        self.assertIn('Cap">-1<', self.xml.read_text("utf-8"))

    def test_a_new_number_waits_until_it_is_in_the_file(self) -> None:
        set_low_fps(True, self.config)
        self.config.set("low_fps_cap", 45)
        self.assertEqual(file_status("low_fps", self.config, True).label, PENDING)

    def test_graphics_and_flags(self) -> None:
        self.config.set_account("custom_flags", {"FFlagDebugSkyGray": "True"})
        set_graphics(True, self.config)
        set_custom_flags(True, self.config)
        for key in ("graphics", "custom_flags"):
            self.assertEqual(file_status(key, self.config, True).label, "Applied")
        self.config.set("graphics_level", 4)
        self.config.set_account("custom_flags", {"FFlagDebugSkyGray": "False"})
        for key in ("graphics", "custom_flags"):
            self.assertEqual(file_status(key, self.config, True).label, PENDING)

    def test_an_update_is_not_a_pending_restart(self) -> None:
        set_low_fps(True, self.config)
        self.new_version("version-two")
        self.assertEqual(file_status("low_fps", self.config, True).label, "Not active")


class PowerPlanTests(RobloxFolderCase):
    def setUp(self) -> None:
        super().setUp()
        self.plans = {OWN_PLAN: "My Gaming Plan (quiet)", POWER_SAVER: "Energiesparmodus"}
        self.active = OWN_PLAN
        for name, value in (("powercfg", self.powercfg), ("keep_awake", mock.Mock())):
            patch = mock.patch.object(system, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def powercfg(self, command: str, plan: str = "") -> str:
        if command == "/setactive":
            if plan not in self.plans:
                raise OSError("The power scheme does not exist")
            self.active = plan
        if command == "/list":
            return "\n".join(f"GUID: {g}  ({n})" for g, n in self.plans.items())
        return f"GUID des Energieschemas: {self.active}  ({self.plans[self.active]})\n"

    def test_the_exact_plan_comes_back(self) -> None:
        self.assertIn("My Gaming Plan (quiet) comes", set_power_plan(True, self.config)[1])
        self.assertEqual(self.active, POWER_SAVER)
        self.assertEqual(
            saved_power_plan(self.config), (OWN_PLAN, "My Gaming Plan (quiet)"))
        message = set_power_plan(False, self.config)[1]
        self.assertEqual(self.active, OWN_PLAN)
        self.assertTrue(message.endswith("Back to My Gaming Plan (quiet)"))
        self.assertIsNone(saved_power_plan(self.config))

    def test_after_a_crash_the_first_plan_still_counts(self) -> None:
        set_power_plan(True, self.config)
        set_power_plan(True, self.config)  # the next start, still on Power saver
        set_power_plan(False, self.config)
        self.assertEqual(self.active, OWN_PLAN)

    def test_a_plan_chosen_since_replaces_an_old_record(self) -> None:
        set_power_plan(True, self.config)
        other = OWN_PLAN.replace("1", "9")
        self.plans[other] = "Other"
        self.active = other
        set_power_plan(True, self.config)
        set_power_plan(False, self.config)
        self.assertEqual(self.active, other)

    def test_nothing_is_guessed(self) -> None:
        applied, message = set_power_plan(False, self.config)
        self.assertTrue(applied)
        self.assertIn("No earlier plan was saved", message)
        self.assertEqual(self.active, OWN_PLAN)

    def test_a_deleted_plan_is_reported(self) -> None:
        set_power_plan(True, self.config)
        del self.plans[OWN_PLAN]
        applied, message = set_power_plan(False, self.config)
        self.assertTrue(applied)
        self.assertIn("My Gaming Plan (quiet) no longer exists", message)
        self.assertEqual(self.active, POWER_SAVER)

    def test_no_power_saver_on_this_pc(self) -> None:
        del self.plans[POWER_SAVER]
        applied, message = set_power_plan(True, self.config)
        self.assertFalse(applied)
        self.assertIn("My Gaming Plan (quiet) stays active", message)
        self.assertIsNone(saved_power_plan(self.config))

    def test_a_record_from_version_1(self) -> None:
        self.active = POWER_SAVER
        self.config.set_account("power_plan_before", OWN_PLAN)
        set_power_plan(False, self.config)
        self.assertEqual(self.active, OWN_PLAN)


if __name__ == "__main__":
    unittest.main()
