"""Synthetic link tests: patch browser opening; never access external sites."""
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from PySide6.QtTest import QTest

import backup
import card_links
import links
from journal import Journal
from ui_fixture import WindowTests


class CardLinkPolicyTests(unittest.TestCase):
    def test_strict_http_validation_and_correct_tmdb_type(self):
        for invalid in ("file:///C:/test", "magnet:?xt=abc", "javascript:alert(1)",
                        "https://example.test/a b", "https://user:pass@example.test",
                        "https://example.test" + chr(92) + "other", "//example.test",
                        "https://[broken", "https://example.test:99999"):
            self.assertIsNone(card_links.web_url(invalid), invalid)
        self.assertEqual(card_links.web_url("https://example.test/file?x=1&z=2"),
                         "https://example.test/file?x=1&z=2")
        self.assertEqual(card_links.web_url("example.test/file", allow_bare=True),
                         "https://example.test/file")
        view = {"kind": "anime", "tmdbType": "movie", "tmdbId": 92, "displayTitle": "Synthetic"}
        self.assertEqual(card_links.tmdb_url(view, links.clean_query), "https://www.themoviedb.org/movie/92")
        self.assertEqual(card_links.tmdb_url(dict(view, tmdbType="tv"), links.clean_query),
                         "https://www.themoviedb.org/tv/92")
        self.assertEqual(card_links.search_title(dict(view, yearText="2025"), "piratebay"), "Synthetic 2025")
        self.assertEqual(card_links.search_title(dict(view, yearText="2025", displayTitle="Synthetic (2025)"),
                                                  "rutracker"), "Synthetic (2025)")
        self.assertEqual(card_links.tmdb_url(dict(view, tmdbId=0, displayTitle="Длинный тайтл"),
                                             links.clean_query).split("?")[0],
                         "https://www.themoviedb.org/search")
        with patch.object(links, "QDesktopServices") as desktop:
            self.assertFalse(links.open_url("file:///C:/test"))
            desktop.openUrl.assert_not_called()

    def test_release_identity_and_manual_link_precedence(self):
        view = {"id": "123456789abc", "kind": "series", "tmdbId": 42, "tmdbType": "tv"}
        keys = card_links.scanned_keys(view)
        self.assertEqual(keys, ["tmdb:tv:42", "show:123456789abc"])
        prefs = {"download_links": {keys[0]: "https://example.test/release"}}
        self.assertEqual(card_links.custom_url(dict(view, id="aaaaaaaaaaaa"), prefs),
                         "https://example.test/release")
        linked = dict(view, linkedId="manual:abc", manualUrl="https://example.test/legacy")
        self.assertEqual(card_links.custom_url(linked, prefs), linked["manualUrl"])
        prefs["download_links"]["manual:abc"] = ""
        self.assertEqual(card_links.custom_url(dict(linked, manualUrl=""), prefs), "")
        self.assertEqual(card_links.custom_url(view, prefs), "https://example.test/release")


class CardLinkUiTests(WindowTests):
    def test_clickable_icons_source_dialog_and_persistence(self):
        app = self.app
        show_id = app.latestCard["id"]
        cache_key = app.tmdb.cache_key(app._built_by_id[show_id])
        app.tmdb._meta["shows"][cache_key] = {
            "tmdb_id": 321, "media_type": "tv", "title": "Синтетический сериал с длинным названием",
            "original_title": "Synthetic Program", "year": 2021, "updated": int(time.time()),
        }
        app._rebuild_views_only()
        app.navigate("library")
        app.setSearch("Синтетический")
        QTest.qWait(70)
        custom = "https://example.test/download?ref=123"
        with patch("links.open_url", return_value=True) as opened:
            for width, height in ((1020, 700), (1400, 900)):
                self.window.resize(width, height)
                QTest.qWait(70)
                tmdb_button = self.find("objectName", "card-tmdb-" + show_id)
                self.assertTrue(tmdb_button.isEnabled())
                logo = self.find("objectName", "card-tmdb-logo-" + show_id)
                self.wait_for(lambda: logo.property("ready"))
                self.assertTrue(logo.property("source").toString().endswith("media/tmdb-blue-short.svg"))
                self.click(tmdb_button)
                opened.assert_called_with("https://www.themoviedb.org/tv/321")
                self.assertEqual(app.page, "library")
                icon = self.find("objectName", "card-download-" + show_id)
                self.click(icon)
                self.assertEqual(parse_qs(urlsplit(opened.call_args.args[0]).query),
                                 {"q": ["Synthetic Program"]})
                self.assertEqual(app.page, "library")
            app.clearSearch()
            app.navigate("settings")
            QTest.qWait(50)
            self.click(self.find("objectName", "settings-tab-1"))
            self.click(self.find("objectName", "download-source-rutracker"))
            self.assertEqual(app.downloadSource, "rutracker")
            self.assertTrue(app.openTitleDownload(show_id))
            self.assertEqual(parse_qs(urlsplit(opened.call_args.args[0]).query),
                             {"nm": ["Синтетический сериал с длинным названием"]})
            app.openShow(show_id)
            QTest.qWait(70)
            self.click(self.find("objectName", "edit-download-url"))
            field = self.find("objectName", "download-url-field")
            field.setProperty("text", custom)
            self.click(self.find("objectName", "download-url-save"))
            self.assertEqual(app.titleDownloadUrl(show_id), custom)
            self.assertTrue(app.openTitleDownload(show_id))
            opened.assert_called_with(custom)
            self.assertFalse(app.setTitleDownloadUrl(show_id, "file:///C:/test"))
            self.assertEqual(app.titleDownloadUrl(show_id), custom)
            stored = Journal(app.settings["control_dir"]).options
            self.assertEqual(stored["download_source"], "rutracker")
            self.assertEqual(stored["download_links"]["tmdb:tv:321"], custom)
            snapshot = app.journal.backup_data()
            self.assertEqual(snapshot["options"]["download_links"], stored["download_links"])
            self.assertEqual(snapshot["options"]["download_source"], "rutracker")
            backup.validate_backup(snapshot)
            invalid = dict(snapshot, options=dict(snapshot["options"],
                           download_links={"tmdb:tv:321": "file:///C:/test"}))
            with self.assertRaises(ValueError):
                backup.validate_backup(invalid)
            self.click(self.find("objectName", "edit-download-url"))
            self.assertEqual(self.find("objectName", "download-url-field").property("text"), custom)
            self.click(self.find("objectName", "download-url-reset"))
            self.assertEqual(app.titleDownloadUrl(show_id), "")
            self.assertTrue(app.openTitleDownload(show_id))
            self.assertEqual(urlsplit(opened.call_args.args[0]).netloc, "rutracker.org")
            app.setLanguage("en")
            app.setSearch("Sample 00")
            app.navigate("library")
            QTest.qWait(80)
            self.assertEqual(self.find("objectName", "card-tmdb-" + show_id).property("hint"), "Open on TMDB")
            self.assertEqual(self.find("objectName", "card-download-" + show_id).property("hint"),
                             "Search for download on RuTracker")

    def test_manual_legacy_url_is_kept_until_user_edits(self):
        app = self.app
        old = "https://example.test/legacy"
        new = "https://example.test/new"
        entry_id = app.saveManualEntry("", "movie", "Synthetic manual unique", old, True)
        self.assertTrue(entry_id)
        self.assertEqual(app.titleDownloadUrl(entry_id), old)
        with patch("links.open_url", return_value=True) as opened:
            self.assertTrue(app.openTitleDownload(entry_id))
            opened.assert_called_once_with(old)
            self.assertTrue(app.setTitleDownloadUrl(entry_id, new))
            self.assertTrue(app.manualEntry(entry_id)["watched"])
            self.assertEqual(app.manualEntry(entry_id)["url"], new)
            self.assertTrue(app.openTitleDownload(entry_id))
            opened.assert_called_with(new)
            self.assertTrue(app.setTitleDownloadUrl(entry_id, ""))
            self.assertEqual(app.manualEntry(entry_id)["url"], "")
            self.assertTrue(app.openTitleDownload(entry_id))
            self.assertEqual(urlsplit(opened.call_args.args[0]).netloc, "thepiratebay.org")
        self.assertIn(entry_id, app.journal.options["download_links"])
        self.assertTrue(app.deleteManualEntry(entry_id))
        self.assertNotIn(entry_id, app.journal.options["download_links"])


if __name__ == "__main__":
    unittest.main()
