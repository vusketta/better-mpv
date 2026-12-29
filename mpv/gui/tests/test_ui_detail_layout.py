"""Detailed title layout and action regressions using disposable library data."""
from pathlib import Path
import i18n
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QColor
from PySide6.QtTest import QTest

from ui_fixture import WindowTests, walk


class DetailLayoutTests(WindowTests):
    def _active(self, name):
        return next((i for i in walk(self.window.contentItem()) if i.objectName() == name), None)

    def test_manual_title_has_single_heading_and_primary_link(self):
        app = self.app
        self.addCleanup(i18n.set_language, "ru")
        raw_title = "Синтетический фильм с необычно длинным названием " * 3
        key = app.saveManualEntry("", "movie", raw_title, "", False)
        raw = app._built_by_id[key]
        cache_key = app.tmdb.cache_key(raw)
        app.tmdb.image_dir.mkdir(parents=True, exist_ok=True)
        im = QImage(500, 750, QImage.Format_RGB32)
        im.fill(QColor("#587d95"))
        self.assertTrue(im.save(str(app.tmdb.image_dir / "detail-poster.jpg")))
        overview = "Синтетическое описание с несколькими предложениями. " * 18
        app.tmdb._meta["shows"][cache_key] = dict(
            tmdb_id=123, title=raw_title, original_title="Synthetic title", year=2025,
            rating=8.5, genres=["Драма"], overview=overview, poster_file="detail-poster.jpg",
        )
        app._rebuild_views_only()
        app.openShow(key)
        for language in ("ru", "en"):
            app.setLanguage(language)
            for size in ((1020, 700), (1400, 900), (1920, 1080)):
                with self.subTest(language=language, size=size):
                    self.window.resize(*size)
                    QTest.qWait(120)
                    banner = self.find("objectName", "detail-banner")
                    poster = self.find("objectName", "detail-foreground-poster")
                    title = self.find("objectName", "show-title")
                    back = self.find("objectName", "pageHeaderTitle")
                    primary = self.find("objectName", "manual-link")
                    summary = self.find("objectName", "detail-synopsis")
                    self.assertLessEqual(summary.width(), 640)
                    self.assertEqual(round(poster.height()), round(poster.width() * 1.5))
                    self.assertGreaterEqual(poster.width(), 144)
                    self.assertGreater(poster.width(), 200)
                    self.assertEqual(title.property("text"), raw_title)
                    self.assertNotEqual(back.property("text"), raw_title)
                    self.assertTrue(primary.property("primary"))
                    self.assertTrue(primary.isEnabled())
                    self.assertIsNone(self._active("detail-play"))
                    self.assertLessEqual(primary.mapToScene(primary.boundingRect().bottomRight()).x(), banner.width() + banner.x() + 100)
                    self.find("objectName", "show-my-rating")
                    self.find("objectName", "edit-download-url")
        self.window.resize(1920, 1080)
        QTest.qWait(100)
        toggle = self.find("objectName", "expand-detail-synopsis")
        initial = self.find("objectName", "detail-synopsis").height()
        toggle.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key_Space)
        QTest.qWait(60)
        self.assertGreater(self.find("objectName", "detail-synopsis").height(), initial)
        QTest.keyClick(self.window, Qt.Key_Space)
        QTest.qWait(60)
        self.assertAlmostEqual(self.find("objectName", "detail-synopsis").height(), initial, delta=2)

    def test_local_movie_primary_plays_existing_video(self):
        app = self.app
        folder = self.root / "Films"
        folder.mkdir()
        video = folder / "Synthetic.mkv"
        video.touch()
        self.assertEqual(app.saveLibraryFolders([
            dict(path=str(Path(self.first).parents[1]), kind="series"),
            dict(path=str(folder), kind="movie"),
        ]), "")
        key = next(x["id"] for x in app._built_by_id.values() if x["kind"] == "movie")
        app.openShow(key)
        QTest.qWait(100)
        primary = self.find("objectName", "detail-play")
        self.assertTrue(primary.property("primary"))
        self.assertTrue(primary.isEnabled())
        self.assertIsNone(self._active("manual-link"))
        played = []
        app._start_play = lambda path, position, show_id: played.append((Path(path), position, show_id))
        self.click(primary)
        self.assertEqual(played, [(video, 0.0, key)])

    def test_manual_series_and_tracked_anime_preserve_calendar_access(self):
        app = self.app
        manual = app.saveManualEntry("", "series", "Synthetic Manual Series", "", False)
        app.openShow(manual)
        QTest.qWait(80)
        self.assertTrue(self.find("objectName", "manual-link").property("primary"))
        # Manually added shows can get remote rating rosters even without local files.
        self.click(self.find("objectName", "open-episode-heatmap"))
        self.find("objectName", "heatmap-empty")
        self.find("objectName", "heatmap-empty-action")
        self.click(self.find("objectName", "close-heatmap"))
        toggle = self.find("objectName", "toggle-release-details")
        viewport = self.find("objectName", "detail-page")
        # At high DPI the initial fixture is only 485 logical pixels tall.
        # Scroll the header to bring the action into the visible window before
        # clicking, as an actual user would when the detail card is taller.
        overflow = toggle.mapToScene(toggle.boundingRect().bottomRight()).y() - self.window.height()
        if overflow >= 0:
            viewport.setProperty("contentY", viewport.property("contentY") + overflow + 18)
            QTest.qWait(70)
        self.click(toggle)
        self.find("objectName", "releaseTracking")

        raw = next(x for x in app._built_by_id.values() if x.get("folder") == "Sample 00")
        key = raw["id"]
        raw["kind"] = app._by_id[key]["kind"] = "anime"
        app.openShow(key)
        QTest.qWait(80)
        self.find("objectName", "animeSetup")
        self.find("objectName", "releaseTracking")
        self.find("objectName", "detail-play")
        self.click(self.find("objectName", "open-episode-heatmap"))
        self.find("objectName", "episode-heatmap")
        self.click(self.find("objectName", "close-heatmap"))
