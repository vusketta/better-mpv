"""Regression contracts for the extracted playback-facing Qt bridge."""
import logging
import tempfile
import unittest
from unittest.mock import Mock, call

from PySide6.QtCore import Q_ARG, QMetaObject, Qt

from bridge import ControlBridge
from playback_bridge import PlaybackBridge
from player import default_state


class PlaybackBridgeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = ControlBridge(tmp.name, tmp.name, logger=logging.getLogger("test-playback-bridge"))
        self.addCleanup(self.app.shutdown)
        self.app._player_raw = dict(default_state(), running=True, connected=True, idle=False,
                                    embedded=True, path="sample.mkv")

    def test_inherited_qt_slots_signals_and_property_notifications(self):
        app = self.app
        self.assertIsInstance(app, PlaybackBridge)
        meta = app.metaObject()
        for signature in (
            "playShow(QString)", "playShowNext(QString)", "playEpisode(QString,QString,bool)",
            "playbackEpisodes()", "launchPlayer()", "quitMpv()", "togglePause()",
            "seek(double)", "seekBy(double)", "setVolume(double)", "toggleMute()",
            "videoKey(QString)", "setSpeed(double)", "holdSpeed(bool)",
            "setPicturePreset(QString)", "setPictureDeband(bool)", "selectAudio(int)",
            "selectSubtitle(QString)", "toggleSubtitles()", "playerAction(QString)",
            "skipAccept()", "skipCancel()", "nextEpisode()",
        ):
            self.assertGreaterEqual(meta.indexOfSlot(signature), 0, signature)
        for signature in ("playerChanged()", "playerPanelChanged()", "playFileReady()",
                          "playFinished(bool,QString)", "quitFinished()", "slidersReset()"):
            self.assertGreaterEqual(meta.indexOfSignal(signature), 0, signature)
        for prop, signal in {
            "player": "playerChanged", "playerTime": "playerChanged",
            "playbackSummary": "playerChanged", "embeddedVideo": "playerPanelChanged",
            "playerPanel": "playerPanelChanged", "playerIndicator": "playerPanelChanged",
        }.items():
            index = meta.indexOfProperty(prop)
            self.assertGreaterEqual(index, 0, prop)
            self.assertEqual(bytes(meta.property(index).notifySignal().name()).decode(), signal)
        # Exercise the inherited Qt meta-method rather than just Python attribute lookup.
        app.player_manager.command = Mock(return_value={})
        app._sync_player = Mock()
        self.assertTrue(QMetaObject.invokeMethod(app, "setVolume", Qt.DirectConnection,
                                                Q_ARG(float, 18.0)))
        app.player_manager.command.assert_called_once_with("volume", {"value": 18.0}, expected_path=None)
        app._sync_player.assert_called_once_with(remember_volume=True)

    def test_pending_command_coalescing_and_media_change_invalidation(self):
        app = self.app
        # Simulate one in-flight worker without launching threads.
        app._command_active = True
        app._enqueue_command("volume", {"value": 10})
        app._enqueue_command("volume", {"value": 35})
        app._enqueue_command("seek", {"position": 30})
        app._enqueue_command("seek", {"position": 55})
        app._enqueue_command("picture_preset", {"preset": "soft"})
        app._enqueue_command("speed_hold_start", {})
        app._enqueue_command("speed_hold_end", {})
        pending = list(app._pending_commands)
        self.assertEqual(pending[:3], [
            ("volume", {"value": 35}, None),
            ("seek", {"position": 55}, "sample.mkv"),
            ("picture_preset", {"preset": "soft"}, "sample.mkv"),
        ])
        self.assertEqual([cmd[0] for cmd in pending[3:]], ["speed_hold_start", "speed_hold_end"])
        app._discard_commands_for_media_change(True, "")
        self.assertEqual(list(app._pending_commands), pending)
        app._discard_commands_for_media_change(True, "sample.mkv")
        self.assertEqual([cmd[0] for cmd in app._pending_commands],
                         [cmd[0] for cmd in pending if cmd[2] is None])
        app._discard_commands_for_media_change(False, "sample.mkv")
        self.assertFalse(app._pending_commands)

    def test_explicit_picture_confirmation_rejects_stale_file(self):
        app = self.app
        confirmations = []
        app._pictureConfirmed.connect(lambda *args: confirmations.append(args))
        app._sync_player = Mock()
        app.player_manager.command = Mock(side_effect=[
            {"path": "different.mkv", "picturePreset": "soft"},
            {"path": "sample.mkv", "picturePreset": "soft"},
            {"path": "sample.mkv", "pictureDeband": True},
        ])
        app.setPicturePreset("soft")
        self.assertFalse(confirmations)
        app.setPicturePreset("soft")
        app.setPictureDeband(True)
        self.assertEqual(confirmations, [
            ("sample.mkv", "preset", "soft"), ("sample.mkv", "deband", True)
        ])
        self.assertEqual(app.player_manager.command.call_args_list, [
            call("picture_preset", {"preset": "soft", "remember": True}, expected_path="sample.mkv"),
            call("picture_preset", {"preset": "soft", "remember": True}, expected_path="sample.mkv"),
            call("picture_deband", {"enabled": True, "remember": True}, expected_path="sample.mkv"),
        ])

    def test_busy_signal_clears_queue_and_defers_speed_release(self):
        app = self.app
        app._command_active = True
        app._enqueue_command("seek", {"position": 30})
        app._player_busy = True
        app.busyChanged.emit()
        self.assertFalse(app._pending_commands)
        app._command = Mock()
        app.holdSpeed(False)
        self.assertTrue(app._release_speed_when_idle)
        app._command.assert_not_called()
        app._player_busy = False
        app.busyChanged.emit()
        self.assertFalse(app._release_speed_when_idle)
        app._command.assert_called_once_with("speed_hold_end")
