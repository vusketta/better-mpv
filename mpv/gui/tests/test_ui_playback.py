from ui_fixture import WindowTests
import threading
import os
from unittest.mock import patch
from pathlib import Path
from PySide6.QtCore import QObject, QPoint, QPointF, QRect, Qt, QUrl, Slot
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest


class PlaybackTests(WindowTests):
    def test_finish_time_shortcut(self):
        def check(enabled):
            self.commands.clear()
            QTest.keyClick(self.window, Qt.Key_T, Qt.ControlModifier)
            self.assertEqual(self.commands, [("keypress", {"key": "Ctrl+t"})] if enabled else [])

        self.raw.update(embedded=True)
        self.app._sync_player()
        self.app.navigate("library")
        self.window.requestActivate()
        QTest.qWait(70)
        check(False)
        self.app.navigate("player")
        QTest.qWait(70)
        self.assertTrue(self.window.property("live"))
        self.assertTrue(self.window.property("videoTarget"))
        check(True)
        QTest.keyClick(self.window, Qt.Key_F11)
        self.wait_for(lambda: self.window.property("cinema"))
        check(True)
        QTest.keyClick(self.window, Qt.Key_E, Qt.ControlModifier)
        self.assertTrue(self.window.property("episodesOpen"))
        check(False)
        QTest.keyClick(self.window, Qt.Key_Escape)
        QTest.keyClick(self.window, Qt.Key_Escape)
        self.wait_for(lambda: not self.window.property("cinema"))
        self.click(self.find("objectName", "video-mini"))
        self.assertTrue(self.window.property("miniPlayer"))
        check(True)
        self.click(self.find("objectName", "mini-speed"))
        self.assertTrue(self.window.property("speedMenuOpen"))
        check(False)
        QTest.keyClick(self.window, Qt.Key_Escape)
        QTest.keyClick(self.window, Qt.Key_Escape)
        self.wait_for(lambda: not self.window.property("miniPlayer"))
        self.app.navigate("library")
        QTest.qWait(70)
        check(False)
        search = self.find("placeholderText", "Поиск по библиотеке")
        self.click(search)
        self.assertTrue(search.hasActiveFocus())
        check(False)
        self.messages[:] = [msg for msg in self.messages
                            if msg != "This plugin does not support propagateSizeHints()"]

    def test_picture_picker_uses_file_controls_and_closes_in_fullscreen(self):
        self.raw.update(embedded=True, pictureSupported=True, picturePresets=['soft'],
                        picturePreset='off', pictureDeband=False)
        self.app._sync_player()
        self.app.navigate('player')
        self.window.requestActivate()
        QTest.qWait(70)
        self.click(self.find('objectName', 'video-picture'))
        self.assertTrue(self.window.property('pictureOpen'))
        self.assertFalse(self.find('objectName', 'picture-sharp').isEnabled())
        self.click(self.find('objectName', 'picture-soft'))
        self.click(self.find('objectName', 'picture-deband'))
        self.assertEqual(self.commands[-2:], [('picture_preset', {'preset': 'soft', 'remember': True}),
                            ('picture_deband', {'enabled': True, 'remember': True})])
        self.click(self.find('objectName', 'picture-close'))
        self.click(self.find('objectName', 'video-fullscreen'))
        QTest.qWait(70)
        self.click(self.find('objectName', 'video-picture'))
        self.assertTrue(self.window.property('pictureOpen'))
        QTest.keyClick(self.window, Qt.Key_Escape)
        self.assertFalse(self.window.property('pictureOpen'))
        self.assertTrue(self.window.property('cinema'))
        QTest.keyClick(self.window, Qt.Key_Escape)
        self.assertFalse(self.window.property('cinema'))

    def test_picture_preferences_only_confirmed_and_restore_per_anime(self):
        from media import normalize_key
        hit = self.app._episode_index[normalize_key(self.first)]
        hit["show"]["kind"] = "anime"
        key = "picture/" + hit["show"]["id"]
        self.raw.update(pictureSupported=True, picturePresets=["soft"], picturePreset="off", pictureDeband=False)
        self.app._sync_player()
        # A failed or cross-file command does not overwrite the saved choices.
        self.app._confirm_picture("picture_preset", {"preset": "soft", "remember": True},
                                  self.first, dict(self.raw, path="different", picturePreset="soft"))
        self.app._confirm_picture("picture_preset", {"preset": "soft", "remember": True},
                                  self.first, self.raw)
        self.assertNotIn(key, self.app.journal.options)
        self.app._confirm_picture("picture_preset", {"preset": "soft", "remember": True},
                                  self.first, dict(self.raw, picturePreset="soft"))
        self.app._confirm_picture("picture_deband", {"enabled": True, "remember": True},
                                  self.first, dict(self.raw, pictureDeband=True))
        self.assertEqual(self.app.journal.options[key], {"preset": "soft", "deband": True})
        self.assertEqual(self.app.journal.backup_data()["options"][key], {"preset": "soft", "deband": True})
        # The next episode inherits independently saved controls, once only.
        next_hit = self.app._episode_index[normalize_key(self.second)]
        next_hit["show"]["kind"] = "anime"
        new = dict(self.raw, path=self.second)
        self.commands.clear()
        self.app._restore_picture(new, next_hit)
        self.app._restore_picture(new, next_hit)
        self.assertEqual(self.commands[-2:], [("picture_preset", {"preset": "soft"}),
                                             ("picture_deband", {"enabled": True})])
        self.assertEqual(len(self.commands), 2)
        # Missing shader does not prevent independent debanding or erase the choice.
        self.app._picture_session = None
        self.commands.clear()
        self.app._restore_picture(dict(new, picturePresets=[]), next_hit)
        self.assertEqual(self.commands, [("picture_deband", {"enabled": True})])
        self.assertEqual(self.app.journal.options[key]["preset"], "soft")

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
        long_title = "Очень длинное название аудиодорожки " * 4 + "Другой формат"
        self.raw["tracks"] = [{"id": 3, "type": "audio", "lang": "en", "title": long_title},
                              {"id": 4, "type": "sub", "lang": "en", "selected": True}]
        self.app._sync_player()
        QTest.qWait(40)
        option = self.find("text", "EN · " + long_title)
        self.assertTrue(option.property("labelTruncated"))
        self.click(option)
        self.click(self.find("text", "Выкл"))
        self.assertEqual([(action, params["kind"], params["id"]) for action, params in self.commands],
                         [("series_track", "audio", 3), ("series_track", "sub", "no")])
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

    def test_picture_in_picture_restores_geometry_and_unpins_on_stop(self):
        class FakePin(QObject):
            def __init__(self):
                super().__init__()
                self.requests = []

            @Slot(bool, result=bool)
            def pinMiniPlayer(self, pinned):
                self.requests.append(pinned)
                return True

            @Slot(result=QRect)
            def miniPlayerGeometry(self):
                return QRect(40, 50, 480, 316)

        pin = FakePin()
        self.window.setProperty("miniController", pin)
        self.raw.update(embedded=True)
        self.app._sync_player()
        self.app.navigate("player")
        self.window.requestActivate()
        QTest.qWait(70)
        original_size = self.window.size()
        self.click(self.find("objectName", "video-mini"))
        self.assertTrue(self.window.property("miniPlayer"))
        self.assertEqual(self.window.width(), 480)
        self.assertEqual(self.window.height(), 316)
        self.assertEqual(pin.requests, [True, True])
        self.assertTrue(self.find("objectName", "miniPlayerBar").isVisible())
        # The same embedded scene remains the target; controls are outside its clip.
        self.assertTrue(self.window.property("videoTarget").isVisible())
        self.assertEqual(self.window.property("videoClip").height(),
                         self.window.property("videoTarget").height())
        self.assertLess(self.window.property("videoTarget").height(), self.window.height())
        self.commands.clear()
        self.click(self.find("objectName", "mini-play-pause"))
        self.assertTrue(self.commands)
        self.commands.clear()
        slider = self.find("objectName", "mini-seek")
        self.click(slider)
        self.assertEqual(self.commands[-1][0], "seek")
        QTest.keyClick(self.window, Qt.Key_Escape)
        QTest.qWait(60)
        self.assertFalse(self.window.property("miniPlayer"))
        self.assertEqual(self.window.size(), original_size)
        self.assertEqual(pin.requests, [True, True, False])

        self.click(self.find("objectName", "video-mini"))
        self.raw.update(idle=True, path="")
        self.app._sync_player()
        self.wait_for(lambda: not self.window.property("miniPlayer"))
        QTest.qWait(60)
        self.assertEqual(self.window.size(), original_size)
        self.assertEqual(pin.requests, [True, True, False, True, True, False])
        # Only the offscreen plugin lacks native size hints; no QML error is ignored.
        self.messages[:] = [msg for msg in self.messages
                            if msg != "This plugin does not support propagateSizeHints()"]

    def test_mini_player_preserves_speed_and_picture_controls(self):
        self.raw.update(embedded=True, paused=False, speed=1.25, pictureSupported=True,
                        picturePresets=["soft", "sharp", "upscale"], picturePreset="off",
                        pictureDeband=False)
        self.app._sync_player()
        self.app.navigate("player")
        self.window.requestActivate()
        QTest.qWait(70)
        self.click(self.find("objectName", "video-mini"))
        self.assertTrue(self.window.property("miniPlayer"))
        self.commands.clear()
        self.click(self.find("objectName", "mini-speed"))
        self.click(self.find("objectName", "speed-rate-1.5"))
        self.assertIn(("speed", {"value": 1.5}), self.commands)
        self.window.resize(320, 200)
        QTest.qWait(40)
        for name in ("mini-play-pause", "mini-seek", "mini-speed", "mini-picture", "mini-mute", "mini-restore"):
            item = self.find("objectName", name)
            point = item.mapToScene(item.boundingRect().center())
            self.assertGreaterEqual(point.x(), 0)
            self.assertLessEqual(point.x(), self.window.width())
        # Compact speed popup must keep all preset buttons and the custom field
        # inside the PiP window, not disappear above/left of the toolbar.
        self.click(self.find("objectName", "mini-speed"))
        for name in ("speed-rate-0.5", "speed-rate-0.75", "speed-rate-1",
                     "speed-rate-1.25", "speed-rate-1.5", "speed-rate-2",
                     "speed-rate-2.5", "speed-rate-3", "custom-playback-rate"):
            item = self.find("objectName", name)
            rect = item.mapRectToScene(item.boundingRect())
            self.assertGreaterEqual(rect.left(), 0, name)
            self.assertGreaterEqual(rect.top(), 0, name)
            self.assertLessEqual(rect.right(), self.window.width(), name)
            self.assertLessEqual(rect.bottom(), self.window.height(), name)
        self.click(self.find("objectName", "speed-rate-0.5"))
        self.assertIn(("speed", {"value": 0.5}), self.commands)
        self.click(self.find("objectName", "mini-picture"))
        self.assertTrue(self.window.property("pictureOpen"))
        picker = self.window.property("videoOverlay")
        self.assertTrue(picker.isVisible())
        self.assertLessEqual(picker.height(), self.window.property("videoTarget").height())
        scroll = self.find("objectName", "picture-settings-scroll")
        self.assertGreater(scroll.property("contentHeight"), scroll.height())
        deband = self.find("objectName", "picture-deband")
        scroll.setProperty("contentY", min(deband.y(), scroll.property("contentHeight") - scroll.height()))
        QTest.qWait(40)
        self.click(deband)
        self.assertIn(("picture_deband", {"enabled": True, "remember": True}), self.commands)
        QTest.keyClick(self.window, Qt.Key_Escape)
        QTest.qWait(40)
        self.assertFalse(self.window.property("pictureOpen"))
        self.assertTrue(self.window.property("miniPlayer"))
        QTest.keyClick(self.window, Qt.Key_Escape)
        QTest.qWait(60)
        self.assertFalse(self.window.property("miniPlayer"))
        self.messages[:] = [msg for msg in self.messages
                            if msg != "This plugin does not support propagateSizeHints()"]

    def test_picture_in_picture_from_fullscreen_restores_fullscreen(self):
        self.raw.update(embedded=True)
        self.app._sync_player()
        self.app.navigate("player")
        self.window.requestActivate()
        QTest.qWait(70)
        original_size = self.window.size()
        QTest.keyClick(self.window, Qt.Key_F11)
        QTest.qWait(60)
        self.assertTrue(self.window.property("cinema"))
        self.click(self.find("objectName", "video-mini"))
        self.assertTrue(self.window.property("miniPlayer"))
        self.assertFalse(self.window.property("cinema"))
        self.click(self.find("objectName", "mini-restore"))
        self.assertFalse(self.window.property("miniPlayer"))
        self.assertTrue(self.window.property("cinema"))
        QTest.keyClick(self.window, Qt.Key_Escape)
        QTest.qWait(60)
        self.assertFalse(self.window.property("cinema"))
        self.assertEqual(self.window.size(), original_size)
        self.messages[:] = [msg for msg in self.messages
                            if msg != "This plugin does not support propagateSizeHints()"]

    def test_picture_in_picture_from_maximized_and_resize(self):
        self.raw.update(embedded=True)
        self.app._sync_player()
        self.app.navigate("player")
        self.window.showMaximized()
        QTest.qWait(70)
        self.click(self.find("objectName", "video-mini"))
        self.assertTrue(self.window.property("miniPlayer"))
        self.window.resize(320, 200)
        QTest.qWait(30)
        for name in ("mini-play-pause", "mini-seek", "mini-mute", "mini-restore"):
            item = self.find("objectName", name)
            point = item.mapToScene(item.boundingRect().center())
            self.assertGreaterEqual(point.x(), 0)
            self.assertLessEqual(point.x(), self.window.width())
            self.assertLessEqual(point.y(), self.window.height())
        self.click(self.find("objectName", "mini-restore"))
        self.assertFalse(self.window.property("miniPlayer"))
        self.assertTrue(self.window.windowStates() & Qt.WindowMaximized)
        self.messages[:] = [msg for msg in self.messages
                            if msg != "This plugin does not support propagateSizeHints()"]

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
            {"id": 2, "type": "audio", "lang": "ru", "title": "Очень длинное название аудиодорожки " * 4 + "Альтернативный вариант"},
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
        # Tracks with the same long prefix must remain distinguishable:
        # provide their complete label when the rendered text is truncated.
        option = self.find("objectName", "audio-2")
        self.assertTrue(option.property("labelTruncated"))
        self.assertIn("Альтернативный вариант", option.property("text"))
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
