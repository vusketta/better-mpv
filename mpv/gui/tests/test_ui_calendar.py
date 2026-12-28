from datetime import date
from unittest.mock import patch

from PySide6.QtTest import QTest
from ui_fixture import WindowTests


class CalendarTests(WindowTests):
    def test_calendar(self):
        app = self.app
        self.click(self.find("section", "calendar"))
        feed = self.find("objectName", "releaseFeed")
        self.assertEqual(feed.property("count"), 0)
        for width, height in ((1020, 700), (1400, 900)):
            self.window.resize(width, height)
            QTest.qWait(70)
            self.assertEqual(feed.property("count"), 0)
        today = date.today().isoformat()
        show = next(s for s in app._built_by_id.values() if s["folder"] == "Sample 00")
        app.tmdb._meta["shows"][app.tmdb.cache_key(show)] = dict(
            ongoing=True, schedule={"1": {"1": today, "2": today}}, last_season=1,
            last_episode=1, last_air_date=today, next_episode=2, next_season=1, next_air_date=today)
        app._by_id[show["id"]]["displayTitle"] = "Очень длинное название сериала " * 8
        app.calendarChanged.emit()
        QTest.qWait(80)
        self.assertEqual(feed.property("count"), 2)
        for width, height in ((1020, 700), (1400, 900)):
            self.window.resize(width, height)
            QTest.qWait(80)
            self.assertEqual(feed.property("count"), 2)
            button = self.find("text", "Продолжить")
            with patch.object(app, "playEpisode") as play:
                self.click(button)
                play.assert_called_once_with(self.first, show["id"], False)
        self.click(self.find("text", "Список"))
        self.click(self.find("objectName", "releaseFilter-anime"))
        self.assertEqual(feed.property("count"), 0)
        self.click(self.find("objectName", "releaseFilter-"))
        self.click(self.find("text", "Подробнее"))
        self.assertEqual(app.page, "show")
        app.goBack()
        QTest.qWait(80)
        self.assertEqual(app.page, "calendar")
        feed = self.find("objectName", "releaseFeed")
        self.assertEqual(feed.property("count"), 2)

    def test_empty_series_calendar_can_expand_without_displacing_episode_actions(self):
        app = self.app
        key = next(s["id"] for s in app._built_by_id.values() if s["folder"] == "Sample 00")
        app.openShow(key)
        QTest.qWait(70)
        compact = self.find("objectName", "toggle-release-details")
        self.assertFalse(compact.property("checked"))
        with self.assertRaises(AssertionError):
            self.find("objectName", "releaseTracking")
        self.click(compact)
        self.assertTrue(self.find("objectName", "releaseTracking").property("checked"))
        self.click(compact)
        self.assertFalse(compact.property("checked"))

    def test_same_day_preview_opens_selected_episode(self):
        app = self.app
        show = next(s for s in app._built_by_id.values() if s["folder"] == "Sample 00")
        app.tmdb._meta["shows"][app.tmdb.cache_key(show)] = dict(
            ongoing=True, schedule={"3": {str(n): "2099-01-01" for n in range(1, 11)}})
        app.calendarChanged.emit()
        app.openShow(show["id"])
        QTest.qWait(90)
        self.find("objectName", "releasePreview-2").clicked.emit()
        QTest.qWait(100)
        self.assertEqual(self.find("objectName", "releaseFeed").property("currentIndex"), 2)

    def test_unlinked_schedule_is_removed_from_queue(self):
        client = self.app.anilist
        client.pending[42] = None
        with patch("anilist.threading.Thread") as thread:
            client.pump()
            thread.assert_not_called()
        self.assertFalse(client.pending)

    def test_partial_refresh_preserves_series_and_updates_pagination(self):
        discovery = self.app.discovery
        day = "2030-01-01"
        row = dict(day=day, title="Example", clock="", kind="series")

        def refresh(token, more):
            with patch.object(self.app.tmdb, "_token", return_value=token), \
                    patch("release_discovery.anime_page", return_value=([], more)), \
                    patch("release_discovery.series_page", return_value=([row], False)):
                discovery.load(day, False, "", 1, True)
                discovery.timer.stop()
                discovery.start()
                self.wait_for(lambda: not discovery.active)

        refresh("test", True)
        self.assertTrue(discovery.data["more"])
        refresh("", False)
        self.assertEqual(discovery.data["rows"], [row])
        self.assertEqual(discovery.data["errors"], ["token"])
        self.assertFalse(discovery.data["more"])

    def test_release_tracking(self):
        app = self.app
        show = next(s for s in app._built_by_id.values() if s["folder"] == "Sample 00")
        key = show["id"]
        app.tmdb._meta["shows"][app.tmdb.cache_key(show)] = dict(
            ongoing=True, tmdb_id=422, schedule={"3": {"1": "2099-01-01", "2": "2099-01-08"}})
        app._by_id[key]["displayTitle"] = "Очень длинное название сериала " * 8
        app.calendarChanged.emit()
        QTest.qWait(80)
        card = self.find("objectName", "releasePreview-0")
        self.assertEqual(card.property("episode"), "S3 E1")
        app.openShow(key)
        QTest.qWait(70)
        toggle = self.find("objectName", "releaseTracking")
        self.assertTrue(toggle.property("checked"))
        self.find("objectName", "releasePreview-1")
        app.setReleaseTracking(key, False)
        self.assertFalse(toggle.property("checked"))
        self.assertEqual(app.calendarRows, [])
        self.assertFalse(app.journal.backup_data()["options"]["release_tracking"]["tv:422"])
        app.navigate("continue")
        QTest.qWait(60)
        with self.assertRaises(AssertionError):
            self.find("objectName", "releasePreview-0")
        app.openShow(key)
        QTest.qWait(60)
        app.setReleaseTracking(key, True)
        self.assertEqual(len(app.calendarRows), 2)
        self.find("objectName", "openReleases").clicked.emit()
        QTest.qWait(80)
        self.assertEqual(app.page, "calendar")
        self.assertEqual(self.find("objectName", "releaseFeed").property("count"), 2)

    def test_anime_binding(self):
        self._check_anime_binding()

    def test_anime_binding_at_short_logical_height(self):
        # A 485px-high logical window leaves the dialog 449px after its margins.
        self._check_anime_binding(dialog_height=449)

    def _check_anime_binding(self, dialog_height=None):
        import time
        app = self.app
        show = next(s for s in app._built_by_id.values() if s["folder"] == "Sample 00")
        key = show["id"]
        show["kind"] = app._by_id[key]["kind"] = "anime"
        app.openShow(key)
        QTest.qWait(90)
        self.find("objectName", "animeSetup").clicked.emit()
        QTest.qWait(80)
        if dialog_height is not None:
            from PySide6.QtCore import QObject
            dialog = next(d for d in self.window.findChildren(QObject, "anime-binding-dialog")
                          if d.property("opened"))
            dialog.setProperty("height", dialog_height)
            QTest.qWait(60)
            self.assertTrue(dialog.property("compact"))
        with patch("anilist.search", return_value=[dict(label="Sample TV · 2026", media=123)]):
            self.click(self.find("objectName", "animeSearch"))
            self.wait_for(lambda: bool(app.anilist.serial) and not app.anilist.busy)
        QTest.qWait(60)
        self.click(self.find("objectName", "animeMatch-0"))
        self.find("objectName", "animeLocalEpisode").setProperty("text", "13")
        app.anilist.next_request = 0
        stamp = int(time.time()) + 3600
        with patch("anilist.schedule", return_value={"1": stamp, "2": stamp + 604800}):
            self.click(self.find("objectName", "animeSave"))
            self.wait_for(lambda: bool(app.anilist.cache))
        self.assertEqual(app.calendarRows[0]["localEpisode"], 13)
        self.assertEqual(app.calendarRows[1]["localEpisode"], 14)
        self.assertEqual(app.calendarRows[0]["clock"], time.strftime("%H:%M", time.localtime(stamp)))
        backup = app.journal.backup_data()
        self.assertNotIn("anilist_cache", backup["options"])
        self.assertEqual(app.journal.validate_backup(backup)[0]["anime_links"][key]["media"], 123)
        self.assertTrue(app.bindAnime(key, {}))
        self.assertEqual(app.calendarRows, [])

    def test_catalog_identity_survives_download_edits_and_backup(self):
        from urllib.parse import urlsplit
        app = self.app
        app.discovery.state = {"rows": [dict(kind="series", ref=42, title="Example calendar title")]}
        self.assertTrue(app.discovery.plan("series", 42))
        key = "manual:pick-tv-42"
        self.assertEqual(app.manualEntry(key)["url"], "")
        self.assertEqual(app.titleDownloadUrl(key), "")
        with patch("links.open_url", return_value=True) as opened:
            self.assertTrue(app.openTitleTmdb(key))
            opened.assert_called_with("https://www.themoviedb.org/tv/42")
            self.assertTrue(app.openTitleDownload(key))
            self.assertEqual(urlsplit(opened.call_args.args[0]).netloc, "thepiratebay.org")
            custom = "https://example.test/known-release"
            self.assertTrue(app.setTitleDownloadUrl(key, custom))
            self.assertTrue(app.openTitleDownload(key))
            opened.assert_called_with(custom)
        self.assertEqual(app.discovery.existing("series", 42), key)
        self.assertFalse(app.discovery.plan("series", 42))
        self.assertEqual(len(app.journal.manual_entries()), 1)
        self.assertEqual(app.manualEntry(key)["url"], custom)
        backup = app.journal.backup_data()
        self.assertEqual(backup["manual"][0]["id"], key)
        self.assertEqual(backup["manual"][0]["url"], custom)
        app.journal.validate_backup(backup)

    def test_month_and_public_calendar(self):
        from datetime import timedelta
        from PySide6.QtCore import Qt
        app = self.app
        app.navigate("calendar")
        QTest.qWait(80)
        self.click(self.find("objectName", "releaseMonth"))
        today = date.today()
        cell = self.find("objectName", "calendarDay-" + today.isoformat())
        cell.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key_Right)
        QTest.qWait(90)
        tomorrow = today + timedelta(days=1)
        self.assertTrue(self.find("objectName", "calendarDay-" + tomorrow.isoformat()).property("chosen"))
        row = dict(day=tomorrow.isoformat(), title="Будущая премьера " * 7, ref=89, source="AniList",
                   kind="anime", premiere=True, episode=1, clock="19:30", country="JP", genres="Drama",
                   description="Описание", finale=False)
        with patch("release_discovery.anime_page", return_value=([row], True)) as request, \
                patch("anilist.schedule", return_value={}):
            self.click(self.find("objectName", "releaseScope-1"))
            self.wait_for(lambda: bool(app.discovery.data.get("rows")))
            self.assertEqual(request.call_args.args[0], tomorrow)
            QTest.qWait(70)
            for width, height in ((1020, 700), (1400, 900)):
                self.window.resize(width, height)
                QTest.qWait(80)
                self.assertGreater(self.find("objectName", "publicReleaseList").width(), 300)
            self.click(self.find("objectName", "publicRelease-0"))
            self.click(self.find("objectName", "planPublicRelease"))
            self.wait_for(lambda: not app.anilist.busy)
            saved, = app.journal.manual_entries()
            self.assertEqual((saved["id"], saved["url"]), ("manual:anilist-89", ""))
            self.assertEqual(app.titleDownloadUrl(saved["id"]), "")
            self.assertFalse(app.discovery.plan("anime", 89))
            self.click(self.find("objectName", "releaseScope-2"))
            self.wait_for(lambda: request.call_count >= 2 and not app.discovery.data.get("loading"))
            self.assertTrue(request.call_args.args[1])
            self.click(self.find("objectName", "nextPublicPage"))
            self.wait_for(lambda: request.call_count >= 3)
            self.assertEqual(request.call_args.args[2], 2)
            self.click(self.find("objectName", "releaseScope-0"))
