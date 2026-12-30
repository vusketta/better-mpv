"""Typed movie/anime recommendation scopes, including pre-classification caches."""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import card_links
import pick_cache as pc
import picks
from tmdb import ProviderError
import test_pick_cache
from test_picks import view, remote
from ui_fixture import WindowTests, walk


def provider_rows():
    return {"results": [
        {"id": 1, "title": "Japanese-language anime", "genre_ids": [16], "original_language": "ja"},
        {"id": 2, "title": "Japanese-origin anime", "genre_ids": [16], "origin_country": ["JP"],
         "original_language": "en"},
        {"id": 3, "title": "Western animated film", "genre_ids": [16], "original_language": "en"},
        {"id": 4, "title": "Japanese live action", "genre_ids": [18], "original_language": "ja"},
        {"id": 5, "title": "Unclassified animated film", "genre_ids": [16]},
        {"id": 6, "title": "Western co-production", "genre_ids": [16], "origin_country": ["US"]},
    ], "total_pages": 2}


def request(number, kind, views=(), ratings=None, external=True):
    return picks.Request(number, external, kind, "ru-RU", True, list(views), ratings or {},
                         (), (), frozenset(), 1)


class PickMovieCategoryTests(unittest.TestCase):
    setUp = test_pick_cache.CacheTests.setUp

    def test_discover_and_related_exclude_anime_but_keep_western_and_live_action(self):
        with patch.object(self.service, "_token", return_value="offline-test"), \
                patch("tmdb.http_json", return_value=provider_rows()) as http:
            discover, nxt = self.service.discover_picks("movie", (), (), locale="ru-RU")
            related, _ = self.service.related_picks("movie", 777, anime=False, page=1, locale="ru-RU")
            anime, _ = self.service.discover_picks("movie", (), (), anime=True, locale="ru-RU")
            anime_related, _ = self.service.related_picks("movie", 777, anime=True, page=1, locale="ru-RU")
        ids = lambda rows: [r["url"].split("/")[-1] for r in rows]
        self.assertEqual(ids(discover), ["3", "4", "6"])
        self.assertEqual(ids(related), ["3", "4", "6"])
        self.assertEqual(ids(anime), ["1", "2"])
        self.assertEqual(ids(anime_related), ["1", "2"])
        self.assertEqual(nxt, 2)
        self.assertEqual(http.call_count, 4)
        self.assertIn("with_original_language=ja", http.call_args_list[2].args[0])
        self.assertTrue(all(r["japaneseAnimation"] is False for r in discover))
        self.assertTrue(all(r["japaneseAnimation"] is True for r in anime))

    def test_legacy_movie_page_refreshes_only_if_ambiguous_and_keeps_safe_offline_subset(self):
        req = request(1, "movie")
        engine = picks.Engine(self.service, lambda *args: None)
        self.addCleanup(engine.close)
        engine.latest = 1
        deck, _ = engine._deck(req, set(), {})
        key = json.dumps(("movie", "ru-RU", 0, (), 1), ensure_ascii=False)
        old = [remote(1, "movie", ("Animation",)), remote(2, "movie", ("Drama",))]
        pc.write_page(self.service, key, old, 2, self.service.cache_epoch)
        with patch.object(self.service, "discover_picks", side_effect=ProviderError("offline")) as broken:
            rows, nxt = engine._load(deck, ("movie", 0), 1)
            broken.assert_called_once()
        self.assertEqual([picks.identity(r) for r in rows], ["tmdb:movie:2"])
        self.assertEqual(nxt, 2)
        new = [dict(remote(3, "movie", ("Animation",)), japaneseAnimation=False),
               dict(remote(4, "movie", ("Animation",)), japaneseAnimation=True)]
        with patch.object(self.service, "discover_picks", return_value=(new, 0)) as api:
            rows, _ = engine._load(deck, ("movie", 0), 1)
            api.assert_called_once()
            self.assertEqual([picks.identity(r) for r in rows], ["tmdb:movie:3"])
            rows, _ = engine._load(deck, ("movie", 0), 1)
            api.assert_called_once()
        self.assertEqual([picks.identity(r) for r in rows], ["tmdb:movie:3"])

    def test_cached_related_anime_films_cannot_leak_into_movie_shelf(self):
        seed = view("seed", kind="movie", tmdbId=777, manualWatched=True, japaneseAnimation=False)
        req = request(1, "movie", [seed])
        engine = picks.Engine(self.service, lambda *args: None)
        self.addCleanup(engine.close)
        engine.latest = 1
        key = json.dumps(("movie", "ru-RU", 777, (), 1), ensure_ascii=False)
        old = [remote(i, "movie", ("Animation",)) for i in range(10, 30)]
        pc.write_page(self.service, key, old, 0, self.service.cache_epoch)
        rows = [dict(remote(i, "movie"), japaneseAnimation=False) for i in range(30, 40)]
        with patch.object(self.service, "related_picks", return_value=(rows, 0)) as api:
            cards, _, _ = engine._build(req)
            api.assert_called_once()
        self.assertEqual(len(cards), picks.BATCH)
        self.assertTrue(all(int(c["identity"].split(":")[-1]) >= 30 for c in cards))

    def test_movie_seed_and_local_rec_group_uses_verified_category(self):
        history = [
            view("anime-film", kind="movie", tmdbId=1, genres=("Animation",), manualWatched=True,
                 japaneseAnimation=True),
            view("old-animated", kind="movie", tmdbId=2, genres=("Animation",), manualWatched=True),
            view("western-film", kind="movie", tmdbId=3, genres=("Animation",), manualWatched=True,
                 japaneseAnimation=False),
            view("live-action", kind="movie", tmdbId=4, genres=("Drama",), manualWatched=True),
            view("unbound-film", kind="movie", tmdbId=5, genres=(), manualWatched=True),
        ]
        movie = request(1, "movie", history)
        anime = request(1, "anime", history)
        self.assertEqual(set(picks.seed_titles(movie, 1)), {("movie", 3), ("movie", 4)})
        self.assertEqual(set(picks.seed_titles(anime, 1)), {("movie", 1)})
        local = [dict(r, manualWatched=False) for r in history]
        engine = picks.Engine(SimpleNamespace(cache_epoch=0), lambda *args: None)
        self.addCleanup(engine.close)
        engine.latest = 1
        cards, _, _ = engine._build(request(1, "anime", local, external=False))
        self.assertEqual([(c["identity"], c["kind"]) for c in cards], [("tmdb:movie:1", "movie")])
        cards, _, _ = engine._build(request(1, "movie", local, external=False))
        self.assertEqual({c["identity"] for c in cards}, {"tmdb:movie:3", "tmdb:movie:4", "tmdb:movie:5"})

    def test_anime_movies_have_independent_cursor_and_addable_movie_identity(self):
        calls = []
        def discover(category, *args, anime, page, **kwargs):
            calls.append((category, anime, page))
            return [dict(remote(42, category, ("Animation",)), japaneseAnimation=True)], 0
        engine = picks.Engine(SimpleNamespace(cache_epoch=0, discover_picks=discover), lambda *args: None)
        self.addCleanup(engine.close)
        engine.latest = 1
        cards, _, nxt = engine._build(request(1, "anime"))
        self.assertEqual(calls, [("tv", True, 1), ("movie", True, 1)])
        self.assertEqual({c["identity"] for c in cards}, {"tmdb:tv:42", "tmdb:movie:42"})
        movie = next(c for c in cards if c["kind"] == "movie")
        self.assertEqual(card_links.pick_key(movie["kind"], movie["url"]), "manual:pick-movie-42")
        self.assertEqual(nxt, 0)


class MovieCategoryUiTests(WindowTests):
    def shelf(self):
        return self.find('objectName', 'recommendation-shelf')

    def cards(self):
        rows = self.shelf().property('cards')
        return rows.toVariant() if hasattr(rows, 'toVariant') else rows

    def test_native_film_filter_and_anime_movie_add_preserve_media_type(self):
        self.app._all_views = []
        self.app._by_id = {}
        self.window.setProperty('picksState', {'external': True, 'kind': 'movie'})
        calls = []

        def http(url, *args, **kwargs):
            calls.append(url)
            if "/discover/tv?" in url:
                return {"results": [{"id": 1, "name": "Anime series", "genre_ids": [16],
                                     "origin_country": ["JP"]}], "total_pages": 1}
            return dict(provider_rows(), total_pages=1)

        with patch.object(self.app.tmdb, "_token", return_value="offline-test"), \
                patch("tmdb.http_json", side_effect=http):
            self.app.navigate('picks')
            self.wait_for(lambda: not self.shelf().property('loading'))
            cards = self.cards()
            self.assertEqual({c["identity"] for c in cards},
                             {"tmdb:movie:3", "tmdb:movie:4", "tmdb:movie:6"})
            self.assertEqual(len(calls), 1)
            self.click(self.find('objectName', 'picks-anime'))
            self.wait_for(lambda: not self.shelf().property('loading'))
            cards = self.cards()
            self.assertEqual({c["identity"] for c in cards},
                             {"tmdb:tv:1", "tmdb:movie:1", "tmdb:movie:2"})
            movie_index = next(i for i, card in enumerate(cards) if card["identity"] == "tmdb:movie:1")
            movie = cards[movie_index]
            self.assertEqual(movie["kind"], "movie")
            self.assertEqual(movie["url"], "https://www.themoviedb.org/movie/1")
            self.assertFalse([v for v in walk(self.window.contentItem()) if v.objectName() == 'pick-primary'])
            actions = [v for v in walk(self.window.contentItem()) if v.objectName() == 'pick-more']
            with patch.object(self.app.tmdb, "_token", return_value=""):
                self.click(actions[movie_index])
                self.click(self.find('objectName', 'pick-add'))
            self.wait_for(lambda: self.app.journal.manual_entry("manual:pick-movie-1") is not None)
            entry = self.app.journal.manual_entry("manual:pick-movie-1")
            self.assertEqual(entry["kind"], "movie")
            self.assertFalse(entry["watched"])
            self.assertNotIn(entry["id"], self.app.watchlist)
            self.assertIsNone(self.app.journal.manual_entry("manual:pick-tv-1"))
