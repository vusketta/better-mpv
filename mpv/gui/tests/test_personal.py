import json
import logging
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from bridge import ControlBridge
from journal import match_track, preference
from media import normalize_key
from player import default_state
from tmdb import MetadataService


class PersonalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve(strict=True)
        self.paths = []
        for name in ("Test.S01E01.1080p", "Test.S01E02.720p", "Test.S02E01.2160p"):
            path = self.root / "Media" / "Test" / (name + ".mkv")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
            self.paths.append(str(path))
        self.app = self.open()
        self.key = self.app.libraryCard(0)["id"]

    def open(self):
        app = ControlBridge(str(self.root), str(self.root), logger=logging.getLogger("test"))
        # Unrelated desktop players cannot share this temporary profile.
        app.backups.process_check = lambda: False
        self.addCleanup(app.shutdown)
        app.settings["library_roots"] = [str(self.root / "Media")]
        app.tmdb.prefetch = lambda shows: False
        app.tmdb.cached = lambda show: dict(genres=["Test genre"], year=2019, rating=8.5)
        app._reload_library(True, True)
        return app

    def test_bulk_marks_restart_and_later_player_write(self):
        app = self.app
        app.markProgress(self.key, "", -1, True)
        self.assertEqual(app.counts["continue"], 0)
        app.markProgress(self.key, self.paths[1], -1, False)
        restored = self.open()
        self.assertEqual(restored.latestCard["primaryPath"], self.paths[1])
        self.assertEqual(restored.latestCard["watchedCount"], 2)
        restored.markProgress(self.key, "", 1, False)
        self.assertEqual(restored.latestCard["watchedCount"], 1)
        self.assertFalse(restored.history["rows"])
        self.assertEqual(restored.statistics["days"], 0)
        entry = dict(path=self.paths[0], position=60, duration=600, updated=time.time()+2)
        Path(app.settings["resume_state_file"]).write_text(json.dumps({"entries":{"a":entry}}))
        restored._reload_library()
        self.assertEqual(restored.latestCard["progress"]["position"], 60)

    def test_watchlist_survives_restart_filters_and_backup(self):
        import backup
        app = self.app
        self.assertFalse(app.toggleWatchlist("unknown"))
        self.assertTrue(app.toggleWatchlist(self.key))
        movie = app.saveManualEntry("", "movie", "Moon", "", False)
        self.assertTrue(app.toggleWatchlist(movie))
        app = self.open()
        app.setFilter("rating", "9+")
        app.navigate("watchlist")
        self.assertEqual(app.librarySize, 2)
        app.setWatchlistKind("movie")
        self.assertEqual(app.libraryCard(0)["id"], movie)
        app.setSearch("absent")
        self.assertEqual(app.page, "watchlist")
        self.assertEqual(app.librarySize, 0)
        app.clearSearch()
        app.openShow(movie)
        app.goBack()
        self.assertEqual(app.page, "watchlist")
        self.assertEqual(app.watchlistKind, "movie")
        target = self.root / "watchlist.json"
        app.backups.export(target)
        app.backups.preview(target)
        self.assertTrue(app.deleteManualEntry(movie))
        self.assertNotIn(movie, app.watchlist)
        app.backups.restore(target)
        self.assertEqual(set(app.watchlist), {movie, self.key})
        payload = app.journal.backup_data()
        payload["options"]["watchlist"] = [movie, 42]
        with self.assertRaises(ValueError):
            backup.validate_backup(payload)
        app.navigate("library")
        self.assertEqual(app.filters, {"rating": "9+"})

    def test_backlog_priorities_sort_backup_and_restart(self):
        import backup
        app = self.app
        self.assertTrue(app.toggleWatchlist(self.key))
        self.assertEqual(app.watchlistPriorities[self.key], "normal")
        low = app.saveBacklogEntry("movie", "A Title", "", False)
        high = app.saveBacklogEntry("movie", "Z Title", "https://example.test/download", True)
        self.assertEqual(app.saveBacklogEntry("movie", "Z Title", "", False), high)
        self.assertTrue(app.journal.manual_entry(high)["watched"])
        self.assertEqual(app.titleDownloadUrl(high), "https://example.test/download")
        self.assertTrue(app.setWatchlistPriority(low, "low"))
        self.assertTrue(app.setWatchlistPriority(high, "high"))
        self.assertFalse(app.setWatchlistPriority(high, "invalid"))
        app.navigate("watchlist")
        self.assertEqual(app.libraryCard(0)["id"], low)
        self.assertTrue(app.setWatchlistSort("priority"))
        self.assertEqual([app.libraryCard(i)["id"] for i in range(app.librarySize)], [high, self.key, low])
        app.markProgress(high, "", -1, False)
        self.assertIn(high, app.watchlist)
        app = self.open()
        app.navigate("watchlist")
        self.assertEqual(app.watchlistSort, "priority")
        self.assertEqual(app.watchlistPriorities[high], "high")
        snap = app.journal.backup_data()
        self.assertEqual(snap["options"]["watchlist_priorities"], {low: "low", high: "high"})
        backup.validate_backup(snap)
        invalid = dict(snap, options=dict(snap["options"], watchlist_priorities={high:"bogus"}))
        with self.assertRaises(ValueError):
            backup.validate_backup(invalid)
        self.assertTrue(app.deleteManualEntry(low))
        self.assertNotIn(low, app.journal.options["watchlist_priorities"])
        self.assertTrue(app.toggleWatchlist(high))
        self.assertNotIn(high, app.journal.options["watchlist_priorities"])
        self.assertTrue(app.toggleWatchlist(high))
        self.assertEqual(app.watchlistPriorities[high], "normal")

    def test_discover_excludes_library(self):
        service = self.app.tmdb
        titles = {"results": [{"id": i, "title": str(i), "genre_ids": [18]} for i in (1, 2)]}
        with patch.object(service, "_token", return_value="test"), patch(
                "tmdb.http_json", return_value=titles) as http:
            cards, next_page = service.discover_picks("movie", ["drama"], {1}, page=2)
        http.assert_called_once()  # No preliminary genre-list round trip.
        self.assertIn("page=2", http.call_args.args[0])
        self.assertEqual(next_page, 0)
        self.assertIn("with_genres=18", http.call_args.args[0])
        self.assertEqual([card["displayTitle"] for card in cards], ["2"])
        with patch.object(service, "_token", return_value="test"), patch(
                "tmdb.http_json", return_value=titles) as http:
            service.discover_picks("movie", ["drama"], set(), page=3)
            http.assert_called_once()
            self.assertIn("/discover/movie?", http.call_args.args[0])

    def test_add_pick_once(self):
        url = "https://www.themoviedb.org/tv/123"
        for watched in (True, False):
            self.assertTrue(self.app.addPick("anime", "Test", url, watched))
        entry, = self.app.journal.manual_entries()
        self.assertEqual((entry["kind"], entry["url"], entry["watched"]), ("anime", "", True))
        self.assertGreater(entry["watched_at"], 0)
        self.assertEqual(self.app._by_id[entry["id"]]["tmdbId"], 123)
        self.assertEqual(self.app.titleDownloadUrl(entry["id"]), "")
        self.app._by_id.pop(entry["id"], None)
        self.assertTrue(self.app.rateTitle(entry["id"], 10))
        self.assertEqual(self.open().myRatings[entry["id"]], 10)

    def test_pick_identity_links_rating_and_backup(self):
        app = self.app
        url = "https://www.themoviedb.org/tv/357"
        key = app.addPick("series", "An unrelated localized title", url, False)
        self.assertTrue(key)
        download = "https://example.test/own-file"
        self.assertTrue(app.setTitleDownloadUrl(key, download))
        self.assertEqual(app.addPick("series", "Different locale", url, True), key)
        self.assertEqual(app.titleDownloadUrl(key), download)
        self.assertEqual(app._by_id[key]["tmdbType"], "tv")
        with patch("links.open_url", return_value=True) as launch:
            app.openTitleTmdb(key)
            launch.assert_called_once_with(url)
        self.assertTrue(app.rateTitle(key, 8))
        self.assertTrue(app.linkManual(key, self.key))
        with patch("links.open_url", return_value=True) as launch:
            app.openTitleTmdb(self.key)
            launch.assert_called_once_with(url)
        self.assertEqual(app.myRatings[self.key], 8)
        self.assertEqual(app.titleDownloadUrl(self.key), download)
        self.assertTrue(app.rateTitle(self.key, 9))
        self.assertTrue(app.unlinkManual(key))
        self.assertEqual(app.myRatings[key], 9)
        app.toggleGenre("Drama")
        target = self.root / "picks.json"
        app.backups.export(target)
        app.backups.preview(target)
        self.assertTrue(app.deleteManualEntry(key))
        self.assertNotIn(key, app.myRatings)
        app.backups.restore(target)
        restored = self.open()
        self.assertEqual(restored.myRatings[key], 9)
        self.assertEqual(restored.titleDownloadUrl(key), download)
        self.assertEqual(restored._by_id[key]["tmdbId"], 357)
        self.assertTrue(restored.isFavoriteGenre("драма"))
        self.assertEqual(restored.addPick("series", "Название", url, False), key)
        self.assertTrue(restored.manualEntry(key)["watched"])
        self.assertNotEqual(restored.addPick("movie", "Remake", url.replace("/tv/", "/movie/"), False), key)
        self.assertFalse(restored.addPick("movie", "Wrong category", url, False))

    def test_pick_bookmark_atomic_before_scan(self):
        app = self.app
        url = "https://www.themoviedb.org/movie/995"
        with patch.object(app, "_reload_library"):
            key = app.addPick("movie", "Synthetic", url, False, True)
            self.assertNotIn(key, app._by_id)
            self.assertEqual(app.journal.options["watchlist"], [key])
            self.assertEqual(app.journal.manual_entry(key)["url"], "")
            self.assertEqual(app.addPick("movie", "Different locale", url, False, True), key)
            self.assertEqual(app.journal.options["watchlist"], [key])
        restored = self.open()
        self.assertIn(key, restored.watchlist)
        self.assertEqual(restored._by_id[key]["tmdbId"], 995)

    def test_pick_reuses_linked_legacy_identity_with_custom_url(self):
        app = self.app
        key = app.saveManualEntry("", "series", "Custom", "https://example.test/download", False)
        legacy = app._by_id[key]
        legacy["tmdbId"] = 42
        result = app.addPick("series", "Localized title", "https://www.themoviedb.org/tv/42", False, True)
        self.assertEqual(result, key)
        self.assertEqual(len(app.journal.manual_entries()), 1)
        self.assertEqual(app.journal.manual_entry(key)["url"], "https://example.test/download")
        self.assertIn(key, app.journal.options["watchlist"])

    def test_existing_pick_keeps_user_title(self):
        url = "https://www.themoviedb.org/tv/123"
        key = self.app.saveManualEntry("", "anime", "Custom", url, False)
        self.assertTrue(self.app.addPick("series", "Test", url, True))
        entry, = self.app.journal.manual_entries()
        self.assertEqual((entry["id"], entry["title"], entry["kind"]), (key, "Custom", "anime"))
        self.assertTrue(entry["watched"])

    def test_personal_picks(self):
        rows = []
        self.app.picksReady.connect(lambda request, cards, error, next_page: rows.append(cards))
        self.app.toggleGenre("Drama")
        self.app.rateTitle(self.key, 9)
        restored = self.open()
        self.assertEqual(restored.myRatings[self.key], 9)
        self.assertEqual(restored.favoriteGenres, ["Drama"])
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtCore import QCoreApplication
        type(self)._qt_picks = QGuiApplication.instance() or QGuiApplication(["test-personal-picks"])
        def request():
            count = len(rows)
            self.app.requestPicks(False, "series")
            deadline = time.monotonic() + 3
            while len(rows) == count:
                self.assertLess(time.monotonic(), deadline)
                QCoreApplication.processEvents()
                time.sleep(.01)
        request()
        self.assertEqual(rows[-1], [])
        self.app.rateTitle(self.key, 0)
        request()
        self.assertEqual(rows[-1][0]["key"], self.key)
        original = self.app._all_views[0]
        self.app._all_views = [dict(original, id=key, genres=[genre], watchedCount=watched)
                               for key, genre, watched in [("a", "Drama", 0), ("b", "Comedy", 0),
                                                           ("c", "Comedy", 1)]]
        request()
        self.assertEqual([v["key"] for v in rows[-1]], ["a", "b"])
        self.assertTrue(self.app.hidePick("a"))
        request()
        self.assertEqual(rows[-1], [])  # refresh alone cannot repeat b
        self.assertTrue(self.app.hasSeenPicks(False, "series"))
        self.app.restartPicks(False, "series")
        self.assertFalse(self.app.hasSeenPicks(False, "series"))
        request()
        self.assertEqual([v["key"] for v in rows[-1]], ["b"])
        self.assertEqual(self.app.myRatings, {})

    def test_hidden_pick_learns_late_metadata_without_opening_recommendations(self):
        import picks
        from journal import Journal
        app = self.app
        key = self.key
        self.assertEqual(app._by_id[key]["tmdbId"], 0)
        self.assertTrue(app.hidePick(key))
        self.assertEqual(app.journal.options["hiddenPicks"], [key])

        # Simulate the confirmed provider metadata arriving after the dislike
        # on an ordinary library rebuild, while the recommender is not running.
        app.tmdb.cached = lambda show: dict(tmdb_id=512, media_type="tv", title="Test")
        app._rebuild_views_only()
        self.assertIsNone(app._picks_engine)
        self.assertEqual(app._by_id[key]["tmdbId"], 512)
        self.assertCountEqual(app.journal.options["hiddenPicks"], [key, "tmdb:tv:512"])
        with patch.object(app.journal, "save", wraps=app.journal.save) as save:
            app._rebuild_views_only()
            save.assert_not_called()

        # The local files can disappear before the recommendation screen has
        # ever run. A separate journal reader still has the typed provider key.
        for path in self.paths:
            Path(path).unlink()
        app._reload_library(True)
        restored = Journal(app.journal.path.parent)
        hidden = picks.canonical_hidden(restored.options["hiddenPicks"])
        self.assertIn("tmdb:tv:512", hidden)
        self.assertNotIn("tmdb:movie:512", hidden)
        remote = [{"url": "https://www.themoviedb.org/tv/512", "displayTitle": "Same"},
                  {"url": "https://www.themoviedb.org/movie/512", "displayTitle": "Same"},
                  {"url": "https://www.themoviedb.org/tv/513", "displayTitle": "Same"}]
        self.assertEqual(picks.unique_candidates(remote, hidden), remote[1:])

    def test_stale_dismissal_learns_current_linked_provider_identity(self):
        app = self.app
        key = self.key
        linked = "manual:synthetic-late"
        # This is what a previously delivered recommendation card would have
        # contained before the linked entry was assigned provider metadata.
        stale = {"identity": linked, "linkedKey": linked, "title": "Synthetic"}
        view = dict(app._by_id[key], linkedId=linked, tmdbId=619, tmdbType="movie")
        app._publish_views([view])
        self.assertTrue(app.dismissPick(stale))
        self.assertCountEqual(app.journal.options["hiddenPicks"], [key, linked, "tmdb:movie:619"])

    def test_recommendation_genres_use_canonical_identity(self):
        self.assertEqual(self.app.pickGenreChoices(
            ["Драма", "драма", "Drama", "  фантастика ", "Science Fiction", "Comedy", "комедия", "Mystery", ""]),
            ["Драма", "фантастика", "Comedy", "Mystery"])

    def test_collections_and_intersection(self):
        app = self.app
        self.assertTrue(app.editCollection("create", "", "Synthetic"))
        self.assertFalse(app.editCollection("create", "", "synthetic"))
        self.assertTrue(app.editCollection("toggle", "Synthetic", self.key))
        app.journal.save("features", {"probe": True, "online": False})
        app = self.open()
        self.assertFalse(app.features["online"])
        for field, value in dict(year="2019", genre="Test genre", rating="8+", status="Не начато",
                                 collection="Synthetic").items():
            app.setFilter(field, value)
        self.assertEqual(app.librarySize, 1)
        app.setFilter("quality", "480p")
        self.assertNotIn("quality", app.filters)
        self.assertNotIn("probe", app.features)
        self.assertEqual(app.librarySize, 1)
        self.assertTrue(app.editCollection("rename", "Synthetic", "Other"))
        self.assertEqual(app.filters["collection"], "Other")
        self.assertEqual(app.librarySize, 1)
        app.setFilter("rating", "9+")
        self.assertEqual(app.librarySize, 0)
        self.assertTrue(app.editCollection("delete", "Other", ""))
        self.assertNotIn("collection", app.filters)
        self.assertTrue(all(Path(p).exists() for p in self.paths))

    def test_track_reorder_and_ambiguous_language(self):
        track = dict(type="audio", lang="eng", title="Synthetic", id=2)
        pref = preference(dict(tracks=[track], aid=2), "audio")
        tracks = [dict(track, title="Other"), dict(track, id=1)]
        self.assertEqual(match_track(tracks, "audio", pref), 1)
        tracks[1]["title"] = "Third"
        self.assertIsNone(match_track(tracks, "audio", pref))
        self.assertEqual(match_track([], "sub", {"id":"no"}), "no")

    def test_session_time_pause_seek_stall_and_history(self):
        journal = self.app.journal
        hit = self.app._episode_index[normalize_key(self.paths[0])]
        raw = dict(default_state(), path=self.paths[0], connected=True, idle=False, duration=500)
        for t, pos, pause in [(0,0,False),(1,1,False),(2,2,False),(3,350,False),(4,351,False),
                              (5,351,True),(30,351,True),(31,351,False),(55,351,False),
                              (56,352,False),(57,353,False)]:
            journal.sample(dict(raw, position=pos, paused=pause), hit, "Synthetic", now=t)
        journal.sample(default_state(), None, "", now=58)
        restored = self.open()
        self.assertEqual(restored.statistics["total"], "4 с")
        self.assertEqual(restored.statistics["days"], 1)
        self.assertEqual(len(restored.history["rows"]), 1)
        self.assertEqual(restored.latestCard["progress"]["position"], 353)
        self.assertEqual(restored.statistics["completed"], 0)

    def test_history_shows_real_episode_titles(self):
        app = self.app
        journal = app.journal
        hit = app._episode_index[normalize_key(self.paths[0])]
        raw = dict(default_state(), path=self.paths[0], connected=True, idle=False, duration=500)
        journal.sample(dict(raw, position=1), hit, "Старое имя", now=1)
        journal.sample(dict(raw, position=2), hit, "Старое имя", now=2)
        journal.sample(dict(raw, position=2, paused=True), hit, "Старое имя", now=3)
        journal.sample(default_state(), None, "", now=4)
        show_id = hit["show"]["id"]
        views = {show_id: {
            "displayTitle": "Настоящий сериал", "posterUrl": "",
            "seasons": [{"episodes": [{"path": self.paths[0], "episodeTitle": "Настоящая серия"}]}],
        }}
        rows = journal.history(views, 10)["rows"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["title"], "Настоящий сериал")
        self.assertEqual(rows[0]["label"], "S01E01 · Настоящая серия")

        with patch.object(app.tmdb, "episode_title", return_value="Episode title"):
            self.assertEqual(app.history["rows"][0]["label"], "S01E01 · Episode title")
            Path(self.paths[0]).unlink()
            app._reload_library(True)
            self.assertNotIn(normalize_key(self.paths[0]), app._episode_index)
            self.assertEqual(app.history["rows"][0]["label"], "S01E01 · Episode title")

    def test_only_selected_show_materializes_episodes(self):
        app = self.app
        app.tmdb.allow_downloads(False)
        with patch("viewmodel.build_episode_view", side_effect=AssertionError("eager episode")):
            app._reload_library(True)
        self.assertNotIn("seasons", app._by_id[self.key])
        app.openShow(self.key)
        self.assertEqual(app.selectedEpisode(1, 0)["path"], self.paths[2])
        self.assertNotIn("seasons", app._by_id[self.key])
        app.navigate("library")
        self.assertEqual(app.selectedShow, {})

    def test_movie_scan_metadata_dates_and_storage(self):
        from unittest.mock import patch
        from tmdb import MetadataService
        from config import load_settings
        app = self.app
        folder = self.root / "Films"
        nested = folder / "Nested"
        nested.mkdir(parents=True)
        a = folder / "Synthetic.Title.2009.1080p.mp4"
        b = nested / "Second.mp4"
        a.write_bytes(bytes(1024))
        b.write_bytes(bytes(2048))
        (nested / "trailer.mp4").touch()
        app.saveLibraryFolders([dict(path=str(folder), kind="movie")])
        self.assertEqual(load_settings(self.root,self.root)["library_kinds"][str(folder)], "movie")
        self.assertEqual(app.counts["movie"], 2)
        self.assertEqual(app.counts["series"], 0)
        self.assertEqual(app.storage["total"], "3.0 КБ")
        show = app._episode_index[normalize_key(a)]["show"]
        self.assertIsNone(app._episode_index[normalize_key(a)]["next"])
        self.assertNotEqual(app.tmdb.cache_key(show), app.tmdb.cache_key(dict(show,kind="series")))
        service = MetadataService(app.settings)
        service._token = lambda: "offline"
        fake_search = {"results":[dict(id=123,title="Synthetic Title")]}
        details = dict(id=123,title="Localized",original_title="Original", release_date="2009-01-02")
        with patch("tmdb.http_json", side_effect=[fake_search, details]) as get:
            result = service._fetch_metadata(show, 0)
        self.assertEqual(result["title"], "Localized")
        self.assertEqual(result["year"], 2009)
        self.assertIn("/search/movie?", get.call_args_list[0].args[0])
        self.assertIn("primary_release_year=2009", get.call_args_list[0].args[0])
        self.assertIn("/movie/123?", get.call_args_list[1].args[0])
        stamp = show["added"]
        app._reload_library(True)
        self.assertEqual(app._episode_index[normalize_key(a)]["show"]["added"],stamp)
        app.setFeature("movie", False)
        self.assertEqual(app.librarySize, 0)
        self.assertTrue(a.exists())
        app.setFeature("movie", True)
        self.assertEqual(app.librarySize, 2)

    def test_movie_continue_actions_history_and_statistics(self):
        app = self.app
        folder = self.root / "Films"
        folder.mkdir()
        movie = folder / "Synthetic.Film.2020.1080p.mkv"
        movie.touch()
        state = Path(app.settings["resume_state_file"])
        state.write_text(json.dumps({"entries": {"movie": {
            "path": str(movie), "position": 120, "duration": 600, "updated": time.time() - 3600,
        }}}), encoding="utf-8")
        app.saveLibraryFolders([dict(path=str(folder), kind="movie")])
        self.assertEqual(app.counts["continue"], 1)
        self.assertEqual(app.counts["movie"], 1)
        card = app.latestCard
        movie_id = card["id"]
        self.assertEqual(card["kind"], "movie")
        self.assertEqual(card["progress"]["cardStatus"], "20% фильма")
        self.assertEqual(card["progress"]["primaryLabel"], "Продолжить")
        self.assertEqual(card["progress"]["restartLabel"], "Сначала")
        self.assertEqual(card["progress"]["showNext"], False)
        app.openShow(movie_id)
        self.assertEqual(app.selectedOverview["kind"], "movie")
        self.assertEqual(app.selectedOverview["watchedCount"], 0)
        self.assertEqual(app.selectedOverview["seasons"][0]["label"], "Фильм")

        played = []
        app._start_play = lambda path, position, key: played.append((path, position, key))
        episode_path = app._episode_index[normalize_key(str(movie))]["episode"]["path"]
        app.playShow(movie_id)
        app.playEpisode(str(movie), movie_id, True)
        self.assertEqual(played, [(episode_path, 120.0, movie_id), (episode_path, 0.0, movie_id)])

        now = time.time()
        day = time.strftime("%Y-%m-%d", time.localtime(now - 10))
        ledger = Path(app.journal.ledger_path)
        ledger.parent.mkdir(parents=True, exist_ok=True)
        ledger.write_text(json.dumps({
            "v": 1, "id": "movie-session", "path": str(movie),
            "started": now - 180, "at": now - 10, "total": 180,
            "days": {day: 180.0}, "finished": False, "position": 180.0, "duration": 600.0,
        }) + "\n", encoding="utf-8")
        self.assertTrue(app.journal.ingest_ledger(app._resolve_watch_time))
        app._reload_library(True, True)
        title = app._by_id[movie_id]["displayTitle"]
        history = app.history
        self.assertEqual(len(history["rows"]), 1)
        self.assertEqual(history["rows"][0]["title"], title)
        self.assertEqual(history["rows"][0]["label"], "Фильм")
        stats = app.statistics
        self.assertEqual(stats["total"], "3 мин")
        self.assertEqual(stats["top"][0]["title"], title)
        self.assertEqual(stats["top"][0]["duration"], "3 мин")
        self.assertEqual(app.latestCard["progress"]["cardStatus"], "30% фильма")
        app.openShow(movie_id)
        self.assertEqual(app.selectedOverview["progress"]["primaryLabel"], "Продолжить")

        app.markProgress(movie_id, "", -1, True)
        self.assertEqual(app.counts["continue"], 0)
        self.assertEqual(app.latestCard, {})
        self.assertEqual(app.counts["movie"], 1)
        self.assertEqual(len(app.history["rows"]), 1)
        self.assertEqual(app.statistics["total"], "3 мин")
        app.openShow(movie_id)
        self.assertEqual(app.selectedOverview["watchedCount"], 1)
        self.assertEqual(app.selectedOverview["primaryLabel"], "Смотреть сначала")
        self.assertEqual(app.selectedOverview["progress"]["finished"], True)
        self.assertEqual(app._resume_target(str(movie))[0], 0)

        app.markProgress(movie_id, "", -1, False)
        app._reload_library(True, True)
        self.assertEqual(app.counts["continue"], 0)
        self.assertEqual(app.latestCard, {})
        app.openShow(movie_id)
        self.assertEqual(app.selectedOverview["watchedCount"], 0)
        self.assertFalse(app.selectedOverview["hasProgress"])

    def test_manual_metadata_binding_and_title_override(self):
        app = self.app
        app.tmdb.cached = MetadataService.cached.__get__(app.tmdb, MetadataService)
        app.tmdb._token = lambda: "offline"
        app.tmdb.allow_downloads(False)
        app.tmdb.request_episode_ratings = lambda *args, **kwargs: None
        show_id = app.libraryCard(0)["id"]
        raw = app._built_by_id[show_id]
        urls = []

        def fake_http(url, headers=None, timeout=8.0):
            urls.append(url)
            if "/search/tv" in url:
                return {"results": [
                    {"id": 900, "name": "Неправильный сериал", "original_name": "Wrong Show",
                     "first_air_date": "2010-01-01", "overview": "Не то"},
                    {"id": 777, "name": "Правильный сериал", "original_name": "Right Show",
                     "first_air_date": "2020-05-01", "overview": "То, что нужно"},
                ]}
            if "/tv/777" in url:
                return {"id": 777, "name": "Правильный сериал", "original_name": "Right Show",
                        "first_air_date": "2020-05-01", "overview": "То, что нужно",
                        "genres": [{"name": "Драма"}], "vote_average": 8.4,
                        "number_of_seasons": 2, "number_of_episodes": 16, "status": "Returning Series"}
            return {}

        with patch("tmdb.http_json", side_effect=fake_http):
            found = app.searchMetadata(show_id, "Правильный")
            self.assertEqual([item["id"] for item in found], [900, 777])
            self.assertEqual(found[1]["title"], "Правильный сериал")
            self.assertEqual(found[1]["year"], "2020")
            app.openShow(show_id)
            self.assertTrue(app.bindMetadata(show_id, 777, ""))
            self.assertEqual(app.selectedOverview["displayTitle"], "Правильный сериал")
            self.assertEqual(app.selectedOverview["originalTitle"], "Right Show")
            info = app.metadataInfo(show_id)
            self.assertTrue(info["hasOverride"])
            self.assertEqual(info["tmdbId"], 777)
            self.assertEqual(info["baseTitle"], "Правильный сериал")
            self.assertTrue(Path(app.tmdb.overrides_path).is_file())

            self.assertTrue(app.saveMetadataTitle(show_id, "Моё название"))
            self.assertEqual(app.selectedOverview["displayTitle"], "Моё название")
            self.assertEqual(app.metadataInfo(show_id)["baseTitle"], "Правильный сериал")
            app._reload_library(True, True)
            app.openShow(show_id)
            self.assertEqual(app.selectedOverview["displayTitle"], "Моё название")

            app.tmdb.clear_cache()
            self.assertTrue(Path(app.tmdb.overrides_path).is_file())
            self.assertTrue(app.metadataInfo(show_id)["hasOverride"])
            self.assertEqual(app.tmdb.cached(raw)["title"], "Моё название")

            self.assertTrue(app.resetMetadata(show_id))
            self.assertFalse(app.metadataInfo(show_id)["hasOverride"])
            self.assertEqual(app.selectedOverview["displayTitle"], raw["folder"])
            self.assertTrue(urls)

    def test_settings_persist_and_disable_recording(self):
        app = self.app
        for flag in ("online", "tracks", "record", "autoScan", "intro"):
            app.setFeature(flag, False)
        app.setRewind(10)
        app = self.open()
        self.assertEqual(app.resume_start(24),14)
        self.assertEqual(app.resume_start(2),0)
        app.setFeature("resume", False)
        self.assertEqual(app.resume_start(24),0)
        self.assertIn("intro_skip-enabled=no", " ".join(app.player_manager._build_args("test", "test")))
        self.assertFalse(app.features["tracks"])
        self.assertFalse(app.tmdb._downloads)
        new_file = Path(self.paths[0]).parent / "S03E01.mkv"
        new_file.touch()
        app.library.expire_scan()
        app._reload_library()
        self.assertEqual(app.libraryCard(0)["episodeCount"], 3)
        app._reload_library(True)
        self.assertEqual(app.libraryCard(0)["episodeCount"], 4)
        hit = app._episode_index[normalize_key(self.paths[0])]
        raw = dict(default_state(), path=self.paths[0], connected=True, idle=False, duration=500)
        for t in range(5):
            app.journal.sample(dict(raw,position=t), hit, "Synthetic", now=t)
        app.journal.flush()
        self.assertFalse(app.history["rows"])
        app._reload_library()
        self.assertEqual(app._resume_target(self.paths[0])[0],4)
        app.setFeature("progress", False)
        app.setFeature("record", True)
        for t in range(5,10):
            app.journal.sample(dict(raw,position=t), hit, "Synthetic", now=t)
        app.journal.flush()
        app._reload_library()
        self.assertTrue(app.history["rows"])
        self.assertEqual(app._resume_target(self.paths[0])[0],4)

    def test_incomplete_backup_and_failed_safety_copy_preserve_state(self):
        app = self.app
        app.setTheme("discord")
        app.markProgress(self.key, self.paths[0], 1, True)
        target = self.root / "backup.json"
        original = app.journal.backup_data()
        self.assertTrue(original["progress"])
        for section in ("progress", "options", "manual", "sessions"):
            broken = original.copy()
            del broken[section]
            target.write_text(json.dumps(broken))
            self.assertFalse(app.previewBackup(str(target)))
            self.assertFalse(app.importBackup(str(target)))
            self.assertEqual(app.journal.backup_data()["progress"], original["progress"])
        broken = dict(original, options={"collections": {"Example": "bad"}})
        target.write_text(json.dumps(broken))
        self.assertFalse(app.importBackup(str(target)))
        self.assertTrue(app.exportBackup(str(target)))
        self.assertTrue(app.previewBackup(str(target)))
        app.setTheme("cinema")
        with patch.object(app.backups, "save_before_restore", side_effect=OSError("full")):
            self.assertFalse(app.importBackup(str(target)))
        self.assertEqual(app.journal.options["theme"], "cinema")
        self.assertTrue(app.importBackup(str(target)))
        self.assertTrue(app.importBackup(str(target)))
        self.assertEqual(app.theme.themeId, "discord")
        copies = list((app.journal.path.parent / "backups").glob("*.json"))
        self.assertEqual(len(copies), 2)
        self.assertIn("cinema", [json.loads(p.read_bytes())["options"]["theme"] for p in copies])

    def test_backup_preview_cannot_replace_data_with_changed_file(self):
        app = self.app
        target = self.root / "preview.json"
        app.setTheme("discord")
        self.assertTrue(app.exportBackup(str(target)))
        self.assertIn("0", app.previewBackup(str(target)))
        payload = json.loads(target.read_bytes())
        payload["options"]["theme"] = "cinema"
        target.write_text(json.dumps(payload))
        self.assertFalse(app.importBackup(str(target)))
        self.assertEqual(app.theme.themeId, "discord")
        self.assertFalse((app.journal.path.parent / "backups").exists())

    def test_export_limits_preserve_existing_destination(self):
        target = self.root / "existing.json"
        target.write_bytes(b"old")
        with patch.object(self.app.backups, "limit", 10):
            self.assertFalse(self.app.exportBackup(str(target)))
        with patch("backup.MAX_RECORDS", 0):
            self.app.markProgress(self.key, self.paths[0], 1, True)
            self.assertFalse(self.app.exportBackup(str(target)))
        self.assertEqual(target.read_bytes(), b"old")

    def test_backup_replacement_failure_leaves_no_temporary_copy(self):
        target = self.root / "backup.json"
        target.write_bytes(b"previous")
        old_files = set(self.root.iterdir())
        with patch("backup.os.replace", side_effect=PermissionError("busy")):
            with self.assertRaises(PermissionError):
                self.app.backups.export(target)
        self.assertEqual(target.read_bytes(), b"previous")
        self.assertEqual(set(self.root.iterdir()), old_files)

    def test_backup_collection_order_and_round_trip(self):
        import backup
        app = self.app
        members = [f"series-{i}" for i in range(10000)]
        app.journal.save("collections", {"Large": members})
        target = self.root / "large.json"
        app.backups.export(target)
        self.assertEqual(app.backups.preview(target)[0], 1)
        app.journal.save("collections", {})
        app.backups.restore(target)
        self.assertEqual(app.journal.options["collections"]["Large"], members)
        payload = app.journal.backup_data()
        payload["options"]["collections"]["Large"] = ["b", "a", "b"]
        with self.assertRaises(ValueError):
            backup.validate_backup(payload)
        self.assertEqual(app.journal.options["collections"]["Large"], members)

    def test_changed_backup_requires_new_preview_even_on_retry(self):
        target = self.root / "copy.json"
        self.app.backups.export(target)
        self.app.backups.preview(target)
        target.write_bytes(target.read_bytes() + b" ")
        for _ in range(2):
            with self.assertRaisesRegex(ValueError, "changed"):
                self.app.backups.restore(target)
        self.assertFalse((self.app.journal.path.parent / "backups").exists())
        self.app.backups.preview(target)
        self.app.backups.restore(target)
        self.assertEqual(len(list((self.app.journal.path.parent / "backups").glob("*.json"))), 1)

    def test_backup_export_restore_and_validation(self):
        app = self.app
        backup = self.root / "backup.json"
        self.assertTrue(app.setTheme("discord"))
        app.setRewind(10)
        app.setAutoplay(False)
        app.setFeature("night", False)
        self.assertTrue(app.editCollection("create", "", "Избранное"))
        self.assertTrue(app.editCollection("toggle", "Избранное", self.key))
        hit = app._episode_index[normalize_key(self.paths[0])]
        raw = dict(default_state(), path=self.paths[0], connected=True, idle=False, duration=500)
        start = time.time() - 30
        for offset in range(3):
            app.journal.sample(dict(raw, position=10 + offset), hit, "Synthetic", now=start + offset)
        app.journal.sample(default_state(), None, "", now=start + 10)
        app.journal.flush()
        app.markProgress(self.key, self.paths[2], 2, True)
        self.assertTrue(app.exportBackup(str(backup)))
        payload = json.loads(backup.read_text(encoding="utf-8"))
        self.assertEqual(payload["format"], "better-mpv-backup")
        self.assertEqual(payload["version"], 1)
        self.assertEqual(payload["options"]["theme"], "discord")
        self.assertEqual(payload["options"]["rewind"], 10)
        self.assertFalse(payload["options"]["features"]["night"])
        self.assertEqual(payload["options"]["collections"], {"Избранное": [self.key]})
        self.assertEqual(len(payload["progress"]), 2)
        self.assertEqual(payload["progress"][0]["path"], normalize_key(self.paths[0]))
        marked = [row for row in payload["progress"] if row["path"] == normalize_key(self.paths[2])]
        self.assertEqual(len(marked), 1)
        self.assertTrue(marked[0]["finished"])
        self.assertEqual(payload["sessions"][0]["title"], "Synthetic")
        text = backup.read_text(encoding="utf-8")
        self.assertNotIn("Bearer", text)
        self.assertNotIn("OMDB_API_KEY", text)

        app.setTheme("cinema")
        app.setRewind(7)
        app.setFeature("night", True)
        app.editCollection("delete", "Избранное", "")
        app.markProgress(self.key, self.paths[2], 2, False)
        with app.journal.db() as conn:
            conn.execute("DELETE FROM sessions")
        app._reload_library()
        self.assertEqual(app.history["rows"], [])
        self.assertEqual(app.collections, {})
        self.assertEqual(app._by_id[self.key]["watchedCount"], 0)

        self.assertTrue(app.importBackup(str(backup)))
        self.assertEqual(app.theme.themeId, "discord")
        self.assertEqual(app.rewindSeconds, 10)
        self.assertFalse(app.autoplay)
        self.assertFalse(app.features["night"])
        self.assertEqual(app.collections, {"Избранное": [self.key]})
        self.assertEqual(len(app.history["rows"]), 1)
        self.assertEqual(app.history["rows"][0]["title"], "Test")
        self.assertEqual(app._by_id[self.key]["watchedCount"], 1)

        bad = self.root / "broken-backup.json"
        bad.write_text('{"format":"not-better-mpv","version":1}', encoding="utf-8")
        self.assertFalse(app.importBackup(str(bad)))
        self.assertEqual(app.theme.themeId, "discord")
        self.assertFalse(app.importBackup(str(self.root / "missing-backup.json")))

    def test_history_filters_and_statistics_csv(self):
        app = self.app
        films = self.root / "Films"
        films.mkdir()
        movie = films / "Cinema.Film.2024.1080p.mkv"
        movie.touch()
        app.saveLibraryFolders([
            dict(path=str(self.root / "Media"), kind="series"),
            dict(path=str(films), kind="movie"),
        ])
        movie_id = next(view["id"] for view in app._by_id.values() if view["kind"] == "movie")
        stamp = lambda y, m, d, h, minute: time.mktime((y, m, d, h, minute, 0, 0, 0, -1))
        with app.journal.db() as db:
            db.execute("DELETE FROM sessions")
            db.executemany(
                "INSERT INTO sessions(path,series,title,label,started,seconds,day,finished,source_id) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                [
                    (normalize_key(self.paths[0]), self.key, "Test", "S01E01 · Первая",
                     stamp(2024, 1, 10, 12, 0), 120.0, "2024-01-10", 0, "filter-series-1"),
                    (normalize_key(str(movie)), movie_id, "Cinema Film", "Фильм",
                     stamp(2024, 2, 15, 18, 30), 300.0, "2024-02-15", 1, "filter-movie-1"),
                    (normalize_key(self.paths[1]), self.key, "Test", "S01E02 · Вторая",
                     stamp(2024, 2, 20, 21, 15), 60.0, "2024-02-20", 0, "filter-series-2"),
                ],
            )
        app.activityChanged.emit()
        self.assertEqual(app.history["rows"][0]["day"], "20.02.2024")
        app.setHistoryFilter("2024-02-01", "2024-02-29", "all")
        rows = app.history["rows"]
        self.assertEqual([row["day"] for row in rows], ["20.02.2024", "15.02.2024"])
        self.assertEqual(app.historyFilter, {"from": "2024-02-01", "to": "2024-02-29", "kind": "all"})
        app.setHistoryFilter("", "", "movie")
        self.assertEqual(len(app.history["rows"]), 1)
        self.assertTrue(app.history["rows"][0]["finished"])
        self.assertEqual(app.history["rows"][0]["label"], "Фильм")
        app.setHistoryFilter("", "", "series")
        self.assertEqual(len(app.history["rows"]), 2)
        app.setHistoryFilter("2024-02-29", "2024-02-01", "all")
        self.assertEqual(app.historyFilter["from"], "2024-02-01")
        self.assertEqual(len(app.history["rows"]), 2)
        app.setHistoryFilter("bad-date", "", "anime")
        self.assertEqual(app.history["rows"], [])
        app.setHistoryFilter("", "", "all")
        self.assertEqual(len(app.history["rows"]), 3)

        csv_path = self.root / "stats.csv"
        neighbor = self.root / "stats.csv.tmp"
        neighbor.write_bytes(b"keep")
        self.assertTrue(app.exportStatisticsCsv(csv_path.as_uri()))
        self.assertEqual(neighbor.read_bytes(), b"keep")
        before = set(self.root.iterdir())
        with patch("backup.os.replace", side_effect=PermissionError("busy")):
            self.assertFalse(app.exportStatisticsCsv(str(csv_path)))
        self.assertEqual(set(self.root.iterdir()), before)
        self.assertEqual(neighbor.read_bytes(), b"keep")
        raw = csv_path.read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        lines = raw.decode("utf-8-sig").splitlines()
        self.assertEqual(lines[0], "Дата;Название;Тип;Секунды;Время")
        self.assertIn("2024-01-10;Test;Сериал;120.0;2 мин", lines)
        self.assertIn("2024-02-20;Test;Сериал;60.0;1 мин", lines)
        self.assertTrue(any(line.startswith("2024-02-15;") and line.endswith(";Фильм;300.0;5 мин") for line in lines))
        self.assertFalse(app.exportStatisticsCsv(""))

    def test_manual_entries_without_files_watched_link_and_backup(self):
        app = self.app
        self.assertEqual(app.saveManualEntry("", "series", "  ", "https://example.com", True), "")
        self.assertEqual(app.saveManualEntry("", "series", "Ручной сериал", "ftp://bad", False), "")
        series_id = app.saveManualEntry("", "series", "Ручной сериал", "example.com/watch", True)
        anime_id = app.saveManualEntry("", "anime", "Ручное аниме", "", False)
        movie_id = app.saveManualEntry("", "movie", "Ручной фильм", "https://example.com/movie", False)
        self.assertTrue(series_id.startswith("manual:"))
        self.assertEqual(app.counts["series"], 2)
        self.assertEqual(app.counts["anime"], 1)
        self.assertEqual(app.counts["movie"], 1)
        self.assertEqual(app.counts["all"], 4)
        entry = app.manualEntry(series_id)
        self.assertEqual(entry["title"], "Ручной сериал")
        self.assertEqual(entry["url"], "https://example.com/watch")
        self.assertTrue(entry["watched"])
        self.assertEqual(app._by_id[series_id]["manualStatus"], "Просмотрено")

        app.setSearch("Ручно")
        self.assertEqual(app.librarySize, 3)
        app.clearSearch()
        with patch("links.open_url", return_value=True) as opened:
            self.assertTrue(app.openManualUrl(movie_id))
            opened.assert_called_once_with("https://example.com/movie")
        self.assertFalse(app.openManualUrl(anime_id))

        app.markProgress(anime_id, "", -1, True)
        self.assertTrue(app.manualEntry(anime_id)["watched"])
        self.assertEqual(app._by_id[anime_id]["manualStatus"], "Просмотрено")
        app.markProgress(anime_id, "", -1, False)
        self.assertFalse(app.manualEntry(anime_id)["watched"])
        self.assertEqual(app._by_id[anime_id]["manualStatus"], "Не просмотрено")

        self.assertTrue(app.editCollection("create", "", "Избранное"))
        self.assertTrue(app.editCollection("toggle", "Избранное", series_id))
        self.assertTrue(app.deleteManualEntry(series_id))
        self.assertEqual(app.manualEntry(series_id), {})
        self.assertEqual(app.collections.get("Избранное"), [])

        backup = self.root / "manual-backup.json"
        self.assertTrue(app.exportBackup(str(backup)))
        payload = json.loads(backup.read_text(encoding="utf-8"))
        self.assertEqual(len(payload["manual"]), 2)
        self.assertTrue(app.deleteManualEntry(movie_id))
        self.assertTrue(app.importBackup(str(backup)))
        self.assertEqual(app.manualEntry(movie_id)["kind"], "movie")
        restored = self.open()
        self.assertEqual(restored.manualEntry(anime_id)["title"], "Ручное аниме")
        self.assertEqual(restored.counts["movie"], 1)

    def test_autoplay_plan_sleep_and_end(self):
        app = self.app
        commands = []
        app._command = lambda action, data: commands.append(data)
        app._player_raw.update(path=self.paths[0], idle=False, connected=True, night={})
        app._update_plan()
        self.assertEqual(commands[-1]["path"], self.paths[1])
        app._player_raw["sleep_active"] = True
        app._update_plan()
        self.assertEqual(commands[-1]["path"], "")
        app._player_raw.update(sleep_active=False, path=self.paths[-1])
        app._update_plan()
        self.assertEqual(commands[-1]["path"], "")
        app.setAutoplay(False)
        self.assertFalse(self.open().autoplay)

    def test_history_groups_by_recorded_day_and_file_before_paging(self):
        from datetime import datetime
        journal = self.app.journal
        start = datetime(2024, 6, 8, 10, 0).timestamp()
        first, second = self.paths[:2]
        with journal.db() as db:
            db.executemany("""INSERT INTO sessions
                (day,path,series,title,label,started,seconds,finished) VALUES(?,?,?,?,?,?,?,?)""", [
                ("2024-06-07", first, self.key, "Previous", "S01E01", start - 86400, 50, 0),
                ("2024-06-08", first.upper(), self.key, "Старое", "S01E01", start, 21.5, 1),
                ("2024-06-08", second, self.key, "Same", "S01E02", start + 40, 4, 0),
                ("2024-06-08", normalize_key(first), self.key, "Same", "S01E01", start + 65, 40.5, 0),
            ])
        page = journal.history(self.app._by_id, 1)
        self.assertTrue(page["more"])
        row, = page["rows"]
        self.assertEqual(row["clock"], "10:00")
        self.assertEqual(row["duration"], "1 мин 2 с")
        self.assertEqual([s["clock"] for s in row["sessions"]], ["10:00:00", "10:01:05"])
        self.assertEqual([s["finished"] for s in row["sessions"]], [True, False])
        full = journal.history(self.app._by_id, 3)
        self.assertFalse(full["more"])
        self.assertEqual([r["day"] for r in full["rows"]], ["08.06.2024", "08.06.2024", "07.06.2024"])
        self.assertEqual([len(r["sessions"]) for r in full["rows"]], [2, 1, 1])
        self.assertEqual(len({r["key"] for r in full["rows"]}), 3)
        self.assertEqual(full["rows"][0], row)
        self.assertEqual(self.app.statistics["total"], "1 мин")
