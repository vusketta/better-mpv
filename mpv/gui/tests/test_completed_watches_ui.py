"""Render and exercise the confirmed-watch counter with synthetic Qt data."""
from datetime import date
import time
from PySide6.QtTest import QTest

from media import normalize_key
from ui_fixture import WindowTests, walk


class CompletedWatchUiTests(WindowTests):
    def test_selected_title_counts_and_live_updates(self):
        app = self.app
        key = app.latestCard["id"]
        app.openShow(key)
        QTest.qWait(70)
        visible = lambda name: [item for item in walk(self.window.contentItem())
                                if item.objectName() == name]
        self.assertFalse(visible("completed-watch-total"))

        day = date.today().isoformat()
        with app.journal.db() as db:
            db.executemany("""INSERT INTO sessions
                (path,series,title,label,started,seconds,day,finished,source_id,eof_confirmed)
                VALUES (?,?,?,?,?,?,?,?,?,?)""",
                [(normalize_key(self.first), key, "Test", "S01E01", time.time(),
                  20, day, 1, f"lua:ui-{i}|{day}", 1) for i in range(2)])
        app.activityChanged.emit()
        for size in [(1020, 700), (1400, 900)]:
            self.window.resize(*size)
            QTest.qWait(70)
            tag = self.find("objectName", "completed-watch-total")
            self.assertTrue(tag.property("text").endswith("2"))
            rows = visible("episode-completed-watches")
            self.assertTrue(any("2" in row.property("countText") for row in rows))
            self.assertLess(tag.width(), self.window.width())
        app.setLanguage("en")
        QTest.qWait(70)
        self.assertEqual(self.find("objectName", "completed-watch-total").property("text"),
                         "Completed playback sessions: 2")
        app.removeHistory(f"{day}|{normalize_key(self.first)}", key, True)
        QTest.qWait(70)
        self.assertFalse(visible("completed-watch-total"))
