"""Exercise skip and reject actions through Main.qml, using an isolated journal."""
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

import pick_feedback as feedback
from picks import BATCH
from ui_fixture import WindowTests, walk


class FeedbackShelfTests(WindowTests):
    def setup_rows(self, count):
        sample = self.app._all_views[0]
        self.app._all_views = [
            dict(sample, kind="series", id=f"test-pick-{i}", linkedId="", tmdbId=0,
                 manualUrl="", watchedCount=0, manualWatched=False, genres=["Drama"],
                 displayTitle=f"Candidate {i}", posterUrl="") for i in range(count)
        ]
        self.app._by_id = {r["id"]: r for r in self.app._all_views}
        self.window.setProperty("picksState", {"external": False, "kind": "series"})
        self.app.navigate("picks")
        self.wait_for(lambda: not self.shelf().property("loading"))

    def shelf(self):
        return self.find("objectName", "recommendation-shelf")

    def cards(self):
        value = self.shelf().property("cards")
        return value if isinstance(value, list) else value.toVariant()

    def action(self, name):
        more = self.find("objectName", "pick-more")
        more.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key_Space)
        button = self.find("objectName", name)
        button.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key_Space)

    def test_new_batch_is_explicit_skip_but_history_and_navigation_are_not(self):
        self.setup_rows(3 * BATCH)
        initial = [c["identity"] for c in self.cards()]
        self.assertNotIn(feedback.SKIP_OPTION, self.app.journal.options)
        self.click(self.find("objectName", "picks-next"))
        self.wait_for(lambda: not self.shelf().property("loading"))
        saved = dict(self.app.journal.options[feedback.SKIP_OPTION])
        self.assertEqual(set(saved), {feedback.fingerprint(k) for k in initial})
        self.click(self.find("objectName", "picks-back"))
        self.click(self.find("objectName", "picks-next"))
        self.assertEqual(self.app.journal.options[feedback.SKIP_OPTION], saved)
        self.click(self.find("objectName", "picks-anime"))
        self.wait_for(lambda: not self.shelf().property("loading"))
        self.app.navigate("library")
        QTest.qWait(20)
        self.app.navigate("picks")
        self.wait_for(lambda: not self.shelf().property("loading"))
        self.assertEqual(self.app.journal.options[feedback.SKIP_OPTION], saved)

    def test_skip_is_soft_and_reject_persists_through_explicit_replay(self):
        self.setup_rows(3)
        skipped = self.cards()[0]["identity"]
        self.action("pick-skip")
        self.wait_for(lambda: len(self.cards()) == 2)
        self.assertIn(feedback.fingerprint(skipped), self.app.journal.options[feedback.SKIP_OPTION])
        removed = self.cards()[0]["identity"]
        kept = self.cards()[1]["identity"]
        self.action("pick-hidden")
        self.wait_for(lambda: len(self.cards()) == 1)
        self.assertIn(removed, self.app.journal.options["hiddenPicks"])
        self.click(self.find("objectName", "picks-restart"))
        self.wait_for(lambda: not self.shelf().property("loading"))
        self.assertEqual([c["identity"] for c in self.cards()], [kept])
        self.click(self.find("objectName", "picks-next"))
        self.wait_for(lambda: not self.shelf().property("loading"))
        self.assertEqual([c["identity"] for c in self.cards()], [skipped])
        self.assertNotIn(removed, [c["identity"] for c in self.cards()])
