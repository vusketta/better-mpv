"""Headless regression for narrow storage removal confirmation."""
from PySide6.QtTest import QTest

from ui_fixture import WindowTests


class StorageDialogTests(WindowTests):
    def test_long_movie_title_keeps_cancel_and_confirm_within_popup(self):
        title = ("Длинное русское название фильма " * 4).strip()
        folder = self.root / "Films"
        folder.mkdir()
        media = folder / (title + ".mkv")
        media.write_bytes(b"x" * 3000)
        self.app.saveLibraryFolders([dict(path=str(folder), kind="movie")])
        self.app.navigate("storage")
        QTest.qWait(80)
        row = self.app.storage["rows"][0]
        self.assertEqual(row["title"], title)
        for width, height in ((1020, 700), (1400, 900)):
            with self.subTest(width=width, height=height):
                self.window.resize(width, height)
                QTest.qWait(60)
                self.click(self.find("objectName", "delete-" + row["key"]))
                QTest.qWait(60)
                title_item = self.find("objectName", "delete-title")
                self.assertEqual(title_item.property("text"), title)
                self.assertGreater(title_item.property("lineCount"), 1)
                # The modal is at most 640 logical px wide; its 24px
                # padding on either side keeps all controls inside it.
                left = (width - 640) / 2 + 24
                right = width - left
                for name in ("delete-title", "cancel-delete", "confirm-delete"):
                    item = self.find("objectName", name)
                    top_left = item.mapToScene(item.boundingRect().topLeft())
                    bottom_right = item.mapToScene(item.boundingRect().bottomRight())
                    self.assertGreaterEqual(top_left.x(), left - 1)
                    self.assertLessEqual(bottom_right.x(), right + 1)
                    self.assertGreaterEqual(top_left.y(), 0)
                    self.assertLessEqual(bottom_right.y(), height)
                self.click(self.find("objectName", "cancel-delete"))
                self.assertTrue(media.exists())


class ThemePreviewTests(WindowTests):
    def test_theme_cards_have_equal_width_and_non_overlapping_previews(self):
        self.app.navigate("settings")
        QTest.qWait(60)
        self.click(self.find("objectName", "settings-tab-3"))
        for width, height in ((1020, 700), (1400, 900)):
            with self.subTest(width=width, height=height):
                self.window.resize(width, height)
                QTest.qWait(80)
                cards = [self.find("objectName", "theme-" + theme["id"])
                         for theme in self.app.theme.themes]
                sizes = [card.width() for card in cards]
                self.assertLessEqual(max(sizes) - min(sizes), 2)
                # Preview must accommodate the 72px sidebar offset,
                # 72px heading, 76px accent and 14px right margin,
                # plus the card's 28px horizontal padding.
                self.assertGreaterEqual(min(sizes), 72 + 72 + 76 + 14 + 28)
