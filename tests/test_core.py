from __future__ import annotations

import json
import logging
import tempfile
import unittest
from pathlib import Path

from core.config import NUMBERS, Config
from core.link_hub import Hub
from core.logger import log, start_logging, stop_logging
from core.optimizer import Keeper, core_mask
from core.rejoin import LogTail, rejoin_uri
from tests.helpers import RobloxFolderCase


class LinkAddressTests(unittest.TestCase):
    def test_accepted(self) -> None:
        for text, expected in {
            "1537690962": "roblox://placeId=1537690962",
            "https://www.roblox.com/games/123/Some-Game": "roblox://placeId=123",
            "https://www.roblox.com/games/123/x?privateServerLinkCode=9876":
                "roblox://placeId=123&linkCode=9876",
            "https://www.roblox.com/share?code=abcdef123456&type=Server":
                "roblox://navigation/share_links?code=abcdef123456&type=Server",
        }.items():
            self.assertEqual(rejoin_uri(text), expected)

    def test_refused(self) -> None:
        for text in (
            "", "calc.exe", "file:///C:/x", "https://roblox.com.evil.net/games/1",
            'roblox://a" & calc', "http://example.com/games/123",
        ):
            with self.assertRaises(ValueError):
                rejoin_uri(text)


class LogTests(unittest.TestCase):
    LOST = "[FLog::Network] Sending disconnect with reason: 277\n"

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.file = Path(temporary.name, "0.1_Player.log")
        self.file.write_text(self.LOST)  # from before we started looking
        self.tail = LogTail(Path(temporary.name))

    def write(self, text: str) -> str:
        with self.file.open("a") as file:
            file.write(text)
        return self.tail.check()

    def test_old_lines_do_not_count(self) -> None:
        self.assertEqual([self.tail.check(), self.tail.check()], ["", ""])

    def test_a_loss_must_still_stand_at_the_next_check(self) -> None:
        self.assertEqual(self.write(self.LOST), "")
        self.assertIn("277", self.tail.check())

    def test_changing_servers_is_not_a_loss(self) -> None:
        self.write("[FLog::Network] Connection lost\n")
        self.assertEqual(self.write("[FLog::Output] ! Joining game 'x'\n"), "")
        self.assertEqual(self.tail.check(), "")

    def test_leaving_is_not_a_loss(self) -> None:
        self.write("[FLog::Network] Sending disconnect with reason: 285\n")
        self.write("[FLog::Network] Connection lost\n")
        self.assertEqual(self.tail.check(), "")

    def test_a_game_cannot_fake_a_loss(self) -> None:
        self.write("[FLog::Output] Error Code: 277\n")
        self.assertEqual(self.tail.check(), "")


class ConfigTests(RobloxFolderCase):
    def test_invalid_numbers_become_defaults(self) -> None:
        for value in (True, "800", 5, None):
            self.config.data["auto_trim_threshold_mb"] = value
            self.assertEqual(
                self.config.number("auto_trim_threshold_mb"),
                NUMBERS["auto_trim_threshold_mb"].default)

    def test_two_copies_do_not_undo_each_other(self) -> None:
        other = Config()
        self.config.set("macro_exe", "a")
        other.set("rdp_file", "b")
        saved = json.loads(self.config.path.read_text("utf-8"))
        self.assertEqual((saved["macro_exe"], saved["rdp_file"]), ("a", "b"))

    def test_a_damaged_file_is_kept(self) -> None:
        self.config.path.write_text("{oops", "utf-8")
        self.assertEqual(Config().data, {})
        self.assertTrue(self.config.path.with_name("config.json.bad").exists())


class OptimizerTests(unittest.TestCase):
    def test_core_mask_takes_the_highest(self) -> None:
        self.assertEqual(core_mask(0b1111, 2), 0b1100)
        self.assertEqual(core_mask(0b0101, 1), 0b0100)
        self.assertEqual(core_mask(0b11, 99), 0b11)
        self.assertEqual(core_mask(0b11, 0), 0b10)

    def test_keeper(self) -> None:
        said: list[tuple[str, bool]] = []

        def apply(pid: int) -> None:
            if pid == 13:
                raise PermissionError("no")

        keeper = Keeper(
            "Test", "Roblox", apply, lambda _pid: None,
            lambda text, ok: said.append((text, ok)))
        self.assertEqual(keeper.keep([1, 13], ()), [1])
        self.assertEqual([ok for _text, ok in said], [True, False])
        self.assertEqual(keeper.keep([13], ()), [])  # not tried again
        keeper.forget_closed([1])
        self.assertEqual(keeper.skipped, set())


class HubTests(unittest.TestCase):
    def setUp(self) -> None:
        self.hub = Hub("0" * 32, lambda: None, lambda *_picture: None)
        self.hub.heartbeat({"worker": "w", "pids": [1, "x", -5], "ram_mb": "lots"})

    def test_reports_are_cleaned(self) -> None:
        info = self.hub.view()[0].info
        self.assertEqual((info["pids"], info["ram_mb"]), ([1], 0))

    def test_only_known_commands(self) -> None:
        with self.assertRaises(ValueError):
            self.hub.queue("w", "format_disk")
        self.hub.queue("w", "trim_now")
        self.assertEqual(self.hub.take_commands("w"), ["trim_now"])
        self.assertEqual(self.hub.take_commands("w"), [])

    def test_no_picture_without_a_request(self) -> None:
        with self.assertRaises(ValueError):
            self.hub.picture({"worker": "w", "jpeg": ""})


class LoggerTests(unittest.TestCase):
    def test_file_and_live_feed(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            feed = start_logging(Path(folder, "logs"))
            lines: list[str] = []
            stop = feed.subscribe(lines.append)
            log.info("hello")
            log.debug("only in the file")
            stop()
            log.info("later")
            stop_logging()
            text = Path(folder, "logs", "afktrim.log").read_text("utf-8")
        self.assertEqual(len(lines), 1)
        self.assertRegex(lines[0], r"^\[\d\d:\d\d:\d\d\] hello$")
        self.assertEqual(len(feed.recent), 2)
        self.assertIn("only in the file", text)

    def tearDown(self) -> None:
        logging.raiseExceptions = True


if __name__ == "__main__":
    unittest.main()
