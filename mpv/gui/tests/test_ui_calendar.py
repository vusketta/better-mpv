from datetime import date
from unittest.mock import patch

from PySide6.QtTest import QTest
from ui_fixture import WindowTests


class CalendarTests(WindowTests):
    def test_open_refreshes_marked_stale_titles_once_without_force(self):
        app = self.app
        first = next(s for s in app._built_by_id.values() if s["folder"] == "Sample 00")
        second = next(s for s in app._built_by_id.values() if s["folder"] == "Sample 01")
        third = next(s for s in app._built_by_id.values() if s["folder"] == "Sample 02")
        app.toggleWatchlist(second["id"])
        for show in (first, second, third):
            app.tmdb._meta["shows"][app.tmdb.cache_key(show)] = dict(
                tmdb_id=100, ongoing=True, updated=1)
        with patch.object(app.tmdb, "needs_refresh", return_value=True), \
                patch.object(app.tmdb, "prefetch", return_value=True) as request:
            app.navigate("calendar")
            QTest.qWait(80)
            request.assert_called_once()
            self.assertCountEqual([row["id"] for row in request.call_args.args[0]], [first["id"], second["id"]])
            self.assertFalse(request.call_args.kwargs.get("force", False))
            app.refreshCalendarIfNeeded()
            request.assert_called_once()
            app.navigate("continue")
            app.navigate("calendar")
            QTest.qWait(80)
            request.assert_called_once()
            app._calendar_next_refresh = 0
            app.refreshCalendarIfNeeded()
            self.assertEqual(request.call_count, 2)

    def test_personal_undated_and_cached_error_are_visible_without_rows(self):
        app = self.app
        first = next(s for s in app._built_by_id.values() if s["folder"] == "Sample 00")
        key = app.tmdb.cache_key(first)
        app.tmdb._meta["shows"][key] = dict(tmdb_id=100, schedule_error=True)
        with patch.object(app.tmdb, "prefetch", return_value=False):
            app.navigate("calendar")
            QTest.qWait(80)
            self.click(self.find("objectName", "releaseScope-1"))
            self.assertEqual(app.calendarStatus["series"]["tracked"], 1)
            self.assertEqual(app.calendarStatus["series"]["undated"], 1)
            self.assertEqual(app.calendarStatus["series"]["errors"], 1)
            status = self.find("objectName", "calendar-fetch-status").property("text")
            self.assertIn("Без подтверждённой даты: 1", status)
            self.assertIn("Не удалось обновить", status)
            self.click(self.find("objectName", "releaseScope-2"))
            text = self.find("objectName", "calendar-fetch-status").property("text") if app.discovery.data.get("loading") else ""
            self.assertNotIn("Без подтверждённой даты", text)

    def test_owned_anilist_queue_is_scoped_and_failure_visible(self):
        app = self.app
        first = next(s for s in app._built_by_id.values() if s["folder"] == "Sample 00")
        first["kind"] = app._by_id[first["id"]]["kind"] = "anime"
        app.journal.save("anime_links", {first["id"]: dict(media=42, first=1, season=1, episode=1,
                                                         localSeason=1, localEpisode=1)})
        with patch.object(app, "_check_anime"), patch.object(app.tmdb, "prefetch", return_value=False), \
                patch("release_discovery.fetch_relations", return_value={42: []}):
            app.navigate("calendar")
            QTest.qWait(80)
            self.click(self.find("objectName", "releaseScope-1"))
            app.anilist.pending[42] = None
            getattr(app.anilist, "statusChanged", app.anilist.changed).emit()
            QTest.qWait(60)
            self.assertTrue(self.find("objectName", "refresh-calendar").property("spinning"))
            self.click(self.find("objectName", "releaseFilter-series"))
            self.assertFalse(self.find("objectName", "refresh-calendar").property("spinning"))
            self.click(self.find("objectName", "releaseFilter-anime"))
            self.assertTrue(self.find("objectName", "refresh-calendar").property("spinning"))
            app.anilist.pending.clear()
            app.anilist.failed.add(42)
            getattr(app.anilist, "statusChanged", app.anilist.changed).emit()
            QTest.qWait(60)
            self.assertFalse(self.find("objectName", "refresh-calendar").property("spinning"))
            self.assertIn("Не удалось обновить", self.find("objectName", "calendar-fetch-status").property("text"))

    def test_season_premiere_does_not_display_fabricated_episode_zero(self):
        app = self.app
        first = next(s for s in app._built_by_id.values() if s["folder"] == "Sample 00")
        key = first["id"]
        row = dict(showId=key, title="Season fixture", poster="", kind="series", day="2099-01-01",
                   season=3, episode=0, seasonPremiere=True, path="", clock="", timestamp=0,
                   localSeason=3, localEpisode=0, aired=False, started=False, finished=False, stale=False)
        with patch.object(app, "_release_rows", side_effect=lambda shows, **_: [row] if key in shows else []), \
                patch.object(app.tmdb, "prefetch", return_value=False):
            app.openShow(key)
            QTest.qWait(80)
            preview = self.find("objectName", "releasePreview-0")
            self.assertEqual(preview.property("episode"), "S3 · Премьера сезона")
            preview.clicked.emit()
            QTest.qWait(80)
            self.assertEqual(app.page, "calendar")
            self.assertEqual(self.find("objectName", "releaseFeed").property("count"), 1)
            self.find("text", "01.01.2099  ·  S3 · Премьера сезона   ·   Подтверждена дата сезона")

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
        random_show = next(s for s in app._built_by_id.values() if s["folder"] == "Sample 17")
        app.tmdb._meta["shows"][app.tmdb.cache_key(random_show)] = dict(
            ongoing=True, next_season=1, next_episode=1, next_air_date=today)
        app.calendarChanged.emit()
        QTest.qWait(80)
        self.assertEqual(feed.property("count"), 2)
        self.assertTrue(app.toggleWatchlist(random_show["id"]))
        QTest.qWait(70)
        self.assertIn(random_show["id"], {r["showId"] for r in app.calendarRows})
        self.assertTrue(app.toggleWatchlist(random_show["id"]))
        QTest.qWait(70)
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
        # Keep the release toggle inside the window for both native mouse clicks.
        self.window.resize(1020, 700)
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

    def test_anilist_search_recovers_after_malformed_response(self):
        app = self.app
        received = []
        app.animeResults.connect(lambda *args: received.append(args))
        with patch("anilist.search", side_effect=[RecursionError("synthetic malformed payload"),
                                                [{"media": 42, "label": "Recovered"}]]):
            first = app.searchAnime("Malformed")
            self.wait_for(lambda: not app.anilist.busy)
            self.assertEqual(received, [(first, [], True)])
            app.anilist.next_request = 0
            second = app.searchAnime("Valid")
            self.wait_for(lambda: not app.anilist.busy)
            self.assertEqual(received[-1], (second, [{"media": 42, "label": "Recovered"}], False))

    def test_partial_refresh_updates_only_confirmed_personal_relations(self):
        import time

        discovery = self.app.discovery
        seeds = {11: "First seed", 12: "Second seed", 13: "New seed"}
        day = date.today().isoformat()
        old = dict(ref=21, names={"english": "Old fact"}, relation="SEQUEL",
                   stamp=0, episode=1, day=day)
        updated = dict(old, ref=22, names={"english": "Updated fact"})
        discovery.cache.update({11: (time.time(), [old]), 12: (time.time(), [dict(old, ref=99)])})
        with patch.object(discovery, "_context", return_value=(seeds, set(), 0)), \
                patch("release_discovery.fetch_relations", return_value={12: [updated]}) as request:
            discovery.setActive(True)
            discovery.refresh(True)
            discovery.timer.stop()
            discovery.start()
            self.wait_for(lambda: not discovery.active)
            self.assertCountEqual(request.call_args.args[0], seeds)
            state = discovery.data
            self.assertCountEqual([row["ref"] for row in state["rows"]], [21, 22])
            self.assertEqual(state["remaining"], 1)
            self.assertEqual(state["errors"], ["AniList"])
            discovery.setActive(False)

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
        self.assertFalse(app.discovery.plan("series", 42))
        key = app.addPick("series", "Example calendar title", "https://www.themoviedb.org/tv/42", False)
        self.assertEqual(key, "manual:pick-tv-42")
        self.assertTrue(app.setReleaseTracking(key, True))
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

    def test_month_and_verified_related_calendar(self):
        from datetime import timedelta, datetime
        from PySide6.QtCore import Qt
        import time

        app = self.app
        seed = next(s for s in app._built_by_id.values() if s["folder"] == "Sample 00")
        seed["kind"] = app._by_id[seed["id"]]["kind"] = "anime"
        app.journal.save("anime_links", {seed["id"]: dict(media=11, first=1, season=1, episode=1,
                                                         localSeason=1, localEpisode=1)})
        app.setReleaseTracking(seed["id"], True)
        today = date.today()
        tomorrow = today + timedelta(days=1)
        stamp = int(datetime.combine(tomorrow, datetime.min.time().replace(hour=19, minute=30)).timestamp())
        row = dict(ref=89, names={"romaji": "Будущая премьера " * 12}, relation="SEQUEL",
                   stamp=0, episode=1, day=tomorrow.isoformat())
        other = dict(row, ref=90, stamp=stamp, day="")
        def response(ids):
            return {i: [row, other] if i == 11 else [] for i in ids}
        with patch("release_discovery.fetch_relations", side_effect=response) as request, \
                patch("anilist.schedule", side_effect=lambda media, **_: ({}, tomorrow.isoformat() if media != 11 else "")):
            app.navigate("calendar")
            QTest.qWait(80)
            self.wait_for(lambda: bool(app.discovery.data.get("rows")))
            self.assertEqual(request.call_args.args[0], (11,))
            self.assertFalse(app.discovery.data["loading"])
            self.assertEqual(len(app.journal.manual_entries()), 0)
            self.assertFalse(app.alerts.enabled())
            self.click(self.find("objectName", "releaseMonth"))
            cell = self.find("objectName", "calendarDay-" + today.isoformat())
            cell.forceActiveFocus()
            QTest.keyClick(self.window, Qt.Key_Right)
            QTest.qWait(90)
            self.assertTrue(self.find("objectName", "calendarDay-" + tomorrow.isoformat()).property("chosen"))
            for width, height in ((1020, 700), (1400, 900)):
                self.window.resize(width, height)
                QTest.qWait(80)
                self.assertEqual(self.find("objectName", "releaseFeed").property("count"), 2)
                self.find("objectName", "follow-related-89")
            self.click(self.find("objectName", "releaseScope-1"))
            self.assertEqual(self.find("objectName", "releaseFeed").property("count"), 0)
            self.click(self.find("objectName", "releaseScope-2"))
            self.assertEqual(self.find("objectName", "releaseFeed").property("count"), 2)
            self.click(self.find("objectName", "hide-related-90"))
            self.assertFalse(app.journal.options["release_tracking"]["anilist:90"])
            self.assertEqual(self.find("objectName", "releaseFeed").property("count"), 1)
            self.click(self.find("objectName", "follow-related-89"))
            self.wait_for(lambda: not app.anilist.busy)
            saved, = app.journal.manual_entries()
            self.assertEqual((saved["id"], saved["url"]), ("manual:anilist-89", ""))
            self.assertTrue(app.releaseInfo(saved["id"])["tracked"])
            self.assertTrue(app.journal.options["release_tracking"]["anilist:89"])
            release, = [r for r in app.calendarRows if r["showId"] == saved["id"] and r["day"]]
            self.assertEqual((release["day"], release["clock"], release["aired"]), (tomorrow.isoformat(), "", False))
            self.assertFalse(app.discovery.plan("anime", 89))
            self.assertFalse(app.discovery.plan("anime", 90))
            # The related title was never followed before the user's click; deleting
            # it must not resurrect it as a new suggestion from the same seed.
            self.assertTrue(app.deleteManualEntry(saved["id"]))
            self.assertFalse(app.discovery.plan("anime", 89))
            app.setFeature("online", False)
            self.assertTrue(app.discovery.data["offline"])
            previous = request.call_count
            app.discovery.refresh(True)
            QTest.qWait(300)
            self.assertEqual(request.call_count, previous)
