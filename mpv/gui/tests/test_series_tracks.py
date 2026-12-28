"""Regression tests for semantic series/anime track memory."""
import logging
import tempfile
import unittest
from unittest.mock import Mock, patch

from bridge import ControlBridge
from media import normalize_key
from player import MpvIpc, PlayerError, PlayerManager, default_state
import series_tracks


def track(kind, id, lang="", title="", codec="aac", **flags):
    return {"type": kind, "id": id, "lang": lang, "title": title, "codec": codec, **flags}


JP = track("audio", 7, "jpn", "Original")
RU = track("audio", 2, "rus", "Russian", default=True)
EN = track("audio", 1, "eng", "English")
FULL = track("sub", 4, "rus", "Full", "ass")
SIGNS = track("sub", 8, "ru", "Signs", "ass", forced=True)


def preference(track):
    return series_tracks.preference_for([track], track["type"], track["id"])


class SemanticTracks(unittest.TestCase):
    def test_title_language_alias_codec_and_reordered_ids(self):
        old = preference(JP)
        now = dict(JP, id=1, lang="JA-jp", title=" ORIGINAL ", codec="opus")
        self.assertEqual(series_tracks.resolve([now, EN], "audio", old), 1)
        self.assertIsNone(series_tracks.resolve([dict(now, title="Other dub")], "audio", old))
        self.assertIsNone(series_tracks.resolve([dict(now, lang="ru")], "audio", old))

    def test_no_guess_for_equal_descriptors_or_unnamed_language_duplicates(self):
        two = [dict(JP, id=1), dict(JP, id=7)]
        self.assertIsNone(series_tracks.resolve(two, "audio", preference(JP)))
        blank = dict(JP, title="")
        self.assertEqual(series_tracks.resolve([dict(blank, id=1)], "audio", preference(blank)), 1)
        self.assertIsNone(series_tracks.resolve([dict(blank, id=1), dict(blank, id=2)], "audio", preference(blank)))

    def test_forced_external_and_commentary_are_distinct(self):
        old = preference(FULL)
        for flag in ("forced", "external", "hearing-impaired", "commentary"):
            with self.subTest(flag=flag):
                self.assertIsNone(series_tracks.resolve([dict(FULL, **{flag: True})], "sub", old))
        self.assertEqual(series_tracks.choices([SIGNS, RU], {"sub": old}, RU["id"]), {"sub": "no"})

    def test_missing_audio_prefers_russian_then_mpvs_auto(self):
        saved = {"audio": preference(JP), "sub": preference(FULL)}
        ru_comment = dict(RU, id=3, commentary=True)
        self.assertEqual(series_tracks.choices([ru_comment, RU, SIGNS], saved, 3), {"audio": 2, "sub": "no"})
        self.assertEqual(series_tracks.choices([EN, SIGNS], saved, 1), {"audio": "auto", "sub": "no"})
        self.assertEqual(series_tracks.choices([EN, RU, FULL], {}, 1), {})
        self.assertEqual(series_tracks.choices([FULL], {"sub": {"id": "no"}}, 1), {"sub": "no"})

    def test_legacy_and_malformed_preferences(self):
        old = {"audio": {"id": 7, "key": ["JPN", "Original", "aac", False, False]},
               "sub": {"id": "no"}, "visibility": False}
        self.assertEqual(series_tracks.resolve([dict(JP, id=1)], "audio", old["audio"]), 1)
        self.assertEqual(series_tracks.clean({"sub": {"id": 1, "key": []},
                                             "audio": {"id": True}, "visibility": "false"}), {})
        self.assertEqual(old["audio"]["key"][0], "JPN")


class SeriesBridge(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = ControlBridge(tmp.name, tmp.name, logger=logging.getLogger("test-series-tracks"))
        self.addCleanup(self.app.shutdown)
        self.hit = {"show": {"id": "synthetic-series", "kind": "anime"}}
        self.first, self.second = "first.mkv", "second.mkv"
        self.key = "tracks/" + self.hit["show"]["id"]
        self.app._episode_index = {normalize_key(p): self.hit for p in (self.first, self.second)}
        self.app._command = Mock()

    def raw(self, path, tracks, aid, sid, token="mpv:1"):
        return dict(default_state(), connected=True, running=True, idle=False, tracks_ready=True,
                    file_token=token, path=path, pid=1, tracks=tracks, aid=aid, sid=sid, sub_visibility=True)

    def observe(self, raw):
        self.app._player_raw = raw
        self.app._observe_series_tracks(raw, self.hit, normalize_key(raw["path"]))

    def test_fallback_never_erases_preference_and_late_catalog_can_restore(self):
        saved = {"audio": preference(JP), "sub": preference(FULL)}
        self.app._save(self.key, saved)
        raw = self.raw(self.first, [EN, RU, SIGNS], EN["id"], SIGNS["id"])
        self.observe(raw)
        self.assertEqual(self.app._command.call_args.args[0], "series_restore_tracks")
        fallback = dict(raw, aid=RU["id"], sid=False)
        self.observe(fallback)
        self.observe(fallback)
        self.assertEqual(self.app.journal.options[self.key], saved)
        new = dict(fallback, tracks=[EN, RU, SIGNS, dict(JP, id=9), dict(FULL, id=2)])
        self.observe(new)
        self.assertEqual(self.app._command.call_count, 2)
        restored = dict(new, aid=9, sid=2)
        self.observe(restored)
        self.observe(restored)
        self.assertEqual(self.app.journal.options[self.key], saved)

    def test_stable_external_switch_learns_but_not_catalog_change(self):
        self.app._save(self.key, {"audio": preference(JP)})
        raw = self.raw(self.first, [RU, JP, FULL], JP["id"], FULL["id"])
        self.observe(raw)
        self.observe(raw)
        self.app._command.reset_mock()
        self.observe(dict(raw, aid=RU["id"]))
        self.assertEqual(self.app.journal.options[self.key]["audio"], preference(RU))
        # Demuxer changes metadata/IDs on the same path; automatic choice not learned.
        changed_catalog = dict(raw, tracks=[JP, FULL], aid=JP["id"])
        self.observe(changed_catalog)
        self.assertEqual(self.app.journal.options[self.key]["audio"], preference(RU))

    def test_confirmed_ui_click_including_same_selected_track_and_no_subs(self):
        raw = self.raw(self.first, [RU, JP, FULL], JP["id"], FULL["id"])
        self.app._player_raw = raw
        self.app.selectAudio(JP["id"])
        _, params = self.app._command.call_args.args
        self.assertNotIn(self.key, self.app.journal.options)
        for wrong in (dict(raw, path=self.second), dict(raw, file_token="other"),
                      dict(raw, aid=RU["id"]), dict(raw, tracks_ready=False)):
            self.app._save_confirmed_series_track(self.first, params, wrong)
            self.assertNotIn(self.key, self.app.journal.options)
        self.app._save_confirmed_series_track(self.first, params, raw)
        self.assertEqual(self.app.journal.options[self.key]["audio"], preference(JP))
        self.app.selectSubtitle("no")
        _, params = self.app._command.call_args.args
        self.app._save_confirmed_series_track(self.first, params, dict(raw, sid=False))
        self.assertEqual(self.app.journal.options[self.key]["sub"], {"id": "no"})
        self.app.forgetTracks(self.hit["show"]["id"])
        self.app._save_confirmed_series_track(self.first, params, dict(raw, sid=False))
        self.assertEqual(self.app.journal.options[self.key], {})

    def test_new_generation_same_path_restores_and_no_preference_does_nothing(self):
        raw = self.raw(self.first, [RU, JP], JP["id"], "no")
        self.observe(raw)
        self.app._command.assert_not_called()
        self.app._save(self.key, {"audio": preference(JP)})
        self.observe(dict(raw, tracks_ready=False))
        self.app._command.assert_not_called()
        self.observe(dict(raw, file_token="mpv:2", aid=RU["id"]))
        self.assertEqual(self.app._command.call_args.args[0], "series_restore_tracks")

    def test_backup_read_without_migration_and_movie_selection_unchanged(self):
        pref = {"audio": {"id": 7, "key": ["jpn", "original", "aac", False, False]}, "sub": {"id": "no"}}
        self.app._save(self.key, pref)
        self.assertEqual(self.app.journal.backup_data()["options"][self.key], pref)
        self.hit["show"]["kind"] = "movie"
        self.app._player_raw = self.raw(self.first, [RU, JP, FULL], RU["id"], FULL["id"])
        self.app.selectAudio(7)
        self.app._command.assert_called_with("audio", {"id": 7})


class SeriesIPC(unittest.TestCase):
    def test_file_loaded_generation_is_independent_of_path(self):
        ipc = MpvIpc("isolated")
        initial = ipc.file_state()
        ipc._consume(b"", b'{"event":"start-file"}\n')
        token, loaded = ipc.file_state()
        self.assertNotEqual(token, initial[0])
        self.assertFalse(loaded)
        ipc._consume(b"", b'{"event":"file-loaded"}\n')
        self.assertEqual(ipc.file_state(), (token, True))
        ipc._consume(b"", b'{"event":"end-file"}\n{"event":"start-file"}\n')
        self.assertNotEqual(ipc.file_state()[0], token)

    def test_worker_resolves_live_catalog_and_validates_disabled_subtitles(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = PlayerManager({"control_dir": tmp})
            props = {"path": "clip.mkv", "track-list": [EN, RU], "aid": 1, "sid": 8, "sub-visibility": True}
            ipc = Mock()
            ipc.get_properties.side_effect = lambda keys: {k: props.get(k) for k in keys}
            ipc.get_property.side_effect = lambda k: props[k]
            def command(cmd):
                name = cmd[1].removeprefix("file-local-options/")
                props[name] = False if cmd[2] == "no" else cmd[2]
            ipc.command.side_effect = command
            params = {"_expected_path": "clip.mkv", "preferences": {"audio": preference(JP), "sub": preference(FULL)}}
            manager._dispatch(ipc, "series_restore_tracks", params)
            self.assertEqual(props["aid"], RU["id"])
            self.assertIs(props["sid"], False)
            ipc.command.assert_any_call(["set_property", "file-local-options/aid", 2])
            ipc.command.assert_any_call(["set_property", "file-local-options/sid", "no"])
            ipc.command.reset_mock()
            # Recycled numeric ID now points to a different stream.
            with self.assertRaises(PlayerError):
                manager._dispatch(ipc, "series_track", {"_expected_path": "clip.mkv", "kind": "audio",
                                  "id": 2, "preference": preference(dict(JP, id=2))})
            ipc.command.assert_not_called()
