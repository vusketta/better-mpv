"""Native Home shelves: width-adaptive actual slices, stable delegates and pagination."""
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from ui_fixture import WindowTests, walk


class HomeShelfTests(WindowTests):
    def seed(self, count=20, continuing=1):
        app = self.app
        app.setFeature("online", False)
        sample = app._all_views[0]
        rows = [dict(sample, id=f"home-{i:02d}", displayTitle=f"Home {i:02d}",
                     canContinue=i < continuing, linkedId="", posterUrl="", backdropUrl="")
                for i in range(count)]
        app._publish_views(rows)
        app.navigate("continue")
        QTest.qWait(50)
        self.page = self.find("objectName", "home-shelf-page")
        return rows

    def cards(self, resume=False):
        name = "home-resume-row" if resume else "home-suggestions-row"
        row = next((v for v in walk(self.page) if v.objectName() == name), None)
        return [] if row is None else [v for v in walk(row) if v.objectName() ==
                                       ("resume-card" if resume else "poster-card")]

    def ids(self, cards):
        result = []
        for card in cards:
            dto = card.property("show")
            value = dto.toVariant() if hasattr(dto, "toVariant") else dto
            result.append(value["id"])
        return result

    def resize(self, width, height, expected):
        self.window.resize(width, height)
        QTest.qWait(65)
        self.assertEqual(self.page.property("capacity"), expected)
        self.assertGreaterEqual(self.page.property("shelfCardWidth"), 168)

    def assert_geometry(self, cards, expected):
        self.assertEqual(len(cards), expected)
        if not cards:
            return
        self.assertEqual(len(set(card.width() for card in cards)), 1)
        self.assertTrue(all(168 <= card.width() <= 208 for card in cards))
        for before, after in zip(cards, cards[1:]):
            self.assertAlmostEqual(after.x() - before.x() - before.width(), 16, delta=1)
        self.assertLessEqual(cards[-1].x() + cards[-1].width(), self.page.width() + 1)
        if expected == self.page.property("capacity"):
            # A full row never leaves enough blank space for another target card.
            self.assertLess(self.page.width() - cards[-1].x() - cards[-1].width(), 113)

    def test_suggestions_fit_real_width_and_retain_shared_delegates(self):
        self.seed()
        original = None
        original_ids = None
        for width, height, expected in ((1020, 700, 4), (1400, 900, 6),
                                        (1920, 1080, 8), (2560, 1440, 11),
                                        (1400, 900, 6), (1020, 700, 4)):
            self.resize(width, height, expected)
            if width == 1920:
                self.assertEqual(self.page.width(), 1808)
            cards = self.cards()
            self.assert_geometry(cards, expected)
            ids = self.ids(cards)
            self.assertEqual(len(set(ids)), expected)
            self.assertNotIn(self.app.latestCard["id"], ids)
            if original is None:
                original, original_ids = cards, ids
                original[0].forceActiveFocus(Qt.TabFocusReason)
            else:
                self.assertEqual(cards[:len(original)], original)
                self.assertEqual(ids[:len(original_ids)], original_ids)
                self.assertTrue(original[0].hasActiveFocus())

    def test_suggestions_refresh_same_size_and_exclude_new_hero(self):
        rows = self.seed()
        self.resize(1920, 1080, 8)
        cards = self.cards()
        self.assert_geometry(cards, 8)
        first_id = self.ids(cards)[0]
        old = next(row for row in rows if row["id"] == first_id)
        # Preserve its sort position, changing its displayed metadata only.
        changed = dict(old, displayTitle=old["displayTitle"] + " updated")
        rows = [changed if row is old else row for row in rows]
        self.app._publish_views(rows)
        self.wait_for(lambda: any(card.property("title") == changed["displayTitle"] for card in self.cards()))
        self.assertEqual(self.cards(), cards)
        before = self.app.latestCard["id"]
        rows = [dict(row, canContinue=row["id"] == first_id) for row in rows]
        self.app._publish_views(rows)
        self.wait_for(lambda: self.app.latestCard["id"] == first_id and first_id not in self.ids(self.cards()))
        self.assert_geometry(self.cards(), 8)
        self.assertIn(before, self.ids(self.cards()))
        self.assertEqual(len(set(self.ids(self.cards()))), 8)

    def test_small_catalogue_never_invents_or_overstretches_cards(self):
        rows = self.seed(count=3)
        self.resize(1920, 1080, 8)
        self.assert_geometry(self.cards(), 2)
        self.assertEqual({row["id"] for row in rows[1:]}, set(self.ids(self.cards())))
        self.app._publish_views(rows[:1])
        self.wait_for(lambda: not self.cards())
        self.assertEqual(self.app.latestCard["id"], rows[0]["id"])

    def test_resume_carousel_fills_width_and_clamps_offset_after_resize(self):
        rows = self.seed(count=22, continuing=22)
        self.resize(1020, 700, 4)
        cards = self.cards(resume=True)
        self.assert_geometry(cards, 4)
        self.assertEqual(self.ids(cards), [row["id"] for row in rows[1:5]])
        next_button = self.find("objectName", "home-resume-next")
        next_button.forceActiveFocus(Qt.TabFocusReason)
        QTest.keyClick(self.window, Qt.Key_Space)
        self.wait_for(lambda: self.page.property("offset") == 1)
        self.assertEqual(self.ids(self.cards(resume=True)), [row["id"] for row in rows[2:6]])
        self.page.setProperty("offset", self.page.property("lastOffset"))
        self.wait_for(lambda: self.ids(self.cards(resume=True))[-1] == rows[-1]["id"])
        self.assertFalse(next_button.isEnabled())
        self.resize(1920, 1080, 8)
        self.assertEqual(self.page.property("offset"), self.page.property("lastOffset"))
        self.assertEqual(self.page.property("offset"), 13)
        result = self.cards(resume=True)
        self.assert_geometry(result, 8)
        self.assertEqual(result[:len(cards)], cards)
        self.assertEqual(self.ids(result), [row["id"] for row in rows[-8:]])
        self.assertFalse(next_button.isEnabled())
        self.assertTrue(self.find("objectName", "home-resume-back").isEnabled())
