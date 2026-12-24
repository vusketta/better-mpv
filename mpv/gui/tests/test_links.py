"""Offline tests for opening RuTracker search links from the control center."""
import logging
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from PySide6.QtCore import QUrl

import links
from bridge import ControlBridge
from player import default_state


class TrackerLinkTests(unittest.TestCase):
    def test_search_url_encoding_and_cleanup(self):
        self.assertEqual(links.rutracker_search_url(""), links.RUTRACKER_SEARCH_URL)
        self.assertEqual(links.rutracker_search_url("   \n\t "), links.RUTRACKER_SEARCH_URL)
        url = links.rutracker_search_url("  Игра \n Престолов  ")
        self.assertTrue(url.startswith("https://rutracker.org/forum/tracker.php?"))
        self.assertEqual(parse_qs(urlparse(url).query), {"nm": ["Игра Престолов"]})
        anime = links.rutracker_search_url("Атака титанов / Attack on Titan")
        self.assertEqual(parse_qs(urlparse(anime).query)["nm"], ["Атака титанов / Attack on Titan"])
        malicious = links.rutracker_search_url("javascript:alert(1)&nm=x\x00")
        self.assertTrue(malicious.startswith("https://rutracker.org/forum/tracker.php?nm="))
        self.assertEqual(parse_qs(urlparse(malicious).query)["nm"], ["javascript:alert(1)&nm=x"])
        self.assertNotIn("javascript:", malicious)
        long_query = links.rutracker_search_url("а" * 500)
        self.assertEqual(len(parse_qs(urlparse(long_query).query)["nm"][0]), links.MAX_QUERY_LENGTH)

    def test_open_url_uses_desktop_services(self):
        calls = []

        class FakeDesktop:
            @staticmethod
            def openUrl(url):
                calls.append(url)
                return True

        with patch.object(links, "QDesktopServices", FakeDesktop):
            self.assertTrue(links.open_url("https://rutracker.org/forum/tracker.php"))
        self.assertEqual(len(calls), 1)
        self.assertIsInstance(calls[0], QUrl)
        self.assertEqual(calls[0].toString(), "https://rutracker.org/forum/tracker.php")

        class FailingDesktop:
            @staticmethod
            def openUrl(url):
                raise RuntimeError("no browser")

        with patch.object(links, "QDesktopServices", FailingDesktop):
            self.assertFalse(links.open_url("https://rutracker.org/forum/tracker.php"))


class TrackerBridgeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve(strict=True)
        self.episode = self.root / "Media" / "GOT" / "S01E01.mkv"
        self.episode.parent.mkdir(parents=True)
        self.episode.touch()
        self.app = ControlBridge(str(self.root), str(self.root), logger=logging.getLogger("test"))
        self.addCleanup(self.app.shutdown)
        self.app.tmdb._token = lambda: ""
        self.app.tmdb.prefetch = lambda shows: False
        self.app.settings["library_roots"] = [str(self.root / "Media")]
        self.app._reload_library(True, True)
        self.show_id = self.app.libraryCard(0)["id"]
        cache_key = self.app.tmdb.cache_key(self.app._built_by_id[self.show_id])
        self.app.tmdb._meta["shows"][cache_key] = {
            "title": "Игра Престолов", "original_title": "Game of Thrones",
            "updated": 1,
        }
        self.app._rebuild_views_only()
        raw = dict(default_state(), running=True, connected=True, idle=False,
                   path=str(self.episode), filename="S01E01.mkv", duration=600)
        self.app.player_manager.state = lambda: dict(raw)
        self.app._sync_player()
        self.toasts = []
        self.app.toast.connect(lambda message, kind: self.toasts.append((message, kind)))

    def test_slots_open_encoded_rutracker_search(self):
        calls = []
        with patch("links.open_url", side_effect=lambda url: calls.append(url) or True):
            self.assertTrue(self.app.openTrackerSearch("  Матрица  "))
            self.assertEqual(parse_qs(urlparse(calls[-1]).query)["nm"], ["Матрица"])
            self.assertTrue(self.app.openTrackerSearch(""))
            self.assertEqual(calls[-1], "https://rutracker.org/forum/tracker.php")
            self.assertTrue(self.app.openTrackerForShow(self.show_id))
            self.assertEqual(parse_qs(urlparse(calls[-1]).query)["nm"], ["Игра Престолов"])
            self.assertTrue(self.app.openTrackerForCurrent())
            self.assertEqual(parse_qs(urlparse(calls[-1]).query)["nm"], ["Игра Престолов"])
            self.assertTrue(self.app.openTrackerForShow("missing"))
            self.assertEqual(calls[-1], "https://rutracker.org/forum/tracker.php")
        self.assertEqual(len(calls), 5)
        self.assertEqual(self.toasts, [])

    def test_browser_failure_reports_toast(self):
        with patch("links.open_url", return_value=False):
            self.assertFalse(self.app.openTrackerSearch("Матрица"))
        self.assertEqual(self.toasts, [("Не удалось открыть браузер", "error")])

    def test_non_library_file_searches_by_parsed_title(self):
        calls = []
        raw = dict(self.app._player_raw, path=str(self.root / "Other" / "My.Movie.mkv"),
                   filename="My.Movie.mkv")
        self.app.player_manager.state = lambda: dict(raw)
        self.app._sync_player()
        with patch("links.open_url", side_effect=lambda url: calls.append(url) or True):
            self.assertTrue(self.app.openTrackerForCurrent())
        self.assertEqual(parse_qs(urlparse(calls[-1]).query)["nm"], ["Other"])


if __name__ == "__main__":
    unittest.main()
