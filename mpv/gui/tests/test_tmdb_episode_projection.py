"""Golden coverage of the extracted TMDB season projections and service boundary."""
from copy import deepcopy
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import episode_metadata as ep
import tmdb


def localized_rows():
    return [
        None, "malformed row", {},
        {"episode_number": 1, "name": "Previous duplicate", "vote_average": 7.8,
         "vote_count": 12, "still_path": "/old.jpg", "air_date": "2021-01-01"},
        {"episode_number": "1", "name": "", "vote_average": 9.16,
         "vote_count": "11", "still_path": "/new.jpg", "air_date": "bad-date"},
        {"episode_number": 2, "name": "N/A", "original_name": " Original\x00  Two ",
         "vote_average": "8.04", "vote_count": "5", "air_date": "2024-02-29"},
        {"episode_number": 3, "vote_average": 8.8, "vote_count": 0, "air_date": "2035-09-10"},
        {"episode_number": 4, "name": "NULL", "vote_average": "nan", "vote_count": 9},
        {"episode_number": 5, "name": " ", "vote_average": 2.0, "vote_count": 1},
        {"episode_number": 5, "still_path": "not/url", "vote_average": 10.1,
         "vote_count": 100, "air_date": "2025-02-30"},
        {"episode_number": "6.9", "name": "x" * 210, "vote_average": 10,
         "vote_count": 2, "still_path": 123, "air_date": "2025-06-05"},
        {"episode_number": 0, "name": "invalid"}, {"episode_number": -2, "name": "invalid"},
        {"episode_number": True, "name": "invalid"}, {"episode_number": "bad", "name": "invalid"},
    ]


def english_rows():
    return [
        None, {"episode_number": 1, "name": "N/A"},
        {"episode_number": 1, "original_name": " English  One ",
         "vote_average": 1, "vote_count": 900, "still_path": "/must-not-use.jpg", "air_date": "2020-01-01"},
        {"episode_number": 1, "name": "Ignored later duplicate"},
        {"episode_number": 2, "name": "Do not replace original"},
        {"episode_number": 3, "name": "Do not add absent primary name"},
        {"episode_number": 4, "name": "NONE"},
        {"episode_number": 5, "name": "New English"},
        {"episode_number": 6, "name": "Do not replace localized"},
        {"episode_number": 7, "name": "Never invent a provider episode"},
    ]


def expected_rows():
    return {
        "1": {"still_path": "/new.jpg", "title": "English One", "rating": 9.2, "votes": 11},
        "2": {"still_path": "", "title": "Original Two", "rating": 8.0, "votes": 5},
        "3": {"still_path": ""},
        "4": {"still_path": ""},
        "5": {"still_path": "not/url", "title": "New English"},
        "6": {"still_path": "123", "title": "x" * 200, "rating": 10.0, "votes": 2},
    }


ROSTER = {"1": "", "2": "2024-02-29", "3": "2035-09-10", "4": "", "5": "", "6": "2025-06-05"}


class EpisodeProjectionTests(unittest.TestCase):
    def test_duplicates_malformed_local_and_english_rows_have_original_semantics(self):
        listed, english = localized_rows(), english_rows()
        original_listed, original_english = deepcopy(listed), deepcopy(english)
        raw, titles, missing = ep.tmdb_episode_titles(listed)
        self.assertEqual(raw, [row for row in listed if isinstance(row, dict)])
        self.assertEqual(titles, {1: "", 2: "Original Two", 3: "", 4: "", 5: "", 6: "x" * 200})
        self.assertEqual(missing, {1, 4, 5})
        before_titles = titles.copy()
        merged = ep.tmdb_english_titles(english, titles, missing)
        self.assertEqual(merged, {1: "English One", 2: "Original Two", 3: "", 4: "", 5: "New English", 6: "x" * 200})
        self.assertEqual(titles, before_titles)
        self.assertEqual(ep.tmdb_episode_rows(raw, merged), expected_rows())
        self.assertEqual(ep.tmdb_episode_roster(raw), ROSTER)
        self.assertEqual(listed, original_listed)
        self.assertEqual(english, original_english)

    def test_empty_and_still_job_selection_preserve_order_and_coercion(self):
        self.assertEqual(ep.tmdb_episode_titles([]), ([], {}, set()))
        self.assertEqual(ep.tmdb_english_titles([], {}, set()), {})
        self.assertEqual(ep.tmdb_episode_rows([], {}), {})
        self.assertEqual(ep.tmdb_episode_roster([]), {})
        rows = {
            "1": {"still_path": "/first.jpg"},
            "2.9": {"still_path": "/second.jpg"},
            "2": {"still_path": "/duplicate.jpg"},
            "3": {"still_path": "https://invalid/image.jpg"},
            "0": {"still_path": "/zero.jpg"},
            "bad": {"still_path": "/bad.jpg"},
            "4": None, "5": {"still_path": ""},
        }
        self.assertEqual(ep.tmdb_still_jobs(7, 0, rows), [
            ("1", "/first.jpg", "still_7_0_1.jpg"),
            ("2", "/second.jpg", "still_7_0_2.jpg"),
            ("2", "/duplicate.jpg", "still_7_0_2.jpg")])
        self.assertEqual(ep.tmdb_still_jobs(7, 2, rows, [2]), [
            ("2", "/second.jpg", "still_7_2_2.jpg"),
            ("2", "/duplicate.jpg", "still_7_2_2.jpg")])
        self.assertEqual(ep.tmdb_still_jobs(0, 0, rows, ["malformed"]), [])
        with self.assertRaises(ValueError):
            ep.tmdb_still_jobs(7, 2, rows, ["malformed"])


class EpisodeServiceBoundaryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.service = tmdb.MetadataService({"control_dir": temp.name})
        self.service._token = lambda: "offline-test"

    def test_legacy_http_injection_fallback_auth_locale_and_timestamp(self):
        svc = self.service
        with patch("tmdb.http_json", side_effect=[{"episodes": localized_rows()}, {"episodes": english_rows()}]) as get, \
                patch("tmdb.time.time", return_value=12345):
            result = svc._fetch_episode_ratings(77, 2, svc.cache_epoch)
        self.assertEqual(result, {"updated": 12345, "episodes": expected_rows(), "roster": ROSTER})
        self.assertEqual([urlparse(call.args[0]).path for call in get.call_args_list],
                         ["/3/tv/77/season/2", "/3/tv/77/season/2"])
        self.assertEqual([parse_qs(urlparse(call.args[0]).query)["language"] for call in get.call_args_list],
                         [["ru-RU"], ["en-US"]])
        self.assertTrue(all(call.args[1] == {"Authorization": "Bearer offline-test"}
                            and call.kwargs["timeout"] == svc.timeout for call in get.call_args_list))
        self.assertIsNone(svc.last_error)

    def test_no_en_fallback_when_already_en_or_name_field_absent(self):
        svc = self.service
        svc.language = "en"
        with patch("tmdb.http_json", return_value={"episodes": localized_rows()}) as get:
            result = svc._fetch_episode_ratings(77, 2, svc.cache_epoch)
        get.assert_called_once()
        self.assertEqual(parse_qs(urlparse(get.call_args.args[0]).query)["language"], ["en-US"])
        self.assertNotIn("title", result["episodes"]["1"])
        self.assertEqual(result["roster"], ROSTER)
        svc.language = "ru"
        with patch("tmdb.http_json", return_value={"episodes": [
            {"episode_number": 3}, {"episode_number": 4, "original_name": "Original"}]}) as get:
            result = svc._fetch_episode_ratings(77, 2, svc.cache_epoch)
        get.assert_called_once()
        self.assertEqual(result["episodes"], {"3": {"still_path": ""}, "4": {
            "still_path": "", "title": "Original"}})

    def test_malformed_provider_failure_and_failed_fallback_contract(self):
        svc = self.service
        for invalid in (None, [], {}, {"episodes": {}}, {"episodes": None}):
            with self.subTest(data=invalid), patch("tmdb.http_json", return_value=invalid):
                self.assertIsNone(svc._fetch_episode_ratings(77, 2, svc.cache_epoch))
                self.assertEqual(svc.last_error, "bad_episode_payload")
        with patch("tmdb.http_json", side_effect=tmdb.ProviderError("HTTP 404")), \
                patch("tmdb.time.time", return_value=999):
            self.assertEqual(svc._fetch_episode_ratings(77, 2, svc.cache_epoch), {"updated": 999, "episodes": {}})
        with patch("tmdb.http_json", side_effect=tmdb.ProviderError("HTTP 429")):
            self.assertIsNone(svc._fetch_episode_ratings(77, 2, svc.cache_epoch))
            self.assertEqual(svc.last_error, "HTTP 429")
        primary = {"episodes": [{"episode_number": 1, "name": "", "vote_average": 8.1,
                                "vote_count": 3, "air_date": "2025-03-01"}]}
        for failed in (None, {"episodes": "invalid"}, tmdb.ProviderError("HTTP 500")):
            svc.last_error = "prior error"
            with self.subTest(fallback=type(failed).__name__), patch("tmdb.http_json", side_effect=[primary, failed]) as get:
                result = svc._fetch_episode_ratings(77, 2, svc.cache_epoch)
            self.assertEqual(get.call_count, 2)
            self.assertEqual(result["episodes"], {"1": {"still_path": "", "rating": 8.1, "votes": 3}})
            self.assertEqual(result["roster"], {"1": "2025-03-01"})
            self.assertEqual(svc.last_error, "prior error")
        svc._token = lambda: ""
        with patch("tmdb.http_json") as get:
            self.assertIsNone(svc._fetch_episode_ratings(77, 2, svc.cache_epoch))
            self.assertEqual(svc.last_error, "no_token")
        get.assert_not_called()

    def test_epoch_invalidated_after_either_http_request_discards_result(self):
        svc = self.service
        for invalidate_on in (1, 2):
            calls = []
            def reply(*args, **kwargs):
                calls.append(args[0])
                if len(calls) == invalidate_on:
                    svc._epoch += 1
                return {"episodes": [{"episode_number": 1, "name": ""}]}
            with self.subTest(invalidate_on=invalidate_on), patch("tmdb.http_json", side_effect=reply):
                self.assertIsNone(svc._fetch_episode_ratings(77, 2, svc.cache_epoch))
            self.assertEqual(len(calls), invalidate_on)
