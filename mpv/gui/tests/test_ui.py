from ui_fixture import WindowTests, walk
import json
from unittest.mock import patch
import os
import threading
import time
from pathlib import Path
from PySide6.QtCore import QObject, Qt, QTimer, QUrl
from PySide6.QtGui import QAccessible, QImage
from PySide6.QtTest import QTest
from media import normalize_key


class WindowTests(WindowTests):
    def test_background_metadata_does_not_scan_or_publish_stale_results(self):
        app = self.app
        app.enable_async_scans()
        app._timer = QTimer(app)
        app.features["autoScan"] = False
        key = app.latestCard["id"]
        show = app._built_by_id[key]
        app.setSearch("Updated")
        app.openShow(key)
        entered, release = threading.Event(), threading.Event()
        prepare = app._updated_views
        workers = []

        def delayed(*args):
            workers.append(threading.get_ident())
            result = prepare(*args)
            entered.set()
            release.wait(3)
            return result

        def update(title):
            app.tmdb._fetch_metadata = lambda *_: {"title": title}
            app.tmdb.ensure_show(show, force=True)

        published = []
        app.selectedShowChanged.connect(lambda: published.append(app.selectedOverview.get("displayTitle")))
        with patch.object(app, "_updated_views", delayed), patch.object(app.library, "build") as build, \
                patch.object(app.tmdb, "prefetch") as prefetch:
            update("Outdated")
            try:
                app._tick()
                self.assertTrue(entered.wait(2))
                self.assertNotEqual(workers[0], threading.get_ident())
                update("Updated")
                app._tick()
            finally:
                release.set()
            self.wait_for(lambda: not app.scanActive)
            app._tick()
            self.wait_for(lambda: not app.scanActive)
            build.assert_not_called()
            prefetch.assert_not_called()
        self.assertEqual(published, ["Updated"])
        self.assertEqual(app.librarySize, 1)
        self.assertEqual(app.libraryCard(0)["id"], key)

    def test_background_details_cannot_replace_new_selection(self):
        app = self.app
        app.enable_async_scans()
        app._timer = QTimer(app)
        app.features["autoScan"] = False
        first, second = (app.libraryCard(i)["id"] for i in range(2))
        app.openShow(first)
        app.tmdb._fetch_metadata = lambda *_: {"title": "Changed in background"}
        app.tmdb.ensure_show(app._built_by_id[first], force=True)
        entered, release = threading.Event(), threading.Event()
        details = app._show_details
        gui = threading.get_ident()

        def delayed(card, **kwargs):
            result = details(card, **kwargs)
            if card["id"] == first and threading.get_ident() != gui:
                entered.set()
                release.wait(3)
            return result

        with patch.object(app, "_show_details", delayed):
            try:
                app._tick()
                self.assertTrue(entered.wait(2))
                app.openShow(second)
            finally:
                release.set()
            self.wait_for(lambda: not app.scanActive)
        self.assertEqual(app.selectedOverview["id"], second)
        self.assertEqual(app._by_id[first]["displayTitle"], "Changed in background")
        self.assertNotIn("seasons", app._by_id[first])

    def test_position_only_scan_skips_prefetch_but_manual_add_fetches(self):
        app = self.app
        app.enable_async_scans()
        with patch.object(app.tmdb, "prefetch") as prefetch:
            app._scheduled_reload()
            self.wait_for(lambda: not app.scanActive)
            prefetch.assert_not_called()
            key = app.saveManualEntry("", "series", "Synthetic manual release", "", False)
            self.wait_for(lambda: not app.scanActive)
            self.assertIn(key, {s["id"] for s in prefetch.call_args.args[0]})

    def test_metadata_arriving_during_progress_scan_catches_up_on_next_tick(self):
        app = self.app
        app.enable_async_scans()
        app._timer = QTimer(app)
        app.features["autoScan"] = False
        key = app.latestCard["id"]
        entered, release = threading.Event(), threading.Event()
        prepare = app._updated_views

        def delayed(*args):
            views = prepare(*args)
            entered.set()
            release.wait(3)
            return views

        history = Path(app.settings["resume_state_file"])
        history.write_text(json.dumps({"entries": {"a": dict(path=self.first, position=120,
                                                              duration=900)}}), encoding="utf-8")
        with patch.object(app, "_updated_views", delayed), patch.object(app, "_rebuild_views_only") as rebuild:
            try:
                app._scheduled_reload()
                self.assertTrue(entered.wait(2))
                app.tmdb._fetch_metadata = lambda *_: {"title": "New title"}
                app.tmdb.ensure_show(app._built_by_id[key], force=True)
            finally:
                release.set()
            self.wait_for(lambda: not app.scanActive)
            self.assertEqual(app.latestCard["progress"]["position"], 120)
            app._tick()
            self.wait_for(lambda: not app.scanActive)
            rebuild.assert_not_called()
        self.assertEqual(app.latestCard["displayTitle"], "New title")
        self.assertEqual(app.latestCard["progress"]["position"], 120)

    def test_search_burst_escape_and_navigation(self):
        app = self.app
        app.navigate("library")
        field = self.find("placeholderText", "Поиск по библиотеке")
        field.forceActiveFocus()
        changes = []
        app.searchChanged.connect(lambda: changes.append(app.search))
        QTest.keyClick(self.window, Qt.Key_1)
        QTest.keyClick(self.window, Qt.Key_2)
        self.wait_for(lambda: app.search == "12")
        self.assertEqual(changes, ["12"])
        self.assertEqual(app.librarySize, 1)
        self.assertEqual(app.libraryCard(0)["folder"], "Sample 12")
        QTest.keyClick(self.window, Qt.Key_Escape)
        self.wait_for(lambda: not app.search)
        field.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key_3)
        QTest.keyClick(self.window, Qt.Key_Escape)
        QTest.qWait(50)  # Allow a stale timer to fire if Escape failed to cancel it.
        self.assertEqual(field.property("text"), "")
        self.assertEqual(app.search, "")
        field.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key_4)
        app.navigate("settings")
        QTest.qWait(50)
        self.assertEqual(app.page, "settings")
        self.assertEqual(field.property("text"), "")
        self.assertEqual(app.search, "")

    def test_reused_posters_and_detail_editors(self):
        app = self.app
        app.navigate("library")
        grid = self.find("objectName", "library-grid")
        QTest.qWait(60)
        for row in (2, 0, 1):
            grid.setProperty("contentY", grid.property("cellHeight") * row)
            QTest.qWait(50)
            cards = [i for i in walk(grid) if i.objectName() == "poster-card"
                     and 0 <= i.mapToItem(grid, i.boundingRect().topLeft()).y() < 5]
            expected = [app.libraryCard(row * grid.property("columns") + col)
                        for col in range(grid.property("columns"))]
            self.assertCountEqual([c.property("title") for c in cards], [v["displayTitle"] for v in expected])
            for card in cards:
                key = card.property("show")["id"]
                names = {i.objectName() for i in walk(card)}
                self.assertIn("card-download-" + key, names)
                self.assertIn("bookmark-" + key, names)
        with patch.object(app.journal, "completed_watch_counts", wraps=app.journal.completed_watch_counts) as counts:
            self.click(cards[0])
            self.assertEqual(app.page, "show")
            self.assertEqual(counts.call_count, 1)
        self.assertIsNone(self.window.findChild(QObject, "download-url-field"))
        self.assertIsNone(self.window.findChild(QObject, "anime-binding-dialog"))
        self.click(self.find("objectName", "edit-download-url"))
        self.find("objectName", "download-url-field")
        QTest.keyClick(self.window, Qt.Key_Escape)
        QTest.qWait(40)
        self.click(self.find("objectName", "show-my-rating"))
        self.find("objectName", "pick-rating-7")
        self.assertIsNone(self.window.findChild(QObject, "download-url-field"))

    def test_library_return_keeps_grid_scroll_focus_and_search(self):
        app = self.app
        self.window.requestActivate()
        self.window.resize(1400, 900)
        app.navigate("library")
        app.setSearch("Sample")
        QTest.qWait(70)
        grid = self.find("objectName", "library-grid")
        grid.setProperty("contentY", grid.property("cellHeight"))
        QTest.qWait(60)
        card = next(item for item in walk(grid) if item.objectName() == "poster-card"
                    and 0 <= item.mapToItem(grid, item.boundingRect().topLeft()).y() < 5)
        key = card.property("show")["id"]
        card.forceActiveFocus(Qt.TabFocusReason)
        offset = grid.property("contentY")
        height = grid.height()
        self.assertGreater(offset, 0)
        QTest.keyClick(self.window, Qt.Key_Return)
        QTest.qWait(50)
        self.assertEqual(app.page, "show")
        self.assertFalse(grid.isVisible())
        self.assertEqual(grid.height(), height)
        self.assertFalse(card.hasActiveFocus())
        app.setTheme("nord")
        app.goBack()
        QTest.qWait(60)
        self.assertIs(grid, self.find("objectName", "library-grid"))
        self.assertEqual(app.search, "Sample")
        self.assertAlmostEqual(grid.property("contentY"), offset, delta=1)
        self.assertEqual(card.property("show")["id"], key)
        self.assertTrue(card.hasActiveFocus())
        caption = next(i for i in walk(card) if i.objectName() == "poster-subtext")
        self.assertEqual(caption.property("color").name(), app.theme.colors["muted"].lower())
        app.navigate("movie")
        self.wait_for(lambda: grid.property("atYBeginning"))
        app.navigate("continue")
        QTest.qWait(60)  # Deliver the Loader's deferred deletion.
        self.assertIsNone(self.window.findChild(QObject, "library-grid"))
        app.openShow(key)
        self.assertIsNone(self.window.findChild(QObject, "library-grid"))

    def test_hidden_grid_keeps_section_during_library_update(self):
        app = self.app
        app.navigate("watchlist")
        key = app._all_views[0]["id"]
        app.toggleWatchlist(key)
        QTest.qWait(50)
        app.openShow(key)
        app._publish_views([dict(v, displayTitle="Длинное название сериала " * 6) for v in app._all_views])
        self.assertEqual(app.librarySize, 1)
        app.goBack()
        QTest.qWait(50)
        self.find("objectName", "bookmark-" + key)
        self.find("text", "Длинное название сериала " * 6)
        app.navigate("library")
        QTest.qWait(50)
        self.assertFalse(any(i.objectName().startswith("backlog-priority-") for i in walk(self.window.contentItem())))

    def test_installed_version_on_status_page(self):
        from config import APP_VERSION
        self.app.navigate("status")
        self.wait_for(lambda: self.window.findChild(QObject, "installedVersion") is not None)
        label = self.window.findChild(QObject, "installedVersion")
        self.assertTrue(label.property("text").startswith(f"BetterMPV v{APP_VERSION} · "))
        self.assertEqual(self.app.version, APP_VERSION)

    def test_tmdb_attribution_in_about_and_credits(self):
        self.app.navigate("status")
        self.wait_for(lambda: self.window.findChild(QObject, "tmdbCreditNotice") is not None)
        notice = self.window.findChild(QObject, "tmdbCreditNotice")
        self.assertEqual(notice.property("text"),
                         "This product uses the TMDB API but is not endorsed or certified by TMDB.")
        logo = self.window.findChild(QObject, "tmdbCreditLogo")
        self.assertIsNotNone(logo)
        source = logo.property("source").toString()
        self.assertTrue(source.endswith("media/tmdb-blue-short.svg"))
        self.assertFalse(source.startswith(("http:", "https:")))
        self.wait_for(lambda: logo.property("creditLogoReady"))
        self.assertGreater(logo.property("implicitWidth"), 0)

    def test_scan_failure_releases_busy_state(self):
        app = self.app
        notifications = []
        app.busyChanged.connect(lambda: notifications.append((app.refreshBusy, app.rescanBusy)))
        with patch.object(app, "_reload_library", side_effect=OSError("offline")):
            for action, busy in ((app.manualRefresh, (True, False)), (app.rescan, (False, True))):
                notifications.clear()
                with self.assertRaises(OSError):
                    action()
                self.assertEqual(notifications, [busy, (False, False)])

    def test_recent_tab_can_be_hidden_and_restored(self):
        self.assertTrue(self.app.features["recent"])
        self.find("section", "recent")
        self.click(self.find("section", "settings"))
        self.click(self.find("objectName", "settings-tab-2"))
        self.click(self.find("text", "Вкладка «Недавно добавлено»"))
        self.assertFalse(self.app.features["recent"])
        with self.assertRaises(AssertionError):
            self.find("section", "recent")

        self.click(self.find("text", "Вкладка «Недавно добавлено»"))
        self.assertTrue(self.app.features["recent"])

    def test_watchlist_from_poster_and_detail(self):
        app = self.app
        app.navigate("library")
        QTest.qWait(80)
        key = app.libraryCard(0)["id"]
        self.click(self.find("objectName", "bookmark-" + key))
        self.assertEqual(app.page, "library")
        self.assertTrue(app.watchlist[key])
        self.click(self.find("section", "watchlist"))
        self.assertEqual(app.librarySize, 1)
        self.click(self.find("objectName", "watchlist-kind-movie"))
        self.assertEqual(app.librarySize, 0)
        self.find("text", "Нет совпадений")
        self.click(self.find("text", "Сбросить фильтры"))
        self.assertEqual(app.watchlistKind, "all")
        self.assertEqual(app.librarySize, 1)
        self.click(self.find("objectName", "poster-card"))
        self.assertEqual(app.page, "show")
        button = self.find("objectName", "bookmark-" + key)
        self.assertTrue(button.property("checked"))
        button.forceActiveFocus(Qt.TabFocusReason)
        QTest.keyClick(self.window, Qt.Key_Space)
        self.assertNotIn(key, app.watchlist)
        app.goBack()
        self.assertEqual(app.page, "watchlist")
        self.assertEqual(app.librarySize, 0)
        QTest.qWait(50)
        self.find("text", "Здесь пока пусто")
        action = self.find("text", "Открыть библиотеку")
        self.assertLessEqual(action.mapToScene(action.boundingRect().bottomRight()).y(), self.window.height())
        self.click(action)
        self.assertEqual(app.page, "library")

    def test_backlog_add_without_file_priority_and_sort(self):
        app = self.app
        app.navigate("watchlist")
        for width, height in ((1020, 700), (1400, 900)):
            self.window.resize(width, height)
            QTest.qWait(70)
            self.assertFalse(any(item.objectName() == "manual-add"
                                 for item in walk(self.window.contentItem())))
            query = "Fictional deferred title " + str(width)
            app.setSearch(query)
            QTest.qWait(70)
            self.click(self.find("objectName", "watchlist-search-library"))
            self.assertEqual(app.page, "library")
            self.assertEqual(app.search, query)
            self.click(self.find("objectName", "library-add-missing"))
            QTest.qWait(40)
            self.assertEqual(self.find("placeholderText", "Название").property("text"), query)
            self.click(self.find("text", "Добавить"))
            self.wait_for(lambda: any(str(width) in x["title"] for x in app.journal.manual_entries()))
            key = next(x["id"] for x in app.journal.manual_entries() if str(width) in x["title"])
            QTest.qWait(60)
            self.click(self.find("objectName", "bookmark-" + key))
            self.wait_for(lambda: len(app.watchlist) == (1 if width == 1020 else 2))
            app.navigate("watchlist")
            app.clearSearch()
            QTest.qWait(60)
            priority = self.find("objectName", "backlog-priority-" + key)
            self.assertIn("Обычный", priority.property("hint"))
            self.click(priority)
            self.click(self.find("objectName", "backlog-set-high"))
            self.assertEqual(app.watchlistPriorities[key], "high")
            self.assertEqual(app.page, "watchlist")
            self.assertIn("Высокий", self.find("objectName", "backlog-priority-" + key).property("hint"))
        self.click(self.find("objectName", "watchlist-sort"))
        self.assertEqual(app.watchlistSort, "priority")
        self.click(self.find("objectName", "watchlist-sort"))
        self.assertEqual(app.watchlistSort, "title")

    def test_resume_unknown_duration_badges_do_not_cross_posters(self):
        app = self.app
        app._publish_views([dict(v, canContinue=i < 4,
                                 displayTitle="Длинное название синтетического сериала " + str(i),
                                 progress=dict(v.get("progress") or {}, remainingSeconds=0,
                                               remainingLabel="Длительность неизвестна"))
                            for i, v in enumerate(app._all_views)])
        app.navigate("continue")
        for width, height in ((1020, 700), (1400, 900)):
            self.window.resize(width, height)
            QTest.qWait(70)
            cards = [item for item in walk(self.window.contentItem()) if item.objectName() == "resume-card"]
            self.assertGreaterEqual(len(cards), 2)
            bounds = []
            for card in cards:
                tag = next(item for item in walk(card) if item.objectName() == "resume-remaining")
                rect = tag.mapRectToScene(tag.boundingRect())
                self.assertEqual(tag.property("text"), "Длительность неизвестна")
                self.assertTrue(card.mapRectToScene(card.boundingRect()).contains(rect))
                self.assertFalse(any(rect.intersects(other) for other in bounds))
                bounds.append(rect)
                accessible = QAccessible.queryAccessibleInterface(card)
                self.assertIn("Длительность неизвестна", accessible.text(QAccessible.Text.Name))

    def test_long_active_filter_exposes_entire_selection(self):
        app = self.app
        genre = "Очень длинная синтетическая категория приключенческих фильмов"
        app._publish_views([dict(v, genres=[genre]) for v in app._all_views])
        app.navigate("library")
        app.setFilter("genre", genre)
        QTest.qWait(70)
        facet = self.find("field", "genre")
        self.assertEqual(facet.property("fullLabel"), "Жанр: " + genre)
        accessible = QAccessible.queryAccessibleInterface(facet)
        self.assertEqual(accessible.text(QAccessible.Text.Name), "Жанр: " + genre)
        self.assertTrue(facet.property("checked"))

    def test_amber_navigation_and_library_shelf(self):
        self.app.navigate("continue")
        self.wait_for(lambda: self.app.latestCard.get("id"))
        self.assertEqual(self.window.property("color").name(), "#100f13")
        for width, height in ((1020, 700), (1400, 900)):
            self.window.resize(width, height)
            QTest.qWait(80)
            home = self.find("section", "continue")
            library = self.find("section", "library")
            self.assertTrue(home.property("chosen"))
            self.assertLess(home.mapToScene(home.boundingRect().center()).x(),
                            library.mapToScene(library.boundingRect().center()).x())
            cards = [item for item in walk(self.window.contentItem())
                     if item.objectName() == "poster-card"]
            self.assertTrue(cards)
            self.assertNotIn(self.app.latestCard["id"], [c.property("show")["id"] for c in cards])
        self.click(library)
        self.assertEqual(self.app.page, "library")
        sample = next(v for v in self.app._all_views if v["folder"] == "Sample 01")
        sample["backdropUrl"] = (Path(__file__).parents[1] / "qml/media/cinema.png").as_uri()
        self.app.setSearch("Sample 01")
        self.wait_for(lambda: self.app.librarySize == 1)
        QTest.qWait(80)
        preview = self.find("objectName", "search-preview")
        grid = self.find("reuseItems", True)
        self.wait_for(lambda: grid.property("atYBeginning"))
        self.assertEqual(preview.property("show")["id"], self.app.libraryCard(0)["id"])

    def test_narrow_poster_keeps_rating_and_finished_badges_separate(self):
        app = self.app
        app._publish_views([dict(v, kind="anime", hasRating=True, ratingText="9.5", completed=True,
                                 progress=dict(v.get("progress") or {}, cardStatus="Просмотрено"))
                            for v in app._all_views])
        app.navigate("library")
        self.window.requestActivate()
        QTest.qWait(80)
        for width, height in ((1020, 700), (1400, 900)):
            self.window.resize(width, height)
            QTest.qWait(40)
            card = self.find("objectName", "poster-card")
            for poster_width in (168, 130):
                card.setWidth(poster_width)
                QTest.qWait(30)
                rating = self.find("objectName", "poster-rating")
                eye = self.find("objectName", "poster-watched")
                self.assertIn(eye, list(walk(card)))
                self.assertIn(rating, list(walk(card)))
                self.assertEqual(eye.y(), rating.y())
                self.assertEqual(eye.width(), 28)
                accessible = QAccessible.queryAccessibleInterface(card)
                self.assertIsNotNone(accessible)
                self.assertIn("Просмотрено", accessible.text(QAccessible.Text.Name))
                self.assertFalse(rating.mapRectToScene(rating.boundingRect()).intersects(
                    eye.mapRectToScene(eye.boundingRect())))
                self.assertTrue(any(item.property("glyph") == "visibility" for item in walk(eye)))
                self.assertFalse(any(item.property("text") in ("Аниме", "Просмотрено") for item in walk(card)))
                self.assertNotEqual(self.find("objectName", "poster-subtext").property("text"), "Просмотрено")
                point = eye.mapToScene(eye.boundingRect().center()).toPoint()
                QTest.mouseMove(self.window, point)
                QTest.qWait(30)
                self.assertTrue(card.property("watchedHovered"))
                hit = self.find("objectName", "poster-card-hit")
                self.assertEqual(hit.property("tooltipText"), "Просмотрено")
                QTest.mouseMove(self.window, rating.mapToScene(rating.boundingRect().center()).toPoint())
                QTest.qWait(30)
                self.assertFalse(card.property("watchedHovered"))
                self.assertIn(card.property("title"), hit.property("tooltipText"))
        self.click(eye)
        self.assertEqual(app.page, "show")

    def test_poster_watched_eye_preserves_other_statuses_and_manual_link(self):
        app = self.app
        app.navigate("library")
        QTest.qWait(80)
        card = self.find("objectName", "poster-card")
        base = dict(card.property("show"))
        # Direct synthetic card mutations bypass the normal model projection.
        base.pop("secondaryText", None)
        for completed, status in ((False, "Ждём продолжения"),
                                  (False, "Все доступные серии просмотрены"),
                                  (True, "Нет на диске")):
            with self.subTest(completed=completed, status=status):
                card.setProperty("show", dict(base, kind="anime", completed=completed,
                                              progress={"cardStatus": status},
                                              missing=completed))
                QTest.qWait(25)
                sub = next(item for item in walk(card) if item.objectName() == "poster-subtext")
                self.assertEqual(sub.property("text"), status)
                self.assertEqual(any(item.objectName() == "poster-watched" for item in walk(card)), completed)
                if completed:
                    self.assertTrue(any(item.property("text") == "Нет на диске" for item in walk(card)))
                self.assertTrue(any(str(item.objectName()).startswith("bookmark-") for item in walk(card)))
        for language, watched, unwatched in (("ru", "Просмотрено", "Не просмотрено"),
                                             ("en", "Watched", "Unwatched")):
            app.setLanguage(language)
            QTest.qWait(40)
            card = self.find("objectName", "poster-card")
            for completed, status, expected in ((True, watched, ""),
                                                 (False, unwatched, "")):
                card.setProperty("show", dict(base, kind="anime", manual=True, completed=completed,
                                              manualStatus=status, manualUrl="https://example.invalid",
                                              progress=None))
                QTest.qWait(25)
                sub = next(item for item in walk(card) if item.objectName() == "poster-subtext")
                self.assertEqual(sub.property("text"), expected)
                download = next(item for item in walk(card) if item.objectName().startswith("card-download-"))
                tmdb = next(item for item in walk(card) if item.objectName().startswith("card-tmdb-"))
                self.assertFalse(download.mapRectToScene(download.boundingRect()).intersects(
                    tmdb.mapRectToScene(tmdb.boundingRect())))
                self.assertLessEqual(download.mapRectToScene(download.boundingRect()).bottom(),
                                     card.mapRectToScene(card.boundingRect()).bottom())
                self.assertEqual(card.property("watchedLabel"), watched)
                self.assertEqual(any(item.objectName() == "poster-watched" for item in walk(card)), completed)
            for status in (watched, unwatched):
                card.setProperty("show", dict(base, kind="anime", manual=False, completed=status == watched,
                                              progress={"cardStatus": status}, hasYear=True, yearText="2026"))
                QTest.qWait(20)
                sub = next(item for item in walk(card) if item.objectName() == "poster-subtext")
                self.assertTrue(sub.property("text").startswith("2026"))
                self.assertNotIn(sub.property("text"), (watched, unwatched))
        app.setLanguage("ru")

    def test_theme_picker_changes_theme_live_and_saves(self):
        def click_theme(name):
            # At high DPI the second row can start below the viewport.
            target = self.find("objectName", "theme-" + name)
            target.forceActiveFocus(Qt.TabFocusReason)
            center = target.mapToScene(target.boundingRect().center())
            self.assertTrue(self.window.contentItem().boundingRect().contains(center))
            self.click(target)

        app = self.app
        self.assertEqual(app.theme.themeId, "amber")
        self.click(self.find("section", "settings"))
        self.click(self.find("objectName", "settings-tab-3"))
        card = self.find("objectName", "theme-amber")
        self.assertTrue(card.property("active"))
        click_theme("discord")
        self.assertEqual(app.theme.themeId, "discord")
        self.assertEqual(app.journal.options.get("theme"), "discord")
        self.assertEqual(self.window.property("color").name(), "#313338")
        self.assertTrue(self.find("objectName", "theme-discord").property("active"))
        self.assertFalse(self.find("objectName", "theme-amber").property("active"))
        click_theme("opencode")
        self.assertEqual(app.theme.themeId, "opencode")
        self.assertEqual(self.window.property("color").name(), "#0f0f10")
        self.assertEqual(app.theme.sky["stops"][0], "#0f0f10")
        self.assertEqual(app.theme.chartInks[0], "#ff8a3d")
        click_theme("graphite")
        self.assertEqual(app.theme.themeId, "graphite")
        self.assertEqual(app.journal.options.get("theme"), "graphite")
        self.assertFalse(app.setTheme("missing"))
        # Все встроенные темы доступны в виде карточек выбора.
        names = [item.property("objectName") for item in walk(self.window.contentItem())
                 if str(item.property("objectName") or "").startswith("theme-")]
        self.assertEqual(len(names), len(app.theme.themes))
        self.assertIn("theme-midnight", names)

    def test_settings_backup_keyboard_and_resume_hint(self):
        self.window.resize(1020, 700)
        QTest.qWait(70)
        self.click(self.find("section", "settings"))
        self.click(self.find("objectName", "setting-resume"))
        rewind = self.find("objectName", "setting-rewind")
        self.assertFalse(rewind.isEnabled())
        self.assertIn("Сначала включите", rewind.property("hint"))
        self.click(self.find("objectName", "settings-tab-1"))
        options = self.find("objectName", "settings-options")
        progress = self.find("objectName", "setting-progress")
        progress.forceActiveFocus(Qt.TabFocusReason)
        for key, name in [(Qt.Key_Down, "exportButton"), (Qt.Key_Tab, "restoreButton"),
                          (Qt.Key_Up, "setting-progress")]:
            QTest.keyClick(self.window, key)
            QTest.qWait(50)
            item = self.window.activeFocusItem()
            self.assertEqual(item.objectName(), name)
            rect = item.mapRectToItem(options, item.boundingRect())
            self.assertGreaterEqual(rect.top(), -1)
            self.assertLessEqual(rect.bottom(), options.height() + 1)

    def test_settings_keyboard_focus_and_scaling(self):
        import i18n
        self.addCleanup(i18n.set_language, "ru")
        app = self.app
        app.navigate("settings")
        QTest.qWait(80)
        def key(code):
            QTest.keyClick(self.window, code)
            QTest.qWait(45)

        def focused(name):
            item = self.window.activeFocusItem()
            self.assertIsNotNone(item)
            self.assertEqual(item.objectName(), name)
            point = item.mapToScene(item.boundingRect().topLeft())
            self.assertGreaterEqual(point.x(), -1)
            self.assertGreaterEqual(point.y(), -1)
            self.assertLessEqual(point.y() + item.height(), self.window.height() + 1)
            self.assertLessEqual(point.x() + item.width(), self.window.width() + 1)
            return item

        native = self.qt.platformName() == "windows"
        for w, h, lang in ((1020, 700, "ru"), (1400, 900, "en")):
            if native:
                available = self.window.screen().availableGeometry()
                w, h = min(w, available.width() - 24), min(h, available.height() - 48)
            self.window.resize(w, h)
            QTest.qWait(50)
            self.assertEqual((self.window.width(), self.window.height()), (w, h))
            if "QT_SCALE_FACTOR" in os.environ and not native:
                self.assertAlmostEqual(self.window.devicePixelRatio(), float(os.environ["QT_SCALE_FACTOR"]), places=2)
            app.setLanguage(lang)
            QTest.qWait(100)
            self.window.requestActivate()
            tab = self.find("objectName", "settings-tab-0")
            tab.forceActiveFocus(Qt.TabFocusReason)
            key(Qt.Key_Right)
            focused("settings-tab-1")
            key(Qt.Key_Right)
            focused("settings-tab-2")
            key(Qt.Key_Down)
            focused("setting-continuePage")
            for _ in range(13):
                key(Qt.Key_Down)
            focused("setting-sleep")
            old = app.features["sleep"]
            key(Qt.Key_Space)
            self.assertEqual(app.features["sleep"], not old)
            key(Qt.Key_Return)
            self.assertEqual(app.features["sleep"], old)
            self.find("objectName", "settings-tab-2").forceActiveFocus(Qt.TabFocusReason)
            key(Qt.Key_Right)
            focused("settings-tab-3")
            key(Qt.Key_Down)
            focused("theme-amber")
            key(Qt.Key_Right)
            focused("theme-cinema")
            key(Qt.Key_Left)
            key(Qt.Key_Up)
            focused("settings-tab-3")
            if lang == "en":
                self.find("text", "Cinema poster")
            key(Qt.Key_Right)
            focused("settings-tab-4")
            key(Qt.Key_Right)
            focused("settings-tab-0")
            key(Qt.Key_Down)
            focused("setting-autoplay")
            key(Qt.Key_Tab)
            focused("setting-resume")
            key(Qt.Key_Space)
            key(Qt.Key_Down)
            focused("setting-tracks")
            key(Qt.Key_Up)
            focused("setting-resume")
            key(Qt.Key_Space)
            key(Qt.Key_Up)
            focused("setting-autoplay")
            key(Qt.Key_Up)
            focused("settings-tab-0")

    def test_english_notifications_and_progress(self):
        import i18n
        import viewmodel
        self.addCleanup(i18n.set_language, "ru")
        self.app.setLanguage("en")
        messages = []
        self.app.toast.connect(lambda message, kind: messages.append(message))
        self.app.saveManualEntry("", "movie", "", "", False)
        self.assertEqual(messages, ["Enter a title"])
        providers, _ = viewmodel.build_providers(None)
        self.assertNotRegex(str(providers), "[А-Яа-я]")
        for theme in self.app.theme.themes:
            self.assertNotRegex(i18n.tr(theme["description"]), "[А-Яа-я]")
        data = dict(active_label="S01E01", active_path=self.first, resume_kind="continue",
                    resume_path=self.first, position=120, duration=750, remaining=630)
        result = viewmodel.build_progress_model({"progress": data})
        self.assertEqual(result["primaryLabel"], "Resume · S01E01")
        self.assertNotRegex(str(result), "[А-Яа-я]")
        self.app.setLanguage("ru")
        self.assertEqual(viewmodel.build_progress_model({"progress": data})["primaryLabel"],
                         "Продолжить · S01E01")

    def test_settings_sidebar_access_at_minimum_window_height(self):
        for theme in ("amber", "cinema"):
            if self.app.theme.themeId != theme:
                self.assertTrue(self.app.setTheme(theme))
            self.window.resize(1020, self.window.minimumHeight())
            QTest.qWait(70)
            for section in ("recent", "calendar", "picks", "history", "stats",
                            "player", "storage", "status", "settings"):
                entry = self.find("section", section)
                self.assertGreaterEqual(entry.mapToScene(entry.boundingRect().topLeft()).y(), 0)
                self.assertLessEqual(entry.mapToScene(entry.boundingRect().bottomLeft()).y(), self.window.height())
            self.click(self.find("section", "settings"))
            self.assertEqual(self.app.page, "settings")

    def test_settings_toggles_and_subtitle_preview(self):
        app = self.app
        def toggle(key):
            row = self.find("objectName", "setting-" + key)
            row.forceActiveFocus(Qt.TabFocusReason)
            QTest.qWait(40)
            QTest.keyClick(self.window, Qt.Key_Space)
            QTest.qWait(40)
        self.click(self.find("section", "settings"))
        self.click(self.find("text", "Умное продолжение"))
        self.assertEqual(app.rewindSeconds, 0)
        self.click(self.find("text", "10 с"))
        self.assertEqual(app.rewindSeconds, 10)
        self.click(self.find("text", "Стиль субтитров"))
        self.click(self.find("text", "Georgia"))
        self.click(self.find("text", "+0,1 с"))
        self.click(self.find("text", "Применить стиль"))
        self.assertTrue(app.features["custom"])
        self.assertEqual(app.subtitleStyle["sub-font"], "Georgia")
        self.assertIn(("sub_delay", {"delay": .1}), self.commands)
        toggle("custom")
        self.assertFalse(app.features["custom"])
        self.click(self.find("text", "Данные"))
        toggle("autoScan")
        self.assertFalse(app.features["autoScan"])
        toggle("record")
        self.assertFalse(app.features["record"])
        self.click(self.find("text", "Интерфейс"))
        toggle("history")
        self.assertFalse(app.features["history"])
        self.assertFalse(any(i.property("glyph") == "schedule" for i in walk(self.window.contentItem())))
        toggle("history")
        self.click(self.find("section", "history"))

    def test_movie_and_storage_pages(self):
        app = self.app
        self.click(self.find("section", "movie"))
        self.click(self.find("text", "Выбрать папки"))
        editor = self.window.findChild(QObject, "libraryFolders")
        other = Path(self.first).parents[2] / "Films"
        other.mkdir()
        (other / "Fictional 1080p.mp4").write_bytes(b"x" * 2048)
        editor.applySelection(-1, QUrl.fromLocalFile(str(other)))
        QTest.qWait(40)
        self.click(self.find("text", "Сохранить"))
        self.assertEqual(app.librarySize, 1)
        self.click(self.find("title", "Fictional 1080p"))
        self.assertEqual(app.selectedOverview["kind"], "movie")
        self.find("text", "Смотреть")
        self.click(self.find("section", "recent"))
        self.assertEqual(app.libraryCard(0)["kind"], "movie")
        self.click(self.find("section", "storage"))
        self.assertEqual(app.storage["total"], "2.0 КБ")
        self.assertFalse(any(item.property("text") == "По разрешению" for item in walk(self.window.contentItem())))
        self.assertNotIn("qualities", app.storage)
        self.assertEqual(next(row["amount"] for row in app.storage["groups"] if row["label"] == "Фильмы"), "2.0 КБ")
        self.click(self.find("hint", "Открыть"))
        self.assertEqual(app.page, "show")
        app.goBack()
        self.assertEqual(app.page, "storage")

    def test_movie_continue_hero_actions(self):
        app = self.app
        root = Path(self.first).parents[2]
        series = Path(self.first).parents[1]
        films = root / "Films"
        films.mkdir()
        movie = films / "Cinema.Film.2024.1080p.mkv"
        movie.touch()
        state = Path(app.settings["resume_state_file"])
        data = json.loads(state.read_text(encoding="utf-8"))
        data["entries"]["movie"] = {
            "path": str(movie), "position": 120, "duration": 600, "updated": time.time() - 1,
        }
        state.write_text(json.dumps(data), encoding="utf-8")
        app.saveLibraryFolders([
            dict(path=str(series), kind="series"),
            dict(path=str(films), kind="movie"),
        ])
        self.assertEqual(app.counts["continue"], 2)
        self.assertEqual(app.latestCard["kind"], "movie")
        movie_id = app.latestCard["id"]
        movie_title = app.latestCard["displayTitle"]
        app.navigate("continue")
        QTest.qWait(50)
        episode_path = app._episode_index[normalize_key(str(movie))]["episode"]["path"]
        played = []
        app._start_play = lambda path, position, key: played.append((path, position, key))
        self.click(self.find("text", "Продолжить"))
        self.assertEqual(played[-1], (episode_path, 120.0, movie_id))
        self.click(self.find("text", "Сначала"))
        self.assertEqual(played[-1], (episode_path, 0.0, movie_id))
        self.click(self.find("text", "Отметить просмотренным"))
        QTest.qWait(50)
        self.click(self.find("text", "Просмотрено"))
        self.wait_for(lambda: app.counts["continue"] == 1)
        QTest.qWait(50)
        self.assertEqual(app.counts["movie"], 1)
        self.assertEqual(app.latestCard["kind"], "series")
        self.assertEqual(app._by_id[movie_id]["watchedCount"], 1)
        app.navigate("movie")
        QTest.qWait(50)
        self.click(self.find("title", movie_title))
        self.assertEqual(app.selectedOverview["kind"], "movie")
        self.assertEqual(app.selectedOverview["watchedCount"], 1)
        self.find("text", "Смотреть сначала")

    def test_new_controls(self):
        app = self.app
        key = app.latestCard["id"]
        app.navigate("library")
        QTest.qWait(50)
        self.assertFalse(any(item.property("field") == "quality" or item.property("text") == "Качество"
                             for item in walk(self.window.contentItem())))
        self.click(self.find("text", "Просмотр"))
        self.click(self.find("text", "В процессе"))
        self.assertEqual(app.librarySize, 1)
        self.click(self.find("hint", "Сбросить фильтры"))
        self.click(self.find("title", "Sample 00"))
        self.click(self.find("text", "Коллекции"))
        field = self.find("placeholderText", "Название коллекции")
        field.setProperty("text", "Offline")
        self.click(self.find("text", "Создать"))
        self.assertEqual(app.collections, {"Offline": [key]})
        self.click(self.find("text", "Offline   ·   1"))
        self.assertEqual(app.collections["Offline"], [])
        QTest.keyClick(self.window, Qt.Key_Escape)
        QTest.qWait(50)
        self.click(self.find("text", "Весь сериал"))
        self.click(self.find("text", "Просмотрено"))
        self.assertEqual(app.selectedOverview["watchedCount"], 2)
        self.click(self.find("text", "Сезон 1"))
        self.click(self.find("text", "Не просмотрено"))
        self.assertEqual(app.selectedOverview["watchedCount"], 1)
        self.click(self.find("section", "history"))
        self.find("text", "История пока пуста")
        self.click(self.find("section", "stats"))
        self.find("text", "Календарь просмотра")
        self.click(self.find("section", "player"))
        self.click(self.find("text", "Настройки и действия"))
        self.click(self.find("text", "Автопереход"))
        self.assertFalse(app.autoplay)

    def test_progress_reuses_scan_without_postponing_folder_checks(self):
        app = self.app
        app.enable_async_scans()
        app._last_scan -= 31
        app.rescan()
        self.wait_for(lambda: not app.scanActive)
        last_scan = app._last_scan
        app._tick()
        self.assertFalse(app.scanActive)
        app.library._raw_time -= 10
        (Path(self.first).parent / "S01E02.mkv").touch()
        app._request_scan("progress")
        self.wait_for(lambda: not app.scanActive)
        self.assertEqual(app._last_scan, last_scan)
        self.assertEqual(app.libraryCard(0)["episodeCount"], 2)

    def test_auto_discovery_and_history(self):
        app = self.app
        app.enable_async_scans()
        new = Path(self.first).parent / "S01E02.mkv"
        new.touch()
        app._last_scan -= 31
        app._tick()
        self.wait_for(lambda: not app.scanActive)
        self.assertEqual(app.libraryCard(0)["episodeCount"], 3)
        hit = app._episode_index[self.first.lower().replace(chr(92), "/")]
        app.journal.last = None
        for i in range(8):
            app.journal.sample(dict(self.raw, position=60+i), hit, "Synthetic", now=i)
        app.navigate("history")
        QTest.qWait(60)
        self.click(self.find("text", "Sample 00"))
        self.assertEqual(app.page, "show")
        app.goBack()
        self.assertEqual(app.page, "history")
        app.navigate("stats")
        QTest.qWait(50)
        self.find("text", "7 с")

    def test_disconnect_retry_cancel_and_recover(self):
        app = self.app
        app.navigate("library")
        QTest.qWait(100)
        folder = Path(self.first).parents[1]
        unplugged = folder.with_name("unplugged")
        folder.rename(unplugged)
        app.rescan()
        QTest.qWait(120)
        warning = self.find("objectName", "library-recovery-message")
        self.assertIn("Подключите диск", warning.property("text"))
        self.click(self.find("objectName", "retry-library"))
        self.assertFalse(app.libraryRoots[0]["exists"])
        self.open_settings_folders()
        editor = self.window.findChild(QObject, "libraryFolders")
        editor.applySelection(0, QUrl.fromLocalFile(str(unplugged)))
        self.click(self.find("text", "Отмена"))
        self.assertEqual(app.settings["library_roots"], [str(folder)])
        app.navigate("library")
        QTest.qWait(50)
        warning = self.find("objectName", "library-recovery-message")
        unplugged.rename(folder)
        self.click(self.find("objectName", "retry-library"))
        self.wait_for(lambda: not warning.isVisible())
        self.assertTrue(app.libraryRoots[0]["exists"])
        self.assertEqual(app.counts["all"], 18)

    def test_failed_library_build_can_retry_from_grid(self):
        app = self.app
        app.navigate("library")
        QTest.qWait(80)
        grid = self.find("reuseItems", True)
        normal = grid.mapRectToScene(grid.boundingRect())
        with patch.object(app.library, "build", side_effect=PermissionError("private-path")):
            app.rescan()
            self.assertNotIn("private-path", app.libraryError)
            self.assertIn("Проверьте доступ", app.libraryError)
        retry = self.find("objectName", "retry-library")
        warning = self.find("objectName", "library-recovery-message")

        def recovery_laid_out():
            # Visibility updates synchronously, but Qt positions the newly shown
            # recovery row on polish. Before that it overlaps the filter bar.
            button = retry.mapRectToScene(retry.boundingRect())
            message = warning.mapRectToScene(warning.boundingRect())
            shelf = grid.mapRectToScene(grid.boundingRect())
            return (retry.isVisible() and retry.isEnabled() and warning.isVisible()
                    and button.width() > 0 and button.height() > 0
                    and button.left() >= message.right()
                    and abs(button.right() - shelf.right()) <= 1
                    and button.bottom() <= shelf.top()
                    and shelf.top() > normal.top())

        self.wait_for(recovery_laid_out)
        with patch.object(app.library, "build", wraps=app.library.build) as build:
            self.click(retry)
            self.wait_for(lambda: not app.libraryError)
            self.assertEqual(build.call_count, 1)
        self.wait_for(lambda: not warning.isVisible()
                      and grid.mapRectToScene(grid.boundingRect()) == normal)

    def open_settings_folders(self):
        if self.app.page != "settings":
            self.app.navigate("settings")
            QTest.qWait(40)
        self.click(self.find("objectName", "settings-tab-1"))
        self.click(self.find("objectName", "settings-library-folders"))

    def test_library_folder_picker_and_cancel(self):
        self.app.navigate("library")
        QTest.qWait(30)
        self.open_settings_folders()
        self.click(self.find("text", "Изменить"))
        # Offscreen uses Qt's own picker. Exercise its real acceptance signal.
        picker = next(w for w in self.qt.topLevelWindows() if w.isVisible() and w != self.window)
        for label in ("Sample 02", "Open"):
            def target():
                return next((i for i in walk(picker.contentItem()) if i.property("text") == label), None)
            self.wait_for(target)
            item = target()
            QTest.mouseClick(picker, Qt.LeftButton, Qt.NoModifier,
                             item.mapToScene(item.boundingRect().center()).toPoint())
            QTest.qWait(40)
        original = Path(self.first).parents[1]
        self.find("path", str(original / "Sample 02"))
        self.click(self.find("text", "Отмена"))
        self.open_settings_folders()
        self.find("path", str(original))
        self.window.requestActivate()
        QTest.qWait(20)
        QTest.keyClick(self.window, Qt.Key_Escape)
        self.assertFalse(self.window.findChild(QObject, "libraryFolders").property("visible"))
        self.assertFalse((original.parent / "script-opts").exists())

    def test_library_folder_editor_rescans_and_reopens(self):
        app = self.app
        app.enable_async_scans()
        app.navigate("library")
        QTest.qWait(30)
        self.open_settings_folders()
        editor = self.window.findChild(QObject, "libraryFolders")
        other = Path(self.first).parents[2] / "Подборка #2"
        (other / "Beta").mkdir(parents=True)
        (other / "Beta" / "01.mp4").touch()
        editor.applySelection(-1, QUrl.fromLocalFile(str(other)))
        QTest.qWait(40)
        row = self.find("path", str(other))
        self.click(next(i for i in walk(row) if i.property("text") == "Аниме"))
        self.click(self.find("text", "Сохранить"))
        self.wait_for(lambda: not (app.scanActive or app._status_active))
        self.assertEqual((app.counts["series"], app.counts["anime"]), (18, 1))
        self.assertEqual(app.status["library"]["animeCount"], 1)
        self.open_settings_folders()
        self.assertEqual(self.find("path", str(other)).property("kind"), "anime")
        editor.applySelection(-1, QUrl.fromLocalFile(str(other)))
        QTest.qWait(40)
        self.click(self.find("text", "Сохранить"))
        self.assertTrue(editor.property("visible"))
        self.assertIn("уже есть", editor.property("error"))
        self.click(self.find("text", "Отмена"))
        self.open_settings_folders()
        self.click(self.find("hint", "Убрать из библиотеки"))
        self.click(self.find("text", "Сохранить"))
        self.wait_for(lambda: not (app.scanActive or app._status_active))
        self.assertEqual((app.counts["series"], app.counts["anime"]), (0, 1))
        self.assertTrue(Path(self.first).exists())

    def test_folder_editor_waits_for_active_scan(self):
        app = self.app
        app.enable_async_scans()
        release = threading.Event()
        build = app.library.build

        def delayed(force_scan):
            release.wait(4)
            return build(force_scan)

        app.library.build = delayed
        app.manualRefresh()
        try:
            self.open_settings_folders()
            self.click(self.find("hint", "Убрать из библиотеки"))
            self.assertFalse(self.find("text", "Сканирую…").isEnabled())
            self.assertTrue(app.saveLibraryFolders([]))
            self.assertEqual(len(app.configuredFolders()), 1)
        finally:
            release.set()
        self.wait_for(lambda: not app.scanActive)
        self.click(self.find("text", "Сохранить"))
        self.wait_for(lambda: not (app.scanActive or app._status_active))
        self.assertEqual(app.counts["all"], 0)
        app.navigate("continue")
        QTest.qWait(60)  # Let the new empty state finish layout before hit testing.
        self.click(self.find("text", "Выбрать папки"))
        self.find("text", "Нет папок для сканирования")
        self.click(self.find("text", "Отмена"))

    def test_equal_length_search_and_reset(self):
        self.app.setSearch("Sample 01")
        QTest.qWait(40)
        self.find("title", "Sample 01")
        self.app.setSearch("Sample 11")
        QTest.qWait(40)
        self.click(self.find("title", "Sample 11"))
        self.assertEqual(self.app.selectedShow["folder"], "Sample 11")
        self.app.goBack()
        self.app.setSearch("missing")
        QTest.qWait(30)
        self.click(self.find("text", "Сбросить поиск"))
        self.assertEqual(self.app.librarySize, 18)
        self.assertTrue(self.find("reuseItems", True).property("atYBeginning"))

    def test_search_heading_only_on_results(self):
        self.app.setSearch("Sample 01")
        QTest.qWait(30)
        self.find("text", "Поиск")
        self.click(self.find("title", "Sample 01"))
        self.assertFalse(any(i.property("text") == "Поиск" for i in walk(self.window.contentItem())))
        self.app.goBack()
        self.assertEqual(self.app.search, "Sample 01")
        self.find("text", "Поиск")

    def test_banner_limits_backdrop_and_fallback_poster(self):
        app = self.app
        app.tmdb.allow_downloads(False)
        app.tmdb.image_dir.mkdir(parents=True, exist_ok=True)
        app.navigate("continue")
        show = app._built_by_id[app.latestCard["id"]]
        self.window.resize(1800, 900)
        for field, width, height in (("poster_file", 500, 750), ("backdrop_file", 1280, 720)):
            image = QImage(width, height, QImage.Format_RGB32)
            image.fill(Qt.blue)
            path = app.tmdb.image_dir / (field + ".png")
            self.assertTrue(image.save(str(path)))
            app.tmdb._meta["shows"][app.tmdb.cache_key(show)] = {field: path.name}
            app._rebuild_views_only()
            self.wait_for(lambda: any(item.width() > 1280 and item.implicitWidth() == width
                                      and item.property("source") == QUrl.fromLocalFile(str(path))
                                      for item in walk(self.window.contentItem())))

    def test_clear_posters_does_not_trigger_download(self):
        app = self.app
        app.enable_async_scans()
        requests = []
        app.tmdb.prefetch = lambda shows, **kw: requests.append(len(shows))
        app.tmdb._fetch_metadata = lambda *a: {"title": "Changed"}
        app.tmdb.ensure_show({"folder": "Sample 00"})
        app._tick()
        self.assertEqual(app.latestCard["displayTitle"], "Changed")
        app.clearCache("posters")
        self.wait_for(lambda: not (app.cacheBusy or app._scan_active or app._status_active))
        self.assertEqual(app.latestCard["displayTitle"], "Sample 00")
        self.assertEqual(requests, [])
        app.manualRefresh()
        self.wait_for(lambda: not (app._scan_active or app._status_active))
        self.assertEqual(requests, [18])

    def test_scan_started_before_clear_does_not_restore_posters(self):
        app = self.app
        entered, release = threading.Event(), threading.Event()
        build = app.library.build
        calls = []

        def delayed(force_scan):
            entered.set()
            release.wait(3)
            return build(force_scan)

        def fetch(show, epoch):
            calls.append(show["id"])
            return {"title": "obsolete", "updated": time.time()}

        app.library.build = delayed
        app.tmdb._token = lambda: "offline"
        app.tmdb._fetch_metadata = fetch
        app.enable_async_scans()
        app.rescan()
        self.assertTrue(entered.wait(1))
        app.clearCache("posters")
        self.wait_for(lambda: not app.cacheBusy)
        release.set()
        self.wait_for(lambda: not (app._scan_active or app._status_active or app.tmdb.is_fetching()))
        self.assertEqual(calls, [])
        self.assertEqual(app.tmdb.cache_info()["metadata_entries"], 0)
