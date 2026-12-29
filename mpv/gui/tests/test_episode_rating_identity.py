"""Typed episode facts must never outlive a provider rebind."""
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from tmdb import MetadataService
import viewmodel


class RatingIdentityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.service = MetadataService({"control_dir": temp.name})
        self.service._token = lambda: "test"
        self.service._omdb_key = lambda: "test"
        self.show = {"id": "test", "folder": "Test series", "kind": "series",
                     "episodes": [{"id": "e1", "path": str(Path(temp.name) / "S01E01.mkv"), "filename": "S01E01.mkv",
                                   "label": "S01E01", "season": 1, "episode": 1}],
                     "seasons": [{"season": 1, "label": "Season 1", "episode_count": 1}]}
        self.key = self.service.cache_key(self.show)

    def metadata(self, media_id):
        return {"tmdb_id": media_id, "media_type": "tv", "title": f"Show {media_id}",
                "original_title": f"Show {media_id}", "updated": int(time.time())}

    def result(self, media_id):
        filename = f"still_{media_id}_1_1.jpg"
        self.service.image_dir.mkdir(parents=True, exist_ok=True)
        (self.service.image_dir / filename).write_bytes(b"synthetic-jpeg")
        return {"source": "omdb", "imdb_id": f"tt{media_id}", "titles_checked": True, "stills_checked": True,
                "roster": {"1": f"20{media_id:02d}-01-01"},
                "episodes": {"1": {"rating": 8 if media_id == 11 else 7, "votes": 1, "source": "TMDB",
                                   "title": f"Episode {media_id}", "still": filename}}}

    def seed(self, key, media_id):
        self.service._meta["shows"][key] = self.metadata(media_id)
        result = self.result(media_id)
        self.service._meta["episode_ratings"][key] = {
            "tmdb_id": media_id, "imdb_id": result["imdb_id"],
            "seasons": {"1": dict(result, updated=int(time.time()), stills_for=[1])}}

    def bind(self, media_id):
        with patch.object(self.service, "_fetch_details", return_value={"id": media_id}), \
             patch.object(self.service, "_fetch_metadata", return_value=self.metadata(media_id)):
            self.service.bind_override(self.show, media_id)

    def assert_hidden(self):
        self.assertIsNone(self.service.episode_rating(self.show, 1, 1))
        self.assertEqual(self.service.episode_title(self.show, 1, 1), "")
        self.assertIsNone(self.service.still_file(self.show, 1, 1))
        self.assertNotIn("roster", self.service.episode_season_snapshot(self.show, 1))
        view = viewmodel.build_show_view(self.show, self.service)
        episode = view["seasons"][0]["episodes"][0]
        self.assertFalse(episode["hasRating"])
        self.assertEqual(episode["stillUrl"], "")

    def wait_idle(self):
        deadline = time.monotonic() + 3
        while self.service.is_fetching() and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertFalse(self.service.is_fetching())

    def test_rebind_and_switch_language_never_display_old_facts(self):
        self.seed(self.key, 11)
        self.seed("en:" + self.key, 11)
        self.assertEqual(self.service.episode_rating(self.show, 1, 1)["rating"], 8)
        self.bind(22)
        self.assert_hidden()
        self.service.set_language("en")
        self.assert_hidden()
        self.service.set_language("ru")
        self.assert_hidden()

    def test_rebind_while_worker_in_flight_discards_old_result(self):
        self.seed(self.key, 11)
        started, release = threading.Event(), threading.Event()

        def fetch(key, season, meta, epoch):
            self.assertEqual(meta["tmdb_id"], 11)
            started.set()
            release.wait(5)
            return self.result(11)

        with patch.object(self.service, "_fetch_combined_episode_ratings", side_effect=fetch):
            self.assertTrue(self.service.request_episode_ratings(self.show, [1], force=True))
            self.assertTrue(started.wait(1))
            try:
                self.bind(22)
            finally:
                release.set()
            self.wait_idle()
        self.assert_hidden()
    def test_old_disk_entry_cannot_reuse_wrong_imdb_id_or_seasons(self):
        self.seed(self.key, 11)
        self.bind(22)
        # Reproduce stale data from an older app version, left under en:.
        stale = "en:" + self.key
        self.seed(stale, 11)
        old = self.service._meta["episode_ratings"][stale]
        old["seasons"]["2"] = old["seasons"]["1"]
        self.service.set_language("en")
        self.assert_hidden()
        called = []

        def http(url, headers=None, timeout=8):
            called.append(url)
            if "/external_ids" in url:
                self.assertIn("/tv/22/external_ids", url)
                return {"id": 22, "imdb_id": "tt22"}
            if "omdbapi.com" in url:
                self.assertIn("i=tt22", url)
                return {"Response": "True", "Episodes": [{"Episode": "1", "imdbRating": "7.0", "Title": "B"}]}
            self.assertIn("/tv/22/season/1", url)
            self.assertIn("language=en-US", url)
            return {"episodes": [{"episode_number": 1, "name": "B", "air_date": "2022-01-01"}]}

        with patch("tmdb.http_json", side_effect=http):
            self.assertTrue(self.service.request_episode_ratings(self.show, [1]))
            self.wait_idle()
        self.assertEqual(len(called), 3)
        cache = self.service._meta["episode_ratings"][stale]
        self.assertEqual(cache["tmdb_id"], 22)
        self.assertEqual(cache["imdb_id"], "tt22")
        self.assertNotIn("2", cache["seasons"])
        self.assertEqual(self.service.episode_rating(self.show, 1, 1)["rating"], 7)
        self.assertEqual(self.service.episode_title(self.show, 1, 1), "B")
        self.assertEqual(self.service.episode_season_snapshot(self.show, 1)["roster"], {"1": "2022-01-01"})
        self.service.set_language("ru")
        self.assertEqual(self.service.episode_rating(self.show, 1, 1)["rating"], 7)
        # A same-id bind (e.g. personalized title) must keep verified facts.
        self.bind(22)
        self.assertEqual(self.service.episode_rating(self.show, 1, 1)["rating"], 7)

    def test_queued_stale_season_is_removed_and_new_show_is_not_blocked(self):
        self.seed(self.key, 11)
        started, release = threading.Event(), threading.Event()
        seen = []

        def fetch(key, season, meta, epoch):
            seen.append((key, season, meta["tmdb_id"]))
            if meta["tmdb_id"] == 11:
                started.set()
                release.wait(5)
                return None  # Stale failure cannot back off B's request.
            return self.result(22)

        unrelated = {"folder": "Other show", "kind": "series"}
        other_key = self.service.cache_key(unrelated)
        self.seed(other_key, 33)
        with patch.object(self.service, "_fetch_combined_episode_ratings", side_effect=fetch):
            self.assertTrue(self.service.request_episode_ratings(self.show, [1, 2], force=True))
            self.assertTrue(started.wait(1))
            try:
                self.assertTrue(self.service.request_episode_ratings(unrelated, [1], force=True))
                self.bind(22)
                self.assertTrue(self.service.request_episode_ratings(self.show, [1]))
            finally:
                release.set()
            self.wait_idle()
        self.assertEqual(seen, [(self.key, 1, 11), (other_key, 1, 33), (self.key, 1, 22)])
        self.assertEqual(self.service.episode_rating(self.show, 1, 1)["rating"], 7)
        self.assertNotIn((self.key, 1), self.service._rating_failed)

    def test_clear_and_rebind_same_id_discard_pre_reset_job(self):
        self.bind(11)
        started, release = threading.Event(), threading.Event()

        def fetch(*_):
            started.set()
            release.wait(5)
            return self.result(11)

        with patch.object(self.service, "_fetch_combined_episode_ratings", side_effect=fetch):
            self.assertTrue(self.service.request_episode_ratings(self.show, [1]))
            self.assertTrue(started.wait(1))
            try:
                self.assertTrue(self.service.clear_override(self.show))
                self.bind(11)
            finally:
                release.set()
            self.wait_idle()
        self.assert_hidden()

    def test_explicit_mismatched_media_type_is_never_used_as_tv_cache(self):
        self.seed(self.key, 11)
        self.service._meta["episode_ratings"][self.key]["media_type"] = "movie"
        self.assert_hidden()


from ui_fixture import WindowTests
from PySide6.QtTest import QTest


class RatingIdentityWindowTests(WindowTests):
    def test_details_heatmap_and_player_rebind_without_old_rating(self):
        app = self.app
        service = app.tmdb
        show_id = app.latestCard["id"]
        raw = app._built_by_id[show_id]
        key = service.cache_key(raw)
        now = int(time.time())
        for cache_key in (key, service._other_language_key(key)):
            service._meta["shows"][cache_key] = {
                "tmdb_id": 11, "media_type": "tv", "title": "Synthetic A", "season_numbers": [1, 2], "updated": now}
            service._meta["episode_ratings"][cache_key] = {
                "tmdb_id": 11, "media_type": "tv",
                "seasons": {"1": {"episodes": {"1": {"rating": 8.4, "votes": 3, "title": "Old episode"}},
                                  "roster": {"1": "2020-01-01"}}}}
        self.window.resize(1400, 900)
        app._rebuild_views_only()
        with patch.object(service, "request_episode_ratings"), patch("tmdb.http_json", side_effect=AssertionError("network disabled")), \
             patch.object(service, "_token", return_value="test"), patch.object(service, "_fetch_details", return_value={"id": 22}), \
             patch.object(service, "_fetch_metadata", return_value={
                 "tmdb_id": 22, "media_type": "tv", "title": "Synthetic B", "season_numbers": [1, 2], "updated": now}):
            app.openShow(show_id)
            QTest.qWait(80)
            cell = self.find("objectName", "heatmap-cell-1-1")
            self.assertEqual(cell.property("modelData")["text"], "8.4")
            self.assertTrue(app.bindMetadata(show_id, 22, ""))
            self.wait_for(lambda: service.cached(raw).get("tmdb_id") == 22)
            # If binding happens on a worker, wait for the UI's update, too.
            self.wait_for(lambda: not app.selectedEpisode(0, 0).get("hasRating"))
            QTest.qWait(80)
            # With no known provider ratings the graph is compacted to a
            # clear status instead of drawing an empty matrix.
            panel = self.find("objectName", "episode-heatmap")
            self.find("objectName", "heatmap-empty")
            self.assertEqual(panel.property("report")["rows"][0]["cells"][0]["state"], "unknown")
            self.assertFalse(panel.property("hasKnownCells"))
            app._refresh_player_view()
            self.assertFalse(app._player_view["current"]["hasRating"])
            self.assertNotEqual(app.selectedEpisode(0, 0)["episodeTitle"], "Old episode")
