"""Native library and backlog grid layout at actual window sizes."""
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from unittest.mock import patch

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

    def verify_grid(self, page, expected, mixed=True):
        grid = self.find("objectName", "library-grid")
        self.assertEqual(grid.property("columns"), expected)
        rows = [item for item in walk(grid) if item.objectName() == "library-poster-row"
                and item.property("index") < expected]
        self.assertEqual(len(rows), expected)
        labels, links, cards, metadata = [], [], [], []
        for row in rows:
            card = next(item for item in walk(row) if item.objectName() == "poster-card")
            title = next(item for item in walk(card) if item.objectName() == "poster-title")
            link = next(item for item in walk(card) if item.objectName().startswith("card-download-"))
            subtext = next(item for item in walk(card) if item.objectName() == "poster-subtext")
            self.assertEqual(title.property("maximumLineCount"), 2)
            self.assertLessEqual(title.property("contentHeight"), title.height() + 1)
            title_bounds = title.mapRectToScene(title.boundingRect())
            link_bounds = link.mapRectToScene(link.boundingRect())
            sub_bounds = subtext.mapRectToScene(subtext.boundingRect())
            self.assertAlmostEqual(title.mapToScene(QPointF(0, title.height())).y(),
                                   link_bounds.top(), delta=1)
            self.assertLessEqual(title_bounds.bottom(), link_bounds.top() + 1)
            self.assertLessEqual(link_bounds.bottom(), sub_bounds.top() + 1)
            if subtext.property("text"):
                self.assertLessEqual(sub_bounds.bottom(), row.mapRectToScene(row.boundingRect()).bottom())
            else:
                self.assertLessEqual(subtext.mapToScene(QPointF(0, subtext.height())).y(),
                                     row.mapRectToScene(row.boundingRect()).bottom())
            self.assertLessEqual(link.mapRectToScene(link.boundingRect()).bottom(),
                                 row.mapRectToScene(row.boundingRect()).bottom())
            self.assertLessEqual(row.height() - card.height(), 12)
            metadata.append(subtext.property("text"))
            labels.append(title)
            links.append(link.mapRectToScene(link.boundingRect()).top())
            cards.append(card)
        self.assertEqual(len(set(links)), 1)
        self.assertEqual(any(metadata), mixed)
        self.assertTrue(any(not text for text in metadata))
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

    def test_movie_without_metadata_and_mixed_series_same_link_baseline(self):
        self.seed()
        app = self.app
        rows = [dict(row, kind="movie" if i < 12 else "series",
                     catalogKind="movie" if i < 12 else "series",
                     hasYear=False, episodeCountText="" if i < 12 else "12 episodes")
                for i, row in enumerate(app._all_views)]
        app._publish_views(rows)
        app.navigate("movie")
        for width, height, count in ((1020, 700, 5), (1400, 900, 7), (1920, 1080, 10)):
            self.window.resize(width, height)
            QTest.qWait(70)
            self.verify_grid("movie", count, mixed=False)
            self.assertEqual(self.find("objectName", "library-grid").property("metadataSpace"), 0)
        # Reorder some series into the first visible row of the mixed library.
        rows = [dict(row, displayTitle=f"{i % 3} " + row["displayTitle"])
                for i, row in enumerate(rows)]
        app._publish_views(rows)
        app.navigate("library")
        QTest.qWait(70)
        self.verify_grid("library", 10)
        self.assertEqual(self.find("objectName", "library-grid").property("metadataSpace"), 17)

    def test_movie_metadata_snapshot_change_preserves_scroll_anchor(self):
        self.seed()
        app = self.app
        template = app._all_views[0]
        rows = [dict(template, id=f"synthetic-{i}", displayTitle=f"Movie {i:03}",
                     kind="movie", catalogKind="movie", hasYear=False, episodeCountText="",
                     progress=None, manual=False, posterUrl="", backdropUrl="")
                for i in range(90)]
        app._publish_views(rows)
        app.navigate("movie")
        self.window.resize(1020, 700)
        QTest.qWait(100)
        grid = self.find("objectName", "library-grid")
        self.assertEqual(grid.property("metadataSpace"), 0)
        old_height = grid.property("cellHeight")
        grid.setProperty("contentY", grid.property("originY") + 5 * old_height + 40)
        QTest.qWait(80)
        updated = [dict(rows[0], hasYear=True, yearText="2026"), *rows[1:]]
        app._publish_views(updated)
        QTest.qWait(80)
        self.assertEqual(grid.property("metadataSpace"), 17)
        self.assertAlmostEqual(grid.property("contentY") - grid.property("originY"),
                               5 * grid.property("cellHeight") + 40, delta=2)
        app._publish_views(rows)
        QTest.qWait(80)
        self.assertEqual(grid.property("metadataSpace"), 0)
        self.assertAlmostEqual(grid.property("contentY") - grid.property("originY"),
                               5 * old_height + 40, delta=2)
        row = next(item for item in walk(grid) if item.objectName() == "library-poster-row"
                   and item.property("index") == 6 * grid.property("columns"))
        card = next(item for item in walk(row) if item.objectName() == "poster-card")
        card.forceActiveFocus(Qt.TabFocusReason)
        QTest.qWait(70)
        app._publish_views(updated)
        QTest.qWait(90)
        self.assertTrue(card.hasActiveFocus())
        self.assertTrue(grid.mapRectToScene(grid.boundingRect()).adjusted(-1, -1, 1, 1)
                        .contains(card.mapRectToScene(card.boundingRect())))
        app._publish_views(rows)
        QTest.qWait(90)
        self.assertTrue(card.hasActiveFocus())
        self.assertTrue(grid.mapRectToScene(grid.boundingRect()).adjusted(-1, -1, 1, 1)
                        .contains(card.mapRectToScene(card.boundingRect())))


    def test_hidden_movie_grid_stays_anchored_when_detail_metadata_arrives(self):
        app = self.app
        app.setFeature("online", False)
        rows = [dict(row, kind="movie", catalogKind="movie", hasYear=False,
                     episodeCountText="", progress=None, manual=False, backdropUrl="")
                for row in app._all_views]
        app._publish_views(rows)
        app.navigate("movie")
        self.window.resize(1020, 700)
        QTest.qWait(70)
        grid = self.find("objectName", "library-grid")
        grid.setProperty("contentY", grid.property("originY") + grid.property("cellHeight") + 30)
        QTest.qWait(60)
        app.openShow(rows[0]["id"])
        QTest.qWait(70)
        self.assertEqual(app.page, "show")
        app._publish_views([dict(rows[0], hasYear=True, yearText="2026"), *rows[1:]])
        QTest.qWait(70)
        app.goBack()
        QTest.qWait(80)
        self.assertIs(grid, self.find("objectName", "library-grid"))
        self.assertEqual(grid.property("metadataSpace"), 17)
        self.assertAlmostEqual(grid.property("contentY") - grid.property("originY"),
                               grid.property("cellHeight") + 30, delta=2)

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


    def test_refresh_adjacent_to_search_ru_and_en(self):
        app = self.app
        app.setFeature("online", False)
        app.navigate("library")
        for width, height in ((1020, 700), (1400, 900), (1920, 1080)):
            self.window.resize(width, height)
            for lang in ("ru", "en"):
                app.setLanguage(lang)
                app.setSearch("Sample 01")
                QTest.qWait(70)
                with self.subTest(width=width, language=lang):
                    search = self.find("objectName", "library-search-box")
                    button = self.find("objectName", "library-refresh")
                    header = self.find("objectName", "pageHeaderTitle")
                    tab = self.find("section", "library")
                    sb = search.mapRectToScene(search.boundingRect())
                    bb = button.mapRectToScene(button.boundingRect())
                    self.assertAlmostEqual(sb.center().y(), bb.center().y(), delta=1)
                    self.assertLess(bb.left() - sb.right(), 22)
                    self.assertGreaterEqual(bb.left(), sb.right())
                    self.assertLessEqual(bb.right(), width)
                    self.assertGreaterEqual(sb.left(), tab.mapRectToScene(tab.boundingRect()).right())
                    self.assertLess(bb.bottom(), header.mapRectToScene(header.boundingRect()).top())
                    self.assertTrue(button.isEnabled())
                    old = app.manualRefresh
                    with patch.object(app, "manualRefresh", wraps=old) as refresh:
                        self.click(button)
                        self.wait_for(lambda: refresh.called)
                        self.assertEqual(refresh.call_count, 1)
                    self.wait_for(lambda: not app.refreshBusy)
                    self.assertEqual(app.search, "Sample 01")
                    self.assertTrue(button.isEnabled())
        app.setLanguage("ru")
