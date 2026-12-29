"""Long titles in the native window."""
from datetime import date

from PySide6.QtTest import QTest

from ui_fixture import WindowTests


class TitleTests(WindowTests):
    def test_long_series_title(self):
        app = self.app
        show = next(s for s in app._built_by_id.values() if s["folder"] == "Sample 00")
        title = "Длинное название далёкого созвездия и приключения путешественников за горизонтом"
        app._by_id[show["id"]]["displayTitle"] = title
        app.tmdb._meta["shows"][app.tmdb.cache_key(show)] = dict(
            ongoing=True, next_season=1, next_episode=1, next_air_date=date.today().isoformat())
        app.calendarChanged.emit()
        for page in ("calendar", "show"):
            with self.subTest(page=page):
                if page == "calendar":
                    app.navigate(page)
                else:
                    app.openShow(show["id"])
                for size in ((1020, 700), (1400, 900), (1920, 1080)):
                    self.window.resize(*size)
                    QTest.qWait(100)
                    label = self.find("objectName", page + "-title")
                    self.assertEqual(label.property("text"), title)
                    self.assertFalse(label.property("truncated"), size)
                    self.assertLessEqual(label.property("lineCount"), 2 if page == "calendar" else 3)
                    self.assertGreaterEqual(label.height() + 1, label.property("contentHeight"))
