from datetime import datetime, timezone, timedelta
from unittest import TestCase
from unittest.mock import patch

import anilist
from release_calendar import rows, valid_link


class AniListTests(TestCase):
    def setUp(self):
        self.stamp = int(datetime(2030, 1, 1, 22, 30, tzinfo=timezone.utc).timestamp())
        self.link = dict(media=21, first=101, season=2, episode=1, localSeason=1, localEpisode=13)
        self.show = dict(id="a", kind="anime", manual=True, episodes=[dict(season=1, episode=14, path="14.mkv")])
        self.meta = dict(ongoing=True, schedule={"2": {"2": "2030-01-01"}})

    def calendar(self, offset, delta=-1):
        zone = timezone(timedelta(hours=offset))
        return rows({"a": self.show}, {"a": dict(displayTitle="Test", posterUrl="")},
                    lambda _: self.meta, links={"a": self.link}, now=self.stamp + delta,
                    cache={"21": {"times": {"102": self.stamp, "100": self.stamp - 10}}},
                    local_time=lambda t: datetime.fromtimestamp(t, zone))

    def test_timezone_boundary_and_absolute_numbering(self):
        east, = self.calendar(7)
        west, = self.calendar(-5)
        self.assertEqual((east["day"], east["clock"]), ("2030-01-02", "05:30"))
        self.assertEqual((west["day"], west["clock"]), ("2030-01-01", "17:30"))
        self.assertEqual((east["season"], east["episode"], east["path"]), (2, 2, "14.mkv"))
        self.assertFalse(east["aired"])
        self.assertTrue(self.calendar(7, 0)[0]["aired"])

    def test_fallback_and_collision(self):
        self.meta["schedule"]["1"] = {"14": "2029-12-30"}
        first, second = self.calendar(7)
        self.assertEqual((first["clock"], first["path"]), ("", ""))
        self.assertEqual(second["path"], "14.mkv")
        self.show["episodes"] *= 2
        self.assertFalse(self.calendar(7)[1]["path"])

    def test_link_validation(self):
        self.assertTrue(valid_link(self.link))
        for bad in (False, 0, "2", 1.1, -3, 100000):
            self.assertFalse(valid_link(dict(self.link, first=bad)))

    def test_announced_premiere_does_not_invent_airtime(self):
        media = dict(id=21, status="NOT_YET_RELEASED",
                     startDate=dict(year=2030, month=1, day=2),
                     airingSchedule=dict(nodes=[]))
        with patch("anilist.request", return_value={"Media": media}):
            times, day = anilist.schedule(21, include_announcement=True)
        self.assertEqual((times, day), ({}, "2030-01-02"))
        self.link["first"] = self.link["episode"] = 1
        self.meta = {}
        event, = rows({"a": self.show}, {"a": dict(displayTitle="Test", posterUrl="")},
                      lambda _: {}, links={"a": self.link}, now=self.stamp-86400,
                      cache={"21": {"times": times, "premiere": day}},
                      local_time=lambda t: datetime.fromtimestamp(t, timezone.utc))
        self.assertTrue(event["animePremiere"])
        self.assertEqual(event["animeId"], 21)
        self.assertEqual((event["day"], event["clock"], event["timestamp"], event["aired"]),
                         ("2030-01-02", "", 0, False))

    def test_date_only_announcement_is_not_aired_by_old_tmdb_episode(self):
        self.link["first"] = self.link["episode"] = 1
        self.meta = {"ongoing": True, "last_season": 2, "last_episode": 2,
                     "last_air_date": "2029-12-28"}
        events = rows({"a": self.show}, {"a": dict(displayTitle="Test", posterUrl="")},
                      lambda _: self.meta, links={"a": self.link}, now=self.stamp-86400,
                      cache={"21": {"times": {}, "premiere": "2030-01-02"}},
                      local_time=lambda t: datetime.fromtimestamp(t, timezone.utc))
        premiere, = [e for e in events if e.get("animePremiere")]
        self.assertFalse(premiere["aired"])
        self.assertFalse(any(not e["day"] for e in events))

    def test_provider_payload_size_and_shape_are_bounded(self):
        from io import BytesIO
        with patch("anilist.JSON_LIMIT", 24), patch("anilist.urllib.request.urlopen") as fetch:
            for body in (b'{"data":{"ok":true}}' + b" " * 25, b"[]", b'{"data":[]}', b'{"data":null}', b'[[[[[', b'\xff'):
                with self.subTest(body=body):
                    fetch.return_value.__enter__.return_value = BytesIO(body)
                    with self.assertRaises(ValueError):
                        anilist._request("query", {})
            fetch.return_value.__enter__.return_value = BytesIO(b'{"data":{"ok":true}}')
            self.assertEqual(anilist._request("query", {}), {"ok": True})

    def test_deeply_nested_provider_payload_is_reported_as_value_error(self):
        from io import BytesIO
        data = b'{"data":' + b"[" * 1500 + b"]" * 1500 + b"}"
        with patch("anilist.urllib.request.urlopen") as fetch:
            fetch.return_value.__enter__.return_value = BytesIO(data)
            with self.assertRaises(ValueError):
                anilist._request("query", {})

    def test_payload_and_bad_response(self):
        media = dict(id=21, airingSchedule=dict(nodes=[dict(episode=102, airingAt=self.stamp)]))
        with patch("anilist.request", return_value={"Media": media}):
            self.assertEqual(anilist.schedule(21), {"102": self.stamp})
            with self.assertRaises(ValueError):
                anilist.schedule(42)
