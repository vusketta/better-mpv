"""Local grid thumbnails, cancellation and integration with the Qt image loader."""
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import main  # Configure the PySide6 DLL search path when this test runs alone.
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest

from grid_posters import GridPosters, SAVE_IDLE_SECONDS, poster_window
from ui_fixture import WindowTests, walk


def poster(folder, index, color=0xff286dc1):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"poster_{index}.jpg"
    image = QImage(500, 750, QImage.Format_RGB32)
    image.fill(color)
    if not image.save(str(path)):
        raise OSError("JPEG support required")
    return path.as_uri()


class GridPosterTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.cache = GridPosters(self.folder)
        self.addCleanup(self.cache.stop)

    def test_prefetch_bounds_and_direction(self):
        rows = [dict(posterUrl=str(n)) for n in range(18)]
        rows[9] = {}
        self.assertEqual(poster_window(rows, 4, 8, 2, 1), ["8"])
        self.assertEqual(poster_window(rows, 4, 8, 2, 5), ["8", "10", "11", "12", "13"])
        self.assertEqual(poster_window(rows, 4, 8, 2, -1), ["3", "2"])
        self.assertEqual(poster_window(rows, 4, 8, 2, -3), ["3", "2", "1", "0"])
        self.assertEqual(poster_window(rows, 16, 18, 2, 2), [])

    def test_queued_requests_replaced_on_jump_and_shutdown(self):
        entered, release, finished = threading.Event(), threading.Event(), threading.Event()
        work = []

        def prepare(url, width):
            work.append((url, width))
            entered.set()
            release.wait(3)
            if url == "new":
                finished.set()

        with patch.object(self.cache, "_limit", 1), patch.object(self.cache, "_prepare", prepare):
            try:
                self.cache.schedule(["first", "obsolete"], 192)
                self.assertTrue(entered.wait(2))
                self.cache.schedule(["new", "new"], 320)
            finally:
                release.set()
            self.assertTrue(finished.wait(2))
            self.cache.stop()
            self.cache.schedule(["ignored"], 192)
            self.assertEqual(work, [("first", 192), ("new", 320)])

    def test_overlap_rechecks_only_new_or_invalidated_hits(self):
        cache = self.cache
        a, b, c = [poster(self.folder, n) for n in range(3)]
        cache._prepare(a, 192)
        cache._prepare(b, 192)
        # Inspect the queue before workers drain it.
        with patch.object(cache, "_limit", 0):
            cache.schedule([a, b], 192)
            cache.schedule([b, c], 192)
            self.assertEqual(cache._pending, [(c, 192)])
            cache.schedule([b, c], 192, refresh=True)
            self.assertEqual(cache._pending, [(c, 192), (b, 192)])
            cache.schedule([a, b], 192)
            self.assertEqual(cache._pending, [(a, 192)])
            cache.schedule([a, b], 256)
            self.assertEqual(cache._pending, [(a, 256), (b, 256)])

    def test_idle_delay_starts_after_slow_decode(self):
        cache = self.cache
        url = poster(self.folder, 1)
        prepare = cache._prepare
        saved = threading.Event()
        with patch("grid_posters.time") as clock, patch.object(cache, "_save", lambda *_: saved.set()):
            clock.monotonic.return_value = 10

            def slow_decode(*args):
                prepare(*args)
                clock.monotonic.return_value = 12

            with patch.object(cache, "_prepare", slow_decode):
                cache.schedule([url], 192)
                with cache._changed:
                    self.assertTrue(cache._changed.wait_for(lambda: not cache._pending and not cache._busy, 3))
                    self.assertFalse(saved.is_set())
                    self.assertGreaterEqual(cache._save_after, 12 + SAVE_IDLE_SECONDS)
                    clock.monotonic.return_value = 13
                    cache._changed.notify_all()
                self.assertTrue(saved.wait(2))

    def test_disk_hit_versioning_and_original_fallback(self):
        cache = self.cache
        url = poster(self.folder, 1)
        cache._prepare(url, 192)
        source = cache.source(url, 192)
        self.assertTrue(source.startswith("image://grid/"))
        name = source.split("/")[-1]
        self.assertEqual(cache.image(name).width(), 192)
        self.assertEqual(cache.source(url, 320), url)
        cache._save(cache.folder / name, cache.image(name))
        fresh = GridPosters(self.folder)
        with patch("grid_posters.QImageReader", side_effect=AssertionError("decoded original")):
            fresh._prepare(url, 192)
            self.assertEqual(fresh.source(url, 192), source)
        path = self.folder / "poster_1.jpg"
        path.write_bytes(b"broken")
        fresh._prepare(url, 192)
        self.assertEqual(fresh.source(url, 192), url)
        other = poster(self.folder / "other", 2)
        fresh._prepare(other, 192)
        self.assertEqual(fresh.source(other, 192), other)

    def test_ram_and_disk_eviction_preserve_originals(self):
        first, second = [poster(self.folder, i) for i in (1, 2)]
        cache = self.cache
        with patch("grid_posters.RAM_LIMIT", 192 * 288 * 4), patch("grid_posters.DISK_LIMIT", 1):
            cache._prepare(first, 192)
            cache._prepare(second, 192)
            self.assertEqual(cache.source(first, 192), first)
            self.assertEqual(len(cache._unsaved), 1)
            name = cache.source(second, 192).split("/")[-1]
            cache._save(cache.folder / name, cache.image(name))
            self.assertFalse((cache.folder / name).exists())
            self.assertEqual(len(list(self.folder.glob("*.jpg"))), 2)


class GridPosterUiTests(WindowTests):
    def test_search_and_navigation_can_interrupt_initial_buffer(self):
        app = self.app
        app.setFeature("online", False)
        app._publish_views([dict(app._all_views[0], id=f"test-{n}", displayTitle=f"Test {n:03d}")
                            for n in range(80)])
        for action in ("search", "leave"):
            app.navigate("library")
            grid = self.find("objectName", "library-grid")
            QTest.qWait(10)
            if action == "search":
                app.setSearch("Test 000")
                QTest.qWait(50)
                self.assertEqual(app.librarySize, 1)
                self.assertEqual(grid.property("cacheBuffer"), 0)
                self.find("title", "Test 000")
            app.navigate("continue")
            QTest.qWait(50)
        # tearDown also checks for Qt warnings about cancelled delegates.

    def test_initial_buffer_is_released_and_not_rebuilt_on_return(self):
        app = self.app
        app.setFeature("online", False)
        self.window.resize(1400, 900)
        rows = [dict(app._all_views[0], id=f"test-{n}", displayTitle=f"Test {n:03d}") for n in range(80)]
        app._publish_views(rows)
        app.navigate("library")
        grid = self.find("objectName", "library-grid")
        self.wait_for(lambda: not grid.property("priming"))
        self.assertEqual(grid.property("cacheBuffer"), 0)
        grid.setProperty("contentY", grid.property("cellHeight") * 3)
        QTest.qWait(70)
        grid.setProperty("contentY", 0)
        QTest.qWait(70)
        self.assertEqual(grid.property("cacheBuffer"), 0)
        self.assertTrue(grid.property("atYBeginning"))
        self.find("title", "Test 000")

    def test_prefetched_grid_keeps_originals_and_clears_both_caches(self):
        app = self.app
        app.setFeature("online", False)
        app.navigate("library")
        image_dir = app.tmdb.image_dir
        template = app._all_views[0]
        views = [dict(template, id=str(n), displayTitle=f"Длинное русское название сериала {n:03d}",
                      posterUrl=poster(image_dir, n), hasPoster=True) for n in range(48)]
        app._publish_views(views)
        grid = self.find("objectName", "library-grid")
        cache = app.libraryRows.posters
        self.wait_for(lambda: any(cache.folder.glob("*.jpg")))
        grid.setProperty("contentY", grid.property("cellHeight") * 1.5)

        def visible_thumbnail():
            return any(str(item.property("resolvedPath")).startswith("image://grid/") for item in walk(grid))

        self.wait_for(visible_thumbnail)
        self.assertTrue(all(v["posterUrl"].startswith("file:") for v in app._all_views))
        for width, height in ((1400, 900), (1020, 700)):
            self.window.resize(width, height)
            app.setSearch("несуществующий запрос")
            QTest.qWait(40)
            self.assertEqual(app.librarySize, 0)
            app.clearSearch()
            QTest.qWait(40)
            self.assertEqual(app.librarySize, len(views))
        app.clearCache("posters")
        self.wait_for(lambda: not app.cacheBusy)
        self.assertFalse(cache.folder.exists())
        self.assertFalse(cache._images)
        self.assertTrue(all(not w.is_alive() for w in cache._workers))
        self.assertIsNot(app.libraryRows.posters, cache)
