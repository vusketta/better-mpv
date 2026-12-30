"""Complete image validation is format-based, never a darkness heuristic."""
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage, QColor, QPainter

import image_integrity
import pick_cache
import tmdb


def art(fmt="JPEG"):
    image = QImage(500, 750, QImage.Format_RGB32)
    image.fill(QColor("black"))
    painter = QPainter(image)
    painter.fillRect(0, 30, 500, 385, QColor("#e33528"))
    painter.end()
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    if not image.save(buf, fmt):
        return None
    return bytes(buf.data())


class ImageIntegrityTests(unittest.TestCase):
    def test_artwork_with_black_lower_half_is_preserved(self):
        for fmt in ("JPEG", "PNG", "WEBP"):
            raw = art(fmt)
            if raw is None:
                continue
            with self.subTest(fmt=fmt):
                self.assertTrue(image_integrity.complete_image(raw))
                image = QImage.fromData(raw)
                self.assertEqual(image.pixelColor(250, 700).value(), 0)
                self.assertGreater(image.pixelColor(250, 200).value(), 100)

    def test_reject_incomplete_container_and_non_image(self):
        for fmt in ("JPEG", "PNG", "WEBP"):
            raw = art(fmt)
            if raw is None:
                continue
            with self.subTest(fmt=fmt):
                self.assertFalse(image_integrity.complete_image(raw[:-2]))
                self.assertFalse(image_integrity.complete_image(raw[:len(raw)//2]))
                self.assertFalse(image_integrity.complete_image(raw, max_width=499))
        self.assertFalse(image_integrity.complete_image(b"<html>Error</html>"))

    def test_body_length_check(self):
        data = art()
        response = BytesIO(data)
        response.headers = {"Content-Length": str(len(data)+10)}
        self.assertEqual(image_integrity.read_complete(response, len(data)+20), b"")
        response = BytesIO(data)
        response.headers = {"Content-Length": str(len(data))}
        self.assertEqual(image_integrity.read_complete(response, len(data)), data)
        self.assertEqual(image_integrity.read_complete(BytesIO(data), len(data)-1), b"")

    def test_metadata_download_rejects_bad_bytes_and_keeps_previous_file(self):
        raw = art()
        with tempfile.TemporaryDirectory() as work:
            target = Path(work) / "poster.jpg"
            target.write_bytes(raw)
            for invalid in (b"<html>not an image</html>", raw[:-2]):
                with patch("tmdb.urllib.request.urlopen", return_value=BytesIO(invalid)):
                    self.assertFalse(tmdb._download_file("https://image.tmdb.org/t/p/w500/demo.jpg", target))
                self.assertEqual(target.read_bytes(), raw)
                self.assertFalse(target.with_suffix(".jpg.tmp").exists())

    def test_metadata_refresh_repairs_only_actual_corruption(self):
        good = art()
        with tempfile.TemporaryDirectory() as work:
            service = tmdb.MetadataService({"control_dir": work})
            service.image_dir.mkdir(parents=True)
            poster = service.image_dir / "poster_movie_123.jpg"
            poster.write_bytes(good[:-2])
            show = {"folder": "Sample", "kind": "movie"}
            details = {"id": 123, "title": "Sample", "poster_path": "/new.jpg"}
            with patch.object(service, "_token", return_value="offline"), \
                 patch.object(service, "_search_show", return_value=123), \
                 patch.object(service, "_fetch_details", return_value=details), \
                 patch("tmdb.urllib.request.urlopen", return_value=BytesIO(good)) as fetch:
                result = service.ensure_show(show, force=True)
                self.assertEqual(result["poster_file"], poster.name)
                self.assertFalse(result["image_retry"])
                self.assertEqual(poster.read_bytes(), good)
                fetch.assert_called_once()
                service.ensure_show(show, force=True)
                fetch.assert_called_once()  # A valid black area is not damage.

    def test_pick_cache_rejects_truncated_jpeg_before_atomic_publish(self):
        raw = art()
        with tempfile.TemporaryDirectory() as work:
            service = tmdb.MetadataService({"control_dir": work})
            source = "https://image.tmdb.org/t/p/w342/demo.jpg"
            filename = "pick-w342-demo.jpg"
            with patch("pick_cache.read_art_bytes", return_value=raw[:-2]):
                self.assertFalse(pick_cache.download_art(service, source, filename, 0))
            self.assertFalse((service.image_dir / filename).exists())
            with patch("pick_cache.read_art_bytes", return_value=raw):
                self.assertTrue(pick_cache.download_art(service, source, filename, 0))
            self.assertEqual((service.image_dir / filename).read_bytes(), raw)

from ui_fixture import WindowTests, walk
from PySide6.QtCore import QPointF
from PySide6.QtTest import QTest


class ImageIntegrityUiTests(WindowTests):
    def test_complete_dark_poster_rendered_on_continue_page(self):
        app = self.app
        app.setFeature("online", False)
        app.tmdb.image_dir.mkdir(parents=True, exist_ok=True)
        target = app.tmdb.image_dir / "poster_movie_123.jpg"
        data = art()
        with patch("tmdb.urllib.request.urlopen", return_value=BytesIO(data)):
            self.assertTrue(tmdb._download_file("https://image.tmdb.org/t/p/w500/demo.jpg", target))
        url = target.as_uri()
        rows = [dict(row) for row in app._all_views]
        # Keep the actual resume row and change only the other synthetic card.
        other = next(row for row in rows if row["id"] != app.latestCard["id"])
        other["posterUrl"] = url
        other["hasPoster"] = True
        app._publish_views(rows)
        app.navigate("continue")
        self.window.resize(1400, 1000)
        QTest.qWait(100)

        def photo():
            return next((item for item in walk(self.window.contentItem())
                         if item.property("loadPath") == url), None)
        self.wait_for(lambda: photo() is not None)
        item = photo()
        self.assertAlmostEqual(item.height() / item.width(), 1.5, places=2)
        QTest.qWait(70)
        rendered = self.window.grabWindow()
        self.assertFalse(rendered.isNull())
        ratio = rendered.devicePixelRatio()
        def sample(x, y):
            point = item.mapToScene(QPointF(item.width()*x, item.height()*y))
            x, y = round(point.x()*ratio), round(point.y()*ratio)
            self.assertTrue(0 <= x < rendered.width() and 0 <= y < rendered.height())
            return rendered.pixelColor(x, y)
        self.assertGreater(sample(.5, .3).red(), 100)
        self.assertLess(sample(.5, .82).value(), 8)
