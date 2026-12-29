"""Offscreen detailed page checks, synthetic poster and rating cache only."""
from copy import deepcopy
from unittest.mock import patch

import i18n

from PySide6.QtGui import QImage, QColor
from PySide6.QtTest import QTest
from ui_fixture import WindowTests


class HeatmapWindowTests(WindowTests):
    def test_poster_heatmap_pages_and_spoiler_redaction(self):
        app = self.app
        app.setTheme("amber")
        show_id = app.latestCard["id"]
        raw = app._built_by_id[show_id]
        key = app.tmdb.cache_key(raw)
        app.tmdb.image_dir.mkdir(parents=True, exist_ok=True)
        im = QImage(320, 480, QImage.Format_RGB32)
        im.fill(QColor("#b85c2a"))
        self.assertTrue(im.save(str(app.tmdb.image_dir / "synthetic-poster.jpg")))
        app.tmdb._meta["shows"][key] = dict(tmdb_id=123, title="Длинное русское название сериала " * 3,
                                            poster_file="synthetic-poster.jpg", season_numbers=[0, 1, 2, 3, 4, 5, 6])
        app.tmdb._meta["episode_ratings"][key] = {"tmdb_id": 123, "media_type": "tv", "seasons": {
            str(season): {"roster": {"1": "2020-01-01", "2": "2099-01-01", "999": "2020-01-03"},
                          "episodes": {"1": {"rating": 9.2, "votes": 31, "source": "IMDb"}}}
            for season in range(7)}}
        app._rebuild_views_only()
        with patch.object(app.tmdb, "request_episode_ratings") as request:
            self.window.resize(1400, 900)
            app.openShow(show_id)
            QTest.qWait(120)
            panel = self.find("objectName", "episode-heatmap")
            self.assertEqual(list(panel.property("seasons")), [1, 2, 3, 4, 5])
            self.find("objectName", "detail-poster-backdrop")
            self.find("objectName", "detail-foreground-poster")
            cell = self.find("objectName", "heatmap-cell-1-1")
            self.assertEqual(cell.property("modelData")["text"], "9.2")
            self.assertAlmostEqual(cell.width(), 58, delta=1)
            self.assertAlmostEqual(cell.height(), 34, delta=1)
            self.click(self.find("objectName", "heatmap-average-toggle"))
            self.assertEqual(self.find("objectName", "heatmap-average-1").property("average")["text"], "9.2")
            self.click(self.find("objectName", "heatmap-average-toggle"))
            self.click(self.find("objectName", "heatmap-episode-next"))
            self.assertEqual(panel.property("episodeOffset"), 8)
            self.click(self.find("objectName", "heatmap-episode-previous"))
            self.click(self.find("objectName", "heatmap-season-next"))
            self.assertEqual(panel.property("seasonOffset"), 5)
            self.assertEqual(panel.property("seasonCount"), 6)
            self.assertEqual(list(panel.property("seasons")), [6])
            self.assertTrue(any(call.args[1] == [6] for call in request.call_args_list))
            self.assertTrue(all(0 not in call.args[1] for call in request.call_args_list))
            self.assertEqual(app.tmdb._meta["episode_ratings"][key]["seasons"]["0"]["episodes"]["1"]["rating"], 9.2)
            self.click(self.find("objectName", "heatmap-season-previous"))
            app.setFeature("spoilers", True)
            QTest.qWait(80)
            cell = self.find("objectName", "heatmap-cell-1-1")
            self.assertEqual(cell.property("modelData"), {"state": "hidden"})
            self.assertFalse(panel.property("averagesAvailable"))
            app.toggleEpisodeSpoilers(self.first)
            QTest.qWait(80)
            cell = self.find("objectName", "heatmap-cell-1-1")
            self.assertEqual(cell.property("modelData")["text"], "9.2")
            self.window.resize(1020, 700)
            QTest.qWait(100)
            self.click(self.find("objectName", "open-episode-heatmap"))
            compact = self.find("objectName", "episode-heatmap")
            self.assertGreater(compact.width(), 0)
            self.assertLessEqual(compact.width(), 1020)
            self.click(self.find("objectName", "close-heatmap"))
            self.window.resize(1400, 900)
            self.wait_for(lambda: bool(panel.property("seasons")))
            self.assertEqual(list(panel.property("seasons")), [1, 2, 3, 4, 5])

    def test_specials_only_chart_is_empty_in_both_languages(self):
        app = self.app
        self.addCleanup(i18n.set_language, "ru")
        app.setFeature("online", True)
        manual = app.saveManualEntry("", "series", "Synthetic specials only", "", True)
        raw = app._built_by_id[manual]
        key = app.tmdb.cache_key(raw)
        app.tmdb._meta["shows"][key] = dict(tmdb_id=123, season_numbers=[0])
        facts = {"tmdb_id": 123, "media_type": "tv", "seasons": {
            "0": {"roster": {"2": "2020-01-01"}, "episodes": {"2": {"rating": 9.5}}}}}
        app.tmdb._meta["episode_ratings"][key] = facts
        self.window.resize(1920, 1080)
        app._rebuild_views_only()
        for language in ("ru", "en"):
            app.setLanguage(language)
            app.openShow(manual)
            self.wait_for(lambda: app.selectedOverview.get("id") == manual)
            QTest.qWait(80)
            panel = self.find("objectName", "episode-heatmap")
            self.assertEqual(list(panel.property("seasons")), [])
            self.assertEqual(panel.property("seasonCount"), 0)
            self.assertEqual(panel.property("episodeCount"), 0)
            self.assertFalse(panel.property("averagesAvailable"))
            self.find("objectName", "heatmap-empty")
            with patch.object(app.tmdb, "request_episode_ratings") as request:
                app.requestRatingHeatmap(0)
                request.assert_not_called()
            self.assertEqual(app.tmdb._meta["episode_ratings"][key], facts)

    def test_rating_cells_keep_fixed_geometry(self):
        self.addCleanup(i18n.set_language, "ru")
        app = self.app
        show_id = app.latestCard["id"]
        key = app.tmdb.cache_key(app._built_by_id[show_id])
        app.tmdb._meta["shows"][key] = dict(tmdb_id=123, season_numbers=[1, 2])
        app.tmdb._meta["episode_ratings"][key] = {"tmdb_id": 123, "seasons": {
            "1": {"roster": {str(i): "2020-01-01" for i in range(1, 7)},
                  "episodes": {"1": {"rating": 9.2, "votes": 31, "source": "IMDb"}}}}}
        app._rebuild_views_only()
        with patch.object(app.tmdb, "request_episode_ratings"):
            app.openShow(show_id)
            for language in ("ru", "en"):
                app.setLanguage(language)
                for size in ((1020, 700), (1400, 900), (1920, 1080)):
                    with self.subTest(language=language, size=size):
                        self.window.resize(*size)
                        QTest.qWait(100)
                        if size[0] == 1020:
                            self.click(self.find("objectName", "open-episode-heatmap"))
                            cell = self.find("objectName", "heatmap-cell-1-1")
                            self.assertAlmostEqual(cell.width(), 58, delta=1)
                            self.assertAlmostEqual(cell.height(), 34, delta=1)
                            self.click(self.find("objectName", "close-heatmap"))
                            continue
                        panel = self.find("objectName", "episode-heatmap")
                        self.assertLessEqual(panel.width(), 400)
                        self.assertAlmostEqual(panel.height(), panel.property("implicitHeight"), delta=1)
                        cell = self.find("objectName", "heatmap-cell-1-1")
                        self.assertAlmostEqual(cell.width(), 58, delta=1)
                        self.assertAlmostEqual(cell.height(), 34, delta=1)
                        sibling = self.find("objectName", "heatmap-cell-2-1")
                        self.assertAlmostEqual(sibling.width(), cell.width(), delta=1)
                        toggle = self.find("objectName", "toggle-heatmap")
                        self.click(toggle)
                        self.assertLess(panel.height(), 100)
                        self.click(toggle)
                        self.assertAlmostEqual(panel.height(), panel.property("implicitHeight"), delta=1)

    def test_manual_series_ratings_and_no_data_action(self):
        app = self.app
        app.setFeature("online", True)
        manual = app.saveManualEntry("", "series", "Synthetic manual TV", "", False)
        raw = app._built_by_id[manual]
        key = app.tmdb.cache_key(raw)
        from PySide6.QtCore import Qt
        app.openShow(manual)
        for size in ((1920, 1080), (1020, 700)):
            self.window.resize(*size)
            QTest.qWait(70)
            if size[0] == 1020:
                self.click(self.find("objectName", "open-episode-heatmap"))
            self.find("objectName", "heatmap-empty")
            self.click(self.find("objectName", "heatmap-empty-action"))
            QTest.qWait(60)
            self.find("objectName", "metadata-search")
            QTest.keyClick(self.window, Qt.Key_Escape)
            QTest.qWait(60)
        self.window.resize(1920, 1080)
        app.tmdb._meta["shows"][key] = dict(tmdb_id=123, season_numbers=[1, 2])
        app.tmdb._meta["episode_ratings"][key] = {"tmdb_id": 123, "media_type": "tv", "seasons": {
            "1": {"roster": {"1": "2020-01-01"},
                  "episodes": {"1": {"rating": 8.5, "source": "TMDB", "votes": 12}}}}}
        with patch.object(app.tmdb, "request_episode_ratings") as request:
            app._rebuild_views_only()
            app.openShow(manual)
            QTest.qWait(80)
            cell = self.find("objectName", "heatmap-cell-1-1")
            self.assertEqual(cell.property("modelData")["text"], "8.5")
            self.assertTrue(request.called)

    def test_watched_manual_series_reacts_to_whole_mark_without_changing_ratings(self):
        app = self.app
        app.setLanguage("ru")
        self.addCleanup(i18n.set_language, "ru")
        app.setFeature("spoilers", True)
        app.setFeature("online", False)
        # Reproduce the reported UI: no local file, explicitly watched,
        # independent personal rating 7/10, cached provider episode ratings.
        manual = app.saveManualEntry("", "series", "Synthetic watched TV", "", True)
        self.assertTrue(app.rateTitle(manual, 7))
        key = app.tmdb.cache_key(app._built_by_id[manual])
        app.tmdb._meta["shows"][key] = dict(tmdb_id=123, season_numbers=[1, 2])
        facts = {"tmdb_id": 123, "media_type": "tv", "seasons": {
            "1": {"roster": {"1": "2020-01-01", "2": "2099-01-01", "3": "2020-01-03",
                             "9": "2020-01-09"},
                  "episodes": {"1": {"rating": 8.2, "source": "IMDb", "votes": 45},
                               "2": {"rating": 9.9, "source": "TMDB", "votes": 20},
                               "9": {"rating": 9.0, "source": "TMDB", "votes": 30}}},
            "2": {"roster": {"1": "2020-01-01"},
                  "episodes": {"1": {"rating": 7.5, "source": "IMDb", "votes": 12}}}}}
        app.tmdb._meta["episode_ratings"][key] = facts
        original_facts = deepcopy(facts)
        app._rebuild_views_only()
        self.window.resize(1920, 1080)
        app.openShow(manual)
        QTest.qWait(100)
        self.assertTrue(app.selectedOverview["manualWatched"])
        before = app.journal.backup_data()
        before.pop("created_at")  # Export time, not persisted journal data.
        self.assertEqual(self.find("objectName", "show-my-rating").property("text"), "Моя оценка: 7/10")
        self.assertEqual(self.find("objectName", "heatmap-cell-1-1").property("modelData")["text"], "8.2")
        self.assertEqual(self.find("objectName", "heatmap-cell-2-1").property("modelData")["text"], "7.5")
        self.assertEqual(self.find("objectName", "heatmap-cell-1-2").property("modelData")["state"], "future")
        self.assertEqual(self.find("objectName", "heatmap-cell-1-3").property("modelData")["state"], "unrated")
        self.click(self.find("objectName", "heatmap-average-toggle"))
        self.assertEqual(self.find("objectName", "heatmap-average-1").property("average")["text"], "8.6")
        self.assertEqual(self.find("objectName", "heatmap-average-2").property("average")["text"], "7.5")
        # Viewing and expanding the matrix is presentation-only.
        current = app.journal.backup_data()
        current.pop("created_at")
        self.assertEqual(current, before)
        self.click(self.find("text", "Просмотрено"))
        self.wait_for(lambda: not app.selectedOverview["manualWatched"])
        QTest.qWait(80)
        panel = self.find("objectName", "episode-heatmap")
        self.assertFalse(panel.property("averagesAvailable"))
        self.assertEqual(list(panel.property("seasonAverages")), [{}, {}])
        self.assertEqual(self.find("objectName", "heatmap-cell-1-1").property("modelData"), {"state": "hidden"})
        self.assertEqual(self.find("objectName", "heatmap-cell-2-1").property("modelData"), {"state": "hidden"})
        self.assertEqual(self.find("objectName", "heatmap-cell-1-2").property("modelData")["state"], "future")
        with self.assertRaises(AssertionError):
            self.find("objectName", "heatmap-average-1")
        self.click(self.find("text", "Отметить просмотренным"))
        self.wait_for(lambda: app.selectedOverview["manualWatched"])
        QTest.qWait(80)
        self.assertEqual(self.find("objectName", "heatmap-cell-1-1").property("modelData")["text"], "8.2")
        self.assertTrue(panel.property("averagesAvailable"))
        # Only the manual watch timestamp changes; no local progress, history,
        # provider score or personal score is written by the heatmap.
        after = app.journal.backup_data()
        after.pop("created_at")
        self.assertEqual({k: v for k, v in after.items() if k != "manual"},
                         {k: v for k, v in before.items() if k != "manual"})
        self.assertEqual(app.tmdb._meta["episode_ratings"][key], original_facts)
        self.assertEqual(app.myRatings[manual], 7)
        self.assertTrue(app.features["spoilers"])

    def test_local_and_linked_season_marks_do_not_reveal_unverified_remote_episode(self):
        app = self.app
        app.setFeature("spoilers", True)
        app.setFeature("online", False)
        local_id = app.latestCard["id"]
        key = app.tmdb.cache_key(app._built_by_id[local_id])
        app.tmdb._meta["shows"][key] = dict(tmdb_id=123, season_numbers=[1, 2])
        facts = {"tmdb_id": 123, "media_type": "tv", "seasons": {
            "1": {"roster": {"1": "2020-01-01", "2": "2020-01-02"},
                  "episodes": {"1": {"rating": 8.5}, "2": {"rating": 9.9}}},
            "2": {"roster": {"1": "2020-01-01"},
                  "episodes": {"1": {"rating": 7.5}}}}}
        app.tmdb._meta["episode_ratings"][key] = facts
        app._rebuild_views_only()
        self.window.resize(1920, 1080)
        app.openShow(local_id)
        QTest.qWait(80)
        # Mark the two actual local episodes but not the remote-only episode.
        app.markProgress(local_id, "", 1, True)
        app.markProgress(local_id, "", 2, True)
        QTest.qWait(80)
        self.assertTrue(app.selectedOverview["completed"])  # remote total unknown
        panel = self.find("objectName", "episode-heatmap")
        self.assertEqual(self.find("objectName", "heatmap-cell-1-1").property("modelData")["text"], "8.5")
        self.assertEqual(self.find("objectName", "heatmap-cell-1-2").property("modelData"), {"state": "hidden"})
        self.assertEqual(panel.property("seasonAverages")[0], {})
        self.assertEqual(panel.property("seasonAverages")[1]["text"], "7.5")
        # A complete local season with no unverified rating gets its own mean.
        facts["seasons"]["1"]["episodes"].pop("2")
        facts["seasons"]["1"]["roster"].pop("2")
        app._rebuild_views_only()
        app.openShow(local_id)
        QTest.qWait(80)
        self.assertEqual([x["text"] for x in panel.property("seasonAverages")], ["8.5", "7.5"])
        # Link an independently watched manual row, then reset local progress.
        # The historical whole mark must not override local unfinished files.
        entry = app.saveManualEntry("", "series", "Synthetic linked record", "", True)
        self.assertTrue(app.linkManual(entry, local_id))
        self.wait_for(lambda: app.selectedOverview.get("linkedId") == entry)
        self.assertTrue(app.selectedOverview["manualWatched"])
        app.markProgress(local_id, "", -1, False)
        QTest.qWait(80)
        self.assertFalse(app.selectedOverview["availableWatched"])
        self.assertTrue(app.selectedOverview["manualWatched"])
        self.assertEqual(self.find("objectName", "heatmap-cell-1-1").property("modelData"), {"state": "hidden"})
        self.assertEqual(self.find("objectName", "heatmap-cell-2-1").property("modelData"), {"state": "hidden"})
        self.assertFalse(panel.property("averagesAvailable"))
