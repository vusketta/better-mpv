"""A recommendation uses existing synopses without extra provider requests."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import picks
from tmdb import MetadataService, pick_overview


class PickOverviewTests(unittest.TestCase):
    def test_synopsis_from_existing_provider_page_and_local_card(self):
        service = SimpleNamespace(_token=lambda: "synthetic", locale="ru-RU", timeout=4)
        response = {"results": [
            {"id": 11, "name": "Synthetic", "overview": "A voyage.\nA discovery.", "genre_ids": [18]},
            {"id": 12, "name": "Unknown", "overview": {"malformed": True}, "genre_ids": [18]},
        ], "total_pages": 1}
        with patch("tmdb.http_json", return_value=response) as http:
            rows, next_page = MetadataService._pick_page(service, "tv", (), (), False, 1, None, 0)
            cards = picks.choose(rows, set(), {}, (), set(), 4)
            self.assertEqual(http.call_count, 1)
        self.assertEqual(next_page, 0)
        by_title = {c["title"]: c for c in cards}
        self.assertEqual(by_title["Synthetic"]["overview"], "A voyage. A discovery.")
        self.assertEqual(by_title["Unknown"]["overview"], "")
        local = {"id": "local:one", "kind": "series", "displayTitle": "Local",
                 "overview": "A known local synopsis.", "genres": []}
        old_cached = {"id": "local:two", "kind": "series", "displayTitle": "Old",
                      "genres": []}
        with patch("tmdb.http_json", side_effect=AssertionError("unexpected network")):
            by_title = {c["title"]: c for c in picks.choose(
                [local, old_cached], set(), {}, (), set(), 8)}
        self.assertEqual(by_title["Local"]["overview"], "A known local synopsis.")
        self.assertEqual(by_title["Old"]["overview"], "")

    def test_synopsis_is_bounded_and_plain(self):
        self.assertEqual(pick_overview(None), "")
        self.assertEqual(pick_overview(["invalid"]), "")
        self.assertEqual(pick_overview("  A\x00B\tC  "), "A B C")
        result = pick_overview("Story " * 900)
        self.assertLessEqual(len(result), 700)
        self.assertTrue(result.endswith("…"))
