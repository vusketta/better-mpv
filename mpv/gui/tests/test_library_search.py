import logging
import tempfile
import unittest

import bridge
from library_model import LibraryIndex


def card(title, kind="movie", **fields):
    return dict(displayTitle=title, kind=kind, kindLabel=kind, **fields)


class LibrarySearchTests(unittest.TestCase):
    def test_normalized_titles_and_snapshot(self):
        index = LibraryIndex()
        a = card("Звёзды — Амели", originalTitle="Amélie", folder="Spider-Man")
        b = card("Звезды", "series")
        rows = [a, b]
        for query in ("звезды amelie", "AMÉLIE", "spider man", "Spider–Man", "Звёзды: Амели"):
            with self.subTest(query=query):
                self.assertEqual(index.select(rows, "library", query), [a])
        self.assertEqual(index.select(rows, "library", "звезды"), [b, a])
        self.assertEqual(index.select([b], "library", "amelie"), [])
        self.assertEqual(index.select([card("Spider", folder="Man")], "library", "spider-man"), [])
        self.assertEqual(index.select([card("Май")], "library", "маи"), [])

    def test_layout_is_conservative_and_respects_kind(self):
        index = LibraryIndex()
        a, b = card("Матрица"), card("Vfnhbwf", "series")
        rows = [a, b, card("Matrix")]
        self.assertEqual(index.select(rows, "library", "vfnhbwf"), [b])
        self.assertEqual(index.select(rows, "movie", "VFNHbwf"), [a])
        self.assertEqual(index.select(rows, "library", "ьфекшч"), [rows[2]])
        for query in ("vf", "vfт", "matritsa", "---", "ьфекшх"):
            self.assertEqual(index.select(rows, "movie", query), [])

    def test_bridge_status_and_manual_entry_refresh(self):
        with tempfile.TemporaryDirectory() as root:
            app = bridge.ControlBridge(root, root, logger=logging.getLogger("test"))
            try:
                app.tmdb._token = lambda: ""
                app.tmdb.prefetch = lambda shows: False
                app.navigate("movie")
                app.setSearch("vfnhbwf")
                entry = app.saveManualEntry("", "movie", "Матрица", "", True)
                self.assertTrue(entry)
                self.assertEqual(app.libraryCard(0)["id"], entry)
                app.setFilter("status", bridge.tr("Не начато"))
                self.assertEqual(app.libraryCard(0), {})
                hidden = app.saveManualEntry("", "movie", "Vfnhbwf", "", True)
                self.assertTrue(hidden)
                self.assertEqual(app.libraryCard(0), {})
                app.deleteManualEntry(hidden)
                app.setFilter("status", "")
                self.assertEqual(app.libraryCard(0)["id"], entry)
                app.saveManualEntry(entry, "movie", "Амели", "", True)
                self.assertEqual(app.libraryCard(0), {})
                app.clearSearch()
                self.assertEqual(app.libraryCard(0)["id"], entry)
            finally:
                app.shutdown()
