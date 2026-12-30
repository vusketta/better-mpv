"""Offline regression tests. All media and cache paths belong to a temporary directory."""
import json
import logging
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import bridge
import matching
import media
import viewmodel as vm
from config import load_settings, save_library_folders


class LibraryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        # Windows может вернуть TEMP через короткий псевдоним 8.3: проверки
        # библиотеки сравнивают канонические пути.
        self.root = Path(temp.name).resolve(strict=True)
        app = self.app = bridge.ControlBridge(str(self.root), str(self.root), logger=logging.getLogger("test"))
        self.addCleanup(app.shutdown)
        app.tmdb._token = lambda: ""
        app.tmdb.prefetch = lambda shows: False
        self.series = self.root / "Series"
        app.settings["library_roots"] = [str(self.series)]
        self.history = Path(app.settings["resume_state_file"])
        self.messages = []
        app.toast.connect(lambda text, kind: self.messages.append(kind))

    def add(self, show="Alpha", name="S01E01.mkv"):
        path = self.series / show / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        return path

    def progress(self, path, position=25, duration=100, **extra):
        entry = dict(path=str(path), position=position, duration=duration, updated=5, **extra)
        self.history.write_text(json.dumps({"entries": {"a": entry}}), encoding="utf-8")

    @unittest.skipUnless(os.name == "nt", "Windows paths")
    def test_drive_root_and_network_share_round_trip_without_scanning(self):
        paths = ["X:\\", r"\\sample-server\shows\Подборка #2"]
        rows = [self.app.selectedFolder(self.app.folderUrl(p)) for p in paths]
        save_library_folders(self.app.settings, rows)
        self.assertEqual(load_settings(self.root, self.root)["library_roots"], paths)

    def test_folder_changes_survive_restart_and_preserve_config(self):
        opts = self.root / "script-opts"
        opts.mkdir()
        conf = opts / "resume_last.conf"
        before = "# library_roots=example\r\nmenu_key=F3\r\n"
        after = "; keep me\r\nmax_entries=456"
        conf.write_bytes((before + "library_roots=~~/Series;~~/offline\r\n" + after).encode("utf-8-sig"))
        app = bridge.ControlBridge(str(self.root), str(self.root), logger=logging.getLogger("test"))
        self.addCleanup(app.shutdown)
        app.tmdb.prefetch = lambda shows: False
        self.add()
        app._reload_library(True, True)
        rows = app.configuredFolders()
        self.assertTrue(rows[1]["missing"])
        rows[0]["kind"] = "anime"
        other = self.root / "Коллекция #1" / "Anime"
        (other / "Beta").mkdir(parents=True)
        (other / "Beta" / "01.mp4").touch()
        rows.append({"kind": "series", "path": str(other)})
        self.assertEqual(app.saveLibraryFolders(rows), "")
        self.assertEqual(app.counts["anime"], 1)
        self.assertEqual(app.counts["series"], 1)
        data = conf.read_bytes()
        self.assertTrue(data.startswith((before + "library_roots=~~/Series,~~/offline,").encode("utf-8-sig")))
        self.assertTrue(data.endswith(after.encode()))
        loaded = load_settings(self.root, self.root)
        self.assertEqual(loaded["library_roots"], [r["path"] for r in rows])
        built = media.MediaLibrary(loaded).build()
        self.assertEqual({s["folder"]: s["kind"] for s in built["shows"]}, {"Alpha": "anime", "Beta": "series"})

    def test_invalid_folders_and_failed_write_never_replace_settings(self):
        self.add()
        app = self.app
        rows = app.configuredFolders()
        self.assertEqual(app.saveLibraryFolders(rows), "")
        conf = self.root / "script-opts" / "resume_last.conf"
        original = conf.read_bytes()
        for path in ["relative", "a,b", "a;b", "a\nlibrary_roots=b", str(self.series / ".." / "Series")]:
            self.assertTrue(app.saveLibraryFolders(rows + [{"path": path, "kind": "anime"}]))
        with patch("config.os.replace", side_effect=PermissionError("denied")):
            self.assertIn("denied", app.saveLibraryFolders([]))
        self.assertEqual(conf.read_bytes(), original)
        self.assertEqual(list(conf.parent.iterdir()), [conf])
        self.assertEqual(app.configuredFolders(), rows)
        conf.write_bytes(b"library_roots=~~/external\n")
        self.assertTrue(app.saveLibraryFolders([]))
        self.assertEqual(conf.read_bytes(), b"library_roots=~~/external\n")

    def test_offline_root_survives_restart_and_reconnect(self):
        path = self.add()
        self.progress(path, 45, 900)
        app = self.app
        app._reload_library(True, True)
        key = media.show_id_for(path.parent)
        original = self.history.read_bytes()
        event = dict(id="offline", path=str(path), at=1714923000, started=1714923000,
                     days={"2024-05-05": 45}, position=45, duration=900, finished=False)
        with app.journal.db() as db:
            app.journal._apply_ledger_events(db, [event], app._resolve_watch_time, True, True)
        app.navigate("history")
        sessions = app.history["rows"][0]["sessions"]
        self.assertTrue(app.history["rows"][0]["available"])
        unplugged = self.root / "unplugged"
        self.series.rename(unplugged)
        app._reload_library(True)
        self.assertTrue(app._by_id[key]["offline"])
        self.assertEqual(app.history["rows"][0]["sessions"], sessions)
        self.assertFalse(app.prepareDeletion(key).get("token"))
        self.assertFalse(app.missingMovies())
        self.assertIsNone(app._validate_play(str(path), key))
        cold = media.MediaLibrary(app.settings).build(force_scan=True)
        self.assertEqual(cold["shows"][0]["id"], key)
        self.assertTrue(cold["shows"][0]["missing"])
        self.assertEqual(cold["episode_count"], 0)
        unplugged.rename(self.series)
        app._reload_library(True)
        self.assertTrue(app.history["rows"][0]["available"])
        self.assertEqual(app.history["rows"][0]["sessions"], sessions)
        app.navigate("continue")
        self.assertFalse(app._by_id[key]["missing"])
        self.assertEqual(app._resume_target(str(path))[0], 45)
        self.assertEqual(self.history.read_bytes(), original)
        path.unlink()
        app._reload_library(True)
        self.assertEqual(app.counts["all"], 1)
        self.assertTrue(app._by_id[key]["missing"])
        self.assertFalse(app._by_id[key]["offline"])
        self.assertEqual(app.missingMovies(), [])
        self.assertEqual(app.counts["missing"], 0)

    def test_missing_anime_and_episode_survive_restart_and_return(self):
        first = self.add()
        middle = self.add(name="S01E02.mkv")
        last = self.add(name="S01E03.mkv")
        self.progress(middle, 45, 900)
        app = self.app
        app.settings["library_kinds"] = {str(self.series): "anime"}
        app._reload_library(True, True)
        key = media.show_id_for(first.parent)
        middle.unlink()
        app._reload_library(True)
        self.assertEqual(app._resume_target(str(first))[1]["next"]["path"], str(last))
        self.assertIsNone(app._validate_play(str(middle), key))
        self.assertFalse(app.library.contains_path(str(middle)))
        self.assertEqual(app._by_id[key]["progress"]["primaryPath"], str(last))
        self.assertFalse(app._by_id[key]["progress"]["restartPath"])
        first.unlink()
        last.unlink()
        app._reload_library(True)
        lib = media.MediaLibrary(app.settings)
        cold = lib.build()
        self.assertEqual(cold["episode_count"], 0)
        show, = cold["shows"]
        self.assertEqual(show["kind"], "anime")
        self.assertTrue(show["missing"])
        self.assertTrue(all(ep["missing"] for ep in show["episodes"]))
        self.assertEqual(show["episodes"][1]["progress"]["position"], 45)
        middle.touch()
        restored, = lib.build(True)["shows"]
        self.assertFalse(restored["missing"])
        self.assertEqual(restored["episode_count"], 3)
        self.assertEqual(lib.resume_position_for(str(middle)), 45)

    def test_autoplay_crosses_only_known_missing_episodes(self):
        first = self.add()
        last = self.add(name="S01E03.mkv")
        app = self.app
        app._reload_library(True, True)
        app._player_raw.update(path=str(first), idle=False, connected=True, night={})
        with patch.object(app, "_command") as command:
            app._update_plan()
            self.assertEqual(command.call_args.args[1]["path"], "")
            middle = self.add(name="S01E02.mkv")
            app._reload_library(True)
            app._update_plan()
            self.assertEqual(command.call_args.args[1]["path"], str(middle))
            middle.unlink()
            app._reload_library(True)
            app._update_plan()
            self.assertEqual(command.call_args.args[1]["path"], str(last))

    def test_retained_season_does_not_duplicate_a_nested_movie_root(self):
        video = self.add(name="Season 1/S01E01.mkv")
        app = self.app
        app._reload_library(True, True)
        app.settings["library_roots"].append(str(video.parent))
        app.settings["library_kinds"] = {str(video.parent): "movie"}
        app._reload_library(True)
        self.assertEqual(app.counts["all"], 1)
        self.assertEqual(app.counts["movie"], 1)

    def test_storage_and_playback_skip_missing_first_episode(self):
        first = self.add()
        last = self.add(name="S01E02.mkv")
        app = self.app
        app._reload_library(True, True)
        first.unlink()
        app._reload_library(True)
        key = media.show_id_for(first.parent)
        self.assertEqual(app._by_id[key]["primaryPath"], str(last))
        app.navigate("storage")
        self.assertEqual(app.storage["files"], 1)
        self.assertEqual(app.prepareDeletion(key)["files"], [str(last)])
        app.cancelDeletion()

    def test_unreadable_season_keeps_other_seasons_playable(self):
        first = self.add(name="Season 1/S01E01.mkv")
        last = self.add(name="Season 2/S02E01.mkv")
        app = self.app
        app._reload_library(True, True)
        scan = os.scandir

        def failing(folder):
            if Path(folder) == first.parent:
                raise PermissionError("offline")
            return scan(folder)

        with patch("media.os.scandir", side_effect=failing):
            app._reload_library(True)
        card = app.libraryCard(0)
        self.assertFalse(card["missing"])
        self.assertEqual(card["primaryPath"], str(last))
        self.assertTrue(app._built_by_id[card["id"]]["episodes"][0]["offline"])
        with patch.object(app, "_start_play") as start:
            app.playShow(card["id"])
            start.assert_called_once_with(str(last), 0.0, card["id"])
        app._reload_library(True)
        self.assertEqual(app.libraryCard(0)["primaryPath"], str(first))

    def test_offline_movie_cannot_be_forgotten_by_storage_cleanup(self):
        path = self.add("Film", "Example.mkv")
        app = self.app
        app.saveLibraryFolders([dict(path=str(path.parent), kind="movie")])
        key = media.show_id_for(path)
        path.parent.rename(self.root / "unplugged")
        app._reload_library(True)
        self.assertTrue(app._by_id[key]["offline"])
        app.removeMissingMovies([key], True)
        self.assertEqual(self.messages[-1], "error")
        self.assertEqual(app.missingMovies(), [])
        (self.root / "unplugged").rename(path.parent)
        app._reload_library(True)
        self.assertFalse(app._by_id[key]["offline"])
        self.assertEqual(app._validate_play(str(path), key)[0], str(path))

    def test_invalid_offline_snapshot_cannot_escape_root(self):
        snapshot = media.LibrarySnapshot(self.root)
        snapshot.entries = {"series:" + media.normalize_key(self.series): ["../escape.mkv", 3, "bad\x00.mp4"]}
        raw = {"roots": [{"path": str(self.series), "kind": "series", "exists": False}],
               "shows": []}
        snapshot.update(raw)
        self.assertEqual(snapshot.catalog(raw["shows"]), [])

    def test_scan_io_error_preserves_last_complete_series(self):
        video = self.add()
        sibling = self.add("Beta")
        self.progress(video, 45, 900)
        app = self.app
        app._reload_library(True, True)
        scan = os.scandir

        def failing(folder):
            if str(folder) == str(video.parent):
                raise PermissionError("offline")
            return scan(folder)

        with patch("media.os.scandir", side_effect=failing):
            app._reload_library(True)
        self.assertEqual(app.counts["all"], 2)
        self.assertFalse(app.libraryRoots[0]["exists"])
        self.assertTrue(app._by_id[media.show_id_for(video.parent)]["offline"])
        self.assertIsNotNone(app._validate_play(str(sibling), media.show_id_for(sibling.parent)))
        app._reload_library(True)
        self.assertIsNotNone(app._validate_play(str(video), media.show_id_for(video.parent)))
        self.assertEqual(app.latestCard["progress"]["position"], 45)

    def test_first_scan_keeps_readable_sibling_and_caches_it(self):
        video = self.add()
        blocked = self.add("Beta")
        scan = os.scandir

        def failing(folder):
            if str(folder) == str(blocked.parent):
                raise PermissionError("offline")
            return scan(folder)

        app = self.app
        with patch("media.os.scandir", side_effect=failing):
            app._reload_library(True, True)
        key = media.show_id_for(video.parent)
        self.assertEqual(app.counts["all"], 1)
        self.assertIsNotNone(app._validate_play(str(video), key))
        self.series.rename(self.root / "disconnected")
        app._reload_library(True)
        self.assertTrue(app._by_id[key]["offline"])

    def test_removing_last_folder_keeps_video_and_history(self):
        video = self.add()
        self.progress(video)
        original = self.history.read_bytes()
        self.app._reload_library(True, True)
        self.assertEqual(self.app.saveLibraryFolders([]), "")
        self.assertEqual(self.app.counts["all"], 0)
        self.assertEqual(self.app.libraryRoots, [])
        self.assertEqual(load_settings(self.root, self.root)["library_roots"], [])
        self.assertTrue(video.is_file())
        self.assertEqual(self.history.read_bytes(), original)

    def test_fingerprint_rename_survives_restart_and_round_trip(self):
        first = self.add()
        second = self.add(name="S01E02.mkv")
        first.write_bytes(b"episode one")
        second.write_bytes(b"episode two")
        self.progress(first, 42, 900)
        original = self.history.read_bytes()
        app = self.app
        app._reload_library(True, True)
        app.journal.mark([dict(path=str(second))], True)
        folder = first.parent.rename(self.series / "Renamed")
        moved = (folder / first.name).rename(folder / "New.S01E01.mkv")
        app._reload_library(True)
        self.assertEqual(app.counts["all"], 1)
        self.assertEqual(app._resume_target(str(moved))[0], 42)
        self.assertIsNone(app._resume_target(str(first))[1])
        self.assertEqual(app.libraryCard(0)["watchedCount"], 1)
        self.assertEqual(self.history.read_bytes(), original)
        self.history.write_text('{"entries": {}}', encoding="utf-8")
        cold = bridge.ControlBridge(str(self.root), str(self.root), logger=logging.getLogger("test"))
        self.addCleanup(cold.shutdown)
        cold.settings["library_roots"] = [str(self.series)]
        cold.tmdb.prefetch = lambda shows: False
        with patch("relink.open", side_effect=AssertionError("unchanged video reread")):
            cold._reload_library(True, True)
        self.assertEqual(cold._resume_target(str(moved))[0], 42)
        first.parent.mkdir()
        moved.rename(first)
        cold._reload_library(True)
        self.assertEqual(cold._resume_target(str(first))[0], 42)

    def test_manual_link_matching_rules(self):
        manual = dict(id="saved", manual=True, kind="anime", folder="Пример")
        disk = dict(id="disk", kind="anime", folder="Example S01", episodes=[{}])
        meta = {"saved": dict(tmdb_id=42), "disk": dict(tmdb_id="42")}
        def match(*extra):
            return matching.matches([manual, disk, *extra], lambda s: meta.get(s["id"]))

        self.assertEqual(match(), {"saved": ("disk", "tmdb")})
        meta["other"] = meta["disk"]
        self.assertTrue(match(dict(disk, id="other", missing=True)))
        self.assertFalse(match(dict(disk, id="other")))
        meta["duplicate"] = meta["saved"]
        self.assertFalse(match(dict(manual, id="duplicate")))
        meta["saved"].update(original_title="Example", year=2021)
        meta["disk"].update(tmdb_id=43, year=2021)
        self.assertFalse(match())
        meta["disk"].pop("tmdb_id")
        self.assertEqual(match(), {"saved": ("disk", "title")})
        meta["other"] = meta["disk"]
        self.assertFalse(match(dict(disk, id="other")))
        self.assertTrue(match(dict(disk, id="other", kind="movie")))
        meta["disk"]["year"] = 2020
        self.assertFalse(match())
        meta.clear()
        manual["folder"] = "Example"
        self.assertFalse(match())

    def test_manual_link_movie_lifecycle(self):
        app = self.app
        video = self.add(name="Solaris.1972.1080p.mkv")
        video.write_bytes(b"synthetic film")
        entry = app.saveManualEntry("", "movie", "Solaris (1972)", "https://example.org", True)
        self.assertTrue(app.toggleWatchlist(entry))
        app.journal.save("collections", {"Films": [entry]})
        self.assertEqual(app.saveLibraryFolders([dict(path=str(video.parent), kind="movie")]), "")
        key = media.show_id_for(video)
        self.assertEqual(list(app._by_id), [key])
        self.assertEqual(app.collections["Films"], [key])
        self.assertEqual(app.watchlist, {key: True})
        self.assertEqual(app._by_id[key]["linkedId"], entry)
        self.assertEqual(app._by_id[key]["watchedCount"], 1)
        backup = app.journal.backup_data()
        self.assertFalse(backup["sessions"] or backup["progress"])
        app.journal.restore(backup, before_replace=lambda _: None)
        app.markProgress(key, "", -1, False)
        self.assertEqual(app._by_id[key]["watchedCount"], 0)
        moved = video.rename(video.with_name("Other.mkv"))
        app._reload_library(True)
        target = media.show_id_for(moved)
        self.assertEqual(app._by_id[target]["linkedId"], entry)
        moved.write_bytes(b"replacement film")
        app._reload_library(True)
        self.assertIn(entry, app._by_id)
        self.assertFalse(app._by_id[target]["linkedId"])
        self.assertTrue(app.unlinkManual(entry))
        self.assertEqual(app.collections["Films"], [entry])
        self.assertEqual(app.watchlist, {entry: True})

    def test_backlog_auto_match_keeps_priority_watch_state_and_link(self):
        app = self.app
        video = self.add(name="Solaris.1972.1080p.mkv")
        video.write_bytes(b"synthetic film")
        entry = app.saveBacklogEntry("movie", "Solaris (1972)", "https://example.test/release", True)
        self.assertTrue(app.setWatchlistPriority(entry, "high"))
        self.assertEqual(app.saveLibraryFolders([dict(path=str(video.parent), kind="movie")]), "")
        key = media.show_id_for(video)
        self.assertEqual(app.watchlist, {key: True})
        self.assertEqual(app.watchlistPriorities, {key: "high"})
        self.assertEqual(list(app._by_id), [key])
        self.assertEqual(app._by_id[key]["linkedId"], entry)
        self.assertEqual(app._by_id[key]["watchedCount"], 1)
        self.assertEqual(app.titleDownloadUrl(key), "https://example.test/release")
        self.assertTrue(app.unlinkManual(entry))
        self.assertEqual(app.watchlistPriorities, {entry: "high"})

    def test_backlog_merge_duplicate_bookmarks_uses_stable_identity(self):
        app = self.app
        video = self.add(name="Solaris.1972.1080p.mkv")
        video.write_bytes(b"synthetic film")
        app.saveLibraryFolders([dict(path=str(video.parent), kind="movie")])
        key = media.show_id_for(video)
        self.assertTrue(app.toggleWatchlist(key))
        self.assertTrue(app.setWatchlistPriority(key, "high"))
        entry = app.saveBacklogEntry("movie", "Solaris (1972)", "https://example.test/release", False)
        self.assertEqual(app.watchlist, {key: True})
        self.assertEqual(app.journal.options["watchlist"], [entry])
        self.assertEqual(app.watchlistPriorities[key], "high")
        self.assertTrue(app.unlinkManual(entry))
        self.assertEqual(app.watchlistPriorities, {entry: "high"})

    def test_manual_link_missing_movie_and_reused_source(self):
        app = self.app
        video = self.add(name="Film.2014.mkv")
        video.write_bytes(b"first movie")
        entry = app.saveManualEntry("", "movie", "Film 2014", "", True)
        app.saveLibraryFolders([dict(path=str(video.parent), kind="movie")])
        original = media.show_id_for(video)
        video.unlink()
        app._reload_library(True)
        self.assertEqual(app.journal.manual_entry(entry)["title"], "Film 2014")
        video.write_bytes(b"first movie")
        app._reload_library(True)
        self.assertEqual(app._by_id[original]["linkedId"], entry)
        self.assertTrue(app.toggleWatchlist(original))
        moved = video.rename(video.with_name("Moved.mkv"))
        video.write_bytes(b"another movie")
        app._reload_library(True)
        self.assertFalse(app._by_id[original]["linkedId"])
        self.assertEqual(app._by_id[media.show_id_for(moved)]["linkedId"], entry)
        self.assertEqual(app.watchlist, {media.show_id_for(moved): True})
        self.assertTrue(app.toggleWatchlist(media.show_id_for(moved)))
        self.assertEqual(app.watchlist, {})

    def test_activity_refreshes_when_only_backdrop_changes(self):
        self.add()
        app = self.app
        app._reload_library(True)
        changes = []
        app.activityChanged.connect(lambda: changes.append(app.page))
        for page in ("history", "stats"):
            app.navigate(page)
            changes.clear()
            app._publish_views([dict(v, backdropUrl=page + ".png") for v in app._all_views])
            self.assertEqual(changes, [page])

    def test_manual_link_resume_and_rejection(self):
        app = self.app
        video = self.add(name="Film.2014.WEB-DL.mkv")
        self.progress(video, 42, 900)
        entry = app.saveManualEntry("", "movie", "Film 2014", "", True)
        app.saveLibraryFolders([dict(path=str(video.parent), kind="movie")])
        self.assertNotIn(entry, app._by_id)
        self.assertEqual(app._resume_target(str(video))[0], 42)
        self.assertTrue(app.unlinkManual(entry))
        app._reload_library(True)
        self.assertIn(entry, app._by_id)
        snapshot = app.journal.backup_data()
        self.assertTrue(snapshot["rejected"])
        snapshot["links"] = [[entry, "bad"]]
        with self.assertRaises(ValueError):
            app.journal.validate_backup(snapshot)
        del snapshot["links"], snapshot["rejected"]
        app.journal.validate_backup(snapshot)

    def test_manual_link_series_keeps_individual_marks(self):
        self.add("Example.2020.S01")
        missing = self.add("Example.2020.S01", "S01E02.mkv")
        app = self.app
        entry = app.saveManualEntry("", "series", "Example 2020", "", True)
        app._reload_library(True)
        self.assertNotIn(entry, app._by_id)
        view, = app._by_id.values()
        self.assertTrue(view["manualWatched"])
        self.assertEqual(view["watchedCount"], 0)
        self.assertEqual(app.latestCard["id"], view["id"])
        self.assertFalse(view["completed"])
        missing.unlink()
        app._reload_library(True)
        app.markProgress(view["id"], "", -1, True)
        self.assertTrue(app._by_id[view["id"]]["availableWatched"])
        self.assertEqual(len(app.journal.backup_data()["progress"]), 1)

    def test_movie_fingerprint_rejects_reused_source_and_preserves_newer_progress(self):
        video = self.add()
        video.write_bytes(b"one movie")
        other = self.root / "Films"
        other.mkdir()
        self.progress(video, 42, 900)
        app = self.app
        self.assertEqual(app.saveLibraryFolders([dict(path=str(p), kind="movie")
                                                 for p in (video.parent, other)]), "")
        moved = video.rename(other / "New.mkv")
        app._reload_library(True)
        self.assertEqual(app._resume_target(str(moved))[0], 42)
        app.journal.mark([dict(path=str(moved))], True)
        video.write_bytes(b"different movie")
        app._reload_library(True)
        self.assertFalse(app._resume_target(str(video))[1]["episode"]["progress"])
        self.assertTrue(app._resume_target(str(moved))[1]["episode"]["progress"]["finished"])

    def test_moving_another_episode_to_vacated_path_ignores_old_mpv_position(self):
        first = self.add()
        second = self.add(name="S01E02.mkv")
        first.write_bytes(b"first")
        second.write_bytes(b"second")
        self.progress(first, 42, 900)
        lib = self.app.library
        lib.build(True)
        moved = first.rename(first.with_name("Renamed.mkv"))
        lib.build(True)
        second.rename(first)
        lib.build(True)
        self.assertEqual(lib.resume_position_for(str(first)), 0)
        self.assertEqual(lib.resume_position_for(str(moved)), 42)
        data = json.loads(self.history.read_text(encoding="utf-8"))
        data["entries"]["b"] = dict(path=str(second), position=17, duration=900, updated=4)
        self.history.write_text(json.dumps(data), encoding="utf-8")
        lib.build(True)
        self.assertEqual(lib.resume_position_for(str(first)), 17)
        self.assertEqual(lib.resume_position_for(str(moved)), 42)

    def test_move_and_reuse_before_one_scan_keeps_original_position(self):
        source = self.add()
        source.write_bytes(b"first")
        self.progress(source, 42, 900)
        original = self.history.read_bytes()
        lib = self.app.library
        lib.build(True)
        moved = source.rename(source.with_name("Moved.mkv"))
        source.write_bytes(b"other")
        for _ in range(2):
            lib.build(True)
            self.assertEqual(lib.resume_position_for(str(source)), 0)
            self.assertEqual(lib.resume_position_for(str(moved)), 42)
        self.assertEqual(self.history.read_bytes(), original)
        self.app.journal.mark([dict(path=str(source))], True)
        self.assertTrue(lib.find_episode_by_path(str(source))["episode"]["progress"]["finished"])
        self.assertEqual(lib.resume_position_for(str(moved)), 42)

    def test_move_to_vacated_path_keeps_earlier_manual_mark(self):
        first = self.add()
        second = self.add(name="S01E02.mkv")
        first.write_bytes(b"first")
        second.write_bytes(b"second")
        self.progress(first, 42, 900)
        lib = self.app.library
        lib.build(True)
        self.app.journal.mark([dict(path=str(second))], True)
        first.rename(first.with_name("Moved.mkv"))
        lib.build(True)
        second.rename(first)
        lib.build(True)
        self.assertTrue(lib.find_episode_by_path(str(first))["episode"]["progress"]["finished"])

    def test_replacing_move_target_disconnects_cached_and_external_progress(self):
        source = self.add()
        source.write_bytes(b"first")
        self.progress(source, 42, 900)
        lib = self.app.library
        lib.build(True)
        moved = source.rename(source.with_name("Moved.mkv"))
        lib.build(True)
        self.assertEqual(lib.resume_position_for(str(moved)), 42)
        stamp = moved.stat().st_mtime_ns + 2_000_000_000
        moved.write_bytes(b"other")
        os.utime(moved, ns=(stamp, stamp))
        lib.expire_scan()
        self.assertEqual(lib.resume_position_for(str(moved)), 0)
        cold = bridge.ControlBridge(str(self.root), str(self.root), logger=logging.getLogger("test"))
        self.addCleanup(cold.shutdown)
        cold.settings["library_roots"] = [str(self.series)]
        self.assertEqual(cold.library.resume_position_for(str(moved)), 0)
        again = moved.rename(moved.with_name("Again.mkv"))
        cold.library.build(True)
        self.assertEqual(cold.library.resume_position_for(str(again)), 0)

    def test_same_size_replacement_with_preserved_mtime_invalidates_fingerprint(self):
        source = self.add()
        source.write_bytes(b"first")
        self.progress(source, 42, 900)
        lib = self.app.library
        lib.build(True)
        moved = source.rename(source.with_name("Moved.mkv"))
        lib.build(True)
        self.assertEqual(lib.resume_position_for(str(moved)), 42)
        stamp = moved.stat().st_mtime_ns
        replacement = moved.with_suffix(".tmp")
        replacement.write_bytes(b"other")
        os.utime(replacement, ns=(stamp, stamp))
        replacement.replace(moved)
        self.assertEqual(moved.stat().st_mtime_ns, stamp)
        lib.build(True)
        self.assertEqual(lib.resume_position_for(str(moved)), 0)

    def test_fingerprint_requires_unique_source_and_target(self):
        original = self.add()
        original.write_bytes(b"same")
        self.progress(original)
        lib = self.app.library
        lib.build(True)
        original.unlink()
        for folder in ("Copy", "Another"):
            self.add(folder).write_bytes(b"same")
        lib.build(True)
        for folder in ("Copy", "Another"):
            path = self.series / folder / original.name
            self.assertEqual(lib.resume_position_for(str(path)), 0)
            path.unlink()
        target = self.add("New")
        target.write_bytes(b"same")
        lib.build(True)
        self.assertEqual(lib.resume_position_for(str(target)), 0)

    def test_fingerprint_overrides_name_guess_across_roots(self):
        original = self.add()
        original.write_bytes(b"first")
        self.progress(original)
        lib = self.app.library
        lib.build(True)
        original.unlink()
        self.series = self.root / "Other"
        different = self.add()
        different.write_bytes(b"other")
        self.app.settings["library_roots"] = [str(self.series)]
        lib.build(True)
        self.assertEqual(lib.resume_position_for(str(different)), 0)

    def test_fingerprint_waits_for_complete_scan_before_moving(self):
        source = self.add()
        source.write_bytes(b"synthetic anime")
        self.progress(source)
        lib = self.app.library
        lib.settings["library_kinds"] = {str(self.series): "anime"}
        lib.build(True)
        target = source.rename(source.with_name("Renamed.mkv"))
        offline = self.root / "Unavailable"
        lib.settings["library_roots"].append(str(offline))
        lib.build(True)
        self.assertEqual(lib.resume_position_for(str(target)), 0)
        offline.mkdir()
        lib.build(True)
        self.assertEqual(lib.resume_position_for(str(target)), 25)

    def test_single_episode_with_same_name_in_another_show_keeps_progress_unresolved(self):
        self.add("Beta")
        self.progress(self.root / "old" / "Alpha" / "S01E01.mkv")
        built = self.app.library.build()
        self.assertEqual(built["progress"]["unresolved"], 1)
        self.assertFalse(built["shows"][0]["has_progress"])

    def test_episode_filename_cannot_override_different_season_folder_on_move(self):
        self.add("Alpha", "S02/S01E01.mkv")
        self.progress(self.root / "old" / "Alpha" / "Season 1" / "S01E01.mkv")
        self.assertEqual(self.app.library.build()["progress"]["unresolved"], 1)

    def test_move_flat_episode_rejects_conflicting_season_folder(self):
        target = self.add(name="S02/S01E01.mkv")
        self.progress(self.root / "Old" / "Alpha" / "S01E01.mkv")
        self.assertEqual(self.app.library.resume_position_for(str(target)), 0)

    def test_move_flat_episode_accepts_matching_season_folder(self):
        target = self.add(name="S02/S02E01.mkv")
        self.progress(self.root / "Old" / "Alpha" / "S02E01.mkv")
        self.assertEqual(self.app.library.resume_position_for(str(target)), 25)

    def test_move_equivalent_season_folders_across_roots_are_ambiguous(self):
        self.add(name="Season 1/01.mkv")
        self.series = self.root / "Other"
        self.app.settings["library_roots"].append(str(self.series))
        self.add(name="S01/01.mkv")
        self.progress(self.root / "Old" / "Alpha" / "Season 1" / "01.mkv")
        built = self.app.library.build()
        self.assertEqual(built["progress"]["unresolved"], 1)
        self.assertFalse(any(show["has_progress"] for show in built["shows"]))

    def test_move_requires_matching_season_even_for_one_candidate(self):
        path = self.add("Alpha", "S02/01.mkv")
        self.progress(self.root / "old" / "Alpha" / "Season 1" / "01.mkv")
        self.assertEqual(self.app.library.build()["progress"]["unresolved"], 1)
        self.progress(self.root / "old" / "Alpha" / "Season 2" / "01.mkv")
        self.assertEqual(self.app.library.resume_position_for(str(path)), 25)

    def test_ambiguous_move(self):
        self.add("Alpha")
        self.add("Beta")
        self.progress(self.root / "missing" / "S01E01.mkv")
        built = self.app.library.build()
        self.assertEqual(built["progress"]["unresolved"], 1)
        self.assertFalse(any(show["has_progress"] for show in built["shows"]))
        self.progress(self.root / "old" / "Beta" / "S01E01.mkv")
        show = self.app.library.continue_items()[0]
        self.assertEqual(show["folder"], "Beta")

    def test_resolution_is_not_an_episode(self):
        info = media.parse_episode_info(r"X:\Folder\Season 3\Title - 07 [1920x1080].mkv")
        self.assertEqual((info["season"], info["episode"]), (3, 7))
        self.assertEqual(media.parse_episode_info("2x11.mkv")["episode"], 11)

    def test_move_prefers_season_over_flat_duplicate(self):
        self.add(name="01.mkv")
        target = self.add(name="S02/01.mkv")
        self.progress(self.root / "Old" / "Alpha" / "Season 2" / "01.mkv")
        show = self.app.library.continue_items()[0]
        self.assertEqual(show["progress"]["active_path"], str(target))

    def test_exact_progress_wins_relocation_ties_in_either_order(self):
        path = self.add()
        direct = dict(path=str(path), updated=5, position=42)
        moved = dict(path=str(self.root / "old" / path.name), updated=5, position=7)
        for pair in ((direct, moved), (moved, direct)):
            self.history.write_text(json.dumps({"entries": dict(enumerate(pair))}), encoding="utf-8")
            self.assertEqual(self.app.library.resume_position_for(str(path)), 42)

    def test_empty_lua_entries_and_null_snapshot(self):
        self.progress(self.add())
        self.app.library.build()
        self.history.write_text("null", encoding="utf-8")
        self.assertEqual(len(self.app.library.continue_items()), 1)
        self.history.write_text('{"entries":[],"legacy_migrated":true}', encoding="utf-8")
        self.assertEqual(media.load_progress_entries(self.app.settings)["source"], "watch_progress")
        self.assertFalse(self.app.library.continue_items())

    def test_legacy_changes_trigger_reload(self):
        self.add()
        self.app._reload_library(True, True)
        legacy = Path(self.app.settings["resume_legacy_state_file"])
        legacy.write_text(json.dumps({"path": str(self.add()), "position": 3}), encoding="utf-8")
        with patch.object(self.app, "_schedule_library_reload") as schedule:
            self.app._tick()
            schedule.assert_called_once()

    def test_nonfinite_config_and_bad_countdown(self):
        opts = self.root / "script-opts"
        opts.mkdir()
        (opts / "resume_last.conf").write_text("max_entries=1e999\nend_threshold_seconds=nan")
        settings = load_settings(self.root, self.root)
        self.assertEqual(settings["max_entries"], 300)
        self.assertEqual(settings["end_threshold_seconds"], 5)
        self.app.settings["intro"].update(countdown_ms="invalid")
        self.app._reload_library(True, True)
        self.app.navigate("status")
        self.assertIn("2 с", self.app.status["intro_skip"]["modeLabel"])

    def test_invalid_intro_ranges_do_not_report_success(self):
        path = Path(self.app.settings["intro_cache_file"])
        path.write_text(json.dumps({"episodes": {"aniskip:1:e2": {"intervals": [
            {"start": 60, "end": 10}, {"start": "NaN", "end": 10}, {"end": 15},
            {"start": -1, "end": 1}, {"start": 1, "end": 1}]}}}))
        item = vm.build_intro_entries(media.read_intro_skip_cache(str(path)))[0]
        self.assertFalse(item["found"])

    def test_category_headers_and_pause(self):
        self.add()
        anime = self.root / "Anime"
        self.app.settings["library_roots"].append(str(anime))
        (anime / "Beta").mkdir(parents=True)
        for i in range(2):
            (anime / "Beta" / f"E{i+1}.mkv").touch()
        self.app._reload_library(True, True)
        self.app.navigate("series")
        self.assertIn("1 серия", self.app.headerSubtitle)
        self.app.navigate("anime")
        self.assertIn("2 серии", self.app.headerSubtitle)
        raw = dict(self.app.player_manager.state(), running=True, idle=False, path="clip.mkv")
        self.app.player_manager.state = lambda: dict(raw)
        self.app._sync_player()
        self.app.navigate("status")
        raw.update(paused=True)
        self.app._sync_player()
        self.assertIn("пауз", self.app.status["player"]["label"])

    def test_partial_percent_does_not_round_to_finished(self):
        self.progress(self.add(), 3593, 3600)
        self.app._reload_library(True, True)
        self.assertEqual(self.app.latestCard["progress"]["percentBar"], 99)
        self.app.openShow(self.app.latestCard["id"])
        self.assertEqual(self.app.selectedEpisode(0, 0)["stateLabel"], "99%")

    def test_long_episode_numbers_and_prefix(self):
        for name, number in [("S02E1001.mkv", 1001), ("E07.mkv", 7), ("EP023.mkv", 23),
                             ("2x1001.mkv", 1001), ("Example - 07 [720].mkv", 7),
                             ("Example [720] - 1001 [hd].mkv", 1001), ("E" + "9"*40 + ".mkv", None)]:
            with self.subTest(name=name):
                self.assertEqual(media.parse_episode_info(name)["episode"], number)

    def test_extra_markers_only_match_separate_words(self):
        names = ["Advanced S01E01.mkv", "Previewing S01E02.mkv"]
        for name in names + ["Example_NCED01.mkv", "[NCOP].mkv", "clean-opening.mp4", "PV2.mkv"]:
            self.add(name=name)
        episodes = self.app.library.build()["shows"][0]["episodes"]
        self.assertEqual([ep["filename"] for ep in episodes], names)

    def test_zero_completion_threshold(self):
        self.app.settings["end_threshold_seconds"] = 0.0
        path = self.add()
        self.progress(path, 98)
        self.app._reload_library(True, True)
        self.assertEqual(self.app.latestCard["progress"]["resumeKind"], "continue")
        self.assertEqual(self.app._resume_target(str(path))[0], 98)
        self.progress(path, 100)
        self.assertTrue(self.app.library.continue_items()[0]["progress"]["finished"])

    def test_directory_refresh_detects_changes(self):
        original = self.add()
        lib = self.app.library
        first = lib.build()["shows"][0]
        lib._raw_time = 0
        self.assertIs(lib.build()["shows"][0], first)
        other = self.add(name="S01E02.mkv")
        lib._raw_time = 0
        self.assertEqual(lib.build()["episode_count"], 2)
        original.unlink()
        moved = other.rename(other.with_name("S02E03.mkv"))
        lib._raw_time = 0
        self.app._reload_library()
        self.assertEqual(self.app.libraryCard(0)["episodeCount"], 3)
        self.assertEqual(lib.build()["episode_count"], 1)
        self.assertEqual(self.app._resume_target(str(other)), (0.0, None))
        self.assertEqual(self.app._resume_target(str(moved))[1]["episode"]["season"], 2)
        moved.unlink()
        lib._raw_time = 0
        self.app.openShow(first["id"])
        self.app._reload_library()
        self.assertTrue(self.app.selectedShow["missing"])
        self.assertFalse(self.app.selectedShow["primaryPath"])

    def test_same_size_replacement_drops_old_index(self):
        original = self.add()
        self.add("Beta")
        self.app._reload_library(True, True)
        original.unlink()
        self.add("Gamma")
        self.app.library._raw_time = 0
        self.app._reload_library()
        self.assertEqual(self.app.librarySize, 3)
        self.assertEqual(self.app._resume_target(str(original)), (0.0, None))

    def test_unknown_duration(self):
        self.progress(self.add(), 120, 0)
        self.app._reload_library(True, True)
        self.assertEqual(self.app.latestCard["progress"]["caption"], "2:00")
        self.assertEqual(self.app.latestCard["progress"]["resumePosition"], 120)

    def test_update_metadata_for_one_show(self):
        self.add()
        self.add("Beta")
        self.app._reload_library(True, True)
        self.app.enable_async_scans()
        old = self.app._library_views[1]
        self.app.tmdb._fetch_metadata = lambda *args: {"title": "Changed"}
        self.app.tmdb.ensure_show({"folder": "Alpha"})
        self.app._tick()
        self.assertIs(self.app._library_views[0], old)
        self.assertEqual(self.app.libraryCard(1)["displayTitle"], "Changed")
        self.app.tmdb.clear_cache()
        self.app._tick()
        self.assertEqual(self.app.libraryCard(0)["displayTitle"], "Alpha")

    def test_bad_progress(self):
        self.progress(self.add(), "NaN", "Infinity")
        self.app._reload_library(True, True)
        self.assertFalse(self.app.libraryError)
        self.assertEqual(self.app.latestCard["progress"]["duration"], 0)

    def test_interrupted_write(self):
        self.progress(self.add())
        self.app._reload_library(True, True)
        self.history.write_text('{"entries":', encoding="utf-8")
        self.app._reload_library()
        self.assertEqual(self.app.counts["continue"], 1)
        self.history.write_text('{"entries":{}}', encoding="utf-8")
        self.app._reload_library()
        self.assertEqual(self.app.counts["continue"], 0)

    def test_malformed_intro_cache(self):
        path = Path(self.app.settings["intro_cache_file"])
        path.write_text(json.dumps({"updated": "bad", "episodes": {
            "aniskip:8:e1": {"intervals": [{"start": "NaN", "end": 45}]}
        }}), encoding="utf-8")
        items = vm.build_intro_entries(media.read_intro_skip_cache(str(path)))
        self.assertEqual(len(items), 1)

    def test_malformed_metadata(self):
        self.add()
        self.app.tmdb._meta["shows"]["alpha"] = {"year": "?", "genres": 123}
        self.app._reload_library(True, True)
        self.assertEqual(self.app.libraryCard(0)["displayTitle"], "Alpha")

    def test_failed_cache_clear(self):
        path = Path(self.app.settings["intro_cache_file"])
        path.touch()
        with self.assertLogs("test", level="ERROR"), patch("media.os.remove", side_effect=PermissionError()):
            self.app.clearCache("intro_skip")
        self.assertEqual(self.messages, ["error"])
        self.assertFalse(self.app.cacheBusy)
        self.app.clearCache("intro_skip")
        self.assertEqual(self.messages[-1], "success")
        self.assertFalse(path.exists())

    def test_position_update_reuses_other_episodes_and_limits_notifications(self):
        app = self.app
        first = self.add()
        second = self.add(name="S01E02.mkv")
        self.add("Beta")
        self.progress(first, 20)
        app._reload_library(True, True)
        key = app.latestCard["id"]
        app.openShow(key)
        self.assertNotIn("seasons", app._by_id[key])
        previous = app.selectedShow["seasons"][0]["episodes"]
        notifications = []
        app.calendarChanged.connect(lambda: notifications.append("calendar"))
        app.selectedShowChanged.connect(lambda: notifications.append("detail"))
        self.progress(first, 40)
        with patch.object(vm, "build_episode_view", wraps=vm.build_episode_view) as build:
            app._reload_library()
            self.assertEqual(build.call_count, 1)
        current = app.selectedShow["seasons"][0]["episodes"]
        self.assertIs(current[1], previous[1])
        self.assertNotEqual(current[0]["progressText"], previous[0]["progressText"])
        self.assertEqual(notifications, ["detail"])
        app.openShow(app.libraryCard(1)["id"])
        notifications.clear()
        self.progress(second, 40)
        app._reload_library()
        self.assertEqual(notifications, ["calendar"])
        self.progress(second, 100)
        app._reload_library()
        self.assertEqual(notifications, ["calendar", "calendar"])
        app.openShow(key)
        self.assertTrue(app.selectedShow["seasons"][0]["episodes"][1]["finished"])

    def test_incremental_folder_change_drops_stale_path_and_preserves_other_title(self):
        old = self.add()
        self.add("Beta")
        app = self.app
        app._reload_library(True, True)
        other = app._library_views[1]
        renamed = old.rename(old.with_name("Renamed S01E01.mkv"))
        app.library.expire_scan()
        app._reload_library()
        self.assertIs(app._library_views[1], other)
        self.assertIn(media.normalize_key(renamed), app._episode_index)
        self.assertNotIn(media.normalize_key(old), app._episode_index)
        app._reload_library(True)
        self.assertIsNot(app._library_views[1], other)

    def test_progress_refresh_is_incremental(self):
        path = self.add()
        self.add("Beta")
        self.progress(path)
        self.app._reload_library(True, True)
        old = self.app._library_views[1]
        self.progress(path, 45)
        self.app._reload_library()
        self.assertEqual(self.app.latestCard["progress"]["position"], 45)
        self.assertIs(old, self.app._library_views[1])
        self.add("Beta", "S02E01.mkv")
        self.app._reload_library(True)
        self.assertEqual(self.app.libraryCard(1)["episodeCount"], 2)

    def test_index_preserves_order_filters_and_reloads_titles(self):
        from library_model import LibraryIndex, card_at
        catalog = LibraryIndex()

        def card(key, title, kind, added):
            return dict(id=key, displayTitle=title, originalTitle="Original " + key,
                        folder="Folder " + key, kind=kind, kindLabel=kind, added=added, seasons=[1])

        cards = [card("a", "Zulu", "series", 5), card("b", "Alpha", "movie", 1),
                 card("c", "alpha", "anime", 2)]
        self.assertEqual(catalog.select(cards, "library", "  "), [cards[1], cards[2], cards[0]])
        self.assertEqual(catalog.select(cards, "movie", "alPHa   ORIGINAL"), [cards[1]])
        self.assertEqual(catalog.select(cards, "series", "folder zUL"), [cards[0]])
        self.assertEqual(catalog.select(cards, "library", "anime"), [cards[2]])
        updated = [dict(cards[0], displayTitle="Aardvark"), *cards[1:]]
        self.assertEqual(catalog.select(updated, "library", "zulu"), [])
        self.assertEqual(catalog.select(updated, "library", "AARD"), [updated[0]])
        self.assertNotIn("seasons", card_at(updated, 0))
        self.assertEqual(updated[0]["seasons"], [1])
        self.assertEqual(card_at(updated, -1), {})

    def test_card_model_notifies_only_overlapping_changed_positions(self):
        from library_model import LibraryRows
        model = LibraryRows(self.app)
        events = []
        model.dataChanged.connect(lambda first, last, roles: events.append((first.row(), last.row())))
        a, b, c = [{"id": name, "seasons": [1]} for name in "abc"]
        model.update_rows([a, b, c])
        model.update_rows([a, b, c])
        self.assertEqual(events, [])
        model.update_rows([b, a])
        self.assertEqual(events, [(0, 1)])
        self.assertEqual(model.rowCount(), 2)
        self.assertEqual(model.data(model.index(0), model.CardRole), {"id": "b", "secondaryText": ""})
        model.update_rows([c, a, b])
        self.assertEqual(events[-1], (0, 0))

    def test_metadata_aggregate_matches_poster_text_and_only_notifies_on_change(self):
        from library_model import LibraryRows, poster_secondary_text
        model = LibraryRows(self.app)
        events = []
        model.metadataChanged.connect(lambda: events.append(model.hasMetadata))
        manual = {"manual": True, "manualStatus": "Просмотрено", "hasYear": True}
        english = dict(manual, manualStatus="Unwatched")
        title = {"hasYear": True, "yearText": "2026"}
        watch = dict(title, progress={"cardStatus": "Watched"})
        status = dict(title, progress={"cardStatus": "In progress"})
        self.assertEqual(poster_secondary_text(manual), "")
        self.assertEqual(poster_secondary_text(english), "")
        self.assertEqual(poster_secondary_text(watch), "2026")
        self.assertEqual(poster_secondary_text(status), "In progress")
        self.assertEqual(poster_secondary_text(dict(manual, manualStatus="Custom status")), "Custom status")
        self.assertEqual(poster_secondary_text({"episodeCountText": "12 episodes"}), "12 episodes")
        self.assertEqual(poster_secondary_text({"progress": {"cardStatus": ""}, **title}), "")
        model.update_rows([manual, english])
        self.assertEqual(events, [])
        model.update_rows([english, manual, title])
        self.assertEqual(events, [True])
        self.assertEqual(model.data(model.index(2), model.CardRole)["secondaryText"], "2026")
        model.update_rows([title, watch, status, manual])
        self.assertEqual(events, [True])
        model.update_rows([manual, english])
        self.assertEqual(events, [True, False])
        model.update_rows([manual])
        self.assertEqual(events, [True, False])
        model.update_rows([status])
        self.assertEqual(events, [True, False, True])
        model.update_rows([])
        self.assertEqual(events, [True, False, True, False])

    def test_recent_does_not_change_default_library_order(self):
        app = self.app
        app._all_views = [
            dict(id="1", displayTitle="Beta", added=9, kind="series", kindLabel="Series"),
            dict(id="2", displayTitle="Alpha", added=7, kind="series", kindLabel="Series"),
            dict(id="3", displayTitle="Gamma", added=7, kind="series", kindLabel="Series"),
        ]
        for page, order in (("library", "213"), ("recent", "123"), ("library", "213")):
            app._page = page
            app._recompute_library_views()
            self.assertEqual("".join(app.libraryCard(i)["id"] for i in range(3)), order)

    def test_navigation_selection_and_search(self):
        self.add()
        self.app._reload_library(True, True)
        self.app.setSearch("alp")
        self.app.openShow(self.app.libraryCard(0)["id"])
        self.assertEqual(self.app.navSection, "library")
        self.app.goBack()
        self.assertEqual(self.app.search, "alp")
        self.app.openShow(self.app.libraryCard(0)["id"])
        self.app.navigate("status")
        self.assertEqual(self.app.selectedShow, {})

    def test_status_tracks_idle_transition(self):
        self.add()
        self.app._reload_library(True, True)
        raw = self.app.player_manager.state()
        raw.update(running=True, connected=True)
        self.app.player_manager.state = lambda: dict(raw)
        self.app._sync_player()
        self.app.navigate("status")
        raw.update(idle=False, path="file.mkv")
        self.app._sync_player()
        self.assertFalse(self.app.status["player"]["idle"])

    def test_no_false_success_after_failed_rescan(self):
        with self.assertLogs("test", level="ERROR"), patch.object(self.app.library, "build", side_effect=OSError("test")):
            self.app.rescan()
        self.assertEqual(self.messages, ["error"])
        self.assertFalse(self.app.rescanBusy)

    @patch("storage_delete.recycle")
    def test_deletion_rechecks_async_scan_and_consumes_token(self, recycle):
        app = self.app
        self.add()
        app._reload_library(True, True)
        app.navigate("storage")
        key = app.libraryCard(0)["id"]
        token = app.prepareDeletion(key)["token"]
        app._scan_active = True
        try:
            app.confirmDeletion(token)
            recycle.assert_not_called()
            self.assertEqual(app.prepareDeletion(key), {})
        finally:
            app._scan_active = False
        app.confirmDeletion(token)
        recycle.assert_not_called()

    @patch("storage_delete.recycle")
    def test_deletion_rejects_changed_list_and_directory_replacement(self, recycle):
        app = self.app
        first = self.add()
        app._reload_library(True, True)
        app.navigate("storage")
        key = app.libraryCard(0)["id"]
        token = app.prepareDeletion(key)["token"]
        self.add(name="S01E02.mkv")
        app._reload_library(True, True)
        app.confirmDeletion(token)
        recycle.assert_not_called()
        token = app.prepareDeletion(key)["token"]
        first.rename(first.with_suffix(".saved"))
        first.mkdir()
        app.confirmDeletion(token)
        recycle.assert_not_called()

    @patch("storage_delete.recycle")
    def test_deletion_rechecks_playback_between_files(self, recycle):
        app = self.app
        self.add()
        self.add(name="S01E02.mkv")
        app._reload_library(True, True)
        app.navigate("storage")
        key = app.libraryCard(0)["id"]
        plan = app.prepareDeletion(key)
        first, second = plan["files"]
        state = app.player_manager.state()
        recycle.side_effect = lambda path: state.update(running=True, idle=False, path=second)
        with patch.object(app.player_manager, "state", return_value=state):
            app.confirmDeletion(plan["token"])
            app.confirmDeletion(plan["token"])
        recycle.assert_called_once_with(Path(first))
        self.assertEqual(self.messages[-1], "error")

    def test_missing_movie_redirect_cannot_confirm_absence(self):
        import stat
        import storage_delete
        from types import SimpleNamespace
        folder = self.series / "Films"
        folder.mkdir(parents=True)
        original = Path.lstat

        def redirected(path):
            if path == folder:
                return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
            return original(path)

        with patch.object(Path, "lstat", redirected):
            self.assertFalse(storage_delete.confirm_missing_movies([(self.series, folder / "Missing.mkv")]))

    def test_movie_deletion_needs_durable_record(self):
        app = self.app
        video = self.add("Film", "Example.mkv").resolve()
        app.saveLibraryFolders([dict(path=str(video.parent), kind="movie")])
        app.navigate("storage")
        key = media.show_id_for(video)
        token = app.prepareDeletion(key)["token"]
        with patch.object(app.journal, "retain_movie", side_effect=sqlite3.OperationalError("locked")):
            app.confirmDeletion(token)
        self.assertTrue(video.is_file())
        self.assertEqual(self.messages[-1], "error")
        self.assertFalse(app.journal.retained_movies())
        token = app.prepareDeletion(key)["token"]
        with patch("storage_delete.recycle", side_effect=PermissionError("busy")):
            app.confirmDeletion(token)
        self.assertTrue(video.is_file())
        self.assertFalse(app.journal.retained_movies())

    @patch("storage_delete.recycle", new=Path.unlink)
    def test_retained_movie_survives_restart_and_restores_at_same_path(self):
        app = self.app
        video = self.add("Film", "Example.mkv").resolve()
        self.progress(video, position=100)
        app.saveLibraryFolders([dict(path=str(video.parent), kind="movie")])
        key = media.show_id_for(video)
        with app.journal.db() as db:
            db.execute("""INSERT INTO sessions(path, series, title, label, started, seconds, day, finished)
                          VALUES (?, ?, 'Example', 'Movie', 1714923000, 100, '2024-05-05', 1)""",
                       (str(video), key))
        app.navigate("storage")
        token = app.prepareDeletion(key)["token"]
        with patch.object(app, "_start_play") as start:
            app.confirmDeletion(token)
            app._reload_library(True, True)
            self.assertFalse(video.exists())
            self.assertFalse(app.prepareDeletion(key))
            self.assertEqual(app._by_id[key]["displayTitle"], "Example")
            self.assertEqual(app.librarySize, 1)
            self.assertTrue(app.libraryCard(0)["missing"])
            self.assertEqual(app.libraryCard(0)["watchedCount"], 1)
            app.playShow(key)
            app.playEpisode(str(video), key, True)
            start.assert_not_called()
            video.touch()
            app._reload_library(True)
            self.assertFalse(app.libraryCard(0)["missing"])
            self.assertEqual(app.storage["rows"][0]["key"], key)
            app.playShow(key)
            start.assert_called_once()

    @patch("storage_delete.recycle", new=Path.unlink)
    def test_missing_movie_batch_requires_access_and_rechecks_root(self):
        app = self.app
        first = self.add("Films", "One.mkv")
        second = self.add("Films/Extra", "Two.mkv")
        folder = first.parent
        app.saveLibraryFolders([dict(path=str(folder), kind="movie")])
        keys = [media.show_id_for(path) for path in (first, second)]
        app.navigate("storage")
        for key in keys:
            app.confirmDeletion(app.prepareDeletion(key)["token"])
        self.assertEqual(len(app.missingMovies()), 2)
        with patch.object(Path, "lstat", side_effect=PermissionError("access denied")):
            app.removeMissingMovies(keys, True)
        self.assertEqual(self.messages[-1], "error")
        self.assertEqual(len(app.journal.retained_movies()), 2)
        scan = os.scandir

        def denied(path):
            if Path(path) == second.parent:
                raise PermissionError("access denied")
            return scan(path)

        with patch("storage_delete.os.scandir", side_effect=denied):
            app.removeMissingMovies(keys, True)
        self.assertEqual(self.messages[-1], "error")
        self.assertEqual(len(app.journal.retained_movies()), 2)
        app._reload_library(True)
        folder.rename(self.root / "unplugged")
        app.removeMissingMovies(keys, True)
        self.assertEqual(self.messages[-1], "error")
        self.assertEqual(len(app.journal.retained_movies()), 2)
        self.assertFalse(app.scanActive)

    @patch("storage_delete.recycle", new=Path.unlink)
    def test_removal_keeps_history_by_default_and_rejects_restored_movies(self):
        app = self.app
        video = self.add("Film", "Example.mkv").resolve()
        self.progress(video, position=100)
        app.saveLibraryFolders([dict(path=str(video.parent), kind="movie")])
        key = media.show_id_for(video)
        app.editCollection("create", "", "Samples")
        app.editCollection("toggle", "Samples", key)
        event = dict(id="sample", path=str(video), at=1714923000, started=1714923000,
                     days={"2024-05-05": 100}, finished=True)
        with app.journal.db() as db:
            app.journal._apply_ledger_events(db, [event], app._resolve_watch_time, True, True)
        app.navigate("storage")
        app.confirmDeletion(app.prepareDeletion(key)["token"])
        video.touch()
        app.removeMissingMovies([key], True)
        self.assertEqual(self.messages[-1], "error")
        self.assertTrue(video.is_file())
        self.assertFalse(app._by_id[key]["missing"])
        self.assertTrue(app.history["rows"])
        app.confirmDeletion(app.prepareDeletion(key)["token"])
        app.removeMissingMovies([key], False)
        self.assertEqual(app.counts["all"], 0)
        self.assertFalse(app.history["rows"][0]["available"])
        self.assertEqual(app.collections["Samples"], [])
        video.touch()
        app._reload_library(True)
        self.assertEqual(app._by_id[key]["watchedCount"], 1)
        app.confirmDeletion(app.prepareDeletion(key)["token"])
        app.removeMissingMovies([key], True)
        video.touch()
        app._reload_library(True)
        with app.journal.db() as db:
            app.journal._apply_ledger_events(db, [event], app._resolve_watch_time, True, True)
        self.assertEqual(app.history["rows"], [])
        self.assertFalse(app._by_id[key]["hasProgress"])
