from datetime import date
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from PySide6.QtCore import QTimeZone
from release_discovery import anime_page, bounds, series_page
from tmdb import MetadataService


class DiscoveryTests(TestCase):
    def test_premiere_dates_and_daily_filter(self):
        day = date(2028, 2, 29)
        data = {"results": [
            dict(id=45, name="Example", first_air_date="2028-03-01"),
            dict(id=46, name="Anime", genre_ids=[16], origin_country=["JP"]),
            dict(id=47, name="No date"), dict(id=48, name="Adult", adult=True),
            dict(id=49, name="Bad date", first_air_date="2028-04-31")
        ], "total_pages": 2}
        with patch("release_discovery.http_json", return_value=data) as get:
            items, more = series_page(day, True, 1, "test", False)
            params = parse_qs(urlparse(get.call_args.args[0]).query)
            self.assertEqual(params["first_air_date.gte"], ["2028-02-29"])
            self.assertEqual(params["first_air_date.lte"], ["2028-05-28"])
            self.assertEqual([r["day"] for r in items], ["2028-03-01"])
            self.assertTrue(more)
            daily, more = series_page(day, False, 2, "test", False)
            self.assertFalse(more)
            self.assertEqual(daily[0]["day"], "2028-02-29")
            self.assertFalse(daily[0]["premiere"])
            self.assertEqual(parse_qs(urlparse(get.call_args.args[0]).query)["air_date.lte"], ["2028-02-29"])

    def test_midnight_and_incomplete_dates(self):
        day = date(2028, 2, 29)
        zone = QTimeZone(7 * 3600)
        start, end = bounds(day, zone)
        media = dict(id=22, format="TV", title={"romaji": "Example"}, episodes=12)
        response = dict(pageInfo={"hasNextPage": False}, airingSchedules=[
            dict(episode=12, airingAt=start, media=media), dict(episode=1, airingAt=end, media=media),
            dict(episode=1, airingAt=start, media=dict(media, isAdult=True))],
            media=[dict(media, startDate=dict(year=2028, month=3, day=None)),
                   dict(media, startDate=dict(year=2028, month=3, day=1))])
        with patch("release_discovery.anilist.request", return_value={"Page": response}):
            rows, _ = anime_page(day, False, 1, zone, False)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["clock"], "00:00")
            self.assertTrue(rows[0]["finale"])
            premieres, _ = anime_page(day, True, 1, zone, False)
            self.assertEqual([r["day"] for r in premieres], ["2028-03-01"])

    def test_distinct_series_with_same_title(self):
        show = dict(folder="Example", manual=True, kind="series", manual_url="https://www.themoviedb.org/tv/45")
        self.assertEqual(MetadataService._base_key(show), "catalog-tv:45")
        self.assertNotEqual(MetadataService._base_key(dict(show, manual=False)), "catalog-tv:45")
