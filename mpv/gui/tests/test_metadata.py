import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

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
        self.assertTrue(service.needs_refresh(self.show, time.time() + 86401))
        with patch.object(service, "_fetch_details", return_value=None):
            self.assertEqual(service.ensure_show(self.show, force=True), result)
        self.assertEqual(service.cached(self.show)["next_episode"], 3)
        for status in ("Ended", "Canceled"):
            service._meta["shows"][key] = dict(old, status=status)
            self.assertFalse(service.needs_refresh(self.show, time.time() + 86401))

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
        self.meta.prefetch([self.show, {"folder": "Other"}])
        release.set()
        worker.join(timeout=3)
        self.assertEqual(calls, ["Example", "Other"])
        self.assertFalse(self.meta.is_fetching())
        self.assertEqual(self.meta.cache_info()["metadata_entries"], 2)
