import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from i18n import set_language
from journal import Journal


class AnnualReportTests(unittest.TestCase):
    def setUp(self):
        set_language("ru")
        self.addCleanup(set_language, "ru")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.journal = Journal(Path(tmp.name))

    def insert(self, day, path, title, series="", seconds=60, finished=False, started=None):
        timestamp = (datetime.fromisoformat(day + "T12:00:00").timestamp()
                     if started is None else started)
        with self.journal.db() as db:
            db.execute("INSERT INTO sessions(path, series, title, label, started, seconds, day, finished) "
                       "VALUES (?, ?, ?, '', ?, ?, ?, ?)",
                       (path, series, title, timestamp, seconds, day, int(finished)))

    def test_actual_time_local_days_year_boundary_streak_and_ranking(self):
        # The stored local day, not the current timezone or started timestamp,
        # is the boundary for historical viewing statistics.
        self.insert("2023-12-31", "c:/a.mkv", "A", "A", 600, True)
        self.insert("2024-01-01", "c:/a.mkv", "A", "A", 120, True,
                    started=datetime.fromisoformat("2023-12-31T23:59:00").timestamp())
        self.insert("2024-01-02", "C:/A.MKV", "Old A", "A", 300, True)
        self.insert("2024-01-03", "c:/b.mkv", "B", "B", 60)
        self.insert("2024-02-01", "c:/c.mkv", "Outside library C", seconds=120, finished=True)
        self.insert("2024-02-01", "c:/d.mkv", "Outside library D", seconds=60)
        self.insert("2024-02-02", "c:/empty.mkv", "Zero", seconds=0)
        self.insert("2025-01-01", "c:/a.mkv", "A", "A", 100, True)
        views = {"A": dict(displayTitle="New A", metaAvailable=True,
                           genres=["Drama", "Drama", "Comedy"]),
                 "B": dict(displayTitle="B", metaAvailable=False, genres=["Unknown"])}
        report = self.journal.annual_report(views, 2024)
        self.assertEqual(report["seconds"], 660)
        self.assertEqual(report["days"], 4)
        self.assertEqual(report["streak"], 3)
        self.assertEqual(report["completed"], 2)
        self.assertEqual(report["busiest"], "2024-01-02")
        self.assertEqual(len(report["months"]), 12)
        self.assertEqual([m["seconds"] for m in report["months"][:3]], [480, 180, 0])
        self.assertEqual(report["months"][0]["fraction"], 1)
        self.assertEqual(report["top"][0]["title"], "New A")
        self.assertEqual(len(report["top"]), 4)  # unknown IDs do not merge.
        self.assertEqual({row["title"]: row["seconds"] for row in report["genres"]},
                         {"Drama": 420, "Comedy": 420})
        self.assertEqual(report["genreSeconds"], 420)
        self.assertEqual(self.journal.annual_years(date(2026, 1, 1)), [2026, 2025, 2024, 2023])

    def test_no_activity_for_empty_year_and_invalid_year(self):
        # Only actual positive session time qualifies. No progress/manual mark input.
        self.insert("2024-01-01", "c:/v.mkv", "V", seconds=-5)
        report = self.journal.annual_report({}, 2024)
        self.assertEqual((report["seconds"], report["days"], report["streak"], report["completed"]),
                         (0, 0, 0, 0))
        self.assertFalse(report["top"])
        self.assertFalse(report["genres"])
        self.assertEqual(len(report["months"]), 12)
        self.assertEqual(self.journal.annual_years(date(2026, 1, 1)), [2026])
        self.assertEqual(self.journal.annual_report({}, 0), {})

    def test_history_deletion_reflected_without_changing_progress(self):
        self.insert("2024-07-12", "c:/v.mkv", "V", "ID", 80, True)
        self.assertEqual(self.journal.annual_report({}, 2024)["seconds"], 80)
        self.assertTrue(self.journal.remove_history("2024-07-12|c:/v.mkv", "ID", False))
        self.assertEqual(self.journal.annual_report({}, 2024)["seconds"], 0)


if __name__ == "__main__":
    unittest.main()
