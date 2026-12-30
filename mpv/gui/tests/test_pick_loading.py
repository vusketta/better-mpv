"""Regression coverage for bounded progressive refill and visible-first artwork."""
from io import BytesIO
from unittest.mock import Mock, patch
import threading
import time
import unittest

import pick_cache as pc
import picks
from test_pick_cache import remote, request, until
import test_pick_cache
from tmdb import ProviderError


class LoadingTests(unittest.TestCase):
    setUp = test_pick_cache.CacheTests.setUp
    def test_partial_provider_page_emits_before_slow_refill_and_completes(self):
        started, release, progress, done = (threading.Event() for _ in range(4))
        previews, finals, calls = [], [], []

        def http(url, *args, **kwargs):
            from urllib.parse import parse_qs, urlparse
            page = int(parse_qs(urlparse(url).query)["page"][0])
            calls.append(page)
            if page == 2:
                started.set()
                if not release.wait(3):
                    raise AssertionError("test did not release refill")
            ids = range(1, 4) if page == 1 else range(4, 12)
            return {"total_pages": 2, "results": [
                {"id": i, "name": f"Title {i}", "genre_ids": [18],
                 "origin_country": ["US"], "poster_path": "/stub.jpg"}
                for i in ids
            ]}

        def emit_progress(number, cards):
            previews.append((number, cards))
            progress.set()

        def emit_final(*args):
            finals.append(args)
            done.set()

        engine = picks.Engine(self.service, emit_final, progress_publish=emit_progress)
        try:
            with patch.object(self.service, "_token", return_value="offline-test"), patch("tmdb.http_json", side_effect=http):
                engine.submit(request(1))
                self.assertTrue(progress.wait(2))
                self.assertTrue(started.wait(1), "foreground never refilled filtered provider page")
                self.assertEqual(len(previews[0][1]), 3)
                self.assertFalse(done.is_set())
                release.set()
                self.assertTrue(done.wait(2))
                rows = finals[0][1]
                self.assertEqual(len(rows), picks.BATCH)
                self.assertEqual(rows[:3], previews[0][1])
                self.assertEqual(len({r["identity"] for r in rows}), picks.BATCH)
                self.assertEqual(calls, [1, 2])
        finally:
            release.set()
            engine.close()
            until(lambda: not engine.running)

    def test_refill_failure_returns_partial_without_retry_loop(self):
        calls = []

        def discover(*args, page, **kwargs):
            calls.append(page)
            if page == 1:
                return [remote(1), remote(2)], 2
            raise ProviderError("synthetic timeout")

        engine = picks.Engine(self.service, lambda *args: None)
        engine.latest = 1
        with patch.object(self.service, "discover_picks", side_effect=discover):
            cards, error, nxt = engine._build(request(1))
        self.assertEqual(len(cards), 2)
        self.assertFalse(error)
        self.assertGreater(nxt, 0)
        self.assertEqual(calls, [1, 2])

    def test_recent_candidates_fill_remaining_slots_when_provider_exhausts(self):
        rows = [remote(i, poster=False) for i in range(1, picks.BATCH + 2)]
        req = request(1)
        old = picks.Engine(self.service, lambda *args: None)
        old.latest = 1
        with patch.object(self.service, "discover_picks", return_value=(rows[:picks.BATCH - 1], 0)):
            first, _, _ = old._build(req)
        old.accepted(req, first)
        until(lambda: not old.impressions.writing)
        # Clear only synthetic page rows, preserving persistent impressions.
        from contextlib import closing
        import sqlite3
        with closing(sqlite3.connect(self.service.cache_dir / pc.META_NAME)) as db, db:
            db.execute("DELETE FROM pages")
        new = picks.Engine(self.service, lambda *args: None)
        new.latest = 1
        with patch.object(self.service, "discover_picks", return_value=(rows, 0)):
            second, _, _ = new._build(req)
        self.assertEqual(len(second), picks.BATCH)
        self.assertEqual({r["identity"] for r in second[:2]}, {f"tmdb:tv:{picks.BATCH}", f"tmdb:tv:{picks.BATCH + 1}"})

    def test_slow_speculation_does_not_block_new_visible_art(self):
        speculative_started, primary_started, release = (threading.Event() for _ in range(3))
        calls = []
        queue = pc.PosterQueue(self.service, lambda *args: None)
        spec = [dict(identity=f"spec{i}", poster=remote(i)["posterUrl"]) for i in range(1, 5)]
        primary = [dict(identity=f"primary{i}", poster=remote(i)["posterUrl"]) for i in range(5, 9)]
        cached = [dict(identity="already-visible", poster="file:///not-downloaded")]
        queue.resolve(spec)
        queue.resolve(primary)

        def download(service, source, filename, epoch):
            calls.append(source)
            if source in {x["posterSource"] for x in spec}:
                speculative_started.set()
                release.wait(3)
            else:
                primary_started.set()
            return False

        try:
            with patch("pick_cache.download_art", side_effect=download):
                queue.schedule(spec, speculative=True)
                self.assertFalse(speculative_started.wait(.08), "speculation must await visible shelf")
                queue.schedule(cached)
                self.assertTrue(speculative_started.wait(1))
                queue.cancel()
                queue.schedule(primary)
                self.assertTrue(primary_started.wait(1), "foreground art blocked by predictive jobs")
                self.assertEqual(sum(url in {x["posterSource"] for x in spec} for url in calls), 1)
                release.set()
                until(lambda: not queue.workers)
                queue.schedule(primary)
                until(lambda: not queue.workers)
                self.assertEqual(len(calls), 1 + len(primary), "failed visible art retried during same request")
        finally:
            release.set()
            queue.close()
            until(lambda: not queue.workers)

    def test_queued_stale_speculation_cannot_replace_current_generation(self):
        queue = pc.PosterQueue(self.service, lambda *args: None)
        self.addCleanup(queue.close)
        stale = [dict(identity="old", poster=remote(1)["posterUrl"])]
        queue.resolve(stale)
        queue.cancel(2)
        queue.schedule([dict(identity="current", poster="file:///not-downloaded")], generation=2)
        with patch("pick_cache.download_art") as download:
            queue.schedule(stale, speculative=True, generation=1)
            self.assertFalse(queue.spec)
            self.assertFalse(queue.pending)
            download.assert_not_called()

    def test_wait_for_existing_warm_cursor_is_bounded(self):
        engine = picks.Engine(self.service, lambda *args: None)
        self.addCleanup(engine.close)
        req = request(1)
        engine.latest = 1
        deck, seeds = engine._deck(req, set(), {})
        deck.sources.clear()
        deck.busy.add(0)
        start = time.monotonic()
        with patch("picks.CURSOR_WAIT", .05):
            self.assertFalse(engine._step(req, deck, seeds, False))
        self.assertLess(time.monotonic() - start, .3)

    def test_reused_cdn_timeout_is_not_retried(self):
        url = "https://image.tmdb.org/t/p/w342/demo.jpg"
        connection = Mock()
        response = BytesIO(b"ok")
        response.status = 200
        connection.getresponse.side_effect = [response, TimeoutError("synthetic slow CDN")]
        with patch("pick_cache._transport", threading.local()), patch("pick_cache.urllib.request.getproxies", return_value={}), \
                patch("pick_cache.http.client.HTTPSConnection", return_value=connection) as connect:
            self.assertEqual(pc.read_art_bytes(url), b"ok")
            self.assertEqual(pc.read_art_bytes(url), b"")
            self.assertEqual(connection.request.call_count, 2)
            connect.assert_called_once()
