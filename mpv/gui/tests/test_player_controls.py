"""Synthetic IPC and offscreen desktop checks for playback rate and volume."""
import tempfile
import unittest
from unittest.mock import Mock

from player import PlayerError, PlayerManager
from ui_fixture import WindowTests
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest


class ControlsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.player = PlayerManager({"control_dir": tmp.name})
        self.values = {"path": "one.mkv", "speed": 1.25, "pause": False}
        self.ipc = Mock()
        self.ipc.get_property.side_effect = self.values.get

    def test_speed_accepts_only_finite_supported_values(self):
        for value in (0.4, 3.1, float("nan"), True, "unknown"):
            with self.subTest(value=value), self.assertRaises(PlayerError):
                self.player._dispatch(self.ipc, "speed", {"value": value})
        self.ipc.command.assert_not_called()
        for value in (0.5, 1.35, 3.0):
            self.player._dispatch(self.ipc, "speed", {"value": value})
            self.ipc.command.assert_called_with(["set_property", "speed", value])

    def test_hold_restores_old_rate_once(self):
        self.player._dispatch(self.ipc, "speed_hold_start", {})
        self.player._dispatch(self.ipc, "speed_hold_start", {})
        self.ipc.command.assert_called_once_with(["set_property", "file-local-options/speed", 2.0])
        self.player._dispatch(self.ipc, "speed_hold_end", {})
        self.player._dispatch(self.ipc, "speed_hold_end", {})
        self.ipc.command.assert_called_with(["set_property", "file-local-options/speed", 1.25])
        self.assertEqual(self.ipc.command.call_count, 2)

    def test_hold_never_changes_new_file_or_paused_player(self):
        self.values.update(pause=True)
        self.player._dispatch(self.ipc, "speed_hold_start", {})
        self.ipc.command.assert_not_called()
        self.values.update(pause=False, speed=2.25)
        self.player._dispatch(self.ipc, "speed_hold_start", {})
        self.ipc.command.assert_called_once_with(["set_property", "file-local-options/speed", 3.0])
        self.values.update(path="two.mkv")
        self.player._dispatch(self.ipc, "speed_hold_end", {})
        self.assertEqual(self.ipc.command.call_count, 1)

    def test_preferred_volume_preserves_zero_and_respects_override(self):
        self.assertFalse(any(arg.startswith("--volume=") for arg in self.player._build_args("mpv", "pipe")))
        self.player.preferred_volume = 0.0
        self.assertIn("--volume=0.00", self.player._build_args("mpv", "pipe"))
        self.player.extra_args = ["--volume=67"]
        self.assertEqual([x for x in self.player._build_args("mpv", "pipe") if x.startswith("--volume=")], ["--volume=67"])


class UiControlsTests(WindowTests):
    def test_confirmed_zero_volume_retained_not_disconnected_default(self):
        app = self.app
        self.raw.update(volume=35, volume_confirmed=True, pid=111)
        app._sync_player()
        self.assertNotIn("player_volume", app.journal.options)
        self.raw["volume"] = 0
        app.setVolume(0)
        self.assertEqual(app.journal.options["player_volume"], 0)
        self.assertEqual(app.player_manager.preferred_volume, 0)
        self.assertEqual(app.journal.backup_data()["options"]["player_volume"], 0)
        self.raw.update(volume=100, volume_confirmed=False, connected=False)
        app._sync_player()
        self.assertEqual(app.journal.options["player_volume"], 0)

    def test_mouse_hold_and_release_without_pause(self):
        self.raw.update(embedded=True, paused=False)
        self.app._sync_player()
        self.app.navigate("player")
        QTest.qWait(70)
        self.window.requestActivate()
        QTest.qWait(30)
        slot = self.find("objectName", "videoSlot")
        point = slot.mapToScene(slot.boundingRect().center()).toPoint()
        self.commands.clear()
        QTest.mousePress(self.window, Qt.LeftButton, Qt.NoModifier, point)
        QTest.qWait(500)
        QTest.mouseRelease(self.window, Qt.LeftButton, Qt.NoModifier, point)
        QTest.qWait(500)
        self.assertIn(("speed_hold_start", {}), self.commands)
        self.assertIn(("speed_hold_end", {}), self.commands)
        self.assertNotIn(("play_pause", {}), self.commands)

    def test_embedded_speed_menu_and_hold_space(self):
        self.raw.update(embedded=True, paused=False, speed=1.25)
        self.app._sync_player()
        self.app.navigate("player")
        QTest.qWait(70)
        self.window.requestActivate()
        QTest.qWait(30)
        QTest.keyClick(self.window, Qt.Key_F11)
        QTest.qWait(40)
        self.assertTrue(self.window.property("cinema"))
        self.commands.clear()
        QTest.keyPress(self.window, Qt.Key_Space)
        QTest.qWait(500)
        QTest.keyRelease(self.window, Qt.Key_Space)
        QTest.qWait(30)
        self.assertIn(("speed_hold_start", {}), self.commands)
        self.assertIn(("speed_hold_end", {}), self.commands)
        self.assertNotIn(("play_pause", {}), self.commands)
        self.commands.clear()
        QTest.keyClick(self.window, Qt.Key_Space)
        QTest.qWait(40)
        self.assertIn(("play_pause", {}), self.commands)
        self.commands.clear()
        self.click(self.find("objectName", "playback-speed"))
        self.click(self.find("objectName", "speed-rate-1.5"))
        self.assertIn(("speed", {"value": 1.5}), self.commands)
        self.click(self.find("objectName", "playback-speed"))
        custom = self.find("objectName", "custom-playback-rate")
        custom.setProperty("text", "1,35")
        custom.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key_Return)
        QTest.qWait(40)
        self.assertIn(("speed", {"value": 1.35}), self.commands)


if __name__ == "__main__":
    unittest.main()
