"""Deterministic next-shelf prediction and poster queue handoff, no live CDN."""
from dataclasses import replace
from types import SimpleNamespace
import threading
import time
import unittest
from unittest.mock import patch

from age_ratings import AgeFact
import pick_cache as pc
import pick_feedback as feedback
import picks
import test_pick_cache
from test_pick_cache import remote, request, until


class WarmNextShelfTests(unittest.TestCase):
    def test_exact_reservoir_forecast_before_acceptance_and_no_impressions(self):
        calls = []
        def discover(*args, page, **kwargs):
            calls.append(page)
            return [remote(i, poster=False) for i in range(1, 21)], 2
        service = SimpleNamespace(cache_epoch=0, discover_picks=discover)
        engine = picks.Engine(service, lambda *args: None)
        self.addCleanup(engine.close)
        req = replace(request(1), hidden=("tmdb:tv:3",),
                      skipped={feedback.fingerprint("tmdb:tv:4"): time.time()})
        engine.latest = 1
        first, error, nxt = engine._build(req)
        self.assertFalse(error)
        self.assertEqual(len(first), picks.BATCH)
        snapshot = engine.feedback_snapshot
        upcoming = replace(req, page=nxt)
        preview, error, _ = engine._build(upcoming, warm=True, anticipated=first)
        self.assertFalse(error)
        self.assertEqual(len(preview), picks.BATCH)
        self.assertEqual(calls, [1])
        self.assertFalse(engine.has_seen(True, req.kind))
        self.assertEqual(engine.feedback_snapshot, snapshot)
        engine.accepted(req, first)
        actual = replace(upcoming, number=2)
        engine.latest = 2
        next_cards, _, _ = engine._build(actual)
        self.assertEqual(preview, next_cards)
        self.assertEqual(calls, [1])
        self.assertEqual(len(engine.seen[(True, req.kind)]), picks.BATCH)
        self.assertFalse({"tmdb:tv:3", "tmdb:tv:4"} & {r["identity"] for r in first + preview})

    def test_warm_request_targets_missing_slots_then_full_shelf_after_replacement(self):
        requests = []
        service = SimpleNamespace(cache_epoch=0)
        engine = picks.Engine(service, lambda *args: None)
        self.addCleanup(engine.close)
        def build(req, *, warm=False, anticipated=()):
            requests.append((req.number, req.page, req.limit, warm, len(anticipated)))
            if warm:
                return [], "", 0
            return [{"identity": f"tmdb:tv:{i}"} for i in range(1, 3)], "", req.page + 1
        with patch.object(engine, "_build", side_effect=build):
            engine.submit(request(1))
            until(lambda: not engine.running)
            engine.submit(replace(request(2), page=2, limit=2))
            until(lambda: not engine.running)
        self.assertEqual(requests, [
            (1, 1, picks.BATCH, False, 0), (1, 2, picks.BATCH - 2, True, 2),
            (2, 2, 2, False, 0), (2, 3, picks.BATCH, True, 2),
        ])

    def test_age_forecast_resolves_verified_facts_only_and_never_fetches_more(self):
        pages, lookups = [], []
        def discover(*args, page, **kwargs):
            pages.append(page)
            return [remote(i, poster=False) for i in range(1, 21)], page + 1
        def cached(category, number):
            if number <= 2 * picks.BATCH:
                return AgeFact("18+", 1, "US", "TV-MA")
            return None
        def lookup(*args, **kwargs):
            lookups.append(args)
            return None
        service = SimpleNamespace(cache_epoch=0, discover_picks=discover,
                                  age_ratings=SimpleNamespace(cached_fact=cached, lookup_fact=lookup))
        engine = picks.Engine(service, lambda *args: None)
        self.addCleanup(engine.close)
        req = replace(request(1), age="18+")
        engine.latest = 1
        first, _, nxt = engine._build(req)
        self.assertEqual(len(first), picks.BATCH)
        preview, _, _ = engine._build(replace(req, page=nxt), warm=True, anticipated=first)
        self.assertEqual(len(preview), picks.BATCH)
        self.assertEqual(pages, [1])
        self.assertEqual(lookups, [])
        self.assertFalse(engine.has_seen(True, req.kind, age="18+"))
        engine.accepted(req, first)
        engine.latest = 2
        actual, _, _ = engine._build(replace(req, number=2, page=nxt))
        self.assertEqual(actual, preview)
        self.assertEqual(lookups, [])
        self.assertEqual(pages, [1])
        # Once the verified reservoir is exhausted, even a speculative age
        # continuation must not scan new provider pages/certificates.
        engine.accepted(replace(req, number=2), actual)
        later, _, _ = engine._build(replace(req, number=2, page=nxt + 1), warm=True, anticipated=actual)
        self.assertEqual(later, [])
        self.assertEqual(pages, [1])
        self.assertEqual(lookups, [])


class PosterHandoffTests(unittest.TestCase):
    setUp = test_pick_cache.CacheTests.setUp

    def cards(self, count=picks.BATCH):
        return [dict(identity=f"predict-{i}", poster=remote(i)["posterUrl"]) for i in range(1, count + 1)]

    def test_six_speculative_posters_cached_without_invisible_signals_or_second_download(self):
        downloads, published = [], []
        queue = pc.PosterQueue(self.service, lambda *args: published.append(args))
        self.addCleanup(queue.close)
        spec = self.cards(picks.BATCH + 1)
        queue.resolve(spec)
        queue.cancel(1)
        def download(service, source, filename, epoch):
            downloads.append(source)
            service.image_dir.mkdir(parents=True, exist_ok=True)
            (service.image_dir / filename).write_bytes(b"synthetic-poster")
            return True
        with patch("pick_cache.download_art", side_effect=download):
            queue.schedule(spec, speculative=True, generation=1)
            self.assertFalse(downloads)  # Wait for the accepted visible shelf.
            queue.schedule([dict(identity="visible", poster="file:///cached")], generation=1)
            until(lambda: not queue.workers)
            self.assertEqual(downloads, [card["posterSource"] for card in spec[:picks.BATCH]])
            self.assertEqual(published, [])  # No QML churn for invisible art.
            queue.cancel(2)
            next_cards = [dict(card) for card in spec[:picks.BATCH]]
            queue.resolve(next_cards)  # Same idempotent resolver used by foreground.
            self.assertTrue(all(card["poster"].startswith("file:") for card in next_cards))
            queue.schedule(next_cards, generation=2)
            until(lambda: not queue.workers)
            self.assertEqual(len(downloads), picks.BATCH)
            self.assertFalse(queue.pending)

    def test_inflight_speculative_source_becomes_visible_without_duplicate_cdn(self):
        started, release = threading.Event(), threading.Event()
        downloads, published = [], []
        queue = pc.PosterQueue(self.service, lambda *args: published.append(args))
        single = self.cards(1)
        queue.resolve(single)
        def download(service, source, filename, epoch):
            downloads.append(source)
            started.set()
            if not release.wait(3):
                raise AssertionError("not released")
            service.image_dir.mkdir(parents=True, exist_ok=True)
            (service.image_dir / filename).write_bytes(b"synthetic-poster")
            return True
        try:
            with patch("pick_cache.download_art", side_effect=download):
                queue.cancel(1)
                queue.schedule([dict(identity="visible", poster="file:///cached")], generation=1)
                queue.schedule(single, speculative=True, generation=1)
                self.assertTrue(started.wait(1))
                queue.cancel(2)
                visible = [dict(single[0], identity="next-visible")]
                queue.resolve(visible)
                self.assertFalse(visible[0]["poster"])
                queue.schedule(visible, generation=2)
                release.set()
                until(lambda: not queue.workers)
                self.assertEqual(downloads, [single[0]["posterSource"]])
                self.assertEqual(len(published), 1)
                self.assertEqual(published[0][1:3], ("next-visible", single[0]["posterSource"]))
        finally:
            release.set()
            queue.close()
            until(lambda: not queue.workers)

    def test_failed_speculative_jobs_not_retried_on_same_generation(self):
        downloads = []
        queue = pc.PosterQueue(self.service, lambda *args: None)
        self.addCleanup(queue.close)
        spec = self.cards()
        queue.resolve(spec)
        primary = [dict(identity="visible", poster="file:///cached")]
        def fail(service, source, filename, epoch):
            downloads.append(source)
            return False
        with patch("pick_cache.download_art", side_effect=fail):
            queue.schedule(primary)
            queue.schedule(spec, speculative=True)
            until(lambda: not queue.workers)
            self.assertEqual(len(downloads), picks.BATCH)
            queue.schedule(primary)
            queue.schedule(spec, speculative=True)
            until(lambda: not queue.workers)
            self.assertEqual(len(downloads), picks.BATCH)
