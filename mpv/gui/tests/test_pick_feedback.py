"""Explicit skips and permanent rejections use stable typed identities."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest

import backup
import picks
import pick_feedback as feedback
from journal import Journal
from test_picks import view, remote


def request(number, rows, *, external=False, kind="series", hidden=(), skips=None):
    return picks.Request(number, external, kind, "ru-RU", True, rows, {}, (),
                         tuple(hidden), frozenset(), 1, skipped=skips or {})


class RecommendationFeedbackTests(unittest.TestCase):
    def test_skip_rotation_replay_expiry_and_provider_type(self):
        rows = [view("skipped", tmdbId=33), view("alternate"),
                view("same-number", tmdbId=33, tmdbType="movie"),
                view("blocked", tmdbId=34)]
        skipped = feedback.record_skips({}, {"tmdb:tv:33"})
        hidden = ["https://www.themoviedb.org/tv/34"]
        engine = picks.Engine(SimpleNamespace(cache_epoch=0), lambda *_: None)
        req = request(1, rows, hidden=hidden, skips=skipped)
        engine.latest = 1
        cards, error, nxt = engine._build(req)
        self.assertFalse(error)
        self.assertCountEqual([c["key"] for c in cards], ["alternate", "same-number"])
        self.assertTrue(nxt)
        engine.accepted(req, cards)
        req = replace(req, number=2)
        engine.latest = 2
        cards, _, nxt = engine._build(req)
        self.assertEqual([c["key"] for c in cards], ["skipped"])
        self.assertFalse(nxt)
        engine.restart(False, "series")
        self.assertCountEqual([c["key"] for c in engine._build(req)[0]], ["alternate", "same-number"])
        # A fresh process has the same feedback without its runtime session.
        other = picks.Engine(SimpleNamespace(cache_epoch=0), lambda *_: None)
        other.latest = 2
        self.assertCountEqual([c["key"] for c in other._build(req)[0]], ["alternate", "same-number"])
        now = time.time()
        expired = feedback.record_skips({}, {"tmdb:tv:33"}, now - feedback.SKIP_TTL - 1)
        self.assertCountEqual([c["key"] for c in other._build(replace(req, skipped=expired))[0]],
                              ["skipped", "alternate", "same-number"])

    def test_alias_learning_preserves_original_timestamp_and_dislike_across_restarts(self):
        now = time.time() - 3600
        skipped = feedback.record_skips({}, {"original"}, now)
        rows = [
            view("provider-copy", tmdbId=31),
            view("linked", tmdbId=31, linkedId="manual:stable"),
            view("original", linkedId="manual:stable"),
            view("dismissed", tmdbId=32, linkedId="manual:blocked"),
            dict(view("same-name", tmdbId=33), displayTitle="dismissed"),
        ]
        engine = picks.Engine(SimpleNamespace(cache_epoch=0), lambda *_: None)
        req = request(1, rows, hidden=["dismissed"], skips=skipped)
        engine.latest = 1
        cards, _, _ = engine._build(req)
        self.assertEqual([c["key"] for c in cards], ["same-name"])
        hidden, learned = engine.learned_feedback(req)
        self.assertIn("tmdb:tv:32", hidden)
        self.assertIn("manual:blocked", hidden)
        self.assertEqual(learned[feedback.fingerprint("tmdb:tv:31")], now)
        self.assertEqual(learned[feedback.fingerprint("manual:stable")], now)
        other = picks.Engine(SimpleNamespace(cache_epoch=0, discover_picks=lambda *a, **k: (
            [remote(31), remote(32), remote(33)], 0)), lambda *_: None)
        req = request(2, [], external=True, kind="anime", hidden=hidden, skips=learned)
        other.latest = 2
        cards, _, nxt = other._build(req)
        self.assertEqual([c["identity"] for c in cards], ["tmdb:tv:33"])
        self.assertTrue(nxt)
        other.accepted(req, cards)
        cards, _, nxt = other._build(req)
        self.assertEqual([c["identity"] for c in cards], ["tmdb:tv:31"])
        self.assertFalse(nxt)

    def test_legacy_hiding_manual_key_survives_replay_and_deletion(self):
        with TemporaryDirectory() as d:
            journal = Journal(Path(d))
            original = "manual:pick-tv-51"
            journal.ensure_catalog_entry(original, "series", "Synthetic", watched=False)
            hidden = [original, "https://www.themoviedb.org/tv/52"]
            skips = feedback.record_skips({}, {"tmdb:tv:50"})
            journal.save_options({"hiddenPicks": hidden, feedback.SKIP_OPTION: skips,
                                  "favoriteGenres": ["Drama"]})
            self.assertTrue(journal.delete_manual(original))
            journal = Journal(Path(d))
            self.assertEqual(journal.options["hiddenPicks"], hidden)
            self.assertEqual(journal.options[feedback.SKIP_OPTION], skips)
            with journal.db() as db:
                payload = backup.snapshot(db)
            prepared, *_ = backup.validate_backup(payload)
            self.assertEqual(prepared["hiddenPicks"], hidden)
            self.assertEqual(prepared[feedback.SKIP_OPTION], skips)
            self.assertEqual(prepared["favoriteGenres"], ["Drama"])
        engine = picks.Engine(SimpleNamespace(cache_epoch=0, discover_picks=lambda *a, **k: (
            [remote(51), remote(52), remote(53)], 0)), lambda *_: None)
        req = request(1, [], external=True, hidden=hidden)
        engine.latest = 1
        for _ in range(2):
            self.assertEqual([c["identity"] for c in engine._build(req)[0]], ["tmdb:tv:53"])
            engine.restart(True, "series")
        movie = picks.Engine(SimpleNamespace(cache_epoch=0, discover_picks=lambda *a, **k: (
            [remote(51, "movie")], 0)), lambda *_: None)
        movie.latest = 1
        req = replace(req, kind="movie")
        self.assertEqual([c["identity"] for c in movie._build(req)[0]], ["tmdb:movie:51"])

    def test_skip_store_is_bounded_and_contains_no_raw_identifiers(self):
        keys = [f"private show id {i}" for i in range(feedback.MAX_SKIPS + 5)]
        saved = feedback.record_skips({}, keys)
        self.assertEqual(len(saved), feedback.MAX_SKIPS)
        self.assertTrue(all(len(k) == 24 and "private" not in k for k in saved))
        self.assertEqual(feedback.clean_skips({**saved, "bad": 25}), saved)
        self.assertFalse(feedback.valid_skips(saved, time.time() + feedback.SKIP_TTL))
