"""Synthetic score facts, pagination and spoiler-state coverage."""
import unittest
from unittest.mock import Mock

from rating_heatmap import matrix


class RatingHeatmapTests(unittest.TestCase):
    def setUp(self):
        self.raw = {"kind": "anime", "seasons": [{"season": 1}, {"season": 2}]}
        local = {"episode": 1, "season": 1, "path": "fixture/one.mkv", "finished": False}
        self.view = {"kind": "anime", "seasons": [{"season": 1, "episodes": [local]}]}
        self.metadata = Mock()
        self.metadata.cached.return_value = {"season_numbers": [1, 2, 3, 4, 5, 6, 0]}
        facts = {
            1: {"episodes": {"1": {"rating": 9.2, "source": "IMDb", "votes": 45},
                             "2": {}, "3": {"rating": 8.0, "source": "TMDB", "votes": 10}},
                "roster": {"1": "2020-01-01", "2": "2020-01-02", "3": "2099-01-01", "999": ""}},
            2: {"episodes": {}, "roster": {"1": "2020-02-02"}},
        }
        self.metadata.episode_season_snapshot.side_effect = lambda raw, season: facts.get(season, {"episodes": {}})

    def test_cells_use_only_real_facts_and_hide_scores_before_presentation(self):
        report = matrix(self.raw, self.view, self.metadata, today="2026-01-01")
        self.assertEqual(report["seasons"], [1, 2, 3, 4, 5])
        self.assertEqual(report["episodeCount"], 999)
        rows = report["rows"]
        self.assertEqual(len(rows), 8)
        self.assertEqual(rows[0]["cells"][0]["text"], "9.2")
        self.assertEqual(rows[0]["cells"][0]["source"], "IMDb")
        self.assertEqual(report["seasonAverages"][0], {"rating": 9.2, "text": "9.2", "count": 1})
        self.assertEqual(report["seasonAverages"][1], {})
        self.assertEqual(rows[0]["cells"][2]["state"], "unknown")
        self.assertEqual(rows[1]["cells"][0]["state"], "unrated")
        self.assertEqual(rows[1]["cells"][1]["state"], "absent")
        self.assertEqual(rows[2]["cells"][0], {"state": "future", "date": "2099-01-01"})
        hidden = matrix(self.raw, self.view, self.metadata, spoiler_guard=True, today="2026-01-01")
        self.assertEqual(hidden["seasonAverages"], [{}] * 5)
        self.assertEqual(hidden["rows"][0]["cells"][0], {"state": "hidden"})
        self.assertEqual(hidden["rows"][1]["cells"][0], {"state": "hidden"})
        self.view["seasons"][0]["episodes"][0]["finished"] = True
        shown = matrix(self.raw, self.view, self.metadata, spoiler_guard=True, today="2026-01-01")
        self.assertEqual(shown["rows"][0]["cells"][0]["text"], "9.2")

    def test_large_anime_only_builds_requested_page(self):
        result = matrix(self.raw, self.view, self.metadata, episode_offset=992)
        self.assertEqual(len(result["rows"]), 7)
        self.assertEqual(result["rows"][-1]["episode"], 999)
        self.assertEqual(result["rows"][-1]["cells"][0]["state"], "unrated")
        self.assertEqual(result["seasonAverages"][0]["text"], "9.2")
        self.metadata.episode_season_snapshot.reset_mock()
        result = matrix(self.raw, self.view, self.metadata, season_offset=5)
        self.assertEqual(result["seasons"], [6, 0])
        self.assertEqual(result["rows"], [])
        self.assertEqual(self.metadata.episode_season_snapshot.call_count, 2)
