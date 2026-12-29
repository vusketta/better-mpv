from datetime import date
from pathlib import Path
from unittest import TestCase

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from journal import Journal
from release_notifications import CHANNELS, STATE, compare_schedule, compare_files, summary
from ui_fixture import WindowTests


class NotificationTests(TestCase):
    def events(self, previous, **values):
        row = dict(day="2030-01-08", showId="a", season=2, episode=1, title="Example",
                   timestamp=0, aired=False)
        row.update(values)
        return compare_schedule(previous, [row], date(2030, 1, 8), dict.fromkeys(CHANNELS, True))

    def test_rebinding_starts_a_new_schedule(self):
        before, _ = self.events({}, timestamp=1894100000, animeId=42)
        after, events = self.events(before, timestamp=1894103600, animeId=43)
        self.assertFalse(events)
        self.assertEqual(self.events(after, timestamp=1894103600, animeId=43, aired=True)[1][0][0],
                         "notifyRelease")
        self.assertFalse(self.events({"a/2/1": ["2030-01-08", 0, True]}, tmdbId=12, aired=True)[1])

    def test_date_only_anilist_premiere_is_not_a_tmdb_reschedule(self):
        before, _ = self.events({}, animeId=42, tmdbId=42, animePremiere=True)
        changed = dict(day="2030-01-09", animeId=43, tmdbId=42, animePremiere=True)
        self.assertFalse(self.events(before, **changed)[1])
        self.assertFalse(self.events(before, day="2030-01-09", animeId=42, tmdbId=42)[1])
        self.assertEqual(self.events(before, **dict(changed, animeId=42))[1][0][0], "notifyMove")

    def test_move_then_release_once(self):
        before, changes = self.events({}, day="2030-01-11")
        self.assertEqual(changes, [])
        moved, changes = self.events(before)
        self.assertEqual(changes, [("notifyMove", "Example · S2 E1 · 11.01.2030 → 08.01.2030")])
        self.assertFalse(self.events(moved)[1])
        done, changes = self.events(moved, aired=True)
        self.assertEqual(changes, [("notifyRelease", "Example · S2 E1")])
        self.assertFalse(self.events(done, aired=True)[1])
        self.assertFalse(self.events(moved, aired=True, finished=True)[1])
        self.assertFalse(self.events(done, day="2030-01-09")[1])

    def test_precise_airtime_and_source_fallback(self):
        before, _ = self.events({}, timestamp=1894100000)
        self.assertFalse(self.events(before, day="2030-01-09", timestamp=1894100000)[1])
        self.assertFalse(self.events(before, day="2030-01-09")[1])
        moved, changes = self.events(before, timestamp=1894103600, clock="21:30")
        self.assertEqual(changes[0][0], "notifyMove")
        self.assertIn("21:30", changes[0][1])
        self.assertEqual(self.events(moved, timestamp=1894103600, aired=True)[1][0][0], "notifyRelease")

    def test_returning_drive_and_new_root(self):
        ep = dict(id="one", season=1, episode=1)
        show = dict(root="Example", kind="series", id="a", episodes=[ep], watched_count=1)
        built = dict(roots=[dict(path="Example", exists=True)], shows=[show])
        def scan(previous, prefs=None):
            return compare_files(previous, built, {"a": dict(displayTitle="Title")}, lambda _: {}, {"release_tracking": prefs or {}})
        known, changes = scan({})
        self.assertFalse(changes)
        ep["offline"] = True
        missing, changes = scan(known)
        self.assertFalse(changes)
        ep["offline"] = False
        self.assertFalse(scan(missing)[1])
        show["episodes"].append(dict(id="two", season=1, episode=2))
        self.assertFalse(scan(known, {"a": False})[1])
        self.assertEqual(scan(known)[1], [("notifyFile", "Title · S1 E2")])
        show["watched_count"] = 0
        self.assertEqual(scan(known)[1], [])
        self.assertFalse(self.events({}, related=True)[0])

    def test_batch_of_new_episodes_checks_interest_once_per_show(self):
        from unittest.mock import Mock
        episodes = [dict(id="new", season=1, episode=1)]
        built = dict(roots=[dict(path="Example", exists=True)], shows=[
            dict(root="Example", id="a", kind="series", episodes=episodes, watched_count=1)])
        views = {"a": dict(displayTitle="Title")}
        known, _ = compare_files({}, built, views, lambda _: {})
        episodes.extend(dict(id=f"new-{n}", season=1, episode=n) for n in range(2, 102))
        metadata = Mock(return_value={})
        _, events = compare_files(known, built, views, metadata)
        self.assertEqual(len(events), 100)
        self.assertEqual(metadata.call_count, 1)

    def test_multiple_changes_form_one_short_message(self):
        title, text = summary([("notifyFile", "Episode")] * 10)
        self.assertIn("10", title)
        self.assertIn("8", text)
        self.assertEqual(len(text.splitlines()), 3)


class NotificationWindowTests(WindowTests):
    def test_settings_new_file_and_restart(self):
        app = self.app
        sent = []
        app.alerts.message.connect(lambda *args: sent.append(args))
        self.assertFalse(app.alerts.enabled())
        app.navigate("settings")
        QTest.qWait(70)
        self.click(self.find("objectName", "settings-tab-4"))
        button = self.find("objectName", "testNotification")
        self.assertFalse(button.isEnabled())
        toggle = self.find("objectName", "setting-notifyFile")
        toggle.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key_Space)
        QTest.qWait(50)
        self.assertTrue(button.isEnabled())
        self.assertFalse(sent)
        self.click(button)
        self.assertEqual(sent.pop()[0], "BetterMPV")
        Path(self.first).with_name("S01E02.mkv").touch()
        app._reload_library(True)
        app.alerts.check()
        self.assertEqual(len(sent), 1)
        self.assertIn("S1 E2", sent[0][1])
        self.assertNotIn(STATE, app.journal.backup_data()["options"])
        app.journal = Journal(app.settings["control_dir"])
        app.alerts.file_revision = None
        app._reload_library(True)
        app.alerts.check()
        self.assertEqual(len(sent), 1)
        app.setFeature("notifyFile", False)
        Path(self.first).with_name("S01E03.mkv").touch()
        app._reload_library(True)
        app.setFeature("notifyFile", True)
        self.assertEqual(len(sent), 1)

    def test_subscriptions_and_independent_channels(self):
        app = self.app
        received = []
        app.alerts.message.connect(lambda *args: received.append(args))
        show = next(s for s in app._built_by_id.values() if s["folder"] == "Sample 00")
        key = app.tmdb.cache_key(show)
        meta = dict(ongoing=True, next_season=3, next_episode=1, next_air_date="2098-01-02")
        app.tmdb._meta["shows"][key] = meta
        app.setFeature("notifyMove", True)
        meta["next_air_date"] = "2098-01-03"
        app.calendarChanged.emit()
        self.wait_for(lambda: len(received) == 1)
        self.assertIn("03.01.2098", received[0][1])
        app.setReleaseTracking(show["id"], False)
        meta["next_air_date"] = "2098-01-04"
        app.alerts.check()
        self.assertEqual(len(received), 1)
        app.setReleaseTracking(show["id"], True)
        app.setFeature("notifyRelease", True)
        app.setFeature("notifyMove", False)
        meta.update(next_air_date=date.today().isoformat())
        app.alerts.check()
        self.assertEqual(len(received), 1)
        meta.update(last_air_date=date.today().isoformat(), last_season=3, last_episode=1)
        app.alerts.check()
        self.assertEqual(len(received), 2)
        self.assertIn("S3 E1", received[1][1])
