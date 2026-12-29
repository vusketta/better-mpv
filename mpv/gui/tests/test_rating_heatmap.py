"""Synthetic score facts, pagination and spoiler-state coverage."""
import unittest
from copy import deepcopy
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
        self.assertEqual(shown["seasonAverages"][0]["text"], "9.2")

    def test_large_anime_only_builds_requested_page(self):
        result = matrix(self.raw, self.view, self.metadata, episode_offset=992)
        self.assertEqual(len(result["rows"]), 7)
        self.assertEqual(result["rows"][-1]["episode"], 999)
        self.assertEqual(result["rows"][-1]["cells"][0]["state"], "unrated")
        self.assertEqual(result["seasonAverages"][0]["text"], "9.2")
        self.metadata.episode_season_snapshot.reset_mock()
        result = matrix(self.raw, self.view, self.metadata, season_offset=5)
        self.assertEqual(result["seasons"], [6])
        self.assertEqual(result["seasonCount"], 6)
        self.assertEqual(result["rows"], [])
        self.metadata.episode_season_snapshot.assert_called_once_with(self.raw, 6)

    def test_specials_do_not_affect_pages_averages_or_rating_visibility(self):
        raw = {"kind": "anime", "seasons": [{"season": 0}, {"season": 1}]}
        local_special = {"season": 0, "episode": 99, "path": "fixture/special.mkv", "finished": True}
        view = {"kind": "anime", "seasons": [{"season": 0, "episodes": [local_special]}]}
        meta = {"season_numbers": ["0", 1, 2, 3, 4, 5]}
        facts = {0: {"episodes": {"99": {"rating": 1.0}}},
                 1: {"episodes": {"1": {"rating": 8.0}}, "roster": {"1": "2020-01-01"}}}
        before = deepcopy((raw, view, meta, facts))
        self.metadata.cached.return_value = meta
        self.metadata.episode_season_snapshot.side_effect = lambda raw, season: facts.get(season, {})
        report = matrix(raw, view, self.metadata, season_offset=5, episode_offset=96)
        self.assertEqual(report["seasons"], [1, 2, 3, 4, 5])
        self.assertEqual(report["seasonCount"], 5)
        self.assertEqual(report["seasonOffset"], 0)
        self.assertEqual(report["episodeCount"], 1)
        self.assertEqual(report["episodeOffset"], 0)
        self.assertEqual(report["seasonAverages"][0]["text"], "8.0")
        self.assertEqual(report["seasonAverages"][1:], [{}] * 4)
        guarded = matrix(raw, view, self.metadata, spoiler_guard=True)
        self.assertEqual(guarded["rows"][0]["cells"][0], {"state": "hidden"})
        self.assertEqual(guarded["seasonAverages"], [{}] * 5)
        self.assertTrue(all(call.args[1] > 0 for call in self.metadata.episode_season_snapshot.call_args_list))
        self.assertEqual((raw, view, meta, facts), before)

    def test_specials_only_returns_empty_chart_without_requesting_snapshots(self):
        raw = {"kind": "series", "seasons": [{"season": 0}]}
        view = {"kind": "series", "seasons": [{"season": 0, "episodes": [{"episode": 5}]}]}
        self.metadata.cached.return_value = {"season_numbers": [0, "0", False, None, -1]}
        report = matrix(raw, view, self.metadata, season_offset=5, episode_offset=8)
        self.assertEqual(report, {"seasons": [], "rows": [], "seasonAverages": [], "seasonCount": 0,
                                  "seasonOffset": 0, "episodeOffset": 0, "episodeCount": 0})
        self.metadata.episode_season_snapshot.assert_not_called()

    def test_explicit_manual_whole_mark_reveals_remote_aired_scores_only(self):
        raw = dict(kind="series", manual=True, manual_watched=True, seasons=[])
        view = dict(kind="series", manual=True, manualWatched=True, completed=True, seasons=[])
        facts = {
            "roster": {"1": "2020-01-01", "2": "2099-01-01", "3": "2020-01-03",
                       "9": "2020-01-09"},
            "episodes": {"1": {"rating": 8.2, "source": "IMDb", "votes": 45},
                         "2": {"rating": 9.9, "source": "TMDB", "votes": 10},
                         "9": {"rating": 9.0, "source": "TMDB", "votes": 20}},
        }
        self.metadata.cached.return_value = {"season_numbers": [1]}
        self.metadata.episode_season_snapshot.side_effect = lambda raw, season: facts
        before = deepcopy((raw, view, facts))
        watched = matrix(raw, view, self.metadata, spoiler_guard=True, today="2026-01-01")
        self.assertEqual(watched["rows"][0]["cells"][0]["text"], "8.2")
        self.assertEqual(watched["rows"][1]["cells"][0], {"state": "future", "date": "2099-01-01"})
        self.assertEqual(watched["rows"][2]["cells"][0], {"state": "unrated"})
        self.assertEqual(watched["rows"][3]["cells"][0], {"state": "absent"})
        self.assertEqual(watched["seasonAverages"][0], {"rating": 8.6, "text": "8.6", "count": 2})
        self.assertEqual((raw, view, facts), before)
        # Revoke the actual whole mark. Neither scores nor averages may leak.
        raw["manual_watched"] = view["manualWatched"] = view["completed"] = False
        reset = matrix(raw, view, self.metadata, spoiler_guard=True, today="2026-01-01")
        self.assertEqual(reset["rows"][0]["cells"][0], {"state": "hidden"})
        self.assertEqual(reset["rows"][1]["cells"][0], {"state": "future", "date": "2099-01-01"})
        self.assertEqual(reset["seasonAverages"], [{}])

    def test_linked_history_or_local_completed_does_not_authorize_unverified_ratings(self):
        # Even if metadata has an unknown total and the library labels it
        # complete, only actual local episode marks authorize remote ratings.
        raw = dict(kind="anime", manual=False, linked_id="manual-id", manual_watched=True,
                   seasons=[{"season": 1}, {"season": 2}])
        first = dict(episode=1, season=1, path="fixture/one.mkv", finished=True)
        second = dict(episode=1, season=2, path="fixture/two.mkv", finished=True)
        view = dict(kind="anime", manual=False, linkedId="manual-id", manualWatched=True,
                    completed=True, availableWatched=True,
                    seasons=[{"season": 1, "episodes": [first]}, {"season": 2, "episodes": [second]}])
        facts = {
            1: {"roster": {"1": "2020-01-01", "9": "2020-01-09"},
                "episodes": {"1": {"rating": 8.0}, "9": {"rating": 10.0}}},
            2: {"roster": {"1": "2020-01-01", "2": "2099-01-01"},
                "episodes": {"1": {"rating": 7.0}, "2": {"rating": 9.9}}},
        }
        self.metadata.cached.return_value = {"season_numbers": [1, 2]}
        self.metadata.episode_season_snapshot.side_effect = lambda raw, season: facts[season]
        report = matrix(raw, view, self.metadata, spoiler_guard=True, today="2026-01-01")
        self.assertEqual(report["rows"][0]["cells"][0]["text"], "8.0")
        self.assertEqual(report["rows"][0]["cells"][1]["text"], "7.0")
        self.assertEqual(report["seasonAverages"], [{}, {"rating": 7.0, "text": "7.0", "count": 1}])
        later = matrix(raw, view, self.metadata, episode_offset=8, spoiler_guard=True, today="2026-01-01")
        self.assertEqual(later["rows"][0]["cells"][0], {"state": "hidden"})
        # The same rule applies to a local show without any linked manual row.
        raw.pop("linked_id")
        raw["manual_watched"] = False
        view.pop("linkedId")
        view["manualWatched"] = False
        facts[1]["roster"].pop("9")
        facts[1]["episodes"].pop("9")
        completed = matrix(raw, view, self.metadata, spoiler_guard=True, today="2026-01-01")
        self.assertEqual([x["text"] for x in completed["seasonAverages"]], ["8.0", "7.0"])
        second["finished"] = False
        view["completed"] = False
        partial = matrix(raw, view, self.metadata, spoiler_guard=True, today="2026-01-01")
        self.assertEqual(partial["rows"][0]["cells"][1], {"state": "hidden"})
        self.assertEqual(partial["seasonAverages"], [{"rating": 8.0, "text": "8.0", "count": 1}, {}])
