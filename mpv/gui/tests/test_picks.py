import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import picks


def view(key, kind="series", genres=("Drama",), **kwargs):
    return dict(id=key, kind=kind, displayTitle=key, genres=list(genres), yearText="2024",
                watchedCount=0, missing=False, offline=False, **kwargs)


def remote(i, kind="tv", genres=("Drama",)):
    return dict(displayTitle=f"Candidate {i}", yearText="2024", genres=list(genres),
                url=f"https://www.themoviedb.org/{kind}/{i}", rating=7.5, votes=100)


class PickRankingTests(unittest.TestCase):
    def test_relevance_and_reasons_precede_randomness(self):
        history = [view("liked", genres=("Drama",)), view("bad", genres=("Horror",))]
        favorite, learned = picks.profile(history, "series", {"liked": 9, "bad": 1}, ("Comedy",))
        rows = [view("drama", genres=("Drama",)), view("horror", genres=("Horror",)),
                view("favorite", genres=("Comedy",))]
        for seed in range(10):
            cards = picks.choose(rows, favorite, learned, (), set(), seed, limit=1)
            self.assertEqual(cards[0]["key"], "favorite")
            self.assertEqual((cards[0]["reason"], cards[0]["reasonGenre"]), ("favorite", "Comedy"))
        ranked = picks.choose(rows[:2], set(), learned, (), set(), 8)
        self.assertEqual([x["key"] for x in ranked], ["drama", "horror"])
        self.assertEqual(ranked[0]["reason"], "ratings")

    def test_recent_rotation_stays_in_relevance_band(self):
        rows = [view(f"drama{i}") for i in range(9)] + [view("irrelevant", genres=("Horror",))]
        first = picks.choose(rows, {"drama"}, {}, (), set(), 19)
        second = picks.choose(rows, {"drama"}, {}, [c["identity"] for c in first], set(), 20)
        self.assertEqual(first, picks.choose(rows, {"drama"}, {}, (), set(), 19))
        self.assertFalse({x["identity"] for x in first} & {x["identity"] for x in second})
        self.assertTrue(all(c["reason"] == "favorite" for c in first + second))

    def test_provider_identity_is_typed_and_legacy_links_deduplicate(self):
        local = view("manual:pick-tv-22", tmdbId=22)
        other = view("manual:pick-movie-22", kind="movie", tmdbId=22)
        old = view("manual:old", manualUrl="https://www.themoviedb.org/tv/22")
        hidden = picks.canonical_hidden(["https://www.themoviedb.org/tv/22"])
        self.assertEqual(picks.identity(local), picks.identity(old))
        self.assertNotEqual(picks.identity(local), picks.identity(other))
        self.assertEqual(picks.unique_candidates([local, other, old], hidden), [other])
        self.assertEqual(len(picks.unique_candidates([local, old], set())), 1)


class PickEngineTests(unittest.TestCase):
    def req(self, number, *, external=True, page=1, views=(), hidden=(), pending=(), online=True):
        return picks.Request(number, external, "series", "ru-RU", online, list(views), {}, (),
                             tuple(hidden), frozenset(pending), page)

    def test_cache_refilters_added_hidden_and_pending_on_refresh(self):
        calls = []
        def discover(category, genres, excluded, *, anime, page, locale):
            calls.append((category, page, locale))
            return [remote(i) for i in range(1, 13)], 0
        service = SimpleNamespace(cache_epoch=0, discover_picks=discover)
        engine = picks.Engine(service, lambda *args: None)
        engine.epoch = 123
        req1 = self.req(1)
        engine.latest = 1
        first, error, _ = engine._build(req1)
        self.assertFalse(error)
        engine.accepted(req1, first, refresh=True)
        req2 = self.req(2, views=[view("manual:pick-tv-1", tmdbId=1)],
                        hidden=["https://www.themoviedb.org/tv/2"], pending=["tmdb:tv:3"])
        engine.latest = 2
        second, error, _ = engine._build(req2)
        self.assertFalse(error)
        self.assertEqual(calls, [("tv", 1, "ru-RU")])
        self.assertFalse({card["identity"] for card in second} & {"tmdb:tv:1", "tmdb:tv:2", "tmdb:tv:3"})
        self.assertFalse({card["identity"] for card in first} & {card["identity"] for card in second})

    def test_latest_local_does_not_wait_for_old_network(self):
        started = threading.Event()
        release = threading.Event()
        emitted = threading.Event()
        rows = []
        def discover(*args, **kwargs):
            started.set()
            release.wait(5)
            return [remote(1)], 0
        def publish(*args):
            rows.append(args)
            emitted.set()
        engine = picks.Engine(SimpleNamespace(cache_epoch=0, discover_picks=discover), publish)
        try:
            engine.submit(self.req(1))
            self.assertTrue(started.wait(2))
            engine.submit(self.req(2, external=False, views=[view("local")]))
            self.assertTrue(emitted.wait(2))
            self.assertEqual(rows[0][0], 2)
            release.set()
            deadline = time.monotonic() + 2
            while True in engine.running and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertEqual([r[0] for r in rows], [2])
        finally:
            release.set()
            engine.close()

    def test_small_exhausted_pool_and_online_disabled(self):
        engine = picks.Engine(SimpleNamespace(cache_epoch=0), lambda *args: None)
        request = self.req(1, external=False, views=[view("one")])
        engine.latest = 1
        cards, error, nxt = engine._build(request)
        self.assertEqual(len(cards), 1)
        self.assertFalse(error)
        self.assertEqual(nxt, 0)
        cards, error, nxt = engine._build(self.req(2, online=False))
        self.assertEqual(cards, [])
        self.assertTrue(error)
        self.assertEqual(nxt, 0)
