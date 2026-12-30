"""Release completeness regressions, entirely synthetic/offline."""
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import anilist
import release_calendar
import release_discovery
from release_notifications import compare_schedule, CHANNELS
import tmdb
from tmdb import MetadataService
from PySide6.QtTest import QTest
from ui_fixture import WindowTests


class ProviderCompletenessTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.service = MetadataService({"control_dir": temp.name})
        self.today = date.today().isoformat()
        self.tomorrow = (date.today() + timedelta(days=1)).isoformat()

    def test_tmdb_announced_second_season_without_next_episode(self):
        meta = dict(tmdb_id=42, last_season=1, seasons=2, season_numbers=[1, 2],
                    season_air_dates={"2":self.tomorrow}, ongoing=True)
        season1 = {"episodes": [{"episode_number":12, "air_date":self.today}]}
        season2 = {"season_number":2, "episodes": [{"episode_number":1, "air_date":self.tomorrow}]}
        with patch("tmdb.http_json", side_effect=[season1, season2]) as get:
            result = self.service._schedule(meta, {}, "synthetic", self.service.cache_epoch)
        self.assertEqual(result["2"], {"1":self.tomorrow})
        self.assertEqual([x.args[0].rsplit("/", 1)[-1] for x in get.call_args_list], ["1", "2"])
        self.assertNotIn("schedule_error", meta)

    def test_tmdb_partial_season_retry_and_confirmed_null(self):
        meta = dict(tmdb_id=42, last_season=1, next_season=2, seasons=2, ongoing=True,
                    updated=time.time(), schedule_version=tmdb.CALENDAR_VERSION)
        old = {"schedule":{"1":{"1":self.today}, "2":{"2":self.tomorrow}}}
        with patch("tmdb.http_json", side_effect=[{"episodes":[]}, None]):
            meta["schedule"] = self.service._schedule(meta, old, "synthetic", self.service.cache_epoch)
        self.assertTrue(meta["schedule_error"])
        self.assertEqual(meta["schedule"]["2"], old["schedule"]["2"])
        show = {"folder":"Example"}
        self.service._meta["shows"][self.service.cache_key(show)] = meta
        self.assertFalse(self.service.needs_refresh(show, meta["updated"]+1))
        self.assertTrue(self.service.needs_refresh(show, meta["updated"]+tmdb.CALENDAR_RETRY+1))
        partial = {"episodes":[{"episode_number":1,"air_date":self.today},{"episode_number":0}]}
        with patch("tmdb.http_json", side_effect=[{"episodes":[]}, partial]):
            result = self.service._schedule(meta, old, "synthetic", self.service.cache_epoch)
        self.assertEqual(result["2"], {"1":self.today, "2":self.tomorrow})
        with patch("tmdb.http_json", side_effect=[{"episodes":[]},
                    {"episodes":[{"episode_number":2,"air_date":"not a date"}]}]):
            result = self.service._schedule(meta, old, "synthetic", self.service.cache_epoch)
        self.assertEqual(result["2"], old["schedule"]["2"])
        with patch("tmdb.http_json", side_effect=[{"episodes":[]},
                    {"episodes":[{"episode_number":2,"air_date":None}]}]):
            result = self.service._schedule(meta, old, "synthetic", self.service.cache_epoch)
        self.assertEqual(result["2"], {})

    def test_tmdb_episode_from_another_season(self):
        meta = dict(tmdb_id=42, last_season=2, ongoing=True)
        old = {"schedule": {"2": {"3": self.today}}}
        payload = dict(season_number=2, episodes=[
            dict(season_number=1, episode_number=3, air_date=self.tomorrow),
            dict(season_number=2, episode_number=4, air_date=self.tomorrow),
        ])
        with patch("tmdb.http_json", return_value=payload):
            result = self.service._schedule(meta, old, "synthetic", self.service.cache_epoch)
        self.assertEqual(result["2"], {"3": self.today, "4": self.tomorrow})
        self.assertTrue(meta["schedule_error"])

    def test_tmdb_air_date_refreshes_at_hourly_interval(self):
        show = {"folder":"Example"}
        now = time.time()
        meta = dict(updated=now-3601, status="Returning Series", ongoing=True, schedule={},
                    schedule_version=tmdb.CALENDAR_VERSION, next_air_date=self.today)
        self.service._meta["shows"][self.service.cache_key(show)] = meta
        self.assertTrue(self.service.needs_refresh(show, now))
        meta["next_air_date"] = self.tomorrow
        self.assertFalse(self.service.needs_refresh(show, now))
        meta.pop("next_air_date")
        meta["schedule"] = {"2":{"1":self.today}}
        self.assertTrue(self.service.needs_refresh(show, now))
        meta["schedule"] = ["malformed"]
        meta["season_air_dates"] = 17
        self.assertFalse(self.service.needs_refresh(show, now))

    def test_confirmed_season_announcement_without_fabricated_episode(self):
        show = dict(id="a", kind="series", watched_count=1)
        random = dict(id="b", kind="series")
        view = dict(displayTitle="Synthetic", posterUrl="")
        seen = {"a":show, "b":random}
        views = {"a":view, "b":view}
        meta = dict(ongoing=True, last_season=1, last_episode=12, season_air_dates={"2":self.tomorrow})
        def collect():
            return release_calendar.rows(seen, views, lambda _:meta)
        rows = collect()
        event, = rows
        self.assertEqual((event["showId"],event["day"],event["season"],event["episode"]),
                         ("a",self.tomorrow,2,0))
        self.assertTrue(event["seasonPremiere"])
        self.assertFalse(event["aired"])
        self.assertFalse(event["path"])
        state, changes = compare_schedule({}, rows, date.today(), dict.fromkeys(CHANNELS,True))
        self.assertFalse(state)
        self.assertFalse(changes)
        meta["schedule"] = {"2":{"1":self.tomorrow}}
        event, = collect()
        self.assertEqual(event["episode"], 1)
        self.assertFalse(event.get("seasonPremiere", False))

    def test_invalid_cached_anilist_date_does_not_break_other_episodes(self):
        show = dict(id="a", kind="anime", manual=True)
        view = dict(displayTitle="Test", posterUrl="")
        link = dict(media=21, first=1, season=1, episode=1, localSeason=1, localEpisode=1)
        now = time.time()
        rows = release_calendar.rows({"a":show},{"a":view},lambda _: {},
            links={"a":link}, cache={"21":{"partial":True, "times":{"bad":100,"1":None,"2":int(now+3600)}}},
            now=now)
        self.assertEqual([r["episode"] for r in rows], [2])
        self.assertTrue(rows[0]["stale"])

    def test_finished_anilist_keeps_recent_airing_without_undated_pending(self):
        show = dict(id="a", kind="anime", manual=True)
        view = dict(displayTitle="Synthetic", posterUrl="")
        link = dict(media=21, first=1, season=1, episode=1, localSeason=1, localEpisode=1)
        now = time.time()
        rows = release_calendar.rows({"a":show},{"a":view}, lambda _:{}, links={"a":link},
                                     cache={"21":{"status":"FINISHED","times":{"1":int(now-3600)}}},now=now)
        event, = rows
        self.assertTrue(event["aired"])
        self.assertEqual(event["episode"],1)

    def test_anilist_missing_pagination_does_not_confirm_last_page(self):
        now = int(time.time())
        nodes = [dict(episode=n, airingAt=now+n*3600) for n in range(1, 26)]
        for info in (None, {}, {"hasNextPage": "false"}):
            page = dict(nodes=nodes, pageInfo=info)
            with self.subTest(info=info), patch("anilist.request", return_value={
                    "Media": dict(id=42, airingSchedule=page)}) as request:
                result = anilist.schedule(42)
                self.assertTrue(result.partial)
                self.assertEqual(len(result), 25)
                self.assertEqual(request.call_count, 1)
                self.assertEqual(result.retry_after, anilist.RETRY_DELAY)

    def test_anilist_pagination_recent_exact_id_and_rate_limit(self):
        now = int(time.time())
        def response(page):
            data = dict(id=42, status="RELEASING",
                airingSchedule={"nodes":[{"episode":page+1,"airingAt":now+page*3600}],
                                "pageInfo":{"hasNextPage":page==1}})
            payload = {"Media":data}
            if page == 1:
                payload["recent"] = {"airingSchedules":[
                    {"mediaId":42,"episode":1,"airingAt":now-3600},
                    {"mediaId":99,"episode":99,"airingAt":now-3600}]}
            return payload
        with patch("anilist.request", side_effect=lambda q,v:response(v["page"])) as get:
            result = anilist.schedule(42)
        self.assertEqual(set(result), {"1","2","3"})
        self.assertEqual([c.args[1]["page"] for c in get.call_args_list], [1,2])
        self.assertIn("perPage:25", get.call_args.args[0])
        self.assertFalse(result.partial)
        with patch("anilist.request", side_effect=[response(1),anilist.RateLimited(90)]):
            partial = anilist.schedule(42)
        self.assertEqual(set(partial), {"1","2"})
        self.assertTrue(partial.partial)
        self.assertEqual(partial.retry_after,90)
        with patch("anilist._next_slot",time.monotonic()+10),patch("anilist._request") as get:
            with self.assertRaises(anilist.RateLimited):
                anilist.request("synthetic",{})
            get.assert_not_called()


class CalendarCompletenessUiTests(WindowTests):
    def test_marked_new_season_visible_in_calendar_entrypoint(self):
        app = self.app
        marked = next(s for s in app._built_by_id.values() if s["folder"] == "Sample 00")
        unmarked = next(s for s in app._built_by_id.values() if s["folder"] == "Sample 17")
        today = date.today().isoformat()
        for show in (marked, unmarked):
            app.tmdb._meta["shows"][app.tmdb.cache_key(show)] = dict(
                tmdb_id=42 if show is marked else 43, ongoing=True,
                season_air_dates={"2":today}, schedule_version=tmdb.CALENDAR_VERSION,
                schedule={"1":{}}, last_season=1, last_episode=12)
        app.navigate("calendar")
        QTest.qWait(120)
        self.assertEqual(self.find("objectName","releaseFeed").property("count"),1)
        event, = app.calendarRows
        self.assertEqual(event["showId"],marked["id"])
        self.assertTrue(event["seasonPremiere"])
        for width,height in ((1020,700),(1400,900)):
            self.window.resize(width,height)
            QTest.qWait(80)
            self.assertEqual(self.find("objectName","releaseFeed").property("count"),1)

    def test_anilist_malformed_episode_keeps_previous_date(self):
        app = self.app
        client = app.anilist
        now = int(time.time())
        app.journal.save("anilist_cache", {"42": {"times": {"3": now+7200}, "updated": now}})
        nodes = [dict(episode=2, airingAt=now+3600), dict(episode=3, airingAt=None)]
        page = dict(nodes=nodes, pageInfo=dict(hasNextPage=False))
        with patch("anilist.request", return_value={"Media": dict(id=42, airingSchedule=page)}), \
                patch.object(app, "animeIds", return_value={42}), patch.object(client, "pump"):
            def refresh():
                result = anilist.schedule(42, include_titles=True)
                client.finish((client.generation, 42, None, result, 0))

            refresh()
            self.assertEqual(client.cache["42"]["times"], {"2": now+3600, "3": now+7200})
            self.assertTrue(client.cache["42"]["partial"])
            self.assertIn(42, client.pending)
            client.pending.pop(42)
            nodes.pop()
            refresh()
            self.assertEqual(client.cache["42"]["times"], {"2": now+3600})
            self.assertFalse(client.cache["42"].get("partial"))

    def test_anilist_partial_cache_retained_and_retries_bounded(self):
        app = self.app
        client = app.anilist
        now = int(time.time())
        app.journal.save("anilist_cache", {"42":{"times":{"3":now+7200},"updated":now}})
        times = anilist.ScheduleTimes({"2":now+3600})
        times.partial, times.retry_after = True, 60
        with patch.object(app,"animeIds",return_value={42}),patch.object(client,"pump"):
            client.finish((client.generation,42,None,(times,"",{}),0))
            entry = client.cache["42"]
            self.assertEqual(entry["times"],{"2":now+3600,"3":now+7200})
            self.assertTrue(entry["partial"])
            self.assertIn(42,client.pending)
            self.assertIn(42,client.failed)
            for _ in range(anilist.MAX_RETRIES):
                client.pending.pop(42,None)
                client.finish((client.generation,42,None,None,60))
            self.assertNotIn(42,client.pending)
            self.assertFalse(client.working)
            self.assertGreater(client.retry_at[42],time.monotonic())

    def test_large_related_library_rotates_bounded_seed_batches(self):
        discovery = self.app.discovery
        ids = range(1,release_discovery.MAX_SEEDS+3)
        seeds = {i:f"Seed {i}" for i in ids}
        first = set(range(1,release_discovery.MAX_SEEDS+1))
        discovery.opened = True
        discovery.signature = tuple(seeds)
        discovery.requested = first.copy()
        discovery.round_started = time.monotonic() - release_discovery.ROUND_DELAY - 1
        discovery.cache.update({i:(time.time(),[]) for i in first})
        with patch.object(discovery,"_context",return_value=(seeds,set(),0)):
            discovery.refresh(False)
            discovery.timer.stop()
            self.assertEqual(set(discovery.pending),set(ids)-first)
            self.assertEqual(discovery.data["remaining"],2)
        discovery.setActive(False)
