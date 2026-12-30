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
        rows = [view(f"drama{i}") for i in range(picks.BATCH * 2 + 1)] + [view("irrelevant", genres=("Horror",))]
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


class RotationTests(unittest.TestCase):
    req = PickEngineTests.req

    def test_strict_no_repeats_until_explicit_restart(self):
        rows = [view(str(i), genres=("Drama" if i < 3 else "Horror",)) for i in range(15)]
        engine = picks.Engine(SimpleNamespace(cache_epoch=0), lambda *args: None)
        from dataclasses import replace
        returned = []
        for i in range(1, 13):
            req = replace(self.req(i, external=False, views=rows), favorites=("Drama",),
                          locale="ru-RU" if i % 2 else "en-US")
            engine.latest = i
            cards, error, nxt = engine._build(req)
            self.assertFalse(error)
            engine.accepted(req, cards, refresh=True)
            returned.extend(c["key"] for c in cards)
        self.assertEqual(len(returned), 15)
        self.assertEqual(len(set(returned)), 15)
        self.assertEqual(nxt, 0)
        engine.restart(False, "series")
        self.assertTrue(engine._build(req)[0])

    def test_local_rotation_survives_metadata_arrival_and_rebinding(self):
        engine = picks.Engine(SimpleNamespace(cache_epoch=0), lambda *args: None)
        first_req = self.req(1, external=False, views=[view("scanned")])
        engine.latest = 1
        cards, _, _ = engine._build(first_req)
        self.assertEqual([r["key"] for r in cards], ["scanned"])
        engine.accepted(first_req, cards)
        for number, tmdb_id in ((2, 11), (3, 22)):
            # An updated catalog snapshot has assigned a TMDB ID to the same
            # local title, but it is not actually a fresh recommendation.
            request = self.req(number, external=False,
                               views=[view("second-copy", tmdbId=tmdb_id), view("scanned", tmdbId=tmdb_id),
                                      view("candidate-" + str(number))])
            engine.latest = number
            cards, _, nxt = engine._build(request)
            self.assertEqual([r["key"] for r in cards], ["candidate-" + str(number)])
            self.assertEqual(nxt, 0)
            engine.accepted(request, cards)

    def test_local_rotation_survives_cache_clear_and_linked_manual_id(self):
        engine = picks.Engine(SimpleNamespace(cache_epoch=0), lambda *args: None)
        first = self.req(1, external=False, views=[view("scanned", linkedId="manual:stable", tmdbId=11)])
        engine.latest = 1
        cards, _, _ = engine._build(first)
        self.assertEqual([r["identity"] for r in cards], ["tmdb:tv:11"])
        engine.accepted(first, cards)
        for number, row in ((2, view("scanned")), (3, view("manual:stable")),
                            (4, view("scanned-new", linkedId="manual:stable", tmdbId=22))):
            request = self.req(number, external=False, views=[row])
            engine.latest = number
            cards, _, _ = engine._build(request)
            self.assertFalse(cards)
        engine.restart(False, "series")
        cards, _, _ = engine._build(request)
        self.assertEqual([r["key"] for r in cards], ["scanned-new"])

    def test_local_rotation_uses_aliases_of_newly_ineligible_titles(self):
        from dataclasses import replace
        for changes, ratings in (({"watchedCount": 1}, {}),
                                 ({"manualWatched": True}, {}),
                                 ({"offline": True}, {}),
                                 ({"missing": True}, {}),
                                 ({}, {"seen": 9}),
                                 ({"linkedId": "manual:stable"}, {"manual:stable": 9})):
            with self.subTest(changes=changes, ratings=ratings):
                engine = picks.Engine(SimpleNamespace(cache_epoch=0), lambda *args: None)
                first = self.req(1, external=False, views=[view("seen")])
                engine.latest = 1
                cards, _, _ = engine._build(first)
                engine.accepted(first, cards)
                request = replace(self.req(2, external=False, views=[
                    view("second-copy", tmdbId=11),
                    dict(view("seen", tmdbId=11), **changes),
                    view("fresh")]), ratings=ratings)
                engine.latest = 2
                cards, error, nxt = engine._build(request)
                self.assertFalse(error)
                self.assertEqual([r["key"] for r in cards], ["fresh"])
                self.assertEqual(nxt, 0)

    def test_learned_local_provider_and_link_survive_original_row_removal(self):
        engine = picks.Engine(SimpleNamespace(cache_epoch=0), lambda *args: None)
        first = self.req(1, external=False, views=[view("seen")])
        engine.latest = 1
        cards, _, _ = engine._build(first)
        engine.accepted(first, cards)

        # The formerly shown row is no longer eligible, but its identity and
        # linked alias are learned, without presenting it again.
        learned = self.req(2, external=False, views=[
            dict(view("seen", tmdbId=11, linkedId="manual:stable"), watchedCount=1)])
        engine.latest = 2
        self.assertFalse(engine._build(learned)[0])

        # Later the scanned row vanishes entirely. The runtime impressions
        # still exclude both a second provider copy and the newly linked alias.
        last = self.req(3, external=False, views=[
            view("provider-copy", tmdbId=11),
            view("manual:stable", tmdbId=22),
            view("fresh")])
        engine.latest = 3
        self.assertEqual([r["key"] for r in engine._build(last)[0]], ["fresh"])
        engine.restart(False, "series")
        self.assertCountEqual([r["key"] for r in engine._build(last)[0]],
                              ["provider-copy", "manual:stable", "fresh"])

    def test_linked_alias_expansion_is_order_independent(self):
        engine = picks.Engine(SimpleNamespace(cache_epoch=0), lambda *args: None)
        first = self.req(1, external=False, views=[view("seen")])
        engine.latest = 1
        cards, _, _ = engine._build(first)
        engine.accepted(first, cards)
        request = self.req(2, external=False, views=[
            view("provider-copy", tmdbId=22),
            dict(view("scanned-new", tmdbId=22, linkedId="manual:stable"), offline=True),
            dict(view("seen", linkedId="manual:stable"), watchedCount=1),
            view("fresh")])
        engine.latest = 2
        self.assertEqual([r["key"] for r in engine._build(request)[0]], ["fresh"])

    def test_cancelled_local_request_cannot_persist_learned_aliases(self):
        engine = picks.Engine(SimpleNamespace(cache_epoch=0), lambda *args: None)
        first = self.req(1, external=False, views=[view("seen")])
        engine.latest = 1
        cards, _, _ = engine._build(first)
        engine.accepted(first, cards)

        obsolete = self.req(2, external=False, views=[view("seen", tmdbId=11, linkedId="obsolete")])
        current = self.req(3, external=False, views=[view("fresh", tmdbId=11)])
        engine.latest = 3
        engine._build(obsolete)
        self.assertEqual([r["key"] for r in engine._build(current)[0]], ["fresh"])
        self.assertNotIn("obsolete", engine.seen[(False, "series")])

    def test_local_alias_expansion_stays_in_requested_kind(self):
        engine = picks.Engine(SimpleNamespace(cache_epoch=0), lambda *args: None)
        first = self.req(1, external=False, views=[view("seen")])
        engine.latest = 1
        cards, _, _ = engine._build(first)
        engine.accepted(first, cards)
        request = self.req(2, external=False, views=[
            view("fresh", tmdbId=11),
            view("seen", kind="anime", tmdbId=11)])
        engine.latest = 2
        cards, _, _ = engine._build(request)
        self.assertEqual([r["key"] for r in cards], ["fresh"])

    def test_long_run_of_duplicate_provider_pages_advances_once_to_end(self):
        pages = []
        def discover(*args, page, **kwargs):
            pages.append(page)
            return [remote(2 if page == 36 else 1)], page + 1 if page < 36 else 0
        engine = picks.Engine(SimpleNamespace(cache_epoch=0, discover_picks=discover), lambda *args: None)
        results = []
        for i in range(1, 80):
            req = self.req(i)  # refresh even when the previous page was entirely filtered
            engine.latest = i
            cards, error, nxt = engine._build(req)
            self.assertFalse(error)
            engine.accepted(req, cards, refresh=True)
            results.extend(c["identity"] for c in cards)
            if not nxt:
                break
        self.assertEqual(results, ["tmdb:tv:1", "tmdb:tv:2"])
        self.assertEqual(pages, list(range(1, 37)))

    def test_sparse_unfiltered_pages_refill_beyond_two_page_fast_path(self):
        pages, progress = [], []
        def discover(*args, page, **kwargs):
            pages.append(page)
            # Duplicate items and hidden titles can leave only 1-2 valid
            # suggestions per provider page; seek a complete shelf.
            return [remote(99), remote(page * 2), remote(page * 2 + 1)], (page + 1 if page < 8 else 0)
        engine = picks.Engine(SimpleNamespace(cache_epoch=0, discover_picks=discover), lambda *args: None,
                              progress_publish=lambda _, cards: progress.append([c["identity"] for c in cards]))
        self.addCleanup(engine.close)
        req = self.req(1, hidden=("tmdb:tv:99",))
        engine.latest = 1
        cards, error, nxt = engine._build(req)
        ids = [c["identity"] for c in cards]
        self.assertFalse(error)
        self.assertEqual(len(ids), picks.BATCH)
        self.assertEqual(len(set(ids)), picks.BATCH)
        self.assertNotIn("tmdb:tv:99", ids)
        self.assertEqual(pages, [1, 2, 3])
        self.assertTrue(progress)
        self.assertTrue(all(prefix == ids[:len(prefix)] for prefix in progress))
        self.assertGreater(nxt, 0)

    def test_new_online_filter_bypasses_one_slow_stale_online_call(self):
        from dataclasses import replace
        started, release, done = threading.Event(), threading.Event(), threading.Event()
        results = []
        def discover(category, *args, **kwargs):
            if category == "tv":
                started.set()
                release.wait(3)
            return [remote(91, category)], 0
        def emit(*args):
            results.append(args)
            done.set()
        engine = picks.Engine(SimpleNamespace(cache_epoch=0, discover_picks=discover), emit)
        try:
            engine.submit(self.req(1))
            self.assertTrue(started.wait(1))
            engine.submit(replace(self.req(2), kind="movie"))
            self.assertTrue(done.wait(1), "new filter blocked behind old network call")
            self.assertEqual(results[0][0], 2)
            self.assertFalse(engine.has_seen(True, "series"))
        finally:
            release.set()
            engine.close()

    def test_related_liked_seed_then_discover_with_buffered_next(self):
        from dataclasses import replace
        calls = []
        def related(category, seed, **kwargs):
            calls.append(("related", seed))
            return [remote(i) for i in range(10, 30)], 2
        def discover(*args, **kwargs):
            calls.append(("discover", kwargs["page"]))
            return [remote(i, genres=("Comedy",)) for i in range(30, 50)], 0
        engine = picks.Engine(SimpleNamespace(cache_epoch=0, discover_picks=discover,
                                              related_picks=related), lambda *args: None)
        req = replace(self.req(1, views=[view("liked", tmdbId=91), view("hated", tmdbId=92)]),
                      ratings={"liked": 9, "hated": 2})
        engine.latest = 1
        cards, error, _ = engine._build(req)
        self.assertFalse(error)
        self.assertEqual(calls, [("related", 91)])
        self.assertTrue(all(c["reason"] == "similar" and c["reasonTitle"] == "liked" for c in cards))
        engine.accepted(req, cards)
        preview, _, _ = engine._build(req, warm=True, anticipated=cards)
        self.assertEqual(calls, [("related", 91)])  # Already enough new titles in the reservoir.
        req = replace(req, number=2)
        engine.latest = 2
        more, _, _ = engine._build(req)
        self.assertFalse({c["identity"] for c in cards} & {c["identity"] for c in more})
        self.assertEqual(preview, more)
        self.assertEqual(len(calls), 1)  # No unnecessary discovery page for prediction or next.

    def test_next_rereads_last_page_committed_by_cancelled_prefetch(self):
        started, release, warm_done = (threading.Event() for _ in range(3))
        calls, warm_result = [], []

        def discover(*args, page, **kwargs):
            calls.append(page)
            if page == 1:
                return [remote(i) for i in range(1, picks.BATCH + 1)], 2
            started.set()
            release.wait(5)
            return [remote(i) for i in range(picks.BATCH + 1, 2 * picks.BATCH + 1)], 0

        engine = picks.Engine(SimpleNamespace(cache_epoch=0, discover_picks=discover), lambda *args: None)
        first_req = self.req(1)
        engine.latest = 1
        first, error, nxt = engine._build(first_req)
        self.assertFalse(error)
        self.assertEqual(nxt, 2)
        engine.accepted(first_req, first)

        def prefetch():
            try:
                warm_result.append(engine._build(first_req, warm=True, anticipated=first))
            finally:
                warm_done.set()

        real_step = engine._step

        def step(req, deck, seeds, warm):
            if req.number == 2 and not warm:
                # The foreground already snapped the first page. Let the
                # cancelled warm worker finish the final page right before
                # _step checks its exhausted cursors.
                release.set()
                if not warm_done.wait(3):
                    raise AssertionError("Speculative final page did not finish")
            return real_step(req, deck, seeds, warm)

        worker = threading.Thread(target=prefetch, daemon=True)
        try:
            with patch.object(engine, '_step', side_effect=step):
                worker.start()
                self.assertTrue(started.wait(2))
                engine.latest = 2
                second, error, nxt = engine._build(self.req(2, page=2))
                self.assertFalse(error)
                self.assertEqual(len(second), picks.BATCH)
                self.assertFalse({row['identity'] for row in first} &
                                 {row['identity'] for row in second})
                self.assertEqual(nxt, 0)
                self.assertEqual(calls, [1, 2])
                self.assertEqual(warm_result, [([], "", 0)])
        finally:
            release.set()
            worker.join(3)
            engine.close()

    def test_latest_of_three_runs_when_either_busy_slot_frees(self):
        from dataclasses import replace
        started = [threading.Event(), threading.Event()]
        release = [threading.Event(), threading.Event()]
        finished = threading.Event()
        results = []
        def discover(category, *args, anime=False, **kwargs):
            i = 0 if category == "movie" else 1 if anime else -1
            if i >= 0:
                started[i].set()
                release[i].wait(4)
            return [remote(36, category)], 0
        def emit(*args):
            results.append(args)
            finished.set()
        engine = picks.Engine(SimpleNamespace(cache_epoch=0, discover_picks=discover), emit)
        try:
            for i, kind in enumerate(("movie", "anime")):
                engine.submit(replace(self.req(i + 1), kind=kind))
                self.assertTrue(started[i].wait(1))
            engine.submit(self.req(3))
            self.assertEqual(engine.running[True], 2)
            release[1].set()
            self.assertTrue(finished.wait(1), "latest request waited for both stale jobs")
            self.assertEqual([r[0] for r in results], [3])
        finally:
            release[0].set()
            release[1].set()
            engine.close()
