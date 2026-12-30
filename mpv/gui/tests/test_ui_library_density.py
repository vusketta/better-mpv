"""Native library and backlog grid layout at actual window sizes."""
from PySide6.QtTest import QTest

from ui_fixture import WindowTests, walk


class LibraryDensityTests(WindowTests):
    def seed(self):
        app = self.app
        app.setFeature("online", False)
        for row in app._all_views[:12]:
            app.toggleWatchlist(row["id"])
        rows = [dict(row, displayTitle=(f"{i:02} Short" if i % 3 == 0 else
                                        f"{i:02} A very long fictional series title with multiple words"),
                     progress=None, hasYear=i % 2 == 0, yearText="2026",
                     episodeCountText="", manualStatus="", posterUrl="", backdropUrl="")
                for i, row in enumerate(app._all_views)]
        app._publish_views(rows)

    def verify_grid(self, page, expected):
        grid = self.find("objectName", "library-grid")
        self.assertEqual(grid.property("columns"), expected)
        rows = [item for item in walk(grid) if item.objectName() == "library-poster-row"
                and item.property("index") < expected]
        self.assertEqual(len(rows), expected)
        labels, links, cards = [], [], []
        for row in rows:
            card = next(item for item in walk(row) if item.objectName() == "poster-card")
            title = next(item for item in walk(card) if item.objectName() == "poster-title")
            link = next(item for item in walk(card) if item.objectName().startswith("card-download-"))
            subtext = next(item for item in walk(card) if item.objectName() == "poster-subtext")
            self.assertEqual(title.property("maximumLineCount"), 2)
            self.assertLessEqual(title.property("contentHeight"), title.height() + 1)
            self.assertLessEqual(title.y() + title.height(), subtext.y() + 1)
            self.assertLessEqual(subtext.mapRectToScene(subtext.boundingRect()).bottom(),
                                 link.mapRectToScene(link.boundingRect()).top() + 1)
            self.assertLessEqual(link.mapRectToScene(link.boundingRect()).bottom(),
                                 row.mapRectToScene(row.boundingRect()).bottom())
            self.assertLessEqual(row.height() - card.height(), 12)
            labels.append(title)
            links.append(link.mapRectToScene(link.boundingRect()).top())
            cards.append(card)
        self.assertEqual(len(set(links)), 1)
        self.assertTrue(any(label.property("lineCount") == 2 for label in labels))
        self.assertTrue(any(label.property("lineCount") == 1 for label in labels))
        for card in cards:
            self.assertLessEqual(card.mapRectToScene(card.boundingRect()).right(),
                                 grid.mapRectToScene(grid.boundingRect()).right() + 1)
            if page == "watchlist":
                self.assertTrue(any(item.objectName().startswith("backlog-priority-")
                                    for item in walk(card)))

    def test_grid_density_resize_and_link_alignment(self):
        self.seed()
        for page in ("library", "watchlist"):
            self.app.navigate(page)
            for width, height, count in ((1020, 700, 5), (1400, 900, 7), (1920, 1080, 10),
                                         (1020, 700, 5)):
                self.window.resize(width, height)
                QTest.qWait(80)
                with self.subTest(page=page, width=width):
                    self.verify_grid(page, count)
                    if page == "library":
                        chips = [self.find("objectName", "library-filter-" + field)
                                 for field in ("status", "genre", "year", "rating", "collection")]
                        self.assertTrue(all(chip.height() == 34 for chip in chips))
                        self.assertLessEqual(chips[-1].x() + chips[-1].width(), 720)

    def test_folder_editor_moved_to_settings(self):
        self.app.navigate("library")
        QTest.qWait(50)
        self.assertFalse(any(item.objectName() == "libraryExternalSearch"
                             for item in walk(self.window.contentItem())))
        self.app.navigate("settings")
        QTest.qWait(50)
        self.click(self.find("objectName", "settings-tab-1"))
        self.click(self.find("objectName", "settings-library-folders"))
        self.assertTrue(self.find("text", "\u041f\u0430\u043f\u043a\u0438 \u0431\u0438\u0431\u043b\u0438\u043e\u0442\u0435\u043a\u0438").isVisible())
        # Existing popup retains configured data and can be dismissed normally.
        self.find("path", self.app.configuredFolders()[0]["path"])


    def test_watchlist_search_does_not_duplicate_existing_entry_or_add_empty(self):
        app = self.app
        app.setFeature("online", False)
        key = app.libraryCard(1)["id"]
        title = app.libraryCard(1)["displayTitle"]
        app.navigate("watchlist")
        app.setWatchlistKind("anime")
        QTest.qWait(70)
        names = {item.objectName() for item in walk(self.window.contentItem())}
        self.assertFalse({"manual-add", "watchlist-search-library", "library-add-missing"} & names)
        app.setWatchlistKind("all")
        app.setSearch(title)
        QTest.qWait(70)
        self.click(self.find("objectName", "watchlist-search-library"))
        self.assertEqual(app.page, "library")
        self.assertEqual(app.search, title)
        self.assertEqual(app.librarySize, 1)
        self.assertEqual(app.libraryCard(0)["id"], key)
        self.assertFalse(any(item.objectName() == "library-add-missing"
                             for item in walk(self.window.contentItem())))
        self.assertFalse(app.journal.manual_entries())
