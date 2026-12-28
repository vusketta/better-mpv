from datetime import date, datetime

from PySide6.QtTest import QTest

from ui_fixture import WindowTests


class AnnualReportWindowTests(WindowTests):
    def test_year_switch_data_language_and_empty_state(self):
        self.app.navigate("stats")
        QTest.qWait(70)
        self.click(self.find("objectName", "annual-toggle"))
        QTest.qWait(70)
        self.find("objectName", "annual-empty")
        self.assertEqual(self.find("objectName", "annual-year").property("text"), str(date.today().year))

        previous_year = date.today().year - 1
        day = f"{previous_year}-01-01"
        stamp = datetime.fromisoformat(day + "T11:00:00").timestamp()
        title = "Очень длинное русское название сериала для проверки годового отчёта" * 3
        with self.app.journal.db() as db:
            db.execute("INSERT INTO sessions(path,series,title,label,started,seconds,day,finished) "
                       "VALUES (?, '', ?, '', ?, 3600, ?, 1)", (self.first, title, stamp, day))
        self.app.activityChanged.emit()
        QTest.qWait(60)
        self.click(self.find("objectName", "annual-previous"))
        QTest.qWait(60)
        self.assertEqual(self.find("objectName", "annual-year").property("text"), str(previous_year))
        for width, height, language, total in ((1020, 700, "ru", "1 ч 00 мин"),
                                                (1400, 900, "en", "1 h 00 min")):
            with self.subTest(width=width, height=height, language=language):
                self.window.resize(width, height)
                self.app.setLanguage(language)
                QTest.qWait(100)
                self.assertEqual(self.find("objectName", "annual-total").property("text"), total)
                self.assertEqual(self.find("objectName", "annual-month-1").property("text"), total)
                rank_title = self.find("text", title)
                self.assertTrue(rank_title.property("truncated"))
                self.assertGreater(rank_title.width(), 0)
                self.assertLess(rank_title.width(), width)
        self.click(self.find("objectName", "annual-next"))
        QTest.qWait(60)
        self.find("objectName", "annual-empty")
        self.click(self.find("objectName", "annual-toggle"))
        QTest.qWait(50)
        self.find("text", "Export CSV")
