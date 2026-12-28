"""Offscreen detailed page checks, synthetic poster and rating cache only."""
from unittest.mock import patch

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
