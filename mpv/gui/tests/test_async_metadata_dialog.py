"""Manual metadata transactions and real QML interaction, using fake TMDB only."""
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from tmdb import MetadataService, ProviderError
from ui_fixture import WindowTests, walk


def details(tmdb_id):
    return {"id": tmdb_id, "name": "Bound " + str(tmdb_id), "original_name": "Original",
            "first_air_date": "2021-01-01", "genres": [], "number_of_episodes": 8}


class MetadataTransactionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.service = MetadataService({"control_dir": temp.name})
        self.service._token = lambda: "synthetic"
        self.show = dict(folder="Sample", kind="series", id="synthetic")

    def test_prepare_is_read_only_until_authorized_and_details_requested_once(self):
        svc, show = self.service, self.show
        key = svc.cache_key(show)
        svc._meta["shows"][key] = dict(tmdb_id=1, media_type="tv", title="Old")
        svc._overrides[key] = {"tmdb_id": 1, "title": ""}
        with patch("tmdb.http_json", return_value=details(2)) as http:
            prepared = svc.prepare_override(show, 2)
        self.assertEqual(http.call_count, 1)
        self.assertEqual(svc.override_info(show)["tmdbId"], 1)
        self.assertEqual(svc.cached(show)["tmdb_id"], 1)
        self.assertFalse(svc.overrides_path.is_file())
        with self.assertRaises(ProviderError):
            svc.commit_override(prepared, authorize=lambda: False)
        self.assertEqual(svc.cached(show)["tmdb_id"], 1)
        svc.commit_override(prepared, authorize=lambda: True)
        self.assertEqual(svc.cached(show)["tmdb_id"], 2)
        self.assertEqual(svc.override_info(show)["tmdbId"], 2)
        self.assertTrue(svc.overrides_path.is_file())

    def test_reset_without_old_override_and_cache_epoch_fence_prepared_candidate(self):
        svc, show = self.service, self.show
        with patch("tmdb.http_json", return_value=details(2)):
            prepared = svc.prepare_override(show, 2)
            self.assertFalse(svc.clear_override(show))
            with self.assertRaises(ProviderError):
                svc.commit_override(prepared)
            prepared = svc.prepare_override(show, 2)
            svc.clear_cache()
            with self.assertRaises(ProviderError):
                svc.commit_override(prepared)
        self.assertFalse(svc.override_info(show)["hasOverride"])
        self.assertIsNone(svc.cached(show))

    def test_failed_title_or_reset_write_never_reports_an_unpersisted_change(self):
        svc, show = self.service, self.show
        key = svc.cache_key(show)
        with patch("tmdb.http_json", return_value=details(11)):
            svc.bind_override(show, 11, "Saved label")
        saved_bytes = svc.overrides_path.read_bytes()
        saved_meta = svc.cached(show)
        saved_generation = svc.generation
        saved_revision = svc._binding_revision_locked(key)
        for action in (lambda: svc.set_override_title(show, "Unsaved label"),
                       lambda: svc.clear_override(show)):
            with self.subTest(action=action), patch("tmdb.os.replace", side_effect=OSError("disk busy")):
                with self.assertRaises(OSError):
                    action()
                self.assertEqual(svc.overrides_path.read_bytes(), saved_bytes)
                self.assertEqual(svc.cached(show), saved_meta)
                self.assertEqual(svc.generation, saved_generation)
                self.assertEqual(svc._binding_revision_locked(key), saved_revision)
                self.assertEqual(svc.override_info(show)["title"], "Saved label")
                self.assertFalse(svc.overrides_path.with_suffix(".json.tmp").exists())
        reloaded = MetadataService({"control_dir": str(svc.control_dir)})
        self.assertEqual(reloaded.override_info(show)["title"], "Saved label")
        self.assertTrue(svc.clear_override(show))
        self.assertFalse(svc.override_info(show)["hasOverride"])

    def test_failed_override_write_keeps_previous_pin_and_metadata(self):
        svc, show = self.service, self.show
        key = svc.cache_key(show)
        svc._meta["shows"][key] = dict(tmdb_id=1, media_type="tv", title="Old")
        svc._overrides[key] = {"tmdb_id": 1, "title": ""}
        with patch("tmdb.http_json", return_value=details(2)):
            prepared = svc.prepare_override(show, 2)
        with patch.object(svc, "_save_overrides", side_effect=OSError("synthetic disk failure")):
            with self.assertRaises(ProviderError):
                svc.commit_override(prepared)
        self.assertEqual(svc.override_info(show)["tmdbId"], 1)
        self.assertEqual(svc.cached(show)["tmdb_id"], 1)


class AsyncMetadataWindowTests(WindowTests):
    def open_metadata(self):
        self.app.openShow(self.app.latestCard["id"])
        QTest.qWait(50)
        self.click(self.find("text", "Метаданные"))
        return self.find("placeholderText", "Название для поиска в TMDB")

    def visible_text(self, text):
        return any(item.property("text") == text for item in walk(self.window.contentItem()))

    def select_metadata_result(self):
        self.wait_for(lambda: any(item.objectName() == "metadata-select" and item.isEnabled()
                                  for item in walk(self.window.contentItem())))
        QTest.qWait(60)  # Let the asynchronous ListView delegate finish layout.
        self.click(self.find("objectName", "metadata-select"))

    def test_latest_search_and_cancelled_bind_keep_ui_responsive(self):
        app = self.app
        app.tmdb._token = lambda: "synthetic"
        # Automatic online metadata is disabled. A deliberate manual search
        # and bind still works, as with the synchronous public API.
        app.settings["features"] = dict(app.features, online=False)
        app.tmdb.allow_downloads(False)
        app.tmdb.request_episode_ratings = lambda *a, **k: None
        show_id = app.latestCard["id"]
        first_started, first_release = threading.Event(), threading.Event()
        bind_started, bind_release = threading.Event(), threading.Event()
        search_calls, detail_calls = [], []

        def fake_http(url, headers=None, timeout=8.0):
            parsed = urlparse(url)
            if "/search/tv" in parsed.path:
                query = parse_qs(parsed.query)["query"][0]
                search_calls.append(query)
                if query == "Slow first":
                    first_started.set()
                    first_release.wait(4)
                    return {"results": [{"id": 101, "name": "Old result"}]}
                return {"results": [{"id": 202, "name": "New result"}]}
            if "/tv/202" in parsed.path:
                detail_calls.append(202)
                bind_started.set()
                bind_release.wait(4)
                return details(202)
            raise AssertionError("Unexpected provider call")

        try:
            with patch("tmdb.http_json", side_effect=fake_http):
                field = self.open_metadata()
                field.setProperty("text", "Slow first")
                self.click(self.find("objectName", "metadata-search"))
                self.assertTrue(first_started.wait(1))
                self.assertFalse(first_release.is_set())
                self.assertEqual(self.find("objectName", "metadata-status").property("text"), "Поиск…")
                first_job = app._metadata_latest_job
                self.assertEqual(app.requestMetadataSearch(show_id, "Slow first"), first_job.number)
                self.assertEqual(search_calls, ["Slow first"])

                # A second query is possible while the first network call is blocked.
                field.setProperty("text", "Fast second")
                self.click(self.find("objectName", "metadata-search"))
                self.wait_for(lambda: self.visible_text("New result"))
                self.assertFalse(first_release.is_set())
                first_release.set()
                self.wait_for(lambda: not app._metadata_job_running)
                self.assertFalse(self.visible_text("Old result"))

                # Clicking a result is also asynchronous. No tentative override is visible.
                self.select_metadata_result()
                self.assertTrue(bind_started.wait(1))
                self.assertFalse(bind_release.is_set())
                self.assertEqual(self.find("objectName", "metadata-status").property("text"), "Загрузка…")
                self.assertFalse(app.metadataInfo(show_id)["hasOverride"])
                QTest.keyClick(self.window, Qt.Key_Escape)
                self.wait_for(lambda: app._metadata_latest_job is None)
                bind_release.set()
                self.wait_for(lambda: not app._metadata_job_running)
                self.assertFalse(app.metadataInfo(show_id)["hasOverride"])
                self.assertEqual(detail_calls, [202])

                # Reopen through the actual editor, retry and commit. One details
                # request per bind (the former path fetched the same title twice).
                field = self.open_metadata()
                field.setProperty("text", "Fast second")
                self.click(self.find("objectName", "metadata-search"))
                self.wait_for(lambda: self.visible_text("New result"))
                self.select_metadata_result()
                self.wait_for(lambda: app.selectedOverview["displayTitle"] == "Bound 202")
                self.assertEqual(app.metadataInfo(show_id)["tmdbId"], 202)
                self.assertEqual(detail_calls, [202, 202])
                self.wait_for(lambda: not app._metadata_job_running)
        finally:
            app.cancelMetadataRequests()
            first_release.set()
            bind_release.set()
            self.wait_for(lambda: not app._metadata_job_running)

    def test_reset_in_editor_cancels_stale_automatic_match_and_refetches(self):
        app = self.app
        service = app.tmdb
        show_id = app.latestCard["id"]
        raw = app._built_by_id[show_id]
        service.request_episode_ratings = lambda *a, **k: None
        self.assertTrue(app.saveMetadataTitle(show_id, "Local label only"))
        service._token = lambda: "synthetic"
        searches, received = [], []
        first_started, first_release = threading.Event(), threading.Event()
        new_started, new_release = threading.Event(), threading.Event()

        def search(folder, token, category):
            searches.append(folder)
            return 101 if len(searches) == 1 else 202

        def fetch(media_id, *_):
            received.append(media_id)
            gate, release = ((first_started, first_release) if media_id == 101 else
                             (new_started, new_release))
            gate.set()
            release.wait(5)
            data = details(media_id)
            if media_id == 101:
                data["poster_path"] = "/old.jpg"
            return data

        with (patch.object(service, "_search_show", side_effect=search),
              patch.object(service, "_fetch_details", side_effect=fetch),
              patch.object(service, "_download_image") as art):
            try:
                self.assertTrue(service.prefetch([raw], force=True))
                self.assertTrue(first_started.wait(1))
                self.open_metadata()
                self.click(self.find("text", "\u0421\u0431\u0440\u043e\u0441\u0438\u0442\u044c \u043f\u0440\u0438\u0432\u044f\u0437\u043a\u0443"))
                self.assertFalse(app.metadataInfo(show_id)["hasOverride"])
                first_release.set()
                self.wait_for(new_started.is_set)
                self.assertIsNone(service.cached(raw))
                art.assert_not_called()
            finally:
                first_release.set()
                new_release.set()
                self.wait_for(lambda: not service.is_fetching())
            service._token = lambda: ""
            app._tick()
            QTest.qWait(70)
            self.assertEqual(service.cached(raw)["tmdb_id"], 202)
            self.assertEqual(app.selectedOverview["displayTitle"], "Bound 202")
            self.assertEqual(received, [101, 202])

    def test_two_blocked_search_slots_keep_only_latest_pending_and_skip_fallback(self):
        app = self.app
        app.tmdb._token = lambda: "synthetic"
        show_id = app.latestCard["id"]
        starts = {query: threading.Event() for query in ("First", "Second")}
        releases = {query: threading.Event() for query in starts}
        calls, published = [], []
        app.metadataSearchReady.connect(lambda *args: published.append(args))

        def fake_http(url, headers=None, timeout=8.0):
            query = parse_qs(urlparse(url).query)["query"][0]
            calls.append(query)
            if query in starts:
                starts[query].set()
                releases[query].wait(4)
                # With no cancellation guard this would issue a second
                # locale request after the obsolete first one completes.
                return {"results": []}
            return {"results": [{"id": 303, "name": query}]}

        try:
            with patch("tmdb.http_json", side_effect=fake_http):
                first = app.requestMetadataSearch(show_id, "First")
                self.assertTrue(starts["First"].wait(1))
                app.requestMetadataSearch(show_id, "Second")
                self.assertTrue(starts["Second"].wait(1))
                for i in range(10):
                    app.requestMetadataSearch(show_id, "Intermediate " + str(i))
                latest = app.requestMetadataSearch(show_id, "Final")
                app.cancelMetadataRequests(first)  # A discarded dialog only cancels its own request.
                self.assertEqual(calls, ["First", "Second"])
                releases["First"].set()
                self.wait_for(lambda: bool(published))
                self.assertEqual(published[0][0], latest)
                self.assertEqual(published[0][3][0]["title"], "Final")
                releases["Second"].set()
                self.wait_for(lambda: not app._metadata_job_running)
                self.assertEqual(calls, ["First", "Second", "Final"])
                self.assertEqual(len(published), 1)
        finally:
            app.cancelMetadataRequests()
            for gate in releases.values():
                gate.set()
            self.wait_for(lambda: not app._metadata_job_running)

    def test_search_provider_error_shows_retryable_inline_status(self):
        app = self.app
        app.tmdb._token = lambda: "synthetic"
        field = self.open_metadata()
        field.setProperty("text", "Unavailable")
        with patch("tmdb.http_json", side_effect=ProviderError("Synthetic unavailable")) as http:
            self.click(self.find("objectName", "metadata-search"))
            self.wait_for(lambda: self.visible_text("Synthetic unavailable"))
        self.assertEqual(http.call_count, 2)
        self.assertTrue(self.find("objectName", "metadata-search").isEnabled())
        self.assertFalse(app.metadataInfo(app.latestCard["id"])["hasOverride"])
        self.wait_for(lambda: not app._metadata_job_running)
