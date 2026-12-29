"""Synthetic regression tests for stable, read-only MediaLibrary projections."""
from copy import deepcopy
import logging
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import bridge
import media
import viewmodel as vm


def entry(key, **overrides):
    return dict(dict(id=key, title=key, kind="series", url="", added=1,
                     watched=False, watched_at=0), **overrides)


def source():
    return dict(id="local", folder="Local title", root="Z:/synthetic", show_dir="Z:/synthetic/Local",
                kind="series", episode_count=1,
                seasons=[dict(season=1, watched_count=0, started_count=0)],
                episodes=[dict(path="Z:/synthetic/Local/S01E01.mkv", filename="S01E01.mkv",
                               season=1, episode=1, id="episode:1", label="E1")])


class JournalStub:
    """Every query returns fresh rows; links annotate them just as Journal does."""
    def __init__(self):
        self.entries = [entry("manual:standalone"), entry("manual:linked", pending_link="local")]

    def merge(self, *args):
        pass

    def manual_entries(self):
        return deepcopy(self.entries)

    def linked_entries(self, entries, catalog, aliases, progress):
        by_id = {show["id"]: show for show in catalog}
        linked = {}
        for item in entries:
            target = item.get("pending_link")
            if target in by_id and by_id[target]["kind"] == item["kind"]:
                linked[target] = item
        return linked


class ProjectionReuseTests(unittest.TestCase):
    def setUp(self):
        self.library = media.MediaLibrary({})
        self.library.journal = self.journal = JournalStub()
        self.raw = dict(roots=[], shows=[source()], episode_count=1)
        self.library._raw = self.raw
        self.progress = {}
        resolved = patch.object(media, "_resolve_all_progress",
                                side_effect=lambda *args, **kwargs: (deepcopy(self.progress), {}))
        resolved.start()
        self.addCleanup(resolved.stop)

    def build(self):
        return {show["id"]: show for show in self.library.build(reuse_scan=True)["shows"]}

    def test_unchanged_manual_and_linked_cards_keep_identity(self):
        self.journal.entries.extend(entry(f"manual:{i}") for i in range(98))
        before, after = self.build(), self.build()
        self.assertEqual(len(before), 100)
        self.assertEqual(before, after)
        for key in before:
            self.assertIs(before[key], after[key])
        self.assertEqual(after["local"]["linked_id"], "manual:linked")
        self.assertNotIn("manual:linked", after)

    def test_manual_changes_rebuild_only_affected_card(self):
        before = self.build()
        manual = self.journal.entries[0]
        for name, value, projected, expected in (
            ("title", "Changed", "folder", "Changed"),
            ("kind", "anime", "kind", "anime"),
            ("url", "https://example.invalid/title", "manual_url", "https://example.invalid/title"),
            ("added", 15, "added", 15),
            ("watched_at", 22, "manual_watched_at", 22),
            ("watched", True, "watched_count", 1),
            ("pending_link", "missing", "pending_link", "missing"),
            ("rejected", ["another"], "rejected", ["another"]),
            ("watched", False, "watched_count", 0),
        ):
            with self.subTest(field=name):
                old = before[manual["id"]]
                old_values = deepcopy(old)
                manual[name] = value
                after = self.build()
                self.assertIsNot(old, after[manual["id"]])
                self.assertEqual(after[manual["id"]][projected], expected)
                self.assertEqual(old, old_values)
                self.assertIs(before["local"], after["local"])
                before = after

    def test_linked_edit_and_progress_changes_invalidate_projection(self):
        old = self.build()
        self.journal.entries[1].update(title="New manual title", url="https://example.invalid/link",
                                       watched=True, watched_at=25, added=10)
        edited = self.build()
        card = edited["local"]
        self.assertIsNot(old["local"], card)
        self.assertEqual(card["manual_title"], "New manual title")
        self.assertEqual(card["manual_url"], "https://example.invalid/link")
        self.assertTrue(card["manual_watched"])
        self.assertEqual(card["manual_watched_at"], 25)
        self.assertEqual(card["added"], 10)
        path = media.normalize_key(self.raw["shows"][0]["episodes"][0]["path"])
        self.progress[path] = dict(position=91, duration=100, finished=False, updated=31)
        after = self.build()
        self.assertIsNot(card, after["local"])
        self.assertEqual(after["local"]["progress"]["position"], 91)
        self.assertEqual(after["local"]["started_count"], 1)
        self.assertIsNone(card["progress"])
        self.assertIs(old["manual:standalone"], after["manual:standalone"])
        self.assertIs(after["local"], self.build()["local"])
        self.library.settings["end_threshold_seconds"] = 10
        finished = self.build()["local"]
        self.assertIsNot(finished, after["local"])
        self.assertEqual(finished["watched_count"], 1)

    def test_new_catalog_and_invalidation_never_keep_old_linked_base(self):
        before = self.build()
        self.raw["shows"] = [dict(source(), folder="Renamed on disk", missing=True)]
        after = self.build()
        self.assertIsNot(before["local"], after["local"])
        self.assertEqual(after["local"]["folder"], "Renamed on disk")
        self.assertTrue(after["local"]["missing"])
        self.assertIs(before["manual:standalone"], after["manual:standalone"])
        self.library.invalidate()
        self.assertFalse(self.library._manual_projections)
        self.library._raw = self.raw
        rebuilt = self.build()
        self.assertEqual(after, rebuilt)
        for key in rebuilt:
            self.assertIsNot(after[key], rebuilt[key])

    def test_detach_reattach_and_deletion_drop_stale_projections(self):
        old = self.build()
        linked = self.journal.entries[1]
        linked.update(pending_link="", rejected=["local"])
        detached = self.build()
        self.assertNotIn("linked_id", detached["local"])
        self.assertTrue(detached[linked["id"]]["manual"])
        self.assertEqual(detached[linked["id"]]["rejected"], ["local"])
        self.assertIs(old["manual:standalone"], detached["manual:standalone"])
        linked.update(pending_link="local", rejected=[])
        attached = self.build()
        self.assertNotIn(linked["id"], attached)
        self.assertEqual(attached["local"]["linked_id"], linked["id"])
        self.assertIsNot(old["local"], attached["local"])
        self.journal.entries.clear()
        deleted = self.build()
        self.assertEqual(set(deleted), {"local"})
        self.assertNotIn("linked_id", deleted["local"])
        self.assertFalse(self.library._manual_projections)


class ProjectionBridgeTests(unittest.TestCase):
    def test_unchanged_refresh_does_not_rebuild_views_or_publish_calendar(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve(strict=True)
        app = bridge.ControlBridge(str(root), str(root), logger=logging.getLogger("test"))
        self.addCleanup(app.shutdown)
        app.tmdb._token = lambda: ""
        app.tmdb.prefetch = lambda shows: False
        folder = root / "Series" / "Example.2020.S01"
        folder.mkdir(parents=True)
        (folder / "S01E01.mkv").touch()
        app.settings["library_roots"] = [str(root / "Series")]
        linked = app.saveManualEntry("", "series", "Example 2020", "", False)
        manual = app.saveManualEntry("", "series", "Unrelated title", "", False)
        app._reload_library(True, True)
        local = media.show_id_for(folder)
        self.assertEqual(app._by_id[local]["linkedId"], linked)
        self.assertEqual(set(app._by_id), {local, manual})
        old = dict(app._by_id)
        calendar = []
        app.calendarChanged.connect(lambda: calendar.append(True))
        with patch.object(vm, "build_show_card", wraps=vm.build_show_card) as build:
            app._reload_library()
            self.assertEqual(build.call_count, 0)
            self.assertFalse(calendar)
            self.assertIs(old[local], app._by_id[local])
            self.assertIs(old[manual], app._by_id[manual])
            app.journal.save_manual(manual, "series", "Another title", "", False)
            app._reload_library()
            self.assertEqual(build.call_count, 1)
            self.assertEqual(calendar, [True])
            self.assertIs(old[local], app._by_id[local])
            self.assertEqual(app._by_id[manual]["displayTitle"], "Another title")
            raw = app._built_by_id[manual]
            app.tmdb.set_override_title(raw, "Metadata override")
            app._reload_library()
            self.assertIs(raw, app._built_by_id[manual])
            self.assertEqual(build.call_count, 2)
            self.assertEqual(calendar, [True, True])
            self.assertIs(old[local], app._by_id[local])
            self.assertEqual(app._by_id[manual]["displayTitle"], "Metadata override")


if __name__ == "__main__":
    unittest.main()
