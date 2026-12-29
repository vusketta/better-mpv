"""One title must keep its identity across calendar, picks, watchlist, and backup."""
import logging
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from bridge import ControlBridge


class UnifiedCatalogTests(unittest.TestCase):
    def test_calendar_pick_backlog_and_manual_download_survive_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            def open_app():
                bridge = ControlBridge(tmp, tmp, logger=logging.getLogger("test-unified"))
                bridge.backups.process_check = lambda: False  # isolated temporary profile
                bridge.settings["library_roots"] = []
                bridge.tmdb.prefetch = lambda shows: False
                bridge.tmdb.cached = lambda show: {}
                bridge._reload_library(True, True)
                return bridge

            catalog = "https://www.themoviedb.org/tv/42"
            download = "https://example.test/a-known-copy"
            key = "manual:pick-tv-42"
            app = open_app()
            try:
                # Unrelated public listings are no longer a valid way to inject a title.
                app.discovery.state = {"rows": [dict(kind="series", ref=42, title="Unrelated")]}
                self.assertFalse(app.discovery.plan("series", 42))
                self.assertEqual(app.addPick("series", "Offline Calendar Title", catalog, False, True), key)
                # The new Picks bookmark action creates one stable catalog record
                # and makes it eligible for the personalized calendar immediately.
                self.assertIn(key, app.watchlist)
                self.assertTrue(app.releaseInfo(key)["tracked"])
                self.assertTrue(app.setReleaseTracking(key, False))
                self.assertFalse(app.releaseInfo(key)["tracked"])
                self.assertTrue(app.setReleaseTracking(key, True))
                self.assertTrue(app.releaseInfo(key)["tracked"])
                self.assertTrue(app.setWatchlistPriority(key, "high"))
                self.assertTrue(app.setTitleDownloadUrl(key, download))
                self.assertEqual(app.addPick("series", "Different locale", catalog, True), key)
                self.assertTrue(app.rateTitle(key, 9))
                self.assertEqual(app.discovery.existing("series", 42), key)
                self.assertEqual(len(app.journal.manual_entries()), 1)
                with patch("links.open_url", return_value=True) as opened:
                    self.assertTrue(app.openTitleTmdb(key))
                    opened.assert_called_once_with(catalog)
                    self.assertTrue(app.openTitleDownload(key))
                    opened.assert_called_with(download)
                dest = Path(tmp) / "combined.json"
                app.backups.export(dest)
                self.assertTrue(app.deleteManualEntry(key))
                app.backups.restore(dest)
            finally:
                app.shutdown()
            reopened = open_app()
            try:
                self.assertEqual(reopened.watchlistPriorities[key], "high")
                self.assertEqual(reopened.myRatings[key], 9)
                self.assertTrue(reopened.manualEntry(key)["watched"])
                self.assertEqual(reopened.titleDownloadUrl(key), download)
                self.assertEqual(reopened.discovery.existing("series", 42), key)
                self.assertEqual(reopened.addPick("series", "Another locale", catalog, False), key)
                self.assertEqual(len(reopened.journal.manual_entries()), 1)
            finally:
                reopened.shutdown()
