"""A confirmed anime film browses with anime without losing movie semantics."""
import unittest
from unittest.mock import patch

import i18n
from card_links import pick_identity, tmdb_type
from library_model import LibraryIndex
from tmdb import MetadataService, japanese_animation
from ui_fixture import WindowTests, walk, QTest


class AnimeFilmFactsTests(unittest.TestCase):
    def test_provider_evidence_not_title_guesses(self):
        for genres, row, expected in (
            ([16], {"original_language": "ja"}, True),
            ([16], {"production_countries": [{"iso_3166_1": "JP"}]}, True),
            ([16], {"origin_country": ["JP"], "original_language": "en"}, True),
            ([16], {"original_language": "en", "production_countries": [{"iso_3166_1": "US"}]}, False),
            ([18], {"original_language": "ja"}, False),
            ([16], {"title": "Japanese Title"}, None),
            ([16], {"original_language": "xx"}, None),
            ([], {"original_language": "ja"}, None),
        ):
            with self.subTest(genres=genres, row=row):
                self.assertIs(japanese_animation(genres, row), expected)

    def test_index_filters_catalog_facet_and_retains_all(self):
        anime_film = dict(id="1", kind="movie", catalogKind="anime", kindLabel="Anime film",
                          displayTitle="Sample Film")
        ordinary_movie = dict(id="2", kind="movie", kindLabel="Movie", displayTitle="Sample Movie")
        anime_series = dict(id="3", kind="anime", kindLabel="Anime", displayTitle="Sample Series")
        rows = [anime_film, ordinary_movie, anime_series]
        index = LibraryIndex()
        self.assertEqual(index.select(rows, "anime", "sample"), [anime_film, anime_series])
        self.assertEqual(index.select(rows, "movie", "sample"), [ordinary_movie])
        self.assertEqual(index.select(rows, "library", "sample"), rows)


class AnimeFilmCatalogWindowTests(WindowTests):
    def _visible_ids(self):
        return {v["id"] for v in self.app._library_views}

    def _active(self, name):
        return next((i for i in walk(self.window.contentItem()) if i.objectName() == name), None)

    def _movie_metadata(self, raw, movie_id, title, classification):
        return dict(tmdb_id=movie_id, media_type="movie", title=title,
                    genres=["Animation", "Drama"], japanese_animation=classification,
                    year=2025, rating=8.2)

    def test_hydration_uses_exact_typed_movie_details_and_legacy_animation_refresh(self):
        app = self.app
        app.setFeature("online", False)
        entry = app.addPick("movie", "Synthetic Film", "https://www.themoviedb.org/movie/123", False)
        raw = app._built_by_id[entry]
        service = MetadataService(app.settings)
        service._token = lambda: "offline"
        legacy = {"tmdb_id": 123, "media_type": "movie", "genres": ["Animation"],
                  "updated": 100}
        cache_key = service.cache_key(raw)
        self.assertTrue(service._needs_show_refresh(raw, cache_key, legacy, 100))
        self.assertFalse(service._needs_show_refresh(raw, cache_key,
                         dict(legacy, japanese_animation=None), 100))
        details = dict(id=123, title="Synthetic Film", original_title="Original Film",
                       release_date="2025-01-01", original_language="ja",
                       genres=[{"id": 16, "name": "Animation"}, {"id": 18, "name": "Drama"}])
        with patch("tmdb.http_json", return_value=details) as get:
            result = service._fetch_metadata(raw, service.cache_epoch)
        self.assertTrue(result["japanese_animation"])
        self.assertEqual(result["media_type"], "movie")
        self.assertIn("/movie/123?", get.call_args.args[0])
        self.assertEqual(get.call_count, 1)
        # Reuse a known classification across languages only for the same typed ID.
        service._meta["shows"][cache_key] = dict(legacy, japanese_animation=True)
        other = service._other_language_key(cache_key)
        service._meta["shows"][other] = dict(legacy)
        service.set_language("en")
        self.assertTrue(service.cached(raw)["japanese_animation"])
        service._meta["shows"][cache_key] = dict(legacy, tmdb_id=456, japanese_animation=True)
        self.assertIsNone(service.cached(raw).get("japanese_animation"))

    def test_anime_film_manual_local_link_watchlist_and_playback_kind(self):
        app = self.app
        self.addCleanup(i18n.set_language, "ru")
        app.setFeature("online", False)
        # Both movie records retain their physical storage type, and neither
        # title nor animation labels alone suffice to move them into Anime.
        manual = app.addPick("movie", "Synthetic Anime Film",
                             "https://www.themoviedb.org/movie/123", True, True)
        western = app.addPick("movie", "Synthetic Western Film",
                              "https://www.themoviedb.org/movie/456", False, True)
        unknown = app.saveManualEntry("", "movie", "日本語 unknown animation", "", False)
        self.assertEqual(manual, "manual:pick-movie-123")
        self.assertEqual(app.journal.manual_entry(manual)["kind"], "movie")
        app.rateTitle(manual, 7)
        app.setTitleDownloadUrl(manual, "https://example.test/film")
        self.assertEqual(app._by_id[manual]["catalogKind"], "movie")
        for entry, number, title, classification in (
            (manual, 123, "Synthetic Anime Film", True),
            (western, 456, "Synthetic Western Film", False),
            (unknown, 789, "日本語 unknown animation", None),
        ):
            raw = app._built_by_id[entry]
            app.tmdb._meta["shows"][app.tmdb.cache_key(raw)] = self._movie_metadata(raw, number, title, classification)
        app._rebuild_views_only()
        self.assertEqual(app._by_id[manual]["catalogKind"], "anime")
        self.assertEqual(app._by_id[manual]["kind"], "movie")
        self.assertEqual(tmdb_type(app._by_id[manual]), "movie")
        self.assertEqual(pick_identity(app._by_id[manual]), 123)
        self.assertEqual(app._by_id[unknown]["catalogKind"], "movie")

        movies = self.root / "Films"
        movies.mkdir()
        file = movies / "Local Feature.mkv"
        file.write_bytes(b"synthetic film")
        anime = self.root / "Anime"
        folder = anime / "Synthetic TV"
        folder.mkdir(parents=True)
        (folder / "S01E01.mkv").touch()
        self.assertEqual(app.saveLibraryFolders([dict(path=str(movies), kind="movie"),
                                                  dict(path=str(anime), kind="anime")]), "")
        local = next(s for s in app._built_by_id.values() if s.get("show_dir") == str(file))
        series = next(s["id"] for s in app._built_by_id.values() if s["kind"] == "anime")
        local_id = local["id"]
        app.tmdb._meta["shows"][app.tmdb.cache_key(local)] = self._movie_metadata(local, 123, "Local Feature", True)
        app._rebuild_views_only()
        self.assertEqual(app.counts["anime"], 3)
        self.assertEqual(app.counts["movie"], 2)
        self.assertEqual(app.counts["all"], 5)

        app.navigate("movie")
        self.assertEqual(self._visible_ids(), {western, unknown})
        app.setSearch("Synthetic Anime Film")
        self.assertFalse(self._visible_ids())
        app.clearSearch()
        app.navigate("anime")
        self.assertEqual(self._visible_ids(), {manual, local_id, series})
        app.navigate("library")
        self.assertEqual(self._visible_ids(), {manual, western, unknown, local_id, series})
        app.setSearch("Synthetic Anime Film")
        self.assertEqual(self._visible_ids(), {manual})
        app.clearSearch()

        app.navigate("watchlist")
        app.setWatchlistKind("anime")
        self.assertEqual(self._visible_ids(), {manual})
        app.setWatchlistKind("movie")
        self.assertEqual(self._visible_ids(), {western})

        self.window.resize(1400, 900)
        app.openShow(manual)
        QTest.qWait(80)
        self.assertTrue(app.selectedOverview["manualWatched"])
        self.assertTrue(self.find("objectName", "manual-link").property("primary"))
        self.assertIsNone(self._active("open-episode-heatmap"))
        self.assertIsNone(self._active("episode-heatmap"))
        self.assertIsNone(self._active("releaseTracking"))
        self.assertEqual(app.selectedRatingHeatmap(0, 0), {})
        self.assertEqual(app.releaseInfo(manual), {})
        self.assertEqual(app.titleDownloadUrl(manual), "https://example.test/film")

        # A manual anime film links to the existing one-file local movie, not
        # to an Anime TV directory, and bookmark/score follow the stable alias.
        self.assertIn(local_id, {r["key"] for r in app.linkCandidates(manual)})
        self.assertNotIn(series, {r["key"] for r in app.linkCandidates(manual)})
        self.assertTrue(app.linkManual(manual, local_id))
        self.wait_for(lambda: app.selectedOverview.get("linkedId") == manual)
        self.assertEqual(app.selectedOverview["id"], local_id)
        self.assertEqual(app.selectedOverview["kind"], "movie")
        self.assertEqual(app.selectedOverview["catalogKind"], "anime")
        self.assertEqual(app.myRatings[local_id], 7)
        self.assertEqual(app.titleDownloadUrl(local_id), "https://example.test/film")
        self.assertTrue(app.watchlist[local_id])
        self.assertEqual(app.selectedRatingHeatmap(0, 0), {})
        self.assertEqual(app.releaseInfo(local_id), {})
        self.assertIsNone(self._active("episode-heatmap"))
        self.assertIsNone(self._active("releaseTracking"))
        self.assertTrue(self.find("objectName", "detail-play").isEnabled())
        self.assertEqual(app.journal.manual_entry(manual)["kind"], "movie")
        self.assertEqual(app._built_by_id[local_id]["episodes"][0]["path"], str(file))
        app.setLanguage("en")
        QTest.qWait(80)
        self.assertEqual(app.selectedOverview["catalogKind"], "anime")
        self.assertEqual(app.selectedOverview["kindLabel"], "Anime film")
        app.navigate("watchlist")
        app.setWatchlistKind("anime")
        self.assertEqual(self._visible_ids(), {local_id})
        self.assertTrue(app.unlinkManual(manual))
        self.wait_for(lambda: manual in app._by_id)
        self.assertEqual(app._by_id[manual]["catalogKind"], "anime")
        self.assertEqual(app.journal.manual_entry(manual)["kind"], "movie")
        self.assertEqual(app.myRatings[manual], 7)
        self.assertTrue(file.exists())
