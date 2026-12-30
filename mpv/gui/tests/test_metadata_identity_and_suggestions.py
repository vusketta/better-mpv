"""Synthetic identity and autocomplete regressions; no live provider calls."""
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from bridge import ControlBridge
from tmdb import MetadataService, ProviderError


def until(predicate, timeout=2):
    stop = time.monotonic() + timeout
    while not predicate() and time.monotonic() < stop:
        time.sleep(.005)
    if not predicate():
        raise AssertionError("worker did not finish")


class MetadataIdentityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.service = MetadataService({"control_dir": temp.name})
        self.service._token = lambda: "synthetic"
        self.service.image_dir.mkdir(parents=True, exist_ok=True)

    def test_artwork_and_text_use_same_pinned_typed_identity(self):
        svc = self.service
        for kind in ("anime", "series", "movie"):
            with self.subTest(kind=kind):
                category = "movie" if kind == "movie" else "tv"
                show = dict(folder="Synthetic " + kind, kind=kind,
                            id="manual:pick-" + category + "-2", manual=True)
                key = svc.cache_key(show)
                other = svc._other_language_key(key)
                wrong = dict(tmdb_id=1, media_type=category, title="Wrong",
                             poster_file="wrong.jpg", backdrop_file="wrong-bg.jpg")
                right = dict(tmdb_id=2, media_type=category, title="Right",
                             poster_file="right.jpg", backdrop_file="right-bg.jpg")
                for name in ("wrong.jpg", "wrong-bg.jpg", "right.jpg", "right-bg.jpg"):
                    (svc.image_dir / name).touch()
                svc._meta["shows"][key], svc._meta["shows"][other] = wrong, right
                self.assertEqual(svc.cached(show)["tmdb_id"], 2)
                self.assertEqual(svc.override_info(show)["baseTitle"], "Right")
                self.assertEqual(svc.poster_file(show).name, "right.jpg")
                self.assertEqual(svc.backdrop_file(show).name, "right-bg.jpg")
                self.assertTrue(svc.needs_refresh(show))
                # Same numeric ID of a different media type is not the title.
                svc._meta["shows"][other] = dict(right, media_type="tv" if category == "movie" else "movie")
                self.assertIsNone(svc.cached(show))
                self.assertIsNone(svc.poster_file(show))
                self.assertIsNone(svc.backdrop_file(show))

    def test_ordinary_language_fallback_still_works(self):
        svc = self.service
        show = dict(folder="Unpinned", kind="movie")
        key = svc.cache_key(show)
        other = svc._other_language_key(key)
        svc._meta["shows"][other] = dict(tmdb_id=1, title="Other locale", poster_file="a.jpg")
        (svc.image_dir / "a.jpg").touch()
        self.assertEqual(svc.cached(show)["title"], "Other locale")
        self.assertEqual(svc.poster_file(show).name, "a.jpg")
        svc._meta["shows"][key] = dict(tmdb_id=2, title="Primary", poster_file="b.jpg")
        (svc.image_dir / "b.jpg").touch()
        self.assertEqual(svc.cached(show)["title"], "Primary")
        self.assertEqual(svc.poster_file(show).name, "b.jpg")

    def test_late_prefetch_cannot_overwrite_rebind_or_restore_reset(self):
        svc = self.service
        for kind in ("series", "movie", "anime"):
            show = dict(folder="Synthetic " + kind, kind=kind)
            category = "movie" if kind == "movie" else "tv"
            key = svc.cache_key(show)
            for resetting in (False, True):
                with self.subTest(kind=kind, resetting=resetting):
                    old_id = 2 if resetting else 1
                    started, release = threading.Event(), threading.Event()
                    result = []
                    def fetch(*_):
                        if threading.current_thread() is threading.main_thread():
                            return dict(tmdb_id=2, media_type=category, title="Bound")
                        started.set()
                        release.wait(3)
                        return dict(tmdb_id=old_id, media_type=category, title="Late")
                    with patch.object(svc, "_fetch_metadata", side_effect=fetch), \
                            patch.object(svc, "_fetch_details", return_value={"id": 2}):
                        worker = threading.Thread(target=lambda: result.append(svc.ensure_show(show, force=True)))
                        worker.start()
                        try:
                            self.assertTrue(started.wait(1))
                            if resetting:
                                self.assertTrue(svc.clear_override(show))
                            else:
                                svc.bind_override(show, 2)
                        finally:
                            release.set()
                            worker.join(3)
                        self.assertFalse(worker.is_alive())
                    self.assertEqual(result, [None])
                    if resetting:
                        self.assertIsNone(svc.cached(show))
                        self.assertNotIn(key, svc._meta["shows"])
                    else:
                        self.assertEqual(svc.cached(show)["tmdb_id"], 2)
                        self.assertEqual(svc.cached(show)["title"], "Bound")

    def test_failure_after_new_bind_cannot_backoff_new_identity(self):
        svc = self.service
        show = dict(folder="Synthetic late failure", kind="movie")
        key = svc.cache_key(show)
        def fetch(*_):
            svc._overrides[key] = {"tmdb_id": 2, "title": ""}
            svc._meta["shows"][key] = dict(tmdb_id=2, media_type="movie", title="Bound")
            return None
        with patch.object(svc, "_fetch_metadata", side_effect=fetch):
            self.assertIsNone(svc.ensure_show(show, force=True))
        self.assertNotIn(key, svc._failed)
        self.assertEqual(svc.cached(show)["tmdb_id"], 2)

    def test_unpinned_reset_requeues_while_old_prefetch_is_in_flight(self):
        svc = self.service
        show = dict(folder="Unpinned title", kind="series")
        key = svc.cache_key(show)
        started, release = threading.Event(), threading.Event()
        second_started, second_release = threading.Event(), threading.Event()
        calls = []

        def fetch(*_):
            calls.append(None)
            if len(calls) == 1:
                started.set()
                release.wait(5)
                return dict(tmdb_id=1, media_type="tv", title="Late candidate")
            second_started.set()
            second_release.wait(5)
            return dict(tmdb_id=2, media_type="tv", title="New candidate")

        with patch.object(svc, "_fetch_metadata", side_effect=fetch):
            self.assertTrue(svc.prefetch([show]))
            self.assertTrue(started.wait(1))
            try:
                # Reset is meaningful even without any explicit override.
                svc.clear_override(show)
                svc.prefetch([show])
                release.set()
                self.assertTrue(second_started.wait(2))
                self.assertIsNone(svc.cached(show))
                self.assertNotIn(key, svc._failed)
            finally:
                release.set()
                second_release.set()
                until(lambda: not svc.is_fetching())
            self.assertEqual(len(calls), 2)
            self.assertEqual(svc.cached(show)["tmdb_id"], 2)

    def test_same_id_rebind_rejects_late_ordinary_success_and_failure(self):
        svc = self.service
        show = dict(folder="Rebound title", kind="series")
        key = svc.cache_key(show)
        initial = dict(tmdb_id=11, media_type="tv", title="Original")
        with patch.object(svc, "_fetch_metadata", return_value=initial):
            svc.bind_override(show, 11)
        new = dict(initial, title="Fresh provider details")
        for late in (initial, None):
            with self.subTest(late=late):
                def fetch(*_):
                    svc.clear_override(show)
                    with patch.object(svc, "_fetch_metadata", return_value=new):
                        svc.bind_override(show, 11)
                    return late
                with patch.object(svc, "_fetch_metadata", side_effect=fetch):
                    self.assertIsNone(svc.ensure_show(show, force=True))
                self.assertEqual(svc.cached(show)["title"], "Fresh provider details")
                self.assertNotIn(key, svc._failed)

    def test_reset_clears_previous_retry_backoff(self):
        svc = self.service
        show = dict(folder="Previous failure", kind="series")
        key = svc.cache_key(show)
        svc._failed[key] = time.time()
        svc._failed[svc._other_language_key(key)] = time.time()
        self.assertFalse(svc.prefetch([show]))
        svc.clear_override(show)
        with patch.object(svc, "_fetch_metadata", return_value={
                "tmdb_id": 21, "media_type": "tv", "title": "New match"}):
            self.assertTrue(svc.prefetch([show]))
            until(lambda: not svc.is_fetching())
        self.assertEqual(svc.cached(show)["tmdb_id"], 21)
        self.assertFalse(svc._failed)

    def test_title_only_edit_preserves_inflight_provider_match(self):
        svc = self.service
        show = dict(folder="Custom label", kind="series")
        provider = dict(tmdb_id=11, media_type="tv", title="Provider title")

        def fetch(*_):
            svc.set_override_title(show, "My label")
            return provider

        with patch.object(svc, "_fetch_metadata", side_effect=fetch):
            self.assertEqual(svc.ensure_show(show, force=True), provider)
        self.assertEqual(svc.cached(show)["title"], "My label")
        self.assertEqual(svc.override_info(show)["baseTitle"], "Provider title")

    def test_clear_cache_and_reset_during_manual_bind_fence_late_commit(self):
        svc = self.service
        show = dict(folder="Synthetic bind", kind="series")
        key = svc.cache_key(show)
        svc._overrides[key] = {"tmdb_id": 1, "title": ""}
        def fetch(*_):
            svc.clear_cache()
            return dict(tmdb_id=2, media_type="tv", title="Late")
        with patch.object(svc, "_fetch_metadata", side_effect=fetch), \
                patch.object(svc, "_fetch_details", return_value={"id": 2}):
            with self.assertRaises(ProviderError):
                svc.bind_override(show, 2)
        self.assertNotIn(key, svc._meta["shows"])
        self.assertEqual(svc.override_info(show)["tmdbId"], 1)
        def reset(*_):
            svc.clear_override(show)
            return dict(tmdb_id=2, media_type="tv", title="Late")
        with patch.object(svc, "_fetch_metadata", side_effect=reset), \
                patch.object(svc, "_fetch_details", return_value={"id": 2}):
            with self.assertRaises(ProviderError):
                svc.bind_override(show, 2)
        self.assertNotIn(key, svc._meta["shows"])
        self.assertFalse(svc.override_info(show)["hasOverride"])


class SuggestionHarness:
    requestTitleSuggestions = ControlBridge.requestTitleSuggestions
    _title_suggestions_worker = ControlBridge._title_suggestions_worker
    _finish_title_suggestions = ControlBridge._finish_title_suggestions

    def __init__(self, search):
        self.features = {"online": True}
        self.tmdb = SimpleNamespace(cache_epoch=0, search_titles=search)
        self._closing = False
        self._title_suggestion_lock = threading.Lock()
        self._title_suggestion_number = 0
        self._title_suggestion_pending = None
        self._title_suggestion_running = False
        self.public = []
        self.queued = []
        self.titleSuggestionsReady = SimpleNamespace(emit=lambda *args: self.public.append(args))
        self._titleSuggestionsResult = SimpleNamespace(emit=lambda *args: self.queued.append(args))
        self.local = [dict(title="Local", source="library", year="", originalTitle="")]

    def _local_title_suggestions(self, *_):
        return list(self.local)

    def drain(self):
        for result in self.queued:
            self._finish_title_suggestions(*result)
        self.queued.clear()


class SuggestionWorkerTests(unittest.TestCase):
    def test_local_results_work_offline_and_full_local_list_needs_no_remote(self):
        calls = []
        app = SuggestionHarness(lambda *args: calls.append(args))
        app.features["online"] = False
        app.requestTitleSuggestions("Syn", "series")
        self.assertEqual(app.public, [("Syn", "series", app.local)])
        self.assertFalse(app._title_suggestion_running)
        app.features["online"] = True
        app.local *= 4
        app.requestTitleSuggestions("Synthetic", "series")
        self.assertFalse(app._title_suggestion_running)
        self.assertEqual(calls, [])

    def test_slow_provider_one_worker_latest_request_and_no_stale_signal(self):
        calls = []
        started, release = threading.Event(), threading.Event()
        def search(query, kind):
            calls.append((query, kind))
            started.set()
            release.wait(3)
            return [dict(title=query)]
        app = SuggestionHarness(search)
        try:
            app.requestTitleSuggestions("First", "series")
            self.assertTrue(started.wait(1))
            for i in range(10):
                app.requestTitleSuggestions("Intermediate" + str(i), "series")
            app.requestTitleSuggestions("Final", "anime")
            self.assertEqual(calls, [("First", "series")])
        finally:
            release.set()
            until(lambda: not app._title_suggestion_running)
        self.assertEqual(calls, [("First", "series"), ("Final", "anime")])
        before = len(app.public)
        app.drain()
        self.assertEqual(len(app.public), before + 1)
        self.assertEqual(app.public[-1][:2], ("Final", "anime"))
        self.assertEqual([row["title"] for row in app.public[-1][2]], ["Local", "Final"])

    def test_queued_reverse_order_result_only_publishes_latest_number_and_epoch(self):
        app = SuggestionHarness(lambda *_: [])
        app._title_suggestion_number = 3
        app.tmdb.cache_epoch = 2
        for number, epoch, query in ((3,2,"latest"), (2,2,"older"), (3,1,"old epoch")):
            app._finish_title_suggestions(number, epoch, query, "series", [dict(title=query)])
        self.assertEqual(app.public, [("latest", "series", [dict(title="latest")])])

    def test_disable_online_cancels_pending_and_ignores_old_epoch(self):
        calls = []
        started, release = threading.Event(), threading.Event()
        def search(query, kind):
            calls.append(query)
            started.set()
            release.wait(3)
            return [dict(title=query)]
        app = SuggestionHarness(search)
        try:
            app.requestTitleSuggestions("First", "series")
            self.assertTrue(started.wait(1))
            app.requestTitleSuggestions("Pending", "series")
            app.features["online"] = False
            app.tmdb.cache_epoch += 1
        finally:
            release.set()
            until(lambda: not app._title_suggestion_running)
        app.features["online"] = True
        before = len(app.public)
        app.drain()
        self.assertEqual(len(app.public), before)
        self.assertEqual(calls, ["First"])

    def test_closing_retires_worker_without_starting_pending_call(self):
        calls = []
        started, release = threading.Event(), threading.Event()
        def search(query, kind):
            calls.append(query)
            started.set()
            release.wait(3)
            return [dict(title=query)]
        app = SuggestionHarness(search)
        try:
            app.requestTitleSuggestions("First", "series")
            self.assertTrue(started.wait(1))
            app.requestTitleSuggestions("Pending", "series")
            app._closing = True
        finally:
            release.set()
            until(lambda: not app._title_suggestion_running)
        app.drain()
        self.assertEqual(calls, ["First"])
        self.assertFalse(app.queued)

    def test_provider_failure_does_not_strand_worker(self):
        calls = []
        def search(query, kind):
            calls.append(query)
            if query == "Failure":
                raise OSError("synthetic")
            return [dict(title=query)]
        app = SuggestionHarness(search)
        app.requestTitleSuggestions("Failure", "series")
        until(lambda: not app._title_suggestion_running)
        app.requestTitleSuggestions("Success", "series")
        until(lambda: not app._title_suggestion_running)
        app.drain()
        self.assertEqual(calls, ["Failure", "Success"])
        self.assertEqual(app.public[-1][2][-1]["title"], "Success")
