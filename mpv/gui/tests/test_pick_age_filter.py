"""Explicit age filter: scoped discovery, bounded international verification."""
from dataclasses import replace
from types import SimpleNamespace
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import picks
from age_ratings import AgeFact
import test_pick_cache
from test_picks import view, remote


def request(number, age="", genres=(), *, kind="series", external=True, views=(), online=True):
    return picks.Request(number, external, kind, "ru-RU", online, list(views), {}, (),
                         (), frozenset(), 1, genres=tuple(genres), age=age)


class PickAgeFilterTests(unittest.TestCase):
    setUp = test_pick_cache.CacheTests.setUp

    def test_movie_discover_uses_international_certificate_lookup_and_genre_scope(self):
        rows = {"total_pages": 1, "results": [
            {"id": 1, "title": "Drama", "genre_ids": [18]},
            {"id": 2, "title": "Comedy", "genre_ids": [35]},
            {"id": 3, "title": "Horror", "genre_ids": [27]},
        ]}
        calls = []
        def lookup(category, number, **kwargs):
            calls.append((category, number))
            age, label = ("16+", "PG-13") if number == 1 else ("18+", "R")
            return AgeFact(age, time.time(), "US", label)
        self.service.age_ratings = SimpleNamespace(lookup_fact=lookup)
        engine = picks.Engine(self.service, lambda *args: None)
        self.addCleanup(engine.close)
        req = request(1, "16+", ("drama", "comedy"), kind="movie")
        engine.latest = 1
        with patch.object(self.service, "_token", return_value="offline-test"), \
                patch("tmdb.http_json", return_value=rows) as api:
            cards, error, nxt = engine._build(req)
        self.assertFalse(error)
        self.assertEqual([(c["identity"], c["ageRating"], c["ageRatingRegion"]) for c in cards],
                         [("tmdb:movie:1", "16+", "US")])
        self.assertEqual(nxt, 0)
        query = parse_qs(urlparse(api.call_args_list[0].args[0]).query)
        self.assertNotIn("certification_country", query)
        self.assertNotIn("region", query)
        self.assertNotIn("certification", query)
        self.assertEqual(set(query["with_genres"][0].split("|")), {"18", "35"})
        api.assert_called_once()
        self.assertCountEqual(calls, [("movie", 1), ("movie", 2)])

    def test_tv_lookup_bounded_and_continuation_checks_unseen_candidates(self):
        calls, active, peak = [], 0, 0
        lock = threading.Lock()
        def lookup(category, number, **kwargs):
            nonlocal active, peak
            with lock:
                calls.append((category, number))
                active += 1
                peak = max(peak, active)
            try:
                time.sleep(.015)
                return "12+" if number in (1, 5, 14, 17) else "16+"
            finally:
                with lock:
                    active -= 1
        service = SimpleNamespace(cache_epoch=0, age_ratings=SimpleNamespace(lookup=lookup),
                                  discover_picks=lambda *a, **k: ([remote(i) for i in range(1, 21)], 0))
        engine = picks.Engine(service, lambda *args: None)
        self.addCleanup(engine.close)
        result = []
        for n in (1, 2):
            req = request(n, "12+")
            engine.latest = n
            cards, error, nxt = engine._build(req)
            self.assertFalse(error)
            engine.accepted(req, cards)
            result += [c["identity"] for c in cards]
            self.assertLessEqual(len(calls), n * picks.MAX_AGE_LOOKUPS)
        self.assertEqual(set(result), {"tmdb:tv:1", "tmdb:tv:5", "tmdb:tv:14", "tmdb:tv:17"})
        self.assertEqual(len(result), 4)
        self.assertLessEqual(peak, picks.MAX_AGE_WORKERS)
        self.assertEqual(nxt, 0)

    def test_movie_certificate_preserves_international_provenance(self):
        def discover(*args, **kwargs):
            self.assertNotIn("age_rating", kwargs)
            return [dict(remote(i), url=f"https://www.themoviedb.org/movie/{i}", japaneseAnimation=False)
                    for i in range(1, 7)], 0
        def lookup(category, number, **kwargs):
            self.assertEqual(category, "movie")
            return AgeFact("16+", time.time(), "US", "PG-13") if number < 5 else AgeFact("unknown", time.time(), "", "")
        service = SimpleNamespace(cache_epoch=0, age_ratings=SimpleNamespace(lookup_fact=lookup), discover_picks=discover)
        engine = picks.Engine(service, lambda *args: None)
        self.addCleanup(engine.close)
        engine.latest = 1
        cards, error, _ = engine._build(request(1, "16+", kind="movie"))
        self.assertFalse(error)
        self.assertEqual(len(cards), 4)
        self.assertTrue(all((c["ageRating"], c["ageRatingRegion"], c["ageRatingLabel"]) == ("16+", "US", "PG-13") for c in cards))

    def test_movie_full_cached_shelf_never_requests_additional_pages_or_certificates(self):
        self.service.age_ratings = SimpleNamespace(
            cached_fact=lambda category, number: AgeFact("16+", time.time(), "US", "PG-13"),
            lookup_fact=lambda *a, **k: self.fail("cached certificate must not require network"))
        with patch.object(self.service, "_token", return_value="offline-test"), \
                patch("tmdb.http_json", return_value={"total_pages": 2, "results": [
                    {"id": i, "title": f"Movie {i}", "genre_ids": [18]} for i in range(1, picks.BATCH + 3)]}) as api:
            engine = picks.Engine(self.service, lambda *args: None)
            self.addCleanup(engine.close)
            engine.latest = 1
            cards, error, nxt = engine._build(request(1, "16+", kind="movie"))
        self.assertFalse(error)
        self.assertEqual(len(cards), picks.BATCH)
        self.assertTrue(all(c["ageRatingRegion"] == "US" for c in cards))
        api.assert_called_once()
        self.assertGreater(nxt, 0)

    def test_retired_russian_evidence_never_matches(self):
        def lookup(category, number, **kwargs):
            return AgeFact("16+", time.time(), "US", "TV-14")
        service = SimpleNamespace(cache_epoch=0, age_ratings=SimpleNamespace(
            lookup_fact=lookup, cached_fact=lambda *a: AgeFact("18+", time.time(), "RU", "18+")),
            discover_picks=lambda *a, **k: ([dict(remote(1), ageRating="18+",
                ageRatingRegion="RU", ageRatingSource="discover")], 0))
        engine = picks.Engine(service, lambda *args: None)
        self.addCleanup(engine.close)
        engine.latest = 1
        self.assertEqual(engine._build(request(1, "18+")), ([], "", 0))
        engine.latest = 2
        cards, error, nxt = engine._build(request(2, "16+"))
        self.assertFalse(error)
        self.assertEqual([(c["identity"], c["ageRating"], c["ageRatingRegion"]) for c in cards],
                         [("tmdb:tv:1", "16+", "US")])

    def test_sparse_18plus_automatically_builds_full_stable_shelf(self):
        pages, calls, progress = [], [], []
        wanted = {22, 41, 45, 59, 61, 65, 69, 73}
        def discover(*args, page, **kwargs):
            pages.append(page)
            return [remote(i) for i in range((page - 1) * 20 + 1, page * 20 + 1)], page + 1
        def lookup(category, number, **kwargs):
            calls.append(number)
            age, label = ("18+", "TV-MA") if number in wanted else ("16+", "TV-14")
            return AgeFact(age, time.time(), "US", label)
        service = SimpleNamespace(cache_epoch=0, age_ratings=SimpleNamespace(lookup_fact=lookup),
                                  discover_picks=discover)
        engine = picks.Engine(service, lambda *args: None,
                              progress_publish=lambda _, cards: progress.append([c["identity"] for c in cards]))
        self.addCleanup(engine.close)
        engine.latest = 1
        cards, error, nxt = engine._build(request(1, "18+"))
        final = [card["identity"] for card in cards]
        self.assertFalse(error)
        self.assertEqual(set(final), {f"tmdb:tv:{i}" for i in wanted})
        self.assertEqual(len(final), picks.BATCH)
        self.assertTrue(all(c["ageRating"] == "18+" for c in cards))
        self.assertEqual(pages, [1, 2, 3, 4])
        self.assertLessEqual(len(calls), picks.MAX_AGE_SCAN_LOOKUPS)
        self.assertGreater(nxt, 0)
        self.assertTrue(progress)
        self.assertTrue(all(prefix == final[:len(prefix)] for prefix in progress))

    def test_cached_tv_facts_across_pages_do_not_consume_network_budget(self):
        pages, calls = [], []
        def discover(*args, page, **kwargs):
            pages.append(page)
            return [remote(i) for i in range((page - 1) * 20 + 1, page * 20 + 1)], page + 1
        def cached(category, number):
            age, label = ("18+", "TV-MA") if number % 10 == 0 else ("16+", "TV-14")
            return AgeFact(age, time.time(), "US", label)
        def lookup(*args, **kwargs):
            calls.append(args)
            return None
        service = SimpleNamespace(cache_epoch=0, age_ratings=SimpleNamespace(cached_fact=cached, lookup_fact=lookup),
                                  discover_picks=discover)
        engine = picks.Engine(service, lambda *args: None)
        self.addCleanup(engine.close)
        engine.latest = 1
        cards, error, nxt = engine._build(request(1, "18+"))
        self.assertFalse(error)
        self.assertEqual(len(cards), picks.BATCH)
        self.assertEqual(pages, [1, 2, 3, 4])
        self.assertEqual(calls, [])
        self.assertGreater(nxt, 0)

    def test_no_match_scan_is_bounded_and_continuation_does_not_rewind(self):
        pages, calls = [], []
        def discover(*args, page, **kwargs):
            pages.append(page)
            return [remote(i) for i in range((page - 1) * 20 + 1, page * 20 + 1)], page + 1 if page < 5 else 0
        def lookup(category, number, **kwargs):
            calls.append(number)
            return AgeFact("18+" if number > 80 else "16+", time.time(), "US",
                           "TV-MA" if number > 80 else "TV-14")
        service = SimpleNamespace(cache_epoch=0, age_ratings=SimpleNamespace(lookup_fact=lookup),
                                  discover_picks=discover)
        engine = picks.Engine(service, lambda *args: None)
        self.addCleanup(engine.close)
        engine.latest = 1
        first, error, nxt = engine._build(request(1, "18+"))
        self.assertEqual((first, error), ([], ""))
        self.assertGreater(nxt, 0)
        self.assertEqual(pages, [1, 2, 3, 4])
        self.assertLessEqual(len(calls), picks.MAX_AGE_SCAN_LOOKUPS)
        engine.latest = 2
        second, error, _ = engine._build(replace(request(2, "18+"), page=nxt))
        self.assertFalse(error)
        self.assertEqual(pages, [1, 2, 3, 4, 5])
        self.assertEqual(len(second), picks.BATCH)
        self.assertTrue(all(c["ageRating"] == "18+" for c in second))
        self.assertEqual(len(calls), len(set(calls)))

    def test_provider_age_failure_stops_multi_page_scan_and_returns_error(self):
        pages, calls = [], []
        def discover(*args, page, **kwargs):
            pages.append(page)
            return [remote(i) for i in range((page - 1) * 20 + 1, page * 20 + 1)], page + 1
        def lookup(category, number, **kwargs):
            calls.append(number)
            return None
        service = SimpleNamespace(cache_epoch=0, age_ratings=SimpleNamespace(lookup=lookup),
                                  discover_picks=discover)
        engine = picks.Engine(service, lambda *args: None)
        self.addCleanup(engine.close)
        engine.latest = 1
        cards, error, nxt = engine._build(request(1, "18+"))
        self.assertFalse(cards)
        self.assertTrue(error)
        self.assertEqual(nxt, 0)
        self.assertEqual(pages, [1])
        self.assertLessEqual(len(calls), picks.MAX_AGE_LOOKUPS)

    def test_failed_certificates_do_not_create_endless_empty_page(self):
        calls = []
        def lookup(category, number, **kwargs):
            calls.append(number)
            return None
        service = SimpleNamespace(cache_epoch=0, age_ratings=SimpleNamespace(lookup=lookup),
                                  discover_picks=lambda *a, **k: ([remote(1), remote(2)], 0))
        engine = picks.Engine(service, lambda *args: None)
        self.addCleanup(engine.close)
        engine.latest = 1
        cards, error, nxt = engine._build(request(1, "unknown"))
        self.assertFalse(cards)
        self.assertTrue(error)
        self.assertEqual(nxt, 0)
        engine.latest = 2
        cards, error, nxt = engine._build(request(2, "unknown"))
        self.assertFalse(cards)
        self.assertTrue(error)
        self.assertEqual(nxt, 0)
        self.assertCountEqual(calls, [1, 2])

    def test_local_age_and_genre_filters_unknown_unbound_not_failed_typed(self):
        views = [
            view("known", genres=("Drama",), ageRating="12+"),
            view("wrong", genres=("Horror",), ageRating="12+"),
            view("lookup", tmdbId=10, genres=("Drama",)),
            view("unbound", genres=("Drama",)),
            view("unknown", tmdbId=11, genres=("Drama",)),
            view("failed", tmdbId=12, genres=("Drama",)),
        ]
        calls = []
        def lookup(category, number, **kwargs):
            calls.append(number)
            return {10: "12+", 11: "unknown", 12: None}[number]
        engine = picks.Engine(SimpleNamespace(cache_epoch=0, age_ratings=SimpleNamespace(lookup=lookup)),
                              lambda *args: None)
        self.addCleanup(engine.close)
        first = request(1, "12+", ("drama",), external=False, views=views)
        engine.latest = 1
        cards, error, nxt = engine._build(first)
        self.assertFalse(error)
        self.assertEqual({c["key"] for c in cards}, {"known", "lookup"})
        engine.accepted(first, cards)
        self.assertTrue(engine.has_seen(False, "series", ["drama"], "12+"))
        second = request(2, "unknown", ("drama",), external=False, views=views)
        engine.latest = 2
        cards, error, _ = engine._build(second)
        self.assertFalse(error)
        self.assertEqual({c["key"] for c in cards}, {"unbound", "unknown"})
        self.assertNotIn("failed", {c["key"] for c in cards})
        self.assertCountEqual(calls, [10, 11, 12])
        # Offline local data can be absent, but no network is attempted.
        req = request(3, "unknown", ("drama",), external=False, views=views, online=False)
        engine.latest = 3
        cards, _, _ = engine._build(req)
        self.assertIn("failed", {c["key"] for c in cards})
        self.assertCountEqual(calls, [10, 11, 12])

    def test_no_age_filter_never_calls_lookup(self):
        helper = SimpleNamespace(lookup=lambda *a, **k: self.fail("unfiltered age lookup"))
        engine = picks.Engine(SimpleNamespace(cache_epoch=0, age_ratings=helper,
                              discover_picks=lambda *a, **k: ([remote(1)], 0)), lambda *args: None)
        self.addCleanup(engine.close)
        engine.latest = 1
        cards, _, _ = engine._build(request(1))
        self.assertEqual(len(cards), 1)

    def test_switching_tv_age_band_reuses_same_public_pages(self):
        rows = {"total_pages": 1, "results": [
            {"id": i, "name": f"Series {i}", "genre_ids": [18]} for i in range(1, 21)]}
        calls = []
        def lookup(category, number, **kwargs):
            calls.append(number)
            band, raw = ("16+", "TV-14") if number % 2 else ("18+", "TV-MA")
            return AgeFact(band, time.time(), "US", raw)
        self.service.age_ratings = SimpleNamespace(lookup_fact=lookup)
        engine = picks.Engine(self.service, lambda *args: None)
        self.addCleanup(engine.close)
        with patch.object(self.service, "_token", return_value="offline-test"), \
                patch("tmdb.http_json", return_value=rows) as api:
            engine.latest = 1
            first, _, _ = engine._build(request(1, "16+"))
            engine.latest = 2
            second, _, _ = engine._build(request(2, "18+"))
        api.assert_called_once()
        self.assertEqual(len(first), picks.BATCH)
        self.assertEqual(len(second), picks.BATCH)
        self.assertTrue(all(c["ageRating"] == "16+" for c in first))
        self.assertTrue(all(c["ageRating"] == "18+" for c in second))
        # The real helper joins/cache-hits completed lookups; cancelled
        # in-flight calls are allowed to be retried within the request budget.
        self.assertLessEqual(len(calls), 2 * picks.MAX_AGE_LOOKUPS)

    def test_slow_verification_emits_first_success_and_stops_at_deadline(self):
        blocked, release, progress = threading.Event(), threading.Event(), threading.Event()
        active = []
        def lookup(category, number, **kwargs):
            if number == 1:
                return "12+"
            active.append(number)
            blocked.set()
            release.wait(2)
            return "12+"
        service = SimpleNamespace(cache_epoch=0, age_ratings=SimpleNamespace(lookup=lookup),
                                  discover_picks=lambda *a, **k: ([remote(i) for i in range(1, 5)], 0))
        engine = picks.Engine(service, lambda *args: None, progress_publish=lambda *args: progress.set())
        self.addCleanup(engine.close)
        engine.latest = 1
        try:
            with patch("picks.AGE_WAIT", .15):
                start = time.monotonic()
                cards, error, nxt = engine._build(request(1, "12+"))
                elapsed = time.monotonic() - start
            self.assertTrue(blocked.is_set())
            self.assertTrue(progress.is_set())
            self.assertLess(elapsed, .4)
            self.assertFalse(error)
            self.assertEqual([c["identity"] for c in cards], ["tmdb:tv:1"])
            self.assertGreater(nxt, 0)
        finally:
            release.set()
            engine.close()
