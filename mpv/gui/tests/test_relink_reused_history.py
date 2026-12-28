"""File generation regression: renaming a replacement must not move old watch history."""
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path
import tempfile
import time
import unittest

from journal import Journal
from media import MediaLibrary, normalize_key


class ReusedHistoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        media = root / "Media"
        folder = media / "Synthetic"
        folder.mkdir(parents=True)
        self.source = folder / "S01E01.mkv"
        self.dest = folder / "S01E03.mkv"
        self.source.write_bytes(b"original synthetic video" * 100)
        control = str(root / "state")
        self.journal = Journal(control)
        self.library = MediaLibrary({"control_dir": control, "library_roots": [str(media)]})
        self.library.journal = self.journal
        self.key = self.library.build(True)["shows"][0]["id"]
        self.old_path, self.new_path = map(normalize_key, (self.source, self.dest))

    def insert_session(self, started, source_id, title, *, day=None, eof=True):
        day = day or date.today().isoformat()
        with self.journal.db() as db:
            db.execute("""
                INSERT INTO sessions(path, series, title, label, started, seconds, day,
                                     finished, source_id, eof_confirmed)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (self.old_path, self.key, title, "E1", started, 30, day,
                      int(eof), source_id, int(eof)))

    def count(self, path):
        return self.journal.completed_watch_counts(self.key, [path]).get(path, 0)

    def replace(self):
        self.source.write_bytes(b"different replacement video" * 200)
        self.library.build(True)
        with self.journal.db() as db:
            return db.execute("SELECT cutoff FROM reused_paths WHERE path=?",
                              (self.old_path,)).fetchone()[0]

    def move(self):
        self.source.rename(self.dest)
        self.library.build(True)

    def session_paths(self):
        with self.journal.db() as db:
            return dict(db.execute("SELECT source_id, path FROM sessions"))

    def test_move_after_replacement_only_transfers_current_views(self):
        today = date.today().isoformat()
        past = time.time() - 120
        old_id = f"lua:{int(past)}-100-1|{today}"
        self.insert_session(past, old_id, "Original")
        self.assertEqual(self.count(self.old_path), 1)
        cutoff = self.replace()
        self.assertEqual(self.count(self.old_path), 0)
        fresh = cutoff + 5
        fresh_id = f"lua:{int(fresh)}-100-2|{today}"
        self.insert_session(fresh, fresh_id, "Replacement")
        # A session recorded by the center itself is also part of history.
        self.insert_session(past, None, "Original fallback history", eof=False)
        self.assertEqual(self.count(self.old_path), 1)
        self.move()
        self.assertEqual(self.count(self.new_path), 1)
        self.assertEqual(self.session_paths(), {
            old_id: self.old_path, fresh_id: self.new_path, None: self.old_path})
        with self.journal.db() as db:
            self.assertEqual(db.execute("SELECT title,seconds FROM sessions ORDER BY id").fetchall(),
                             [("Original", 30.0), ("Replacement", 30.0),
                              ("Original fallback history", 30.0)])

    def test_old_midnight_segments_stay_with_prior_file(self):
        self.replace()
        yesterday = date.today() - timedelta(days=1)
        today = date.today().isoformat()
        old_day = yesterday.isoformat()
        loaded = datetime.combine(yesterday, dtime(23, 45)).timestamp()
        midnight = datetime.combine(date.today(), dtime.min).timestamp()
        cutoff = loaded + 300  # After load but before the surviving daily segment.
        with self.journal.db() as db:
            db.execute("UPDATE reused_paths SET cutoff=? WHERE path=?", (cutoff, self.old_path))
        # Here the earlier segment was deleted, but the ID records the file-load time.
        late = f"lua:{int(loaded)}-50-1|{today}"
        self.insert_session(midnight, late, "Old split", day=today)
        # Legacy Lua session IDs don't contain a timestamp: group surviving rows.
        first, second = f"lua:legacy-split|{old_day}", f"lua:legacy-split|{today}"
        self.insert_session(loaded, first, "Legacy split", day=old_day)
        self.insert_session(midnight, second, "Legacy split", day=today)
        fresh = f"lua:{int(midnight)}-50-2|{today}"
        self.insert_session(midnight + 1, fresh, "Current session", day=today)
        self.assertEqual(self.count(self.old_path), 1)
        self.move()
        self.assertEqual(self.count(self.new_path), 1)
        self.assertEqual(self.session_paths(), {
            late: self.old_path, first: self.old_path, second: self.old_path, fresh: self.new_path})

    def test_normal_rename_keeps_all_history(self):
        stamp = time.time() - 30
        source_id = f"lua:{int(stamp)}-50-1|{date.today().isoformat()}"
        self.insert_session(stamp, source_id, "Original")
        self.insert_session(stamp, None, "Center recording", eof=False)
        self.move()
        self.assertEqual(self.count(self.new_path), 1)
        self.assertEqual(self.session_paths(), {source_id: self.new_path, None: self.new_path})
