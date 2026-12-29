"""A recommendation uses existing synopses without extra provider requests."""
import unittest
import json
import threading
from dataclasses import replace
from urllib.parse import urlparse, parse_qs
from types import SimpleNamespace
from unittest.mock import patch

import picks
import pick_cache as pc
import test_pick_cache
from test_pick_cache import until, request, remote
from tmdb import MetadataService, pick_overview


class PickOverviewTests(unittest.TestCase):
    def test_synopsis_from_existing_provider_page_and_local_card(self):
        service = SimpleNamespace(_token=lambda: "synthetic", locale="ru-RU", timeout=4)
        response = {"results": [
            {"id": 11, "name": "Synthetic", "overview": "A voyage.\nA discovery.", "genre_ids": [18]},
            {"id": 12, "name": "Unknown", "overview": {"malformed": True}, "genre_ids": [18]},
        ], "total_pages": 1}
        with patch("tmdb.http_json", return_value=response) as http:
            rows, next_page = MetadataService._pick_page(service, "tv", (), (), False, 1, None, 0)
            cards = picks.choose(rows, set(), {}, (), set(), 4)
            self.assertEqual(http.call_count, 1)
        self.assertEqual(next_page, 0)
        by_title = {c["title"]: c for c in cards}
        self.assertEqual(by_title["Synthetic"]["overview"], "A voyage. A discovery.")
        self.assertEqual(by_title["Unknown"]["overview"], "")
        local = {"id": "local:one", "kind": "series", "displayTitle": "Local",
                 "overview": "A known local synopsis.", "genres": []}
        old_cached = {"id": "local:two", "kind": "series", "displayTitle": "Old",
                      "genres": []}
        with patch("tmdb.http_json", side_effect=AssertionError("unexpected network")):
            by_title = {c["title"]: c for c in picks.choose(
                [local, old_cached], set(), {}, (), set(), 8)}
        self.assertEqual(by_title["Local"]["overview"], "A known local synopsis.")
        self.assertEqual(by_title["Old"]["overview"], "")

    def test_synopsis_is_bounded_and_plain(self):
        self.assertEqual(pick_overview(None), "")
        self.assertEqual(pick_overview(["invalid"]), "")
        self.assertEqual(pick_overview("  A\x00B\tC  "), "A B C")
        result = pick_overview("Story " * 900)
        self.assertLessEqual(len(result), 700)
        self.assertTrue(result.endswith("…"))


class LazyPickOverviewTests(unittest.TestCase):
    setUp = test_pick_cache.CacheTests.setUp

    def queue(self):
        emitted = []
        queue = pc.OverviewQueue(self.service, lambda *args: emitted.append(args))
        self.addCleanup(queue.close)
        return queue, emitted

    def test_legacy_fresh_page_stays_fast_then_gains_synopsis_without_reset(self):
        key = json.dumps(("anime", "ru-RU", 0, (), 1), ensure_ascii=False)
        row = remote(912, poster=False)
        pc.write_page(self.service, key, [row], 0, self.service.cache_epoch)
        movie_key = json.dumps(("anime", "ru-RU", ("movie", 0), (), 1), ensure_ascii=False)
        pc.write_page(self.service, movie_key, [], 0, self.service.cache_epoch)
        req = replace(request(1), kind="anime")
        engine = picks.Engine(self.service, lambda *args: None)
        engine.latest = 1
        self.addCleanup(engine.close)
        with patch.object(self.service, "discover_picks") as discover, \
                patch("tmdb.http_json") as http:
            cards, _, _ = engine._build(req)
            self.assertEqual(len(cards), 1)
            self.assertFalse(cards[0]["overview"])
            discover.assert_not_called()
            http.assert_not_called()
        engine.accepted(req, cards)
        until(lambda: not engine.impressions.writing)
        queue, emitted = self.queue()
        with patch.object(self.service, "_token", return_value="offline-test"), \
                patch("tmdb.http_json", return_value={"id": 912, "overview": "Localized story."}) as http:
            queue.request(1, "tmdb:tv:912", "ru-RU")
            until(lambda: not queue.running)
            self.assertEqual(emitted[-1][3:], ("Localized story.", "ru-RU", "ready"))
            queue.request(2, "tmdb:tv:912", "ru-RU")
            until(lambda: not queue.running)
            http.assert_called_once()
        fresh, rows, nxt = pc.read_page(self.service, key)
        self.assertTrue(fresh)
        self.assertEqual(rows[0]["overview"], "Localized story.")
        self.assertEqual(nxt, 0)
        self.assertTrue(engine.has_seen(True, "anime"))
        self.assertEqual(len(engine.impressions.recent[(True, "anime")]), 1)

    def test_anime_discover_and_related_preserve_localized_synopsis(self):
        response = {"total_pages": 1, "results": [
            {"id": 91, "name": "Anime", "genre_ids": [16], "origin_country": ["JP"],
             "overview": "Localized anime synopsis."}]}
        with patch.object(self.service, "_token", return_value="offline-test"), \
                patch("tmdb.http_json", return_value=response) as http:
            a, _ = self.service.discover_picks("tv", (), (), anime=True, locale="ru-RU")
            b, _ = self.service.related_picks("tv", 12, anime=True, page=1, locale="ru-RU")
        self.assertEqual(a[0]["overview"], b[0]["overview"])
        self.assertEqual(a[0]["overview"], "Localized anime synopsis.")
        self.assertEqual(http.call_count, 2)
        self.assertIn("language=ru-RU", http.call_args.args[0])

    def test_missing_russian_uses_english_once_and_reuses_typed_cache(self):
        queue, emitted = self.queue()
        responses = [{"id": 5, "overview": ""}, {"id": 5, "overview": "English fallback."}]
        with patch.object(self.service, "_token", return_value="offline-test"), \
                patch("tmdb.http_json", side_effect=responses) as http:
            queue.request(1, "tmdb:tv:5", "ru-RU")
            until(lambda: not queue.running)
            self.assertEqual(emitted[-1][3:], ("English fallback.", "en-US", "ready"))
            self.assertEqual([parse_qs(urlparse(c.args[0]).query)["language"][0]
                              for c in http.call_args_list], ["ru-RU", "en-US"])
        self.assertEqual(pc.read_synopsis(self.service, "tmdb:tv:5", "ru-RU"), ("English fallback.", "en-US"))
        self.assertIsNone(pc.read_synopsis(self.service, "tmdb:movie:5", "ru-RU"))
        new, emissions = self.queue()
        with patch("tmdb.http_json") as http:
            new.request(2, "tmdb:tv:5", "en-US")
            until(lambda: not new.running)
            http.assert_not_called()
        self.assertEqual(emissions[-1][3:], ("English fallback.", "en-US", "ready"))

    def test_localized_catalog_cache_reuses_exact_type_without_api(self):
        self.service._meta["shows"] = {
            "movie:collision": {"tmdb_id": 8, "media_type": "movie", "overview": "Wrong type"},
            "correct": {"tmdb_id": 8, "media_type": "tv", "overview": "Cached Russian"},
        }
        queue, emitted = self.queue()
        with patch("tmdb.http_json") as http:
            queue.request(1, "tmdb:tv:8", "ru-RU")
            until(lambda: not queue.running)
            http.assert_not_called()
        self.assertEqual(emitted[-1][3:], ("Cached Russian", "ru-RU", "ready"))

    def test_error_backoff_and_negative_cache_distinguish_missing_from_failure(self):
        queue, emitted = self.queue()
        from tmdb import ProviderError
        with patch.object(self.service, "_token", return_value="offline-test"), \
                patch("tmdb.http_json", side_effect=ProviderError("synthetic timeout")) as http:
            for n in (1, 2):
                queue.request(n, "tmdb:tv:10", "ru-RU")
                until(lambda: not queue.running)
            http.assert_called_once()
        self.assertEqual(emitted[-1][5], "error")
        self.assertIsNone(pc.read_synopsis(self.service, "tmdb:tv:10", "ru-RU"))
        with patch.object(self.service, "_token", return_value="offline-test"), \
                patch("tmdb.http_json", return_value={"id": 11, "overview": ""}) as http:
            for n in (3, 4):
                queue.request(n, "tmdb:tv:11", "ru-RU")
                until(lambda: not queue.running)
            self.assertEqual(http.call_count, 2)
        self.assertEqual(emitted[-1][3:], ("", "ru-RU", "ready"))

    def test_cancelled_hover_skips_fallback_and_replaces_pending(self):
        queue, emitted = self.queue()
        started, release = threading.Event(), threading.Event()
        calls = []
        def http(url, *args, **kwargs):
            number = int(urlparse(url).path.split("/")[-1])
            calls.append(number)
            if number == 1:
                started.set()
                release.wait(3)
                return {"id": 1, "overview": ""}
            return {"id": number, "overview": "Current hover."}
        try:
            with patch.object(self.service, "_token", return_value="offline-test"), \
                    patch("tmdb.http_json", side_effect=http):
                queue.request(1, "tmdb:tv:1", "ru-RU")
                self.assertTrue(started.wait(1))
                queue.request(2, "tmdb:tv:2", "ru-RU")
                queue.request(3, "tmdb:tv:3", "ru-RU")
                release.set()
                until(lambda: not queue.running)
            self.assertEqual(calls, [1, 3])
            self.assertEqual([r[0] for r in emitted], [3])
            self.assertIsNone(pc.read_synopsis(self.service, "tmdb:tv:1", "ru-RU"))
        finally:
            release.set()
            queue.close()
            until(lambda: not queue.running)

    def test_clear_cache_during_request_fences_publication_and_disk_write(self):
        queue, emitted = self.queue()
        started, release = threading.Event(), threading.Event()

        def http(*args, **kwargs):
            started.set()
            release.wait(3)
            return {"id": 5, "overview": "Outdated result."}

        try:
            with patch.object(self.service, "_token", return_value="offline-test"), \
                    patch("tmdb.http_json", side_effect=http):
                queue.request(1, "tmdb:tv:5", "ru-RU")
                self.assertTrue(started.wait(1))
                self.service.clear_cache()
                release.set()
                until(lambda: not queue.running)
            self.assertFalse(emitted)
            self.assertIsNone(pc.read_synopsis(self.service, "tmdb:tv:5", "ru-RU"))
            self.assertFalse((self.service.cache_dir / pc.META_NAME).exists())
        finally:
            release.set()
            queue.close()
            until(lambda: not queue.running)
