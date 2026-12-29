from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import patch

from PySide6.QtCore import QTimeZone
from release_discovery import fetch_relations, related_rows, FRESH, MAX_STALE
from tmdb import MetadataService


class DiscoveryTests(TestCase):
    stamp = int(datetime(2030, 1, 1, 22, 30, tzinfo=timezone.utc).timestamp())

    def media(self, ref, **overrides):
        return dict(id=ref, type="ANIME", format="TV", isAdult=False, status="NOT_YET_RELEASED",
                    title=dict(romaji="Related", english="English title"),
                    nextAiringEpisode=dict(airingAt=self.stamp, episode=1)) | overrides

    def edge(self, relation, ref, **overrides):
        return dict(relationType=relation, node=self.media(ref, **overrides))

    def test_only_confirmed_one_hop_relations(self):
        edges = [self.edge("SEQUEL", 21), self.edge("PREQUEL", 22), self.edge("SIDE_STORY", 23),
                 self.edge("SPIN_OFF", 24), self.edge("SAME_UNIVERSE", 25), self.edge("PARENT", 26),
                 self.edge("CHARACTER", 27), self.edge("OTHER", 28), self.edge("ADAPTATION", 29),
                 self.edge("SUMMARY", 30), self.edge("SEQUEL", 31, isAdult=True),
                 self.edge("SEQUEL", 32, type="MANGA"), self.edge("SEQUEL", 33, format="MUSIC"),
                 self.edge("SEQUEL", 34, status="FINISHED"),
                 self.edge("SEQUEL", 35, nextAiringEpisode={}, startDate=dict(year=2030, month=2, day=None)),
                 self.edge("SEQUEL", 36, nextAiringEpisode={}, startDate=dict(year=2030, month=2, day=31)),
                 self.edge("SEQUEL", 37, nextAiringEpisode={}, startDate=dict(year=2030, month=2, day=1)),
                 self.edge("SEQUEL", 1), self.edge("SEQUEL", True)]
        payload = {"Page": {"media": [
            {"id": 1, "relations": {"edges": edges}},
            {"id": 99, "relations": {"edges": [self.edge("SEQUEL", 98)]}}
        ]}}
        with patch("anilist.request", return_value=payload) as get:
            result = fetch_relations([1])
            self.assertEqual(list(result), [1])
            self.assertEqual([r["ref"] for r in result[1]], [21, 22, 23, 24, 25, 26, 37])
            self.assertEqual(result[1][-1]["day"], "2030-02-01")
            query, variables = get.call_args.args
            self.assertEqual(variables, {"ids": [1]})
            self.assertIn("id_in:$ids", query)
            self.assertIn("relationType(version:3)", query)
            self.assertNotIn("recommendations", query)
            self.assertNotIn("airingSchedules(", query)
            get.reset_mock()
            self.assertEqual(fetch_relations([]), {})
            get.assert_not_called()

    def test_dates_timezone_dedup_optout_and_current_seeds(self):
        item = dict(ref=21, names={"romaji": "Related", "english": "English"},
                    relation="SEQUEL", stamp=self.stamp, episode=1, day="")
        before = self.stamp - 3600
        cache = {1:(before,[item]), 2:(before+1,[item]), 99:(before,[dict(item, ref=22)])}
        def project(seeds, excluded=(), offset=7, now=before+1):
            return related_rows(seeds, cache, excluded=excluded, zone=QTimeZone(offset*3600), language="en", now=now)
        row, = project({1:"First", 2:"Second"})
        self.assertEqual((row["ref"], row["title"], row["seedTitle"], row["day"], row["clock"]),
                         (21, "English", "Second", "2030-01-02", "05:30"))
        west, = project({1:"First"}, offset=-5)
        self.assertEqual((west["day"], west["clock"]), ("2030-01-01", "17:30"))
        self.assertEqual(project({1:"First"}, {21}), [])
        self.assertEqual(project({}), [])
        self.assertFalse(row["stale"])
        stale, = project({1:"First"}, now=before+FRESH+1)
        self.assertTrue(stale["stale"])
        self.assertEqual(project({1:"First"}, now=before+MAX_STALE+1), [])

    def test_distinct_series_with_same_title(self):
        show = dict(folder="Example", manual=True, kind="series", manual_url="https://www.themoviedb.org/tv/45")
        self.assertEqual(MetadataService._base_key(show), "catalog-tv:45")
        self.assertNotEqual(MetadataService._base_key(dict(show, manual=False)), "catalog-tv:45")
