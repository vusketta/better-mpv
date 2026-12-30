"""Strict OR genre filters, isolated rotation and provider query contracts."""
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import picks
import test_pick_cache
from test_picks import view, remote
from tmdb import canonical_pick_genres, pick_filter_genre_choices


def request(number, genres=(), *, kind="movie", external=True, views=(), favorites=()):
    return picks.Request(number, external, kind, "ru-RU", True, list(views), {}, tuple(favorites),
                         (), frozenset(), 1, genres=tuple(genres))


class PickGenreFilterTests(unittest.TestCase):
    setUp = test_pick_cache.CacheTests.setUp

    def test_explicit_movie_or_query_and_local_postfilter(self):
        rows = {"total_pages": 2, "results": [
            {"id": 1, "title": "Drama", "genre_ids": [18]},
            {"id": 2, "title": "Comedy", "genre_ids": [35]},
            {"id": 3, "title": "Horror", "genre_ids": [27]},
            {"id": 4, "title": "Unknown", "genre_ids": []},
        ]}
        with patch.object(self.service, "_token", return_value="offline-test"), \
                patch("tmdb.http_json", return_value=rows) as api:
            cards, nxt = self.service.discover_picks("movie", ("horror",), set(), locale="en-US",
                                                      filter_genres=("drama", "comedy"))
        self.assertEqual({r["displayTitle"] for r in cards}, {"Drama", "Comedy"})
        self.assertEqual(nxt, 2)
        query = parse_qs(urlparse(api.call_args.args[0]).query)
        self.assertEqual(set(query["with_genres"][0].split("|")), {"18", "35"})

    def test_anime_or_split_has_mandatory_animation_and_budget(self):
        calls = []
        def api(url, *args, **kwargs):
            query = parse_qs(urlparse(url).query)
            genres = query["with_genres"][0]
            category = "movie" if "/discover/movie" in url else "tv"
            calls.append((category, genres))
            # Deliberately return an unrelated anime and live action, too.
            return {"total_pages": 1, "results": [
                {"id": 1, "title": "A", "genre_ids": [16, 18], "original_language": "ja"},
                {"id": 2, "title": "B", "genre_ids": [16, 35], "original_language": "ja"},
                {"id": 3, "title": "C", "genre_ids": [16, 27], "original_language": "ja"},
                {"id": 4, "title": "D", "genre_ids": [18], "original_language": "ja"},
            ]}
        engine = picks.Engine(self.service, lambda *args: None)
        self.addCleanup(engine.close)
        reports = []
        with patch.object(self.service, "_token", return_value="offline-test"), patch("tmdb.http_json", side_effect=api):
            for number in (1, 2):
                req = request(number, ("drama", "comedy"), kind="anime")
                engine.latest = number
                cards, error, nxt = engine._build(req)
                self.assertFalse(error)
                engine.accepted(req, cards)
                reports.extend(c["identity"] for c in cards)
                self.assertLessEqual(len(calls), number * picks.MAX_REFILL_FETCH)
        self.assertEqual(set(reports), {"tmdb:movie:1", "tmdb:movie:2", "tmdb:tv:1", "tmdb:tv:2"})
        self.assertEqual(len(reports), 4)
        test_pick_cache.until(lambda: not engine.impressions.writing)
        self.assertEqual(set(calls), {("tv", "16,18"), ("movie", "16,18"),
                                      ("tv", "16,35"), ("movie", "16,35")})

    def test_unsupported_genre_has_no_network_or_broad_fallback(self):
        with patch("tmdb.http_json") as api:
            cards, nxt = self.service.discover_picks("movie", (), (), filter_genres=("news",))
        self.assertEqual((cards, nxt), ([], 0))
        api.assert_not_called()
        engine = picks.Engine(self.service, lambda *args: None)
        self.addCleanup(engine.close)
        engine.latest = 1
        with patch.object(self.service, "discover_picks") as api:
            cards, error, nxt = engine._build(request(1, ("news",)))
        self.assertEqual((cards, error, nxt), ([], "", 0))
        api.assert_not_called()

    def test_filtered_scope_independent_of_unfiltered_seen_and_global_hide(self):
        views = [view("A", kind="movie", genres=("Drama",)), view("B", kind="movie", genres=("Comedy",)),
                 view("C", kind="movie", genres=("Horror",)), view("D", kind="movie", genres=())]
        engine = picks.Engine(SimpleNamespace(cache_epoch=0), lambda *args: None)
        self.addCleanup(engine.close)
        for number, filters, expected in ((1, ("drama", "comedy"), {"A", "B"}),
                                           (2, ("comedy", "drama"), set()),
                                           (3, ("drama",), {"A"}),
                                           (4, (), {"A", "B", "C", "D"})):
            req = request(number, filters, external=False, views=views)
            engine.latest = number
            cards, _, _ = engine._build(req)
            self.assertEqual({c["key"] for c in cards}, expected)
            engine.accepted(req, cards)
        self.assertTrue(engine.has_seen(False, "movie", ["drama", "comedy"]))
        engine.restart(False, "movie", ["drama", "comedy"])
        self.assertFalse(engine.has_seen(False, "movie", ["drama", "comedy"]))
        self.assertTrue(engine.has_seen(False, "movie"))
        req = replace(request(5, ("drama","comedy"), external=False, views=views), hidden=("A",))
        engine.latest = 5
        cards, _, _ = engine._build(req)
        self.assertEqual([c["key"] for c in cards], ["B"])

    def test_filtered_provider_cache_isolated_and_favorite_not_provider_filter(self):
        calls = []
        def discover(*args, filter_genres=(), **kw):
            calls.append(tuple(filter_genres))
            return [remote(1, "movie", ("Drama",)), remote(2, "movie", ("Comedy",)),
                    remote(3, "movie", ("Horror",))], 0
        with patch.object(self.service, "discover_picks", side_effect=discover), \
                patch.object(self.service, "related_picks") as related:
            for number, filters, expected in ((1, ("drama",), {1}), (2, ("comedy",), {2}),
                                              (3, ("drama",), {1}), (4, (), {1, 2, 3})):
                # Separate engines simulate returning to the same cache.
                engine = picks.Engine(self.service, lambda *args: None)
                engine.latest = number
                req = request(number, filters, favorites=("Horror",))
                cards, error, _ = engine._build(req)
                self.assertFalse(error)
                self.assertEqual({int(c["identity"].split(":")[-1]) for c in cards}, expected)
                engine.close()
            related.assert_not_called()
        self.assertEqual(calls, [("drama",), ("comedy",), ()])

    def test_provider_genre_choices_and_canonical_keys(self):
        film = {r["key"] for r in pick_filter_genre_choices("movie", "en-US")}
        tv = {r["key"] for r in pick_filter_genre_choices("series", "en-US")}
        anime = {r["key"] for r in pick_filter_genre_choices("anime", "ru-RU")}
        self.assertIn("horror", film)
        self.assertNotIn("news", film)
        self.assertIn("news", tv)
        self.assertNotIn("horror", tv)
        self.assertEqual(anime, film | tv)
        self.assertEqual(canonical_pick_genres((" Drama ", "drama", "COMEDY")), ("comedy", "drama"))

    def test_many_filter_scopes_and_explicit_replays_remain_bounded(self):
        engine = picks.Engine(SimpleNamespace(cache_epoch=0), lambda *args: None)
        self.addCleanup(engine.close)
        for number in range(1, picks.MAX_FILTER_SCOPES * 3):
            genre = f"synthetic-{number}"
            req = request(number, (genre,), external=False, views=[
                view("A", kind="movie", genres=(genre,))
            ])
            engine.latest = number
            cards, _, _ = engine._build(req)
            engine.accepted(req, cards)
            if number % 2:
                engine.restart(False, "movie", [genre])
        self.assertLessEqual(len(engine.seen), picks.MAX_FILTER_SCOPES)
        self.assertLessEqual(len(engine.recent), picks.MAX_FILTER_SCOPES)
