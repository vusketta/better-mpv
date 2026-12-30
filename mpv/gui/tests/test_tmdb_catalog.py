"""Characterization of the catalogue projections moved out of MetadataService."""
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import episode_metadata
import tmdb
import tmdb_catalog as catalog
from config import load_settings


class CatalogueHelpersTests(unittest.TestCase):
    def test_existing_exports_are_same_functions_and_constants(self):
        for name in ("genre_key", "canonical_pick_genres", "canonical_pick_age",
                     "provider_genre_ids", "provider_genre_keys", "pick_filter_genre_choices",
                     "japanese_animation", "pick_overview", "normalize_title", "has_cyrillic",
                     "title_score", "PICK_AGES"):
            self.assertIs(getattr(tmdb, name), getattr(catalog, name), name)
        for old, new in (("_season_list", "season_list"), ("_rating", "rating"),
                         ("_local_episode_map", "local_episode_map"), ("_valid_imdb_id", "valid_imdb_id")):
            self.assertIs(getattr(tmdb.MetadataService, old), getattr(episode_metadata, new), old)

    def test_ru_en_genre_keys_and_provider_category_boundaries(self):
        self.assertEqual(tmdb.genre_key(" \u0414\u0440\u0430\u043c\u0430 "), "drama")
        self.assertEqual(tmdb.genre_key("DRAMA"), "drama")
        self.assertEqual(tmdb.genre_key(None), "")
        values = ["Comedy", " \u0414\u0440\u0430\u043c\u0430 ", "DRAMA", "", None, 1, "X" * 101, "Custom genre"]
        self.assertEqual(tmdb.canonical_pick_genres(values), ("comedy", "custom genre", "drama"))
        self.assertEqual(tmdb.canonical_pick_genres("Drama"), ())
        self.assertEqual(tmdb.provider_genre_ids("movie", ["Comedy", "Drama", "Kids"]), (35, 18))
        self.assertEqual(tmdb.provider_genre_ids("tv", ["Comedy", "Drama", "Kids"]), (35, 18, 10762))
        self.assertEqual(tmdb.provider_genre_keys("tv", ["Drama", "Action"]), ("drama",))
        en = {row["key"]: row["label"] for row in tmdb.pick_filter_genre_choices("movie", "en-US")}
        ru = {row["key"]: row["label"] for row in tmdb.pick_filter_genre_choices("movie", "ru-RU")}
        self.assertEqual(set(en), set(ru))
        self.assertEqual((en["drama"], ru["drama"]), ("Drama", "\u0414\u0440\u0430\u043c\u0430"))
        self.assertNotIn("kids", en)
        self.assertIn("kids", {r["key"] for r in tmdb.pick_filter_genre_choices("anime", "en-US")})
        self.assertEqual(tmdb.canonical_pick_age("16+"), "16+")
        self.assertEqual(tmdb.canonical_pick_age("unknown"), "unknown")
        self.assertEqual(tmdb.canonical_pick_age(" 16+ "), "")

    def test_title_matching_preserves_unicode_punctuation_prefix_and_ties(self):
        self.assertEqual(tmdb.normalize_title("  \u0401\u0436! The_Show: 2024 "), "\u0435\u0436 the_show 2024")
        self.assertEqual(tmdb.normalize_title(None), "")
        self.assertEqual(tmdb.normalize_title("\u30a2\u30cb\u30e1!"), "\u30a2\u30cb\u30e1")
        self.assertTrue(tmdb.has_cyrillic("\u0451"))
        self.assertFalse(tmdb.has_cyrillic("Anime \u30a2\u30cb\u30e1"))
        self.assertEqual(tmdb.title_score("", ["Test"]), 0.0)
        self.assertEqual(tmdb.title_score("Title!", ["Other", "TITLE"]), 1.0)
        self.assertAlmostEqual(tmdb.title_score("abc", ["abc def"]), .85 + .1 * 3 / 7)
        self.assertEqual(tmdb.title_score("abc", ["xyz"]), 0.0)
        self.assertEqual(catalog.best_title_match([None, {"id": 0, "title": "Title"},
            {"id": 42, "title": "Title"}, {"id": 43, "name": "TITLE"}], "title"), 42)
        self.assertIsNone(catalog.best_title_match([{"id": 42, "title": "xyz"}], "abc"))
        self.assertEqual(catalog.search_folder("Title.2024.1080p", "movie"), ("Title", "2024"))
        self.assertEqual(catalog.search_folder("Title.2024.1080p", "tv"), ("Title.2024.1080p", ""))

    def test_anime_classification_uses_verified_genres_origin_and_language(self):
        cases = [
            ([16], {"origin_country": ["JP"], "original_language": "en"}, True),
            ([16], {"production_countries": [None, {"iso_3166_1": "JP"}]}, True),
            ([16], {"original_language": "ja"}, True),
            ([16], {"origin_country": ["US"], "original_language": "xx"}, False),
            ([16], {"origin_country": ["jp"], "original_language": "xx"}, None),
            ([16], {"title": "\u30a2\u30cb\u30e1"}, None),
            ([18], {"origin_country": ["JP"], "original_language": "ja"}, False),
            ([True], {"origin_country": ["JP"]}, None),
            ("16", {"original_language": "ja"}, None),
        ]
        for genres, row, expected in cases:
            with self.subTest(genres=genres, row=row):
                self.assertIs(tmdb.japanese_animation(genres, row), expected)

    def test_synopsis_bounds_and_episode_values_stay_compatible(self):
        self.assertEqual(tmdb.pick_overview(None), "")
        self.assertEqual(tmdb.pick_overview(" A\x00 \n B\t\x7f C "), "A B C")
        self.assertEqual(tmdb.pick_overview("x" * 3000), "x" * 699 + "\u2026")
        self.assertEqual(tmdb.MetadataService._season_list([True, "2", 0, "bad", 2, -1]), [2, 0])
        self.assertEqual(tmdb.MetadataService._rating({"rating": "9.16", "votes": -1}),
                         {"rating": 9.2, "votes": 0, "source": "TMDB"})
        self.assertIsNone(tmdb.MetadataService._rating({"rating": 11}))
        self.assertEqual(tmdb.MetadataService._valid_imdb_id(" tt123 "), "tt123")
        self.assertEqual(tmdb.MetadataService._valid_imdb_id("TT123"), "")
        self.assertEqual(tmdb.MetadataService._local_episode_map({"episodes": [
            {"season": 0, "episode": 1}, {"season": "2", "episode": "3"},
            {"season": 2, "episode": 3}, {"season": 2, "episode": 0}, None]}), {0: [1], 2: [3]})


class CatalogueEntryPointTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.service = tmdb.MetadataService(load_settings(tmp.name, tmp.name))
        self.service._token = lambda: "synthetic-token"

    def test_discovery_projection_and_cursor_through_legacy_http_patch_point(self):
        valid = {"id": 7, "title": "x" * 251, "genre_ids": [18, 35],
                 "original_language": "en", "release_date": "2024-01-03",
                 "overview": "Text\x00\n here", "vote_average": 12, "vote_count": -8,
                 "poster_path": "/stub.png"}
        other = dict(valid, id=8, title="Second", poster_path="https://invalid/image.png")
        payload = {"total_pages": 900, "results": [None, dict(valid, id=True),
                    dict(valid, id=2, adult=True), dict(valid, id=3, media_type="tv"),
                    dict(valid, id=4, genre_ids=[27]), dict(valid, id=5, genre_ids=[16, 18], original_language="ja"),
                    dict(valid, id=6), valid, other]}
        with patch("tmdb.http_json", return_value=payload) as get:
            cards, following = self.service.discover_picks("movie", (), {6}, page=499,
                                                            locale="ru-RU", filter_genres=("drama",))
        self.assertEqual(following, 500)
        self.assertEqual([row["url"] for row in cards],
                         ["https://www.themoviedb.org/movie/7", "https://www.themoviedb.org/movie/8"])
        self.assertEqual(cards[0], {"displayTitle": "x" * 250,
            "genres": ["\u0414\u0440\u0430\u043c\u0430", "\u041a\u043e\u043c\u0435\u0434\u0438\u044f"],
            "overview": "Text here", "japaneseAnimation": False, "yearText": "2024",
            "rating": 10., "votes": 0, "posterUrl": "https://image.tmdb.org/t/p/w342/stub.png",
            "url": "https://www.themoviedb.org/movie/7"})
        self.assertEqual(cards[1]["posterUrl"], "")
        get.assert_called_once()
        query = parse_qs(urlparse(get.call_args.args[0]).query)
        self.assertEqual((query["page"], query["language"], query["with_genres"]), (["499"], ["ru-RU"], ["18"]))
        with patch("tmdb.http_json", return_value={"results": []}):
            self.assertEqual(self.service.discover_picks("tv", (), set(), page=500), ([], 0))
        with patch("tmdb.http_json", return_value={"results": {}}):
            with self.assertRaisesRegex(tmdb.ProviderError, "Invalid recommendation response"):
                self.service.discover_picks("tv", (), set())

    def test_search_dedup_limit_locale_fallback_and_folder_match(self):
        rows = [None, {"id": 0, "name": "invalid"}, {"id": 4, "name": " "},
                {"id": "5", "name": " Title ", "original_name": "Original",
                 "first_air_date": "2020-05-01", "overview": " Synopsis "},
                {"id": 5, "name": "duplicate"}]
        rows.extend({"id": i, "name": f"Title {i}"} for i in range(6, 20))
        with patch("tmdb.http_json", side_effect=[{"results": []}, {"results": rows}]) as get:
            matches = self.service.search_titles("Title")
        self.assertEqual(len(matches), 10)
        self.assertEqual(matches[0], {"id": 5, "title": "Title", "originalTitle": "Original",
                                     "year": "2020", "overview": "Synopsis"})
        self.assertEqual([row["id"] for row in matches], list(range(5, 15)))
        self.assertEqual([parse_qs(urlparse(c.args[0]).query)["language"][0] for c in get.call_args_list],
                         ["ru-RU", "en-US"])
        with patch("tmdb.http_json", return_value={"results": [{"id": 77, "title": "Title"}]}) as get:
            self.assertEqual(self.service._search_show("Title.2024.1080p", "synthetic-token", "movie"), 77)
        query = parse_qs(urlparse(get.call_args.args[0]).query)
        self.assertEqual((query["query"], query["primary_release_year"]), (["Title"], ["2024"]))
        with patch("tmdb.http_json") as http:
            self.assertEqual(self.service.search_titles("Title", should_continue=lambda: False), [])
            http.assert_not_called()
