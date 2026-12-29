"""Explicit RU age filter: scoped movie query, bounded typed verification."""
from dataclasses import replace
from types import SimpleNamespace
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import picks
import test_pick_cache
from test_picks import view, remote


def request(number, age="", genres=(), *, kind="series", external=True, views=(), online=True):
    return picks.Request(number, external, kind, "ru-RU", online, list(views), {}, (),
                         (), frozenset(), 1, genres=tuple(genres), age=age)


class PickAgeFilterTests(unittest.TestCase):
    setUp = test_pick_cache.CacheTests.setUp

    def test_exact_movie_discover_ru_is_scoped_and_never_looks_up_each_title(self):
        rows = {"total_pages": 1, "results": [
            {"id": 1, "title": "Drama", "genre_ids": [18]},
            {"id": 2, "title": "Comedy", "genre_ids": [35]},
            {"id": 3, "title": "Horror", "genre_ids": [27]},
        ]}
        def lookup(*args, **kwargs):
            self.fail("Exact movie Discover should not request per-title ages")
        self.service.age_ratings = SimpleNamespace(lookup=lookup,
                                                   peek=lambda category, number: "18+" if number == 2 else None)
        engine = picks.Engine(self.service, lambda *args: None)
        self.addCleanup(engine.close)
        req = request(1, "16+", ("drama", "comedy"), kind="movie")
        engine.latest = 1
        with patch.object(self.service, "_token", return_value="offline-test"), \
                patch("tmdb.http_json", return_value=rows) as api:
            cards, error, nxt = engine._build(req)
        self.assertFalse(error)
        self.assertEqual([(c["identity"], c["ageRating"]) for c in cards], [("tmdb:movie:1", "16+")])
        self.assertEqual(nxt, 0)
        query = parse_qs(urlparse(api.call_args.args[0]).query)
        self.assertEqual(query["certification_country"], ["RU"])
        self.assertEqual(query["region"], ["RU"])
        self.assertEqual(query["certification"], ["16+"])
        self.assertEqual(set(query["with_genres"][0].split("|")), {"18", "35"})
        api.assert_called_once()
        self.assertNotIn((self.service.cache_epoch, "tmdb:movie:1"), engine.age_values)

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
