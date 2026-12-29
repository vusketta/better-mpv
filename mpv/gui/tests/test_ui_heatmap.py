"""Offscreen detailed page checks, synthetic poster and rating cache only."""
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
                                            poster_file="synthetic-poster.jpg", season_numbers=[1, 2, 3, 4, 5, 6])
        app.tmdb._meta["episode_ratings"][key] = {"tmdb_id": 123, "media_type": "tv", "seasons": {
            str(season): {"roster": {"1": "2020-01-01", "2": "2099-01-01", "999": "2020-01-03"},
                          "episodes": {"1": {"rating": 9.2, "votes": 31, "source": "IMDb"}}}
            for season in range(1, 7)}}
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
            self.assertTrue(any(call.args[1] == [6] for call in request.call_args_list))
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
