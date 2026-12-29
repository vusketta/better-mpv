from unittest import TestCase

from release_calendar import rows


class ReleaseCalendarTests(TestCase):
    def events(self, episodes, **meta):
        show = dict(id="a", kind="anime", episodes=episodes, watched_count=1)
        view = dict(displayTitle="Example", posterUrl="")
        return rows({"a": show}, {"a": view}, lambda _: dict(ongoing=True, **meta))

    def test_only_available_copy_and_invalid_numbers(self):
        ep = dict(season=1, episode=1, path="new.mkv")
        day = "2099-01-01"
        schedule = {"1": {"1": day, "0": day, "9" * 5000: day}, "0": {"1": day}}
        row, = self.events([dict(ep, missing=True, path="old.mkv"), ep], schedule=schedule)
        self.assertEqual(row["path"], "new.mkv")

    def test_batch_and_changed_date(self):
        events = self.events([], schedule={"2": {"1": "2099-01-03", "2": "2099-01-04"}},
                             next_season=2, next_episode=1, next_air_date="2099-01-04")
        self.assertEqual([(e["episode"], e["day"]) for e in events],
                         [(1, "2099-01-04"), (2, "2099-01-04")])
        self.assertFalse(any(e["aired"] for e in events))

    def test_no_guessing_or_launching_unavailable_files(self):
        ep = dict(season=1, episode=1, path="a.mkv")
        for files in ([ep, ep], [dict(ep, missing=True)], [dict(ep, offline=True)],
                      [dict(ep, filename="OVA.mkv")], [dict(ep, season=2)]):
            aired, pending = self.events(files, last_season=1, last_episode=1,
                                         last_air_date="2020-04-04")
            self.assertTrue(aired["aired"])
            self.assertFalse(aired["path"])
            self.assertFalse(pending["day"])

    def test_watched_and_missing_preserves_history(self):
        ep = dict(season=2, episode=3, path="b.mkv", missing=True, progress={"finished": True})
        event = self.events([ep], schedule={"2": {"3": "2021-01-01"}})[0]
        self.assertTrue(event["finished"])
        self.assertFalse(event["path"])
        self.assertFalse(event["aired"])

    def test_anime_tracking_follows_metadata_and_manual_link(self):
        show = dict(id="local", kind="anime", linked_id="manual")
        meta = dict(tmdb_id=33, ongoing=True, next_season=1, next_episode=1, next_air_date="2099-01-01")
        views = {"local": dict(displayTitle="Anime", posterUrl="")}

        def calendar(prefs):
            return rows({"local": show}, views, lambda _: meta, prefs)

        self.assertEqual(len(calendar({})), 1)
        self.assertFalse(calendar({"manual": False}))
        self.assertFalse(calendar({"tv:33": False}))
        self.assertFalse(calendar({"manual": False, "tv:33": True}))
        self.assertFalse(calendar({"local": False}))

    def test_interest_is_explicit_and_optout_beats_all_aliases(self):
        meta = dict(tmdb_id=33, ongoing=True, next_season=1, next_episode=1, next_air_date="2099-01-01")
        views = {"local": dict(displayTitle="Example", posterUrl=""), "other": dict(displayTitle="Same", posterUrl="")}
        show = dict(id="local", kind="series", episodes=[])
        other = dict(id="other", kind="series", episodes=[])
        def calendar(options):
            return rows({"local": show, "other": other}, views, lambda _: dict(meta, tmdb_id=33 if _ is show or _.get("id") == "local" else 44),
                        options=options)
        self.assertEqual(calendar({}), [])
        self.assertEqual(len(calendar({"watchlist": ["local"]})), 1)
        self.assertFalse(calendar({"watchlist": ["local"], "release_tracking": {"tv:33": False}}))
        self.assertEqual(len(calendar({"release_tracking": {"local": True}})), 1)
        self.assertEqual(len(calendar({"myRatings": {"local": 9}})), 1)
        self.assertFalse(calendar({"myRatings": {"local": 2}}))
        show["episodes"] = [dict(progress={"position": 60})]
        self.assertEqual(len(calendar({})), 1)
        show["linked_id"] = "manual:synthetic"
        self.assertFalse(calendar({"release_tracking": {"local": True, "manual:synthetic": False}}))

    def test_bulk_calendar_indexes_watchlist_only_once(self):
        class Counted(list):
            reads = 0
            def __iter__(self):
                self.reads += 1
                return super().__iter__()

        watchlist = Counted(("id-4", "id-7", "id-51"))
        options = {"watchlist": watchlist}
        shows = {f"id-{n}": dict(id=f"id-{n}", kind="series") for n in range(100)}
        views = {k: dict(displayTitle=k, posterUrl="") for k in shows}
        events = rows(shows, views, lambda _: dict(ongoing=True, next_season=1,
                      next_episode=1, next_air_date="2099-01-01"), options=options)
        self.assertCountEqual([e["showId"] for e in events], watchlist)
        # One iteration to construct the index and one for the assertion.
        self.assertEqual(watchlist.reads, 2)
        self.assertIs(options["watchlist"], watchlist)

    def test_tracking_profile_and_backup(self):
        from tempfile import TemporaryDirectory
        from journal import Journal
        with TemporaryDirectory() as folder:
            journal = Journal(folder)
            journal.save("release_tracking", {"tv:33": False})
            saved = journal.backup_data()
            reopened = Journal(folder)
            self.assertFalse(reopened.options["release_tracking"]["tv:33"])
            reopened.save("release_tracking", {"tv:33": True})
            reopened.restore(saved, before_replace=lambda _: None)
            self.assertFalse(reopened.options["release_tracking"]["tv:33"])
            saved["options"]["release_tracking"]["tv:33"] = "false"
            with self.assertRaises(ValueError):
                reopened.validate_backup(saved)
