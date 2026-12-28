from ui_fixture import WindowTests
import threading
import os
from unittest.mock import patch
from pathlib import Path
from PySide6.QtCore import QObject, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest


class PlaybackTests(WindowTests):
    def test_available_episode_opens_player_after_check(self):
        app = self.app
        with patch.object(app.player_manager, "play") as play:
            app.playEpisode(self.first, "", True)
            self.wait_for(lambda: not app._player_busy)
            play.assert_called_once_with(self.first, 0.0)
            self.assertEqual(app.page, "player")

    def test_slow_missing_file_keeps_window_responsive_and_skips_player(self):
        app = self.app
        original_page = app.page
        entered = threading.Event()
        release = threading.Event()
        check = os.path.isfile
        errors = []
        app.toast.connect(lambda message, level: errors.append(level))

        def slow_check(path):
            if path != self.first:
                return check(path)
            entered.set()
            release.wait(3)
            return False

        with patch("os.path.isfile", side_effect=slow_check), patch.object(app.player_manager, "play") as play:
            try:
                app.playEpisode(self.first, "", False)
                self.wait_for(entered.is_set)
                self.assertTrue(app._player_busy)
                self.assertEqual(app.page, original_page)
            finally:
                release.set()
            self.wait_for(lambda: not app._player_busy)
            play.assert_not_called()
            self.assertIn("error", errors)
            self.assertEqual(app.page, original_page)

    def test_slider_recovers_after_rejected_command_with_unchanged_state(self):
        self.app.navigate("player")
        QTest.qWait(30)
        def reject(*args, **kwargs):
            raise RuntimeError("rejected")
        self.app.player_manager.command = reject
        self.app.enable_async_commands()
        for maximum, expected in ((900, 60), (100, 35)):
            slider = self.find("to", maximum)
            with self.assertLogs("test", level="ERROR"):
                self.click(slider)
                self.wait_for(lambda: not self.app._command_active)
            self.assertEqual(slider.property("value"), expected)

    def test_volume_above_100_and_unknown_duration(self):
        self.raw.update(volume=125, duration=0)
        self.app.navigate("player")
        QTest.qWait(30)
        self.find("text", "125%")
        slider = self.find("dragPath", "")
        self.assertFalse(slider.isEnabled())
        self.assertEqual(slider.property("value"), 0)

    def test_sliders_update_immediately_when_range_grows(self):
        self.app.navigate("player")
        QTest.qWait(30)
        for duration, position, volume in [(0, 0, 35), (1600, 1300, 145), (1800, 1630, 180)]:
            self.raw.update(duration=duration, position=position, volume=volume, paused=True)
            self.app._sync_player()
            QTest.qWait(20)
            self.assertEqual(self.find("stepSize", 0.1).property("value"), position)
            self.assertEqual(self.find("stepSize", 1).property("value"), volume)

    def test_current_episode_and_season(self):
        self.app.navigate("player")
        self.app.openCurrentShow()
        QTest.qWait(50)
        self.assertEqual(self.app.navSection, "player")
        self.find("isCurrent", True)
        self.click(self.find("text", "Сезон 2  0/1"))
        self.app._reload_library(True)
        QTest.qWait(50)
        self.find("season", 2)
        self.assertEqual(self.app.selectedEpisode(1, 0)["path"], self.second)

    def test_position_only_and_cross_file_drag(self):
        self.app.navigate("player")
        QTest.qWait(30)
        panel_changes = []
        self.app.playerPanelChanged.connect(lambda: panel_changes.append(True))
        for i in range(1, 41):
            self.raw["position"] = i
            self.app._sync_player()
        slider = self.find("to", 900)
        self.assertEqual(slider.property("value"), 40)
        self.assertEqual(self.app.player["remainingText"], "−14:20")
        self.assertFalse(panel_changes)
        point = slider.mapToScene(QPointF(slider.width() * 0.6, slider.height() / 2)).toPoint()
        QTest.mousePress(self.window, Qt.LeftButton, Qt.NoModifier, point)
        self.assertTrue(slider.property("pressed"))
        self.raw.update(position=5, path=self.second)
        self.app._sync_player()
        QTest.mouseRelease(self.window, Qt.LeftButton, Qt.NoModifier, point)
        self.assertFalse(self.commands)
        self.assertEqual(slider.property("value"), 5)

    def test_delayed_cache_clear_is_nonblocking(self):
        self.app.enable_async_scans()
        entered, release = threading.Event(), threading.Event()
        calls = []

        def delayed():
            calls.append(True)
            entered.set()
            release.wait(2)

        self.app.tmdb.clear_cache = delayed
        self.app.clearCache("posters")
        self.assertTrue(entered.wait(1))
        self.assertTrue(self.app.cacheBusy)
        self.app.clearCache("posters")
        self.app.navigate("library")
        self.assertEqual(self.app.page, "library")
        release.set()
        self.wait_for(lambda: not (self.app.cacheBusy or self.app._scan_active or self.app._status_active))
        self.assertEqual(len(calls), 1)

    def test_file_switch_discards_pending_seek(self):
        started, release = threading.Event(), threading.Event()

        def command(name, params, *, expected_path):
            if name == "next_episode":
                self.assertEqual(expected_path, self.raw["path"])
            self.commands.append((name, params))
            started.set()
            release.wait(2)

        self.app.player_manager.command = command
        self.app.enable_async_commands()
        self.app.nextEpisode()
        self.assertTrue(started.wait(1))
        self.app.seek(50)
        self.app.selectAudio(2)
        self.app.setVolume(35)
        self.app.setVolume(70)
        self.raw["path"] = self.second
        release.set()
        self.wait_for(lambda: not self.app._command_active)
        self.assertEqual(self.commands, [("next_episode", {}), ("volume", {"value": 70})])

    def test_drag_commits_once_on_release(self):
        self.app.navigate("player")
        QTest.qWait(40)
        for maximum, action in [(900, "seek"), (100, "volume")]:
            slider = self.find("to", maximum)
            point = slider.mapToScene(QPointF(slider.width() * 0.7, slider.height() / 2)).toPoint()
            QTest.mousePress(self.window, Qt.LeftButton, Qt.NoModifier, point)
            value = slider.property("value")
            self.raw.update(position=100, volume=10)
            self.app._sync_player()
            self.assertEqual(slider.property("value"), value)
            self.assertFalse(self.commands)
            QTest.mouseRelease(self.window, Qt.LeftButton, Qt.NoModifier, point)
            self.assertEqual(len(self.commands), 1)
            self.assertEqual(self.commands.pop()[0], action)

    def test_timeline_hover_thumbnail_preview(self):
        app = self.app

        class FakeThumbs:
            def __init__(self):
                self.requests = []
                self.cancels = []

            def request(self, path, position, token):
                self.requests.append((path, position, token))

            def cancel(self, reset=False):
                self.cancels.append(bool(reset))

            def shutdown(self):
                pass

        fake = FakeThumbs()
        app._thumbs = fake
        preview_png = Path(self.first).parents[2] / "preview.jpg"
        frame = QImage(32, 18, QImage.Format.Format_RGB32)
        frame.fill(Qt.black)
        self.assertTrue(frame.save(str(preview_png), "JPG"))
        preview_url = QUrl.fromLocalFile(str(preview_png)).toString()
        app.navigate("player")
        QTest.qWait(40)
        slider = self.find("stepSize", 0.1)
        card = self.window.findChild(QObject, "seekPreview")
        self.assertIsNotNone(card)
        self.assertFalse(card.isVisible())
        point = slider.mapToScene(QPointF(slider.width() * 0.5, slider.height() / 2)).toPoint()
        QTest.mouseMove(self.window, point)
        self.wait_for(lambda: bool(fake.requests))
        path, position, token = fake.requests[-1]
        self.assertGreater(token, 0)
        self.assertAlmostEqual(position, 450.0, delta=25.0, msg=str(fake.requests))
        self.assertTrue(card.isVisible())
        image = self.window.findChild(QObject, "seekPreviewImage")
        # Пока кадр в пути, курсор сдвинулся: новый запрос ждёт ответа на первый,
        # а после ответа автоматически запрашивается кадр для новой позиции.
        before = len(fake.requests)
        point2 = slider.mapToScene(QPointF(slider.width() * 0.7, slider.height() / 2)).toPoint()
        QTest.mouseMove(self.window, point2)
        QTest.qWait(130)
        self.assertEqual(len(fake.requests), before)
        app._thumbResult.emit({"token": token, "path": path, "time": position,
                               "url": preview_url, "ok": True})
        QTest.qWait(25)
        self.assertEqual(app.thumbnailPreview["token"], token)
        self.assertTrue(app.thumbnailPreview["ok"])
        self.assertEqual(image.property("source").toString(), "")
        self.wait_for(lambda: len(fake.requests) > before)
        path2, position2, token_latest = fake.requests[-1]
        self.assertGreater(token_latest, token)
        self.assertAlmostEqual(position2, 630.0, delta=30.0, msg=str(fake.requests))
        app._thumbResult.emit({"token": token_latest, "path": path2, "time": position2,
                               "url": preview_url, "ok": True})
        QTest.qWait(25)
        self.assertEqual(image.property("source").toString(), preview_url)
        self.wait_for(lambda: bool(image.property("visible")))
        self.assertTrue(card.isVisible())
        QTest.mouseMove(self.window, QPoint(6, 6))
        self.wait_for(lambda: bool(fake.cancels))
        QTest.qWait(20)
        self.assertFalse(card.isVisible())
        # Смена файла сбрасывает превью и отбрасывает устаревший ответ.
        token2 = app.requestThumbnail(300.0)
        self.assertGreater(token2, 0)
        app._thumbResult.emit({"token": token2, "path": self.raw["path"], "time": 300.0,
                               "url": preview_url, "ok": True})
        self.assertTrue(app.thumbnailPreview["ok"])
        self.raw["path"] = self.second
        app._sync_player()
        self.assertEqual(app.thumbnailPreview, {})
        self.assertIn(True, fake.cancels)
        app._thumbResult.emit({"token": token2, "path": self.second, "time": 300.0,
                               "url": preview_url, "ok": True})
        self.assertEqual(app.thumbnailPreview, {})

    def test_grid_at_end_after_history_change(self):
        self.app.navigate("library")
        QTest.qWait(40)
        grid = self.find("reuseItems", True)
        grid.positionViewAtEnd()
        QTest.qWait(40)
        end = grid.property("contentY")
        self.assertGreater(end, 0)
        history = Path(self.app.settings["resume_state_file"])
        history.write_text('{"entries":[]}', encoding="utf-8")
        self.app._reload_library()
        QTest.qWait(40)
        self.assertAlmostEqual(grid.property("contentY"), end, delta=2)
        self.assertEqual(self.app.counts["continue"], 0)
        self.click(self.find("title", "Sample 17"))
        self.assertEqual(self.app.selectedShow["folder"], "Sample 17")

    def test_track_changes_and_disabled_overlay(self):
        self.raw.update(tracks=[{"id": 2, "type": "audio", "lang": "ru", "title": "First"},
                                {"id": 4, "type": "sub", "lang": "en", "selected": True}])
        self.app.navigate("player")
        QTest.qWait(40)
        self.raw["tracks"] = [{"id": 3, "type": "audio", "lang": "en", "title": "Second"},
                              {"id": 4, "type": "sub", "lang": "en", "selected": True}]
        self.app._sync_player()
        QTest.qWait(40)
        self.click(self.find("text", "EN · Second"))
        self.click(self.find("text", "Выкл"))
        self.assertEqual(self.commands, [("audio", {"id": 3}), ("subtitle", {"id": "no"})])
        self.app._player_busy = True
        self.app.busyChanged.emit()
        self.click(self.find("section", "library"))
        self.assertEqual(self.app.page, "player")

    def test_offline_video_during_playback_keeps_resume_position(self):
        app = self.app
        path = Path(self.first)
        folder = path.parent.parent
        offline = folder.with_name("disconnected")
        app.navigate("player")
        self.raw.update(position=91, duration=900)
        app._sync_player()
        folder.rename(offline)
        try:
            app._reload_library(True)
            self.assertTrue(app.player["connected"])
            self.raw.update(running=False, connected=False, idle=True, path="")
            app._sync_player()
            self.assertIsNone(app._validate_play(self.first, None))
        finally:
            offline.rename(folder)
        app._reload_library(True)
        self.assertEqual(app._validate_play(self.first, None)[1], 60)

    def test_embedded_keys_and_countdown(self):
        self.raw.update(embedded=True, night={"seconds": 0})
        self.app._sync_player()
        self.app.navigate("player")
        QTest.qWait(70)
        self.window.requestActivate()
        QTest.qWait(30)
        self.commands.clear()
        QTest.keyClick(self.window, Qt.Key_F11)
        QTest.qWait(40)
        self.assertTrue(self.window.property("cinema"))
        QTest.keyPress(self.window, Qt.Key_H)
        QTest.keyRelease(self.window, Qt.Key_H)
        QTest.keyClick(self.window, Qt.Key_Escape)
        QTest.qWait(50)
        self.assertFalse(self.window.property("cinema"))
        QTest.keyClick(self.window, Qt.Key_B)
        self.assertEqual([cmd for cmd in self.commands if cmd[0].startswith("key")],
                         [("keydown", {"key": "h"}), ("keyup", {"key": "h"}),
                          ("keypress", {"key": "b"})])
        self.raw.update(idle=True, path="", night={"seconds": 7, "label": "S02E01"})
        self.app._sync_player()
        self.app._observe_playback()
        QTest.qWait(40)
        QTest.keyClick(self.window, Qt.Key_Escape)
        QTest.keyClick(self.window, Qt.Key_Return)
        self.assertEqual(self.commands[-2:], [("night-cancel", {}), ("night-play", {})])

    def test_fullscreen_episode_picker_and_slow_switch(self):
        app = self.app
        self.raw.update(embedded=True)
        app._sync_player()
        app.navigate("player")
        self.window.requestActivate()
        QTest.qWait(70)
        QTest.keyClick(self.window, Qt.Key_F11)
        QTest.qWait(50)
        self.click(self.find("objectName", "video-episodes"))
        self.assertTrue(self.find("objectName", "cinema-episode-0").property("checked"))
        self.click(self.find("objectName", "video-tracks"))
        self.assertFalse(self.window.property("episodesOpen"))
        self.assertTrue(self.window.property("tracksOpen"))
        QTest.keyClick(self.window, Qt.Key_Escape)
        QTest.keyClick(self.window, Qt.Key_E, Qt.ControlModifier)
        QTest.qWait(40)
        with patch.object(app, "_start_play") as start:
            QTest.keyClick(self.window, Qt.Key_Down)
            QTest.keyClick(self.window, Qt.Key_Return)
            start.assert_called_once_with(self.second, 0, app.latestCard["id"])
        self.assertFalse(self.window.property("episodesOpen"))
        app._player_busy = True
        app.busyChanged.emit()
        self.raw.update(path="", idle=True)
        app._sync_player()
        QTest.qWait(700)
        self.assertTrue(self.window.property("cinema"))
        self.raw.update(path=self.second, idle=False)
        app._on_play_finished(True, "")
        self.click(self.find("objectName", "video-episodes"))
        self.assertTrue(self.find("objectName", "cinema-episode-1").property("checked"))
        QTest.keyClick(self.window, Qt.Key_Escape)
        self.assertFalse(self.window.property("episodesOpen"))
        self.assertTrue(self.window.property("cinema"))
        QTest.keyClick(self.window, Qt.Key_Escape)
        self.assertFalse(self.window.property("cinema"))

    def test_fullscreen_episode_scroll_survives_library_refresh(self):
        for number in range(2, 32):
            Path(self.first).with_name(f"S01E{number:02}.mkv").touch()
        self.app._reload_library(True)
        self.raw.update(embedded=True)
        self.app._sync_player()
        self.app.navigate("player")
        self.window.requestActivate()
        QTest.qWait(70)
        QTest.keyClick(self.window, Qt.Key_F11)
        QTest.keyClick(self.window, Qt.Key_E, Qt.ControlModifier)
        QTest.qWait(60)
        episodes = self.find("objectName", "cinema-episodes")
        episodes.setProperty("contentY", 460.)
        QTest.qWait(40)
        self.assertAlmostEqual(episodes.property("contentY"), 460.)
        self.app.continueShowsChanged.emit()
        QTest.qWait(60)
        self.assertAlmostEqual(episodes.property("contentY"), 460.)

    def test_fullscreen_missing_episode_is_disabled(self):
        Path(self.second).unlink()
        self.app._reload_library(True)
        self.raw.update(embedded=True)
        self.app._sync_player()
        self.app.navigate("player")
        self.window.requestActivate()
        QTest.qWait(70)
        QTest.keyClick(self.window, Qt.Key_F11)
        QTest.qWait(50)
        self.click(self.find("objectName", "video-episodes"))
        missing = self.find("objectName", "cinema-episode-1")
        self.assertFalse(missing.isEnabled())
        self.assertIn("Нет на диске", missing.property("text"))
        with patch.object(self.app, "_start_play") as start:
            self.click(missing)
            start.assert_not_called()
        QTest.keyClick(self.window, Qt.Key_Escape)
        self.assertTrue(self.window.property("cinema"))

    def test_embedded_tracks_expand_from_transport(self):
        self.raw.update(embedded=True, tracks=[
            {"id": 2, "type": "audio", "lang": "ru", "title": "First"},
            {"id": 4, "type": "sub", "lang": "en", "selected": True},
        ])
        self.app._sync_player()
        self.app.navigate("player")
        video = self.find("objectName", "videoSlot")
        for width, height in ((1020, 700), (1400, 900)):
            self.window.resize(width, height)
            QTest.qWait(40)
            self.assertAlmostEqual(video.width() / video.height(), 16 / 9, delta=0.02)
        tracks = self.find("objectName", "video-tracks")
        picker = self.window.findChild(QObject, "embeddedTrackPicker")
        self.assertIsNotNone(picker)
        self.assertFalse(picker.isVisible())
        self.click(tracks)
        self.assertTrue(picker.isVisible())
        self.click(self.find("objectName", "player-show-tracks"))
        self.assertFalse(picker.isVisible())
        self.click(self.find("objectName", "player-show-episodes"))
        self.assertEqual(self.app.page, "show")
        self.app.goBack()
        self.assertEqual(self.app.page, "player")

    def test_failed_quit_is_reported(self):
        self.app.navigate("player")
        errors = []
        self.app.toast.connect(lambda message, kind: errors.append(kind))
        self.app.player_manager.quit = lambda: None
        self.app.quitMpv()
        self.wait_for(lambda: not self.app.playerBusy)
        self.assertEqual(errors, ["error"])

    def test_playback_commands_and_season_deletion(self):
        app = self.app
        app.openShow(app.latestCard["id"])
        QTest.qWait(50)
        play = []
        app._start_play = lambda path, position, key: play.append((path, position))
        app.playShow(app.latestCard["id"])
        app.playShowNext(app.latestCard["id"])
        app.playEpisode(self.first, app.latestCard["id"], True)
        self.assertEqual(play, [(self.first, 60), (self.second, 0), (self.first, 0)])
        self.click(self.find("text", "Сезон 2  0/1"))
        Path(self.second).unlink()
        app._reload_library(True)
        QTest.qWait(40)
        self.find("season", 2)
        self.assertTrue(app.selectedEpisode(1, 0)["missing"])
        self.assertFalse(app.selectedShow["progress"]["showNext"])
        app.playShowNext(app.selectedShow["id"])
        self.assertEqual(len(play), 3)
