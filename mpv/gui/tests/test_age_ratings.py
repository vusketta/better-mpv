"""Synthetic, offline age certificate validation, cache and hydration checks."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from age_ratings import (KNOWN_TTL, MAX_ACTIVE, UNKNOWN,
                         UNKNOWN_TTL, FAILURE_TTL, details_fields, metadata_record,
                         normalize_ru, response_rating, response_fact, metadata_fact, VERSION)
from config import load_settings
from tmdb import MetadataService, ProviderError
from viewmodel import build_show_card


def movie_payload(number, *ratings):
    return {"id": number, "results": [
        {"iso_3166_1": "RU", "release_dates": [{"certification": r} for r in ratings]},
        {"iso_3166_1": "US", "release_dates": [{"certification": "PG-13"}]},
    ]}


def tv_payload(number, rating):
    return {"id": number, "results": [
        {"iso_3166_1": "RU", "rating": rating},
        {"iso_3166_1": "US", "rating": "TV-MA"},
    ]}


class AgeRatingParserTests(unittest.TestCase):
    def test_ru_first_and_conservative_multiple_releases(self):
        for value in ("0+", "6+", "12+", "16+", "18+"):
            self.assertEqual(normalize_ru(" " + value + " "), value)
        for value in ("PG-13", "R", "12", 12, "18 +", "", None, "18+ (RU)", "TV-MA"):
            self.assertIsNone(normalize_ru(value))
        self.assertEqual(response_rating("movie", movie_payload(123, "12+", "16+", "6+")), "16+")
        self.assertEqual(response_rating("tv", tv_payload(123, "6+")), "6+")
        self.assertEqual(response_rating("movie", {"results": [
            {"iso_3166_1": "US", "release_dates": [{"certification": "18+"}]}]}), UNKNOWN)
        self.assertEqual(response_rating("movie", movie_payload(1, "", "NR")), "16+")
        self.assertEqual(response_fact("movie", movie_payload(1, "", "NR"))[2:], ("US", "PG-13"))
        self.assertEqual(response_rating("tv", {"results": []}), UNKNOWN)
        self.assertEqual(response_rating("tv", {"results": [
            {"iso_3166_1": "RU", "rating": "12+"},
            {"iso_3166_1": "RU", "rating": "18+"}]}), "18+")
        # No guessing from adult, language, genre, unsupported or another market.
        self.assertEqual(response_rating("tv", {"adult": True, "original_language": "ru",
                                                "genre_ids": [16], "results": []}), UNKNOWN)
        for malformed in (None, {}, {"results": None}, {"results": [None]},
                          {"results": [{"iso_3166_1": "RU"}]},
                          {"results": [{"iso_3166_1": "RU", "rating": 18}]},
                          {"results": [{"iso_3166_1": "ru", "rating": "18+"}]}):
            self.assertIsNone(response_rating("tv", malformed))
        self.assertIsNone(response_rating("movie", {"results": [
            {"iso_3166_1": "RU", "release_dates": [{"certification": 16}]}]}))

    def test_international_bands_provenance_no_guessing(self):
        for original, band in (("TV-Y", "0+"), ("TV-G", "0+"), ("TV-Y7", "12+"),
                               ("TV-PG", "12+"), ("TV-14", "16+"), ("TV-MA", "18+")):
            fact = response_fact("tv", {"results": [{"iso_3166_1": "US", "rating": original}]}, 1)
            self.assertEqual(fact, (band, 1, "US", original))
        # Do not let an unsupported foreign region or a movie code masquerade
        # as a US television rating; adapt only explicit mapped certificates.
        for region, rating in (("FR", "18+"), ("US", "R"), ("JP", "R18+"), ("GB", "bad")):
            self.assertEqual(response_rating("tv", {"results": [{"iso_3166_1": region, "rating": rating}]}), UNKNOWN)
        fact = response_fact("tv", {"results": [{"iso_3166_1": "US", "rating": "TV-14"},
                                               {"iso_3166_1": "GB", "rating": "18"}]})
        self.assertEqual((fact.rating, fact.region, fact.label), ("18+", "GB", "18"))
        # RU is authoritative even when another market has a higher code.
        fact = response_fact("tv", tv_payload(1, "6+"))
        self.assertEqual((fact.rating, fact.region, fact.label), ("6+", "RU", "6+"))


    def test_incomplete_foreign_row_does_not_destroy_known_ru_or_create_unknown(self):
        malformed = {"iso_3166_1": "GB", "rating": None}
        known = {"iso_3166_1": "RU", "rating": "12+"}
        self.assertEqual(response_rating("tv", {"results": [malformed, known]}), "12+")
        self.assertIsNone(response_rating("tv", {"results": [malformed]}))
        self.assertIsNone(response_rating("tv", {"results": [{"iso_3166_1": "RU", "rating": None},
                                                           {"iso_3166_1": "US", "rating": "TV-14"}]}))


    def test_appended_metadata_requires_exact_type_region_and_valid_stamp(self):
        now = 1000000
        data = {"id": 123, "release_dates": movie_payload(123, "12+", "16+")}
        fields = details_fields("movie", 123, data, now)
        self.assertEqual(fields, {"age_rating": "16+", "age_rating_region": "RU",
                                  "age_rating_checked_at": now, "age_rating_label": "16+",
                                  "age_rating_version": VERSION})
        self.assertEqual(details_fields("movie", 456, data, now), {})
        self.assertEqual(details_fields("tv", 123, data, now), {})
        self.assertEqual(details_fields("movie", 123, {"id": 123}, now), {})
        self.assertEqual(details_fields("movie", 123, {"id": 123,
                         "release_dates": movie_payload(456, "18+")}, now), {})
        entry = dict(fields, tmdb_id=123, media_type="movie")
        self.assertEqual(metadata_record(entry, "movie", 123, now), ("16+", now))
        self.assertIsNone(metadata_record(entry, "tv", 123, now))
        self.assertIsNone(metadata_record(entry, "movie", 456, now))
        self.assertIsNone(metadata_record(dict(entry, age_rating_region="US"), "movie", 123, now))
        self.assertIsNone(metadata_record(entry, "movie", 123, now + KNOWN_TTL + 1))
        self.assertIsNone(metadata_record(dict(entry, age_rating_checked_at=10**1000), "movie", 123, now))


class AgeRatingsServiceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.settings = load_settings(tmp.name, tmp.name)
        self.service = MetadataService(self.settings)
        self.service._token = lambda: "offline"
        self.cache = self.service.age_ratings

    def test_typed_lookup_cache_and_no_network_after_clear_without_token(self):
        def fake(url, headers, timeout):
            if "/movie/123/" in url:
                return movie_payload(123, "12+", "16+")
            if "/tv/123/" in url:
                return tv_payload(123, "6+")
            self.fail(url)

        self.assertIsNone(self.cache.peek("movie", 123))
        self.assertFalse((self.service.cache_dir / "pick-pages-v1.sqlite").exists())
        with patch("tmdb.http_json", side_effect=fake) as get:
            self.assertEqual(self.cache.lookup("movie", 123), "16+")
            self.assertEqual(self.cache.lookup("tv", 123), "6+")
            self.assertEqual(self.cache.lookup("movie", 123), "16+")
            self.assertEqual(get.call_count, 2)
            self.assertIn("/movie/123/release_dates", get.call_args_list[0].args[0])
            self.assertIn("/tv/123/content_ratings", get.call_args_list[1].args[0])
        # Persist only public typed data, usable offline in a fresh service.
        other = MetadataService(self.settings)
        other._token = lambda: ""
        with patch("tmdb.http_json", side_effect=AssertionError("network forbidden")):
            self.assertEqual(other.age_ratings.cached("movie", 123), "16+")
            self.assertEqual(other.age_ratings.cached("tv", 123), "6+")
            self.assertIsNone(other.age_ratings.cached("movie", 999))
            self.assertEqual(other.age_ratings.lookup("movie", 123), "16+")
            self.assertEqual(other.age_ratings.lookup("tv", 123), "6+")
            other.clear_cache()
            self.assertIsNone(other.age_ratings.peek("movie", 123))
            self.assertIsNone(other.age_ratings.lookup("movie", 123))

    def test_unknown_and_failed_lookups_are_distinct_with_separate_ttls(self):
        now = 1000000.0
        with patch("age_ratings.time.time", return_value=now), \
             patch("tmdb.http_json", side_effect=[{"id": 1, "results": []},
                   ProviderError("temporary"), tv_payload(3, "12+")]) as get:
            self.assertEqual(self.cache.lookup("tv", 1), UNKNOWN)
            self.assertEqual(self.cache.lookup("tv", 1), UNKNOWN)
            self.assertIsNone(self.cache.lookup("tv", 2))
            self.assertIsNone(self.cache.lookup("tv", 2))
            # Wrong response ID cannot be cached as 'unknown'.
            self.assertIsNone(self.cache.lookup("tv", 4))
            self.assertEqual(get.call_count, 3)
        with patch("age_ratings.time.time", return_value=now + FAILURE_TTL + 1), \
             patch("tmdb.http_json", return_value=tv_payload(2, "12+")) as get:
            self.assertEqual(self.cache.lookup("tv", 2), "12+")
            self.assertEqual(self.cache.lookup("tv", 1), UNKNOWN)
            self.assertEqual(get.call_count, 1)
        with patch("age_ratings.time.time", return_value=now + UNKNOWN_TTL + 1), \
             patch("tmdb.http_json", return_value=tv_payload(1, "16+")) as get:
            self.assertEqual(self.cache.lookup("tv", 1), "16+")
            self.assertEqual(get.call_count, 1)

    def test_fresh_local_metadata_is_used_and_newer_fact_overrides_lookup(self):
        now = time.time()
        entry = dict(tmdb_id=123, media_type="movie", age_rating="12+",
                     age_rating_region="RU", age_rating_checked_at=now)
        self.service._meta["shows"]["movie:example"] = entry
        self.service._token = lambda: ""
        with patch("tmdb.http_json", side_effect=AssertionError("network forbidden")):
            self.assertEqual(self.cache.lookup("movie", 123), "12+")
            self.assertIsNone(self.cache.lookup("tv", 123))
            self.assertEqual(self.cache.peek("movie", 123, entry), "12+")
            entry.update(age_rating="16+", age_rating_checked_at=time.time())
            self.assertEqual(self.cache.lookup("movie", 123), "16+")
            # An unrelated region never moves into the certificate facet.
            entry = dict(tmdb_id=456, media_type="movie", age_rating="18+",
                         age_rating_region="US", age_rating_checked_at=now)
            self.service._meta["shows"]["movie:other"] = entry
            self.assertIsNone(self.cache.lookup("movie", 456))

    def test_legacy_unknown_is_refetched_and_foreign_provenance_survives_restart(self):
        now = time.time()
        self.service.cache_dir.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.service.cache_dir / "pick-pages-v1.sqlite")) as db, db:
            db.execute("CREATE TABLE age_certificates (category TEXT, media_id INTEGER, rating TEXT, stamp REAL)")
            db.executemany("INSERT INTO age_certificates VALUES (?, ?, ?, ?)",
                           [("tv", 1, "unknown", now), ("tv", 2, "6+", now)])
        self.service._meta["shows"]["tv:legacy"] = dict(tmdb_id=1, media_type="tv", age_rating="unknown",
                                                        age_rating_region="RU", age_rating_checked_at=now)
        with patch("tmdb.http_json", return_value={"id": 1, "results": [{"iso_3166_1": "US", "rating": "TV-14"}]}) as get:
            self.assertEqual(self.cache.lookup_fact("tv", 1)[2:], ("US", "TV-14"))
            self.assertEqual(self.cache.lookup("tv", 1), "16+")
            self.assertEqual(self.cache.lookup("tv", 2), "6+")
            get.assert_called_once()
        other = MetadataService(self.settings)
        with patch("tmdb.http_json", side_effect=AssertionError("network forbidden")):
            fact = other.age_ratings.cached_fact("tv", 1)
            self.assertEqual((fact.rating, fact.region, fact.label), ("16+", "US", "TV-14"))
        fields = details_fields("tv", 1, {"id": 1, "content_ratings": {"results": [{"iso_3166_1": "US", "rating": "TV-14"}]}})
        fact = metadata_fact(dict(fields, tmdb_id=1, media_type="tv"), "tv", 1)
        self.assertEqual((fact.rating, fact.region, fact.label), ("16+", "US", "TV-14"))


    def test_global_concurrency_and_duplicate_join(self):
        active = 0
        max_active = 0
        calls = []
        lock = threading.Lock()
        def fake(url, headers, timeout):
            nonlocal active, max_active
            number = int(url.split("/")[-2])
            with lock:
                active += 1
                max_active = max(max_active, active)
                calls.append(number)
            time.sleep(.04)
            with lock:
                active -= 1
            return tv_payload(number, "12+")
        ids = [1, 1, 1, 2, 3, 4, 5]
        start = threading.Barrier(len(ids))
        def lookup(number):
            start.wait(timeout=2)
            return self.cache.lookup("tv", number)
        with patch("tmdb.http_json", side_effect=fake), ThreadPoolExecutor(max_workers=len(ids)) as pool:
            self.assertEqual(list(pool.map(lookup, ids)), ["12+"] * len(ids))
        self.assertLessEqual(max_active, MAX_ACTIVE)
        self.assertEqual(calls.count(1), 1)
        self.assertEqual(set(calls), set(ids))

    def test_clear_and_cancel_fence_late_network_result(self):
        started = threading.Event()
        release = threading.Event()
        def fake(url, headers, timeout):
            started.set()
            self.assertTrue(release.wait(2))
            return tv_payload(1, "18+")
        with patch("tmdb.http_json", side_effect=fake), ThreadPoolExecutor(max_workers=1) as pool:
            job = pool.submit(self.cache.lookup, "tv", 1)
            self.assertTrue(started.wait(1))
            self.service.clear_cache()
            release.set()
            self.assertIsNone(job.result(timeout=2))
        self.assertIsNone(self.cache.peek("tv", 1))
        self.assertFalse((self.service.cache_dir / "pick-pages-v1.sqlite").exists())
        with patch("tmdb.http_json") as get:
            self.assertIsNone(self.cache.lookup("tv", 1, should_continue=lambda: False))
            self.assertIsNone(self.cache.lookup("tv", 1, deadline=time.monotonic() - 1))
            get.assert_not_called()

    def test_disk_memory_caps_and_elapsed_deadline(self):
        # A tiny temporary budget exercises eviction without thousands of writes.
        with patch("age_ratings.MEMORY_LIMIT", 2), patch("age_ratings.DISK_LIMIT", 3), \
             patch("tmdb.http_json", side_effect=lambda url, headers, timeout: tv_payload(
                 int(url.split("/")[-2]), "6+")):
            for number in range(1, 7):
                self.assertEqual(self.cache.lookup("tv", number), "6+")
        self.assertLessEqual(len(self.cache.memory), 2)
        with closing(sqlite3.connect(self.service.cache_dir / "pick-pages-v1.sqlite")) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM age_certificates_v2").fetchone()[0], 3)
        def late(url, headers, timeout):
            time.sleep(.45)
            return tv_payload(999, "18+")
        with patch("tmdb.http_json", side_effect=late) as get:
            self.assertIsNone(self.cache.lookup("tv", 999, deadline=time.monotonic() + .35))
            self.assertEqual(get.call_count, 1)
        self.assertIsNone(self.cache.peek("tv", 999))

    def test_hydration_uses_existing_detail_http_and_gui_reads_cache_only(self):
        raw = dict(id="manual:pick-movie-123", kind="movie", manual=True, folder="Synthetic",
                   episodes=[], seasons=[], episode_count=1)
        details = dict(id=123, title="Synthetic", genres=[], release_dates=movie_payload(123, "16+"))
        with patch("tmdb.http_json", return_value=details) as get:
            hydrated = self.service._fetch_metadata(raw, self.service.cache_epoch)
            self.assertEqual(get.call_count, 1)
            self.assertIn("/movie/123?", get.call_args.args[0])
            self.assertIn("append_to_response=release_dates", get.call_args.args[0])
        self.assertEqual(hydrated["age_rating"], "16+")
        self.service._meta["shows"][self.service.cache_key(raw)] = hydrated
        with patch("tmdb.http_json", side_effect=AssertionError("GUI path must not use network")), \
             patch.object(self.cache, "_disk", side_effect=AssertionError("GUI path must not open age DB")):
            self.assertEqual(build_show_card(raw, self.service)["ageRating"], "16+")
        # A provider refusal to include appended ratings must not erase a fresh
        # certificate or turn it into verified 'unknown'.
        without_append = dict(details)
        without_append.pop("release_dates")
        with patch("tmdb.http_json", return_value=without_append):
            refreshed = self.service._fetch_metadata(raw, self.service.cache_epoch)
        self.assertEqual(refreshed["age_rating"], "16+")
