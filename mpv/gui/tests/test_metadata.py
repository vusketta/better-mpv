from io import BytesIO
import runpy
from pathlib import Path
from urllib.error import HTTPError
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

import tmdb
from tmdb import MetadataService


class MetadataTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.meta = MetadataService({"control_dir": temp.name})
        self.meta._token = Mock(return_value="")
        self.show = {"folder": "Example"}

    def test_ongoing_cache_migration_and_refresh(self):
        service = self.meta
        key = service.cache_key(self.show)
        old = dict(updated=time.time(), status="Returning Series", tmdb_id=421, episodes=2)
        service._meta["shows"][key] = old
        self.assertTrue(service.needs_refresh(self.show))
        service._token.return_value = "test"
        details = dict(id=421, name="Example", status="Returning Series", number_of_episodes=3,
                       next_episode_to_air=dict(season_number=1, episode_number=3, air_date="2030-01-01"))
        season = {"episodes": [{"episode_number": 4, "air_date": "2030-01-08"},
                               {"episode_number": 5, "air_date": None}]}
        with patch("tmdb.http_json", return_value=season), \
                patch.object(service, "_fetch_details", return_value=details) as fetch, \
                patch.object(service, "_search_show", side_effect=AssertionError):
            result = service.ensure_show(self.show)
            fetch.assert_called_once_with(421, "test", "tv")
        self.assertEqual(result["next_air_date"], "2030-01-01")
        self.assertEqual(result["schedule"], {"1": {"4": "2030-01-08"}})
        with patch.object(service, "_fetch_details", return_value=details), patch("tmdb.http_json", return_value=None):
            stale = service.ensure_show(self.show, force=True)
        self.assertTrue(stale["schedule_error"])
        self.assertEqual(stale["schedule"], result["schedule"])
        result = stale
        self.assertFalse(service.needs_refresh(self.show))
        self.assertTrue(service.needs_refresh(self.show, time.time() + tmdb.CALENDAR_RETRY + 1))
        self.assertTrue(service.needs_refresh(self.show, time.time() + 86401))
        with patch.object(service, "_fetch_details", return_value=None):
            self.assertEqual(service.ensure_show(self.show, force=True), result)
        self.assertEqual(service.cached(self.show)["next_episode"], 3)
        for status in ("Ended", "Canceled"):
            service._meta["shows"][key] = dict(old, status=status)
            self.assertFalse(service.needs_refresh(self.show, time.time() + 86401))

    def test_failed_write_retries_on_flush(self):
        self.meta._fetch_metadata = Mock(return_value={"title": "Example"})
        with patch("tmdb.os.replace", side_effect=OSError("busy")):
            self.meta.ensure_show(self.show)
        self.assertFalse(self.meta.meta_path.with_suffix(".json.tmp").exists())
        self.meta.flush_cache()
        reloaded = MetadataService({"control_dir": self.meta.control_dir})
        self.assertEqual(reloaded.cached(self.show)["title"], "Example")

    def test_intro_provider_bounds_and_redacts_responses(self):
        helper = runpy.run_path(str(Path(__file__).resolve().parents[2] / "intro_skip/intro_skip_helper.py"))
        url = "https://example.invalid"
        with patch("urllib.request.urlopen") as fetch:
            response = fetch.return_value.__enter__.return_value
            response.read.return_value = b" " * (helper["JSON_LIMIT"] + 1)
            with self.assertRaisesRegex(helper["ProviderError"], "too large"):
                helper["http_json"](url)
            response.read.assert_called_once_with(helper["JSON_LIMIT"] + 1)
            fetch.side_effect = HTTPError(url, 404, "private", {}, BytesIO(b"private"))
            with self.assertRaisesRegex(helper["ProviderError"], "^HTTP 404$"):
                helper["http_json"](url)

    def test_provider_size_limits(self):
        url = "https://example.invalid/data"
        target = self.meta.control_dir / "poster.jpg"
        from PySide6.QtCore import QBuffer, QIODevice
        from PySide6.QtGui import QImage
        image = QImage(10, 15, QImage.Format_RGB32)
        image.fill(0x00112233)
        buffer = QBuffer()
        buffer.open(QIODevice.WriteOnly)
        self.assertTrue(image.save(buffer, "JPEG"))
        raw = bytes(buffer.data())
        responses = [BytesIO(data) for data in (b"{}", b"{} ", raw, raw + b"extra")]
        with patch.multiple(tmdb, JSON_LIMIT=2, IMAGE_LIMIT=len(raw)), patch(
            "tmdb.urllib.request.urlopen", side_effect=responses
        ):
            self.assertEqual(tmdb.http_json(url), {})
            with self.assertRaises(tmdb.ProviderError):
                tmdb.http_json(url)
            self.assertTrue(tmdb._download_file(url, target))
            self.assertFalse(tmdb._download_file(url, target))
            self.assertEqual(target.read_bytes(), raw)

    def test_bulk_image_checks_reuse_one_scan_and_recheck_missing_files(self):
        service = self.meta
        service._token.return_value = "test"
        service.image_dir.mkdir(parents=True, exist_ok=True)
        poster = service.image_dir / "poster.jpg"
        poster.write_bytes(b"abc")
        shows = [{"folder": f"Sample {i}"} for i in range(100)]
        for show in shows:
            service._meta["shows"][service.cache_key(show)] = dict(updated=time.time(), poster_file=poster.name)
        images = set()
        self.assertEqual(service.cache_info(images=images)["image_bytes"], 3)
        with patch.object(Path, "is_file", side_effect=AssertionError("per-card stat")):
            self.assertFalse(service.needs_refresh(shows[0], images=images))
            self.assertFalse(service.prefetch(shows))
        with patch.object(service, "_image_files", side_effect=AssertionError("full scan")):
            self.assertFalse(service.prefetch(shows[:1]))
        poster.unlink()
        self.assertTrue(service.needs_refresh(shows[0], images=set()))

    def test_art_paths_use_language_fallback_and_recheck_disk(self):
        service = self.meta
        service.image_dir.mkdir(parents=True, exist_ok=True)
        poster = service.image_dir / "poster.jpg"
        poster.touch()
        key = service.cache_key(self.show)
        other = service._other_language_key(key)
        service._meta["shows"][other] = {"poster_file": "../poster.jpg", "backdrop_file": "bad\x00name"}
        with patch.object(service, "cached", side_effect=AssertionError("full copy")):
            self.assertEqual(service.poster_file(self.show), poster)
            self.assertIsNone(service.backdrop_file(self.show))
            poster.unlink()
            self.assertIsNone(service.poster_file(self.show))
            poster.touch()
            service._meta["shows"][key] = {"poster_file": 12, "backdrop_file": poster.name}
            self.assertIsNone(service.poster_file(self.show))
            self.assertEqual(service.backdrop_file(self.show), poster)

    def test_missing_credentials_do_not_launch_worker(self):
        self.assertFalse(self.meta.prefetch([self.show] * 100))
        self.meta._token.assert_called_once()
        self.assertFalse(self.meta.is_fetching())

    def test_old_fetch_cannot_restore_cleared_cache(self):
        started = threading.Event()
        release = threading.Event()

        def fetch(show, epoch):
            started.set()
            release.wait(2)
            return {"title": "stale"}

        self.meta._fetch_metadata = fetch
        worker = threading.Thread(target=self.meta.ensure_show, args=(self.show,))
        worker.start()
        self.assertTrue(started.wait(1))
        self.meta.clear_cache()
        release.set()
        worker.join(timeout=3)
        self.assertFalse(worker.is_alive())
        self.assertIsNone(self.meta.cached(self.show))
        self.assertFalse(self.meta.meta_path.exists())

    def test_clear_during_image_write(self):
        self.meta.cache_dir.mkdir()
        epoch, _ = self.meta.revisions()

        def write(url, target):
            target.write_bytes(b"test")
            self.meta.clear_cache()
            return True

        with patch("tmdb._download_file", side_effect=write):
            self.assertFalse(self.meta._download_image("offline", "test.jpg", epoch))
        self.assertEqual(self.meta.cache_info()["image_files"], 0)

    def test_retry_after_partial_download(self):
        self.meta._fetch_metadata = lambda *args: {"updated": int(time.time()), "image_retry": True}
        self.meta.ensure_show(self.show)
        self.assertTrue(self.meta.needs_refresh(self.show))
        self.assertTrue(self.meta._recently_failed("example", time.time()))

    def test_refetch_after_clear_during_active_request(self):
        started, release = threading.Event(), threading.Event()
        calls = []

        def fetch(show, epoch):
            calls.append(epoch)
            started.set()
            release.wait(2)
            return {"title": str(epoch), "updated": time.time()}

        self.meta._token = lambda: "offline"
        self.meta._fetch_metadata = fetch
        self.meta.prefetch([self.show])
        self.assertTrue(started.wait(1))
        worker = self.meta._worker
        self.meta.clear_cache()
        self.meta.prefetch([self.show])
        release.set()
        worker.join(timeout=3)
        self.assertEqual(calls, [0, 1])
        self.assertEqual(self.meta.cached(self.show)["title"], "1")

    def test_malformed_fields_and_future_cache_time(self):
        self.meta._meta["shows"]["example"] = {
            "title": ["broken"], "genres": [None, {}, "Sample"], "rating": 10**400,
            "updated": 2 * time.time(),
        }
        cached = self.meta.cached(self.show)
        self.assertIsNone(cached["rating"])
        self.assertFalse(cached["title"])
        self.assertEqual(cached["genres"], ["Sample"])
        self.assertTrue(self.meta.needs_refresh(self.show))

    def test_deeply_nested_cache_is_ignored(self):
        self.meta.cache_dir.mkdir()
        self.meta.meta_path.write_text("[" * 10000 + "]" * 10000)
        self.assertEqual(self.meta._load_meta()["shows"], {})

    def test_add_while_prefetch_active(self):
        started, release = threading.Event(), threading.Event()
        calls = []

        def fetch(show, epoch):
            calls.append(show["folder"])
            started.set()
            release.wait(2)
            return {"title": show["folder"], "updated": time.time()}

        self.meta._fetch_metadata = fetch
        self.meta._token = lambda: True
        self.meta.prefetch([self.show])
        self.assertTrue(started.wait(1))
        worker = self.meta._worker
        with patch.object(self.meta, "_save_meta", wraps=self.meta._save_meta) as save:
            self.meta.prefetch([self.show, {"folder": "Other"}])
            release.set()
            worker.join(timeout=3)
            save.assert_called_once()
        self.assertEqual(calls, ["Example", "Other"])
        self.assertFalse(self.meta.is_fetching())
        self.assertEqual(self.meta.cache_info()["metadata_entries"], 2)
