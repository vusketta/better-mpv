from ui_fixture import WindowTests, walk
import json
import logging
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse
from PySide6.QtCore import Qt
from PySide6.QtQml import QQmlEngine, QQmlExpression
from PySide6.QtTest import QTest
from bridge import ControlBridge
from media import normalize_key
from player import default_state
from picks import BATCH


class PersonalTests(WindowTests):
    def start_local_picks(self):
        # Exercise the user's explicit source selection without a real online cold start.
        self.window.setProperty("picksState", {"external": False, "kind": "series"})
        self.app.navigate("picks")

    def pick_titles(self):
        return [item.property("text") for item in walk(self.window.contentItem())
                if item.objectName() == "pick-title" and item.property("text")]

    def click_pick_action(self, name):
        item = self.find("objectName", name)
        item.forceActiveFocus()
        QTest.qWait(40)
        self.click(item)

    def test_recommendations_next_page(self):
        pages = []
        def discover(*args, page, **kwargs):
            pages.append(page)
            ids = range(1, BATCH + 1) if page == 1 else range(BATCH - 1, 2 * BATCH + 1)
            return [dict(displayTitle=f"Pick {i}", yearText="", genres=[],
                         url=f"https://www.themoviedb.org/tv/{i}") for i in ids], 2 if page == 1 else 0
        self.start_local_picks()
        QTest.qWait(120)
        with patch.object(self.app.tmdb, "discover_picks", side_effect=discover):
            self.click(self.find("objectName", "picks-online"))
            more = self.find("objectName", "picks-next")
            back = self.find("objectName", "picks-back")
            self.assertFalse(back.isEnabled())
            self.wait_for(lambda: len(self.pick_titles()) == BATCH and more.isEnabled() and pages)
            first = self.pick_titles()
            self.click(more)
            self.wait_for(lambda: len(self.pick_titles()) == BATCH and not set(first) & set(self.pick_titles()))
            second = self.pick_titles()
            self.assertEqual(len(set(first + second)), BATCH * 2)
            self.assertTrue(back.isEnabled())
            self.click(back)
            self.assertEqual(self.pick_titles(), first)
            self.click(more)
            self.assertEqual(self.pick_titles(), second)
            self.assertEqual(pages, [1, 2])
            self.assertFalse(more.isEnabled())
            self.click_pick_action("pick-more")
            self.click(self.find("objectName", "pick-watched"))
            entry, = self.app.journal.manual_entries()
            self.assertTrue(entry["watched"])
            self.assertEqual(entry["title"], second[0])
            self.click(self.find("objectName", "pick-rating-9"))
            self.assertEqual(self.app.myRatings, {entry["id"]: 9})
            self.click_pick_action("pick-bookmark")
            saved = {row["title"]: row["watched"] for row in self.app.journal.manual_entries()}
            self.assertEqual(saved, {second[0]: True, second[1]: False})
            added = next(row for row in self.app.journal.manual_entries() if not row["watched"])
            self.assertIn(added["id"], self.app.journal.options["watchlist"])
            self.assertFalse(added["url"])
            self.assertNotIn("hiddenPicks", self.app.journal.options)

    def test_recommendations_replace_hidden_card(self):
        template = self.app._all_views[0]
        self.app._all_views = [dict(template, id=str(i), kind="series", watchedCount=0,
                                    displayTitle="Очень длинное русское название сериала " + str(i))
                               for i in range(2 * BATCH)]
        self.start_local_picks()
        self.wait_for(lambda: len(self.pick_titles()) == BATCH)
        first = self.pick_titles()
        self.click(self.find("objectName", "picks-next"))
        self.wait_for(lambda: len(self.pick_titles()) == BATCH and not set(first) & set(self.pick_titles()))
        for action in ("pick-watched", "pick-hidden"):
            self.click_pick_action("pick-more")
            self.click(self.find("objectName", action))
            if action == "pick-watched":
                self.click(self.find("text", "Без оценки"))
                self.assertEqual(self.app.myRatings, {})
        hidden = self.app.journal.options["hiddenPicks"]
        self.assertEqual(len(set(hidden)), 2)
        back = self.find("objectName", "picks-back")
        self.assertTrue(back.isEnabled())
        self.click(back)
        self.assertEqual(self.pick_titles(), first)
        self.click(self.find("objectName", "picks-next"))
        self.assertEqual(len(self.pick_titles()), BATCH - 2)
        self.click(self.find("objectName", "picks-anime"))
        self.wait_for(lambda: not self.pick_titles())
        self.assertFalse(back.isEnabled())

    def test_recommendations_refresh_and_switch_while_provider_slow(self):
        from PySide6.QtCore import QTimer
        app = self.app
        template = app._all_views[0]
        app._all_views = [dict(template, id=f"synthetic-{i}", displayTitle=f"Local {i}",
                               watchedCount=0, kind="series") for i in range(10000)]
        self.start_local_picks()
        self.wait_for(lambda: len(self.pick_titles()) == BATCH)
        initial = self.pick_titles()
        self.click(self.find("objectName", "picks-refresh"))
        self.wait_for(lambda: len(self.pick_titles()) == BATCH and self.pick_titles() != initial)
        self.assertFalse(set(initial) & set(self.pick_titles()))
        current = self.pick_titles()
        started = threading.Event()
        release = threading.Event()
        ticks = []
        timer = QTimer()
        timer.setInterval(20)
        timer.timeout.connect(lambda: ticks.append(time.perf_counter()))
        timer.start()

        def provider(*args, **kwargs):
            started.set()
            release.wait(5)
            return [dict(displayTitle="External late", genres=[], yearText="",
                         url="https://www.themoviedb.org/tv/912")], 0

        def slow_db():
            time.sleep(.65)
            return []
        try:
            # Opening and refreshing must not consult SQLite, even if an old
            # full-manual query would have blocked 650ms.
            with patch.object(app.journal, "manual_entries", side_effect=slow_db) as database, \
                    patch.object(app.tmdb, "discover_picks", side_effect=provider):
                self.click(self.find("objectName", "picks-online"))
                self.wait_for(started.is_set)
                self.assertEqual(self.pick_titles(), current)
                QTest.qWait(160)
                self.assertGreaterEqual(len(ticks), 4)
                self.assertFalse(self.find("objectName", "pick-primary").isEnabled())
                self.assertFalse(self.find("objectName", "pick-bookmark").isEnabled())
                self.click(self.find("objectName", "picks-local"))
                self.wait_for(lambda: self.find("objectName", "pick-primary").isEnabled())
                self.assertTrue(all(t.startswith("Local ") for t in self.pick_titles()))
                self.assertFalse(database.called)
                release.set()
                QTest.qWait(200)
                self.assertNotIn("External late", self.pick_titles())
        finally:
            release.set()
            timer.stop()

    def test_rating_from_detail(self):
        key = self.app.latestCard["id"]
        self.app.openShow(key)
        QTest.qWait(120)
        self.click(self.find("objectName", "show-my-rating"))
        self.click(self.find("objectName", "pick-rating-7"))
        self.assertEqual(self.app.myRatings.get(key), 7)
        self.click(self.find("objectName", "show-my-rating"))
        self.click(self.find("text", "Сбросить"))
        self.assertNotIn(key, self.app.myRatings)

    def test_recommendations_show_each_genre_only_once(self):
        app = self.app
        app.journal.save("favoriteGenres", ["Драма", "Drama", "комедия"])
        app.optionsChanged.emit()
        sample = app._all_views[0]
        app._all_views = [dict(sample, id="genre-demo", kind="series", linkedId="",
                               watchedCount=0, manualWatched=False,
                               genres=["Драма", "Drama", "комедия"])]
        app._by_id = {row["id"]: row for row in app._all_views}
        self.window.resize(1400, 900)
        self.start_local_picks()
        self.click(self.find("objectName", "picks-genre-filter"))
        keys = [item.property("genreKey") for item in walk(self.window.contentItem())
                if item.objectName() == "pick-genre"]
        self.assertTrue(keys)
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(keys.count("drama"), 1)
        self.assertEqual(keys.count("comedy"), 1)

    def test_recommendations_page(self):
        self.app.navigate("library")
        for width, height in [(1020, 700), (1400, 900)]:
            self.window.resize(width, height)
            QTest.qWait(80)
            self.app.navigate("picks")
            QTest.qWait(120)
            self.wait_for(lambda: self.find("objectName", "picks-genre-filter").isVisible())
            self.app.navigate("library")
            QTest.qWait(100)


    def test_missing_episode_row_is_disabled_until_return(self):
        app = self.app
        self.raw.update(default_state())
        app._sync_player()
        key = app.latestCard["id"]
        Path(self.first).unlink()
        app._reload_library(True)
        app.openShow(key)
        for width, height in ((1020, 700), (1400, 900)):
            self.window.resize(width, height)
            QTest.qWait(70)
            row = self.find("stateText", "Нет на диске")
            self.assertFalse(row.isEnabled())
            self.assertEqual(app.selectedShow["primaryPath"], self.second)
        Path(self.first).touch()
        app._reload_library(True)
        self.assertEqual(app.selectedShow["primaryPath"], self.first)
        self.assertEqual(app.selectedShow["progress"]["resumePosition"], 60)

    def test_manual_refresh_during_initial_scan(self):
        self.app.enable_async_scans()
        build = self.app.library.build
        calls = []

        def delayed(force_scan):
            calls.append(force_scan)
            time.sleep(0.04)
            return build(force_scan)

        self.app.library.build = delayed
        self.app.initialize()
        self.app.manualRefresh()
        self.app.rescan()
        self.app.rescan()
        self.app.setSearch("Sample 13")
        self.wait_for(lambda: not self.app._scan_active and not self.app._status_active)
        self.assertEqual(calls, [True, True])
        self.assertFalse(self.app.rescanBusy or self.app.refreshBusy)
        self.assertEqual(self.app.libraryCard(0)["folder"], "Sample 13")

    def test_external_search_menu(self):
        app = self.app
        calls = []

        def menu():
            self.click(self.find("objectName", "showExternalSearch"))

        with patch("links.open_url", side_effect=lambda url: calls.append(url) or True):
            app.navigate("continue")
            QTest.qWait(50)
            self.assertFalse(any(item.objectName() == "libraryExternalSearch"
                                 for item in walk(self.window.contentItem())))
            show_id = app.latestCard["id"]
            key = app.tmdb.cache_key(app._built_by_id[show_id])
            app.tmdb._meta["shows"][key] = {"title": "Настоящее шоу", "updated": int(time.time())}
            app._rebuild_views_only()
            app.openShow(show_id)
            QTest.qWait(60)
            menu()
            QTest.keyClick(self.window, Qt.Key_Escape)
            QTest.qWait(50)
            self.assertFalse(calls)
            menu()
            self.click(self.find("text", "RuTracker"))
            self.assertEqual(parse_qs(urlparse(calls[-1]).query)["nm"], ["Настоящее шоу"])
            menu()
            QTest.keyClick(self.window, Qt.Key_Down)
            QTest.keyClick(self.window, Qt.Key_Space)
            QTest.qWait(50)
            self.assertEqual(len(calls), 2)
            self.assertEqual(urlparse(calls[-1]).netloc, "thepiratebay.org")
            self.assertTrue(parse_qs(urlparse(calls[-1]).query).get("q"))
            app.navigate("player")
            QTest.qWait(60)
            self.click(self.find("text", "Настройки и действия"))
            self.assertFalse(any(item.property("objectName") in ("libraryExternalSearch", "showExternalSearch") or
                                 item.property("text") in ("RuTracker", "The Pirate Bay")
                                 for item in walk(self.window.contentItem())))

    def test_continue_heading_fits_toolbar(self):
        self.app.setLanguage("ru")
        self.app.setSearch("")
        for page, expected in (("continue", "Продолжить просмотр"), ("library", "Вся библиотека")):
            self.app.navigate(page)
            for width in (1020, 1140, 1280, 1400):
                with self.subTest(page=page, width=width):
                    self.window.resize(width, 650)
                    QTest.qWait(80)
                    title = self.find("objectName", "pageHeaderTitle")
                    self.wait_for(lambda: title.property("text") == expected)
                    self.assertFalse(title.property("truncated"), title.property("text"))

    def test_long_russian_movie_title_in_library(self):
        app = self.app
        app.navigate("library")
        title = ("Путешествие за полярный круг: история зимней экспедиции к берегам "
                 "Северного Ледовитого океана и возвращения домой через заснеженные "
                 "горные перевалы Восточной Сибири")
        entry_id = app.saveManualEntry("", "movie", title, "", False)
        self.assertTrue(entry_id)
        app.setSearch("Путешествие за полярный круг")

        def find_card():
            return next((item for item in walk(self.window.contentItem())
                         if item.property("objectName") == "poster-card"
                         and item.property("show")["id"] == entry_id), None)

        self.wait_for(find_card)
        card = find_card()
        label = next(item for item in card.childItems() if item.property("text") == title)
        self.assertEqual(label.property("maximumLineCount"), 2)
        self.wait_for(lambda: label.width() > 0 and label.property("lineCount") == 2)
        self.assertTrue(label.property("truncated"))
        elides_right = QQmlExpression(QQmlEngine.contextForObject(label), label, "elide === Text.ElideRight")
        self.assertTrue(elides_right.evaluate()[0], elides_right.error().toString())
        self.click(card)
        self.wait_for(lambda: app.page == "show")
        self.assertEqual(app.selectedOverview["id"], entry_id)
        self.assertEqual(app.selectedOverview["displayTitle"], title)

    def test_external_search_layout_and_language(self):
        app = self.app
        app.openShow(app.latestCard["id"])
        for width, height, language in ((1020, 700, "ru"), (1400, 900, "en")):
            self.window.resize(width, height)
            app.setLanguage(language)
            QTest.qWait(120)
            button = self.find("objectName", "showExternalSearch")
            self.assertEqual(button.property("caption"), "Искать в интернете" if language == "ru" else "Search the web")
            self.assertGreaterEqual(button.width(), 40)
            self.click(button)
            for site in ("RuTracker", "The Pirate Bay"):
                item = self.find("text", site)
                point = item.mapToScene(item.boundingRect().center())
                self.assertTrue(0 < point.x() < width and 0 < point.y() < height)
            QTest.keyClick(self.window, Qt.Key_Escape)
            QTest.qWait(70)
            self.assertTrue(button.hasActiveFocus())

    def test_topbar_library_controls_only_in_media_library(self):
        app = self.app

        def visible(key, value):
            return any(item.property(key) == value for item in walk(self.window.contentItem()))

        controls = (
            ("placeholderText", "Поиск по библиотеке"),
            ("hint", "Обновить данные"),
        )
        for page in ("continue", "recent", "movie", "series", "anime", "library"):
            app.navigate(page)
            QTest.qWait(100)
            self.assertFalse(visible("objectName", "libraryExternalSearch"))
            self.assertFalse(visible("glyph", "folder_open") and visible("text", "Папки библиотеки"))
            for key, value in controls:
                self.assertTrue(visible(key, value), f"{key}={value!r} missing on {page}")

        app.openShow(app.latestCard["id"])
        QTest.qWait(100)
        for key, value in controls:
            self.assertFalse(visible(key, value), f"{key}={value!r} visible on show")

        for page in ("history", "stats", "storage", "status", "settings", "player"):
            app.navigate(page)
            QTest.qWait(120)
            for key, value in controls:
                self.assertFalse(visible(key, value), f"{key}={value!r} visible on {page}")
        QTest.qWait(120)

    def test_metadata_dialog_bind_and_title(self):
        app = self.app
        app.tmdb._token = lambda: "offline"
        app.tmdb.allow_downloads(False)
        app.tmdb.request_episode_ratings = lambda *args, **kwargs: None
        show_id = app.latestCard["id"]
        raw = app._built_by_id[show_id]

        def fake_http(url, headers=None, timeout=8.0):
            if "/search/tv" in url:
                return {"results": [{
                    "id": 777, "name": "Правильный сериал", "original_name": "Right Show",
                    "first_air_date": "2020-05-01", "overview": "Описание",
                }]}
            if "/tv/777" in url:
                return {
                    "id": 777, "name": "Правильный сериал", "original_name": "Right Show",
                    "overview": "Описание", "first_air_date": "2020-05-01",
                    "genres": [{"name": "Драма"}], "vote_average": 8.1,
                    "number_of_seasons": 1, "number_of_episodes": 8,
                }
            return {}

        app.openShow(show_id)
        QTest.qWait(50)
        with patch("tmdb.http_json", side_effect=fake_http):
            self.click(self.find("text", "Метаданные"))
            field = self.find("placeholderText", "Название для поиска в TMDB")
            field.setProperty("text", "Правильный")
            QTest.qWait(30)
            self.click(self.find("text", "Найти"))
            self.assertTrue(app.metadataInfo(show_id)["hasOverride"] is False)
            self.wait_for(lambda: any(item.objectName() == "metadata-select" and item.isEnabled()
                                      for item in walk(self.window.contentItem())))
            QTest.qWait(60)  # Let the asynchronous ListView delegate finish layout.
            self.click(self.find("objectName", "metadata-select"))
            self.wait_for(lambda: app.selectedOverview["displayTitle"] == "Правильный сериал")
            self.assertEqual(app.selectedOverview["displayTitle"], "Правильный сериал")
            self.assertEqual(app.selectedOverview["originalTitle"], "Right Show")
            self.assertTrue(app.metadataInfo(show_id)["hasOverride"])
            title_field = self.find("placeholderText", "Название для отображения")
            title_field.setProperty("text", "Моё название")
            QTest.qWait(30)
            self.click(self.find("text", "Сохранить название"))
            QTest.qWait(50)
            self.assertEqual(app.selectedOverview["displayTitle"], "Моё название")
            self.assertEqual(app.metadataInfo(show_id)["baseTitle"], "Правильный сериал")
            self.click(self.find("text", "Сбросить привязку"))
            self.wait_for(lambda: not app.metadataInfo(show_id)["hasOverride"])
            self.assertEqual(app.selectedOverview["displayTitle"], raw["folder"])

    def test_backup_controls_in_settings(self):
        self.click(self.find("section", "settings"))
        self.click(self.find("objectName", "settings-tab-0"))
        self.assertFalse(any(item.property("text") == "Резервная копия"
                             for item in walk(self.window.contentItem())))
        self.click(self.find("objectName", "settings-tab-1"))
        QTest.qWait(40)
        self.find("text", "Резервная копия")
        self.find("text", "Экспортировать копию")
        self.find("text", "Восстановить из копии")

    def test_history_and_stats_labels_follow_language(self):
        import i18n
        self.addCleanup(i18n.set_language, "ru")
        for page, russian, english in (("history", "История пока пуста", "No viewing history yet"),
                                       ("stats", "Календарь просмотра", "Viewing calendar")):
            self.app.navigate(page)
            for language, label in (("ru", russian), ("en", english), ("ru", russian)):
                with self.subTest(page=page, language=language):
                    self.app.setLanguage(language)
                    self.wait_for(lambda: any(item.property("text") == label
                                              for item in walk(self.window.contentItem())))

    def test_history_filters_and_stats_csv_controls(self):
        app = self.app
        show_id = app.latestCard["id"]
        started = time.time() - 120
        day = time.strftime("%Y-%m-%d", time.localtime(started))
        with app.journal.db() as db:
            db.execute("DELETE FROM sessions")
            db.execute(
                "INSERT INTO sessions(path,series,title,label,started,seconds,day,finished,source_id) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (normalize_key(self.first), show_id, "Sample 00", "S01E01", started, 60.0, day, 0, "ui-history-1"),
            )
        app.activityChanged.emit()
        self.assertEqual(len(app.statistics["calendar"]), 52 * 7)
        app.navigate("history")
        QTest.qWait(60)
        self.find("text", "Sample 00")
        self.click(self.find("objectName", "history-kind-movie"))
        self.wait_for(lambda: app.historyFilter["kind"] == "movie")
        self.find("text", "Ничего не найдено")
        self.click(self.find("objectName", "history-kind-series"))
        self.wait_for(lambda: app.historyFilter["kind"] == "series")
        self.find("text", "Sample 00")
        from_field = self.find("objectName", "history-date-from")
        from_field.setProperty("text", "2099-01-01")
        to_field = self.find("objectName", "history-date-to")
        to_field.setProperty("text", "2099-12-31")
        self.click(self.find("objectName", "history-apply"))
        self.wait_for(lambda: app.historyFilter["from"] == "2099-01-01")
        self.assertFalse(app.history["rows"])
        self.find("text", "Ничего не найдено")
        self.click(self.find("text", "Сбросить фильтр"))
        self.wait_for(lambda: app.historyFilter["kind"] == "all")
        QTest.qWait(40)
        self.assertEqual(app.historyFilter, {"from": "", "to": "", "kind": "all"})
        self.find("text", "Sample 00")
        app.navigate("stats")
        QTest.qWait(60)
        self.find("text", "Экспортировать CSV")

    def test_keyboard_activation_of_cards(self):
        app = self.app
        app.navigate("library")
        QTest.qWait(50)
        card = next(item for item in walk(self.window.contentItem())
                    if item.property("objectName") == "poster-card")
        card.forceActiveFocus()
        QTest.qWait(30)
        self.assertTrue(card.property("activeFocus"))
        show_id = card.property("show")["id"]
        QTest.keyClick(self.window, Qt.Key_Return)
        QTest.qWait(50)
        self.assertEqual(app.page, "show")
        self.assertEqual(app.selectedOverview["id"], show_id)
        app.goBack()
        QTest.qWait(40)

        other = str(Path(self.first).parents[1] / "Sample 01" / "S01E01.mkv")
        state = Path(app.settings["resume_state_file"])
        data = json.loads(state.read_text(encoding="utf-8"))
        data["entries"]["second"] = {
            "path": other, "position": 30, "duration": 900, "updated": time.time() - 1,
        }
        state.write_text(json.dumps(data), encoding="utf-8")
        app._reload_library(True, True)
        app.navigate("continue")
        QTest.qWait(50)
        resume = next(item for item in walk(self.window.contentItem())
                      if item.property("objectName") == "resume-card")
        played = []
        app._start_play = lambda path, position, key: played.append((path, position, key))
        resume.forceActiveFocus()
        QTest.qWait(30)
        self.assertTrue(resume.property("activeFocus"))
        QTest.keyClick(self.window, Qt.Key_Space)
        QTest.qWait(40)
        self.assertEqual(played[-1][2], resume.property("show")["id"])

    def test_real_titles_in_show_player_and_mpv(self):
        app = self.app
        show_id = app.latestCard["id"]
        raw_show = app._built_by_id[show_id]
        key = app.tmdb.cache_key(raw_show)
        now = int(time.time())
        app.tmdb._meta["shows"][key] = {
            "title": "Настоящее шоу", "original_title": "Real Show", "year": 2024,
            "updated": now, "tmdb_id": 99,
        }
        app.tmdb._meta.setdefault("episode_ratings", {})[key] = {
            "tmdb_id": 99,
            "seasons": {
                "1": {"updated": now, "source": "omdb", "stills_checked": True, "titles_checked": True,
                      "episodes": {"1": {"rating": 9.1, "votes": 5, "source": "IMDb",
                                          "title": "Настоящая серия"}}},
                "2": {"updated": now, "source": "omdb", "stills_checked": True, "titles_checked": True,
                      "episodes": {"1": {"title": "Вторая серия"}}},
            },
        }
        app._rebuild_views_only()
        app._refresh_player_view()
        captured = []
        app.player_manager.set_media_title = lambda path, title: captured.append((path, title)) or True
        app._sync_media_title(force=True)
        self.wait_for(lambda: bool(captured))
        self.assertEqual(captured[-1][0].replace("\\", "/").lower(),
                         self.raw["path"].replace("\\", "/").lower())
        self.assertEqual(captured[-1][1], "Настоящее шоу · S01E01 · Настоящая серия")
        self.assertEqual(app.playerPanel["nextLabel"], "S02E01 · Вторая серия")
        app.openShow(show_id)
        QTest.qWait(50)
        self.find("text", "Настоящая серия")
        self.assertEqual(app.headerTitle, "Настоящее шоу")
        self.assertIn("Real Show", app.headerSubtitle)
        self.assertIn("2024", app.headerSubtitle)
        self.assertNotIn("Sample 00", app.headerSubtitle)
        app.navigate("player")
        QTest.qWait(50)
        self.assertEqual(app.headerSubtitle, "Настоящее шоу · S01E01 · Настоящая серия")
        self.find("text", "S01E01 · Настоящая серия")
        self.find("hint", "Следующая серия · S02E01 · Вторая серия")

    def test_episode_ratings_in_show_and_player(self):
        app = self.app
        show_id = app.latestCard["id"]
        app.openShow(show_id)
        QTest.qWait(40)
        raw = app._built_by_id[show_id]
        key = app.tmdb.cache_key(raw)
        app.tmdb._meta.setdefault("episode_ratings", {})[key] = {
            "tmdb_id": 123,
            "seasons": {"1": {"updated": int(time.time()),
                              "episodes": {"1": {"rating": 8.7, "votes": 321}}}},
        }
        app._rebuild_views_only()
        QTest.qWait(60)
        episode = app.selectedEpisode(0, 0)
        self.assertTrue(episode["hasRating"])
        self.assertEqual(episode["ratingText"], "8.7")
        self.assertEqual(episode["ratingVotes"], 321)
        self.find("text", "8.7")

        app._refresh_player_view()
        QTest.qWait(50)
        self.assertTrue(app._player_view["current"]["hasRating"])
        self.assertEqual(app._player_view["current"]["ratingText"], "8.7")
        app.navigate("player")
        QTest.qWait(60)
        self.find("text", "8.7")

    def test_ongoing_periodic_refresh(self):
        app = self.app
        app.features.update(online=True, autoScan=False)
        app.enable_async_scans()
        key = app.latestCard["id"]
        cache = app.tmdb
        cache._meta["shows"][cache.cache_key(app._built_by_id[key])] = dict(status="Returning Series")
        cache.generation += 1
        app._tick()
        with patch.object(cache, "prefetch") as prefetch:
            app._last_release_check -= 3601
            app._tick()
            self.wait_for(lambda: not app.scanActive)
            self.assertEqual([s["id"] for s in prefetch.call_args.args[0]], [key])
            app._tick()
            self.assertEqual(prefetch.call_count, 1)

    def test_ongoing_filter_and_next_release(self):
        app = self.app
        key = app.latestCard["id"]
        app.navigate("series")
        app.markProgress(key, "", -1, True)
        app.setFilter("status", "Просмотрено")
        self.assertEqual(app.librarySize, 1)
        cache = app.tmdb
        name = cache.cache_key(app._built_by_id[key])
        meta = dict(title="Длинное русское название сериала " * 4, episodes=8, status="Returning Series",
                    next_season=2, next_episode=2, next_air_date="2099-12-20")
        cache._meta["shows"][name] = meta
        cache.generation += 1
        app._tick()
        self.assertEqual(app.librarySize, 0)
        self.assertEqual(app.counts["continue"], 0)
        app.setFilter("status", "В процессе")
        self.assertEqual(app.librarySize, 1)
        app.openShow(key)
        for width, height in ((1020, 700), (1400, 900)):
            self.window.resize(width, height)
            QTest.qWait(80)
            self.assertFalse(self.find("text", "2/8").property("truncated"))
            self.assertFalse(self.find("text", "Следующая серия · 20.12.2099").property("truncated"))
            self.assertEqual(app.selectedOverview["watchedCount"], 2)
        meta.update(status="Ended", episodes=2)
        cache.generation += 1
        app._tick()
        self.assertTrue(app.selectedOverview["completed"])
        self.assertEqual(app.selectedOverview["watchedCount"], 2)
        meta.update(status="Returning Series", episodes=8)
        Path(self.second).with_name("S02E02.mkv").touch()
        app._reload_library(True)
        self.assertEqual(app.latestCard["id"], key)
        self.assertEqual(app.latestCard["progress"]["resumeKind"], "next")
        self.assertEqual(app.latestCard["progress"]["percentBar"], 25)

    def test_manual_link_background_scan(self):
        app = self.app
        app.features["online"] = False
        entry = app.saveManualEntry("", "series", "Ручной сериал", "", True)
        app.openShow(entry)
        app.tmdb._meta["shows"]["ручной сериал"] = dict(tmdb_id=123)
        app.tmdb._meta["shows"]["sample 00"] = dict(tmdb_id=123)
        app.enable_async_scans()
        app.rescan()
        self.wait_for(lambda: not app.scanActive)
        self.assertEqual(app.selectedOverview["linkedId"], entry)
        self.assertNotIn(entry, app._by_id)
        self.assertEqual(app.counts["all"], 18)
        self.assertEqual(app._resume_target(self.first)[0], 60)

    def test_manual_link_picker(self):
        app = self.app
        for width, height, kind in ((1020, 700, "movie"), (1400, 900, "series"), (1020, 700, "series")):
            self.window.resize(width, height)
            entry = app.saveManualEntry("", kind, "Очень длинное русское название " * 5, "", True)
            app.openShow(entry)
            QTest.qWait(80)
            self.click(self.find("objectName", "manual-link"))
            if kind == "movie":
                self.find("text", "Нет доступных файлов этой категории")
                QTest.keyClick(self.window, Qt.Key_Escape)
                QTest.qWait(50)
                continue
            listing = self.find("objectName", "manual-link-list")
            self.assertTrue(listing.hasActiveFocus())
            QTest.keyClick(self.window, Qt.Key_Down)
            self.assertEqual(listing.property("currentIndex"), 1)
            QTest.keyClick(self.window, Qt.Key_Return)
            self.wait_for(lambda: app.selectedOverview.get("linkedId") == entry)
            QTest.qWait(70)
            self.click(self.find("text", "Отменить связывание"))
            self.assertEqual(app.selectedOverview["id"], entry)

    def test_manual_library_entries_ui(self):
        app = self.app
        app.navigate("library")
        app.setSearch("  Ручной сериал  ")
        QTest.qWait(50)
        self.click(self.find("objectName", "library-add-missing"))
        QTest.qWait(50)
        title = self.find("placeholderText", "Название")
        self.assertEqual(title.property("text"), "Ручной сериал")
        self.assertTrue(self.find("objectName", "manual-kind-series").property("checked"))
        url = self.find("placeholderText", "Ссылка для установки (необязательно)")
        url.setProperty("text", "example.com/install")
        self.click(self.find("text", "Добавить"))
        self.wait_for(lambda: len(app.journal.manual_entries()) == 1)
        entry_id = app.journal.manual_entries()[0]["id"]
        self.assertEqual(app.counts["all"], 19)

        app.setSearch("Ручной")
        QTest.qWait(50)
        # GridView also keeps inactive pooled delegates after a no-hit query.
        card = next(item for item in walk(self.window.contentItem())
                    if item.objectName() == "poster-card" and item.property("title") == "Ручной сериал")
        self.assertEqual(card.property("show")["id"], entry_id)
        self.click(card)
        QTest.qWait(50)
        self.assertEqual(app.page, "show")
        self.assertTrue(app.selectedOverview["manual"])
        self.assertEqual(app.selectedOverview["displayTitle"], "Ручной сериал")

        calls = []
        with patch("links.open_url", side_effect=lambda link: calls.append(link) or True):
            button = self.find("objectName", "card-download-" + entry_id)
            self.assertEqual(button.property("hint"), "Открыть сохранённую ссылку")
            self.click(button)
        self.assertEqual(calls[-1], "https://example.com/install")

        self.click(self.find("text", "Отметить просмотренным"))
        QTest.qWait(50)
        self.assertTrue(app._by_id[entry_id]["manualWatched"])
        self.find("text", "Просмотрено")

        self.click(self.find("text", "Изменить"))
        QTest.qWait(50)
        title = self.find("placeholderText", "Название")
        title.setProperty("text", "Обновлённый сериал")
        self.click(self.find("text", "Сохранить"))
        QTest.qWait(50)
        self.assertEqual(app.selectedOverview["displayTitle"], "Обновлённый сериал")
        self.assertEqual(app.journal.manual_entry(entry_id)["title"], "Обновлённый сериал")

        self.click(self.find("text", "Изменить"))
        QTest.qWait(50)
        self.click(self.find("text", "Удалить"))
        QTest.qWait(40)
        self.click(self.find("text", "Подтвердить удаление"))
        self.wait_for(lambda: app.journal.manual_entry(entry_id) is None)
        QTest.qWait(50)
        self.assertEqual(app.counts["all"], 18)

    def test_manual_title_suggestions_and_tab_autocomplete(self):
        app = self.app
        app.tmdb.search_titles = lambda query, kind: [
            {"id": 501, "title": "Игра престолов", "originalTitle": "Game of Thrones",
             "year": "2011", "overview": ""},
            {"id": 502, "title": "Игра в кальмара", "originalTitle": "Squid Game",
             "year": "2021", "overview": ""},
        ]
        app.navigate("library")
        QTest.qWait(50)
        search = self.find("placeholderText", "Поиск по библиотеке")
        search.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key_I)
        QTest.keyClick(self.window, Qt.Key_G)
        self.assertEqual(search.property("text").casefold(), "ig")
        self.wait_for(lambda: app.search.casefold() == "ig")
        self.click(self.find("objectName", "library-add-missing"))
        QTest.qWait(40)
        field = self.find("placeholderText", "Название")
        self.assertEqual(field.property("text").casefold(), "ig")
        deadline = time.monotonic() + 4
        while not any(item.property("text") == "Игра в кальмара"
                      for item in walk(self.window.contentItem())):
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)
            QTest.qWait(40)
        self.assertTrue(field.property("activeFocus"))
        QTest.keyClick(self.window, Qt.Key_Down)
        QTest.qWait(30)
        QTest.keyClick(self.window, Qt.Key_Tab)
        QTest.qWait(50)
        self.assertEqual(field.property("text"), "Игра в кальмара")
        self.click(self.find("text", "Добавить"))
        self.wait_for(lambda: any(
            entry["title"] == "Игра в кальмара" for entry in app.journal.manual_entries()
        ))
        self.assertEqual(app.search, "Игра в кальмара")
        self.assertEqual(app.librarySize, 1)

    def test_add_without_file_only_for_unfiltered_library_miss(self):
        app = self.app
        app.navigate("library")

        def no_missing_action():
            return not any(
                item.objectName() in {"library-add-missing", "manual-add"}
                for item in walk(self.window.contentItem())
            )

        for query in ("", "  ", "Sample 01"):
            app.setSearch(query)
            QTest.qWait(60)
            self.assertTrue(no_missing_action())

        app.setFilter("status", "Просмотрено")
        app.setSearch("Нет такого синтетического сериала")
        QTest.qWait(60)
        self.find("text", "Нет совпадений")
        self.assertTrue(no_missing_action())
        self.click(self.find("text", "Сбросить фильтры"))
        self.assertFalse(app.filters)

        for width, height in ((1020, 700), (1400, 900)):
            self.window.resize(width, height)
            QTest.qWait(65)
            add = self.find("objectName", "library-add-missing")
            self.assertTrue(add.isEnabled())
            self.assertLessEqual(add.mapToScene(add.boundingRect().bottomRight()).y(), height)
            self.assertFalse(any(item.objectName() == "manual-add"
                                 for item in walk(self.window.contentItem())))
            add.forceActiveFocus()
            QTest.keyClick(self.window, Qt.Key_Space)
            QTest.qWait(40)
            field = self.find("placeholderText", "Название")
            self.assertEqual(field.property("text"), app.search)
            self.assertTrue(field.hasActiveFocus())
            self.click(self.find("text", "Отмена"))
            self.assertFalse(app.journal.manual_entries())
            self.assertEqual(app.search, "Нет такого синтетического сериала")

    def test_missing_movie_defaults_to_movie_and_shows_changed_kind_after_save(self):
        app = self.app
        app.setFeature("online", False)
        app.enable_async_scans()
        app.navigate("movie")
        app.setSearch("Fictional title for testing")
        QTest.qWait(65)
        self.click(self.find("objectName", "library-add-missing"))
        QTest.qWait(45)
        self.assertTrue(self.find("objectName", "manual-kind-movie").property("checked"))
        self.click(self.find("objectName", "manual-kind-anime"))
        # During the asynchronous library rebuild after a successful save, the
        # empty result is temporary and must not invite another duplicate add.
        entered, release = threading.Event(), threading.Event()
        build = app.library.build

        def delayed(*args, **kwargs):
            entered.set()
            release.wait(5)
            return build(*args, **kwargs)

        try:
            with patch.object(app.library, "build", side_effect=delayed):
                self.click(self.find("text", "Добавить"))
                self.wait_for(entered.is_set)
                self.assertTrue(app.scanActive)
                self.assertFalse(self.find("objectName", "library-add-missing").isEnabled())
                release.set()
                self.wait_for(lambda: not app.scanActive)
        finally:
            release.set()
        self.wait_for(lambda: len(app.journal.manual_entries()) == 1 and app.librarySize == 1)
        entry, = app.journal.manual_entries()
        self.assertEqual(entry["kind"], "anime")
        self.assertEqual(entry["title"], "Fictional title for testing")
        self.assertEqual(app.page, "library")
        self.assertEqual(app.search, entry["title"])
        self.assertEqual(app.libraryCard(0)["id"], entry["id"])

    def test_language_updates_open_settings_and_persists_per_profile(self):
        import i18n
        import viewmodel as vm
        self.addCleanup(i18n.set_language, "ru")
        app = self.app
        app.enable_async_scans()
        app.navigate("settings")
        QTest.qWait(50)
        self.assertEqual(app.languageId, "ru")
        self.click(self.find("objectName", "language-en"))
        self.wait_for(lambda: not app.scanActive)
        self.assertEqual(app.headerTitle, "Settings")
        self.assertEqual(self.window.title(), "BetterMPV — Control center")
        self.find("text", "App language")
        self.find("text", "Playback")
        self.find("text", "Remember tracks")
        self.assertEqual(vm.plural(21, "hour", "hours", "hours"), "hours")
        self.assertEqual(vm.fmt_bytes(2048), "2.0 KB")
        self.assertEqual(app.storage["rows"][0]["seasons"][0].split("   ")[0], "Season 1")
        self.assertEqual(app.playerPanel["current"]["kindLabel"], "TV show")
        app.navigate("storage")
        QTest.qWait(60)
        key = app.storage["rows"][0]["key"]
        message = []
        app.toast.connect(lambda text, kind: message.append(text))
        self.assertFalse(app.prepareDeletion(key))
        self.assertIn("Close this video in the player first", message)
        other = ControlBridge(app.settings["config_dir"], app.settings["state_dir"],
                              logger=logging.getLogger("test"))
        self.addCleanup(other.shutdown)
        self.assertEqual(other.languageId, "en")
        with tempfile.TemporaryDirectory() as separate:
            self.assertEqual(i18n.read_preference(separate), "ru")
        QTest.qWait(300)
        app.navigate("settings")
        QTest.qWait(120)
        self.click(self.find("objectName", "language-ru"))
        self.wait_for(lambda: not app.scanActive)
        QTest.qWait(120)
        self.assertEqual(app.headerTitle, "Настройки")
        self.find("text", "Воспроизведение")
        self.assertEqual(i18n.read_preference(app.settings["control_dir"]), "ru")

    def test_remove_history_outside_library_and_reset_confirmation(self):
        app = self.app
        with app.journal.db() as db:
            db.executemany("""INSERT INTO sessions
                (path,series,title,label,started,seconds,day,finished)
                VALUES(?,?,?,'S01E01',1714900000,15,?,0)""", [
                ("gone.mkv", "old", "Сериал вне библиотеки", "2024-05-05"),
                ("gone.mkv", "old", "Сериал вне библиотеки", "2024-05-04"),
                ("other.mkv", "other", "Другой сериал", "2024-05-03"),
            ])
        app.navigate("history")
        QTest.qWait(70)
        self.click(self.find("objectName", "history-remove-0"))
        self.click(self.find("objectName", "history-all"))
        self.click(self.find("objectName", "history-cancel"))
        self.assertEqual(len(app.history["rows"]), 3)
        self.click(self.find("objectName", "history-remove-0"))
        self.assertFalse(self.find("objectName", "history-all").property("checked"))
        self.click(self.find("objectName", "history-confirm"))
        self.assertEqual(len(app.history["rows"]), 2)
        self.click(self.find("objectName", "history-remove-0"))
        self.click(self.find("objectName", "history-all"))
        self.click(self.find("objectName", "history-confirm"))
        row, = app.history["rows"]
        self.assertEqual(row["historySeries"], "other")

    def test_daily_history_expands_and_keeps_the_same_file_open(self):
        from datetime import datetime
        import i18n
        self.addCleanup(i18n.set_language, "ru")
        app = self.app
        app.setLanguage("en")
        start = datetime(2024, 5, 5, 18, 30).timestamp()
        sql = """INSERT INTO sessions
            (path,series,title,label,started,seconds,day,finished)
            VALUES(?,?,?,?,?,?, '2024-05-05', 0)"""
        key = app.latestCard["id"]
        with app.journal.db() as db:
            db.executemany(sql, [
                ("gone.mkv", "removed", "Left", "Фильм", start, 7),
                ("gone.mkv", "removed", "Ушёл", "Movie", start + 11, 14),
                (self.first, key, "Sample", "S01E01", start + 20, 6),
                (self.first, key, "Sample", "S01E01", start + 35, 9),
            ])
        app.navigate("history")
        QTest.qWait(70)
        self.assertEqual(len(app.history["rows"]), 2)
        self.find("text", "Movie   ·   Outside library")
        self.find("text", "15 s")
        self.click(self.find("objectName", "history-summary-0"))
        self.find("text", "18:30:20")
        self.find("text", "18:30:35")
        with app.journal.db() as db:
            db.execute(sql, (self.second, key, "Sample", "S02E01", start + 45, 3))
        app.activityChanged.emit()
        QTest.qWait(50)
        self.find("objectName", "history-session-1-0")
        self.find("text", "18:30:35")
        self.click(self.find("objectName", "history-toggle-1"))
        self.assertFalse(any(i.property("text") == "18:30:35" for i in walk(self.window.contentItem())))
        self.click(self.find("objectName", "history-toggle-2"))
        self.find("text", "18:30:11")
        self.click(self.find("objectName", "history-open-1"))
        self.assertEqual(app.page, "show")

    @patch("storage_delete.recycle", new=Path.unlink)
    def test_storage_confirmation_and_recycle(self):
        app = self.app
        app.navigate("storage")
        QTest.qWait(60)
        key = app.storage["rows"][0]["key"]
        target = app._built_by_id[key]["episodes"]
        paths = [Path(ep["path"]) for ep in target]
        sidecar = paths[0].with_suffix(".srt")
        sidecar.write_text("test")
        other = Path(self.first).parents[1] / "Sample 17" / "S01E01.mkv"
        self.raw.update(default_state())
        app._sync_player()
        self.click(self.find("objectName", "delete-" + key))
        self.click(self.find("objectName", "cancel-delete"))
        self.assertTrue(all(path.exists() for path in paths))
        self.click(self.find("objectName", "delete-" + key))
        self.click(self.find("objectName", "confirm-delete"))
        self.assertFalse(any(path.exists() for path in paths))
        self.assertTrue(sidecar.exists())
        self.assertTrue(other.exists())
        self.assertTrue(app._built_by_id[key]["missing"])
        self.assertNotIn(key, {row["key"] for row in app.storage["rows"]})

    def test_movie_cleanup_checks_disk_off_gui_and_rejects_reconnected_file(self):
        import storage_delete

        app = self.app
        folder = self.root / "Films"
        folder.mkdir()
        video = folder / "Sample.mkv"
        video.touch()
        self.assertEqual(app.saveLibraryFolders([dict(path=str(folder), kind="movie")]), "")
        movie = next(iter(app._built_by_id.values()))
        with app.journal.retain_movie(movie):
            video.unlink()
        app._reload_library(True)
        app.enable_async_scans()
        entered, release = threading.Event(), threading.Event()
        gui_thread = threading.get_ident()
        worker_threads = []
        check = storage_delete.confirm_missing_movies

        def delayed(files):
            worker_threads.append(threading.get_ident())
            entered.set()
            if worker_threads[-1] != gui_thread:
                release.wait(5)
            return check(files)

        with patch.object(storage_delete, "confirm_missing_movies", side_effect=delayed) as probe:
            try:
                app.removeMissingMovies([movie["id"]], True)
                self.wait_for(entered.is_set)
                self.assertNotIn(gui_thread, worker_threads)
                self.assertTrue(app.scanActive)
                app.removeMissingMovies([movie["id"]], True)
                video.touch()
            finally:
                release.set()
            self.wait_for(lambda: not app.scanActive)
            probe.assert_called_once()
        self.assertFalse(app._by_id[movie["id"]]["missing"])
        self.assertEqual(len(app.journal.retained_movies()), 1)

    @patch("storage_delete.recycle", new=Path.unlink)
    def test_retained_movie_removal_and_english_ui(self):
        import i18n
        self.addCleanup(i18n.set_language, "ru")
        app = self.app
        folder = Path(self.first).parents[2] / "Films"
        folder.mkdir()
        video = folder / ("В поисках далёкой планеты " * 3 + "2020.mkv")
        video.write_bytes(b"synthetic")
        other = folder / "Январь.mkv"
        other.touch()
        Path(app.settings["resume_state_file"]).write_text(json.dumps({
            "entries": {"a": {"path": str(video), "position": 60, "duration": 900}}
        }), encoding="utf-8")
        self.raw.update(default_state())
        app._sync_player()
        self.assertEqual(app.saveLibraryFolders([dict(path=str(folder), kind="movie")]), "")
        key = app.latestCard["id"]
        app.enable_async_scans()
        app.navigate("storage")
        QTest.qWait(60)
        self.click(self.find("objectName", "delete-" + key))
        self.find("text", "Фильм останется в библиотеке. Прогресс и история просмотра сохранятся.")
        self.click(self.find("objectName", "confirm-delete"))
        self.wait_for(lambda: not app.scanActive)
        self.assertFalse(video.exists())
        self.assertEqual(app.counts["movie"], 2)
        self.assertEqual(len(app.storage["rows"]), 1)
        app.navigate("movie")
        QTest.qWait(60)
        self.find("text", "Нет на диске")
        self.click(self.find("objectName", "clear-missing"))
        self.find("text", video.stem)
        self.click(self.find("objectName", "cancel-removal"))
        app.openShow(key)
        QTest.qWait(60)
        self.assertTrue(app.selectedShow["hasProgress"])
        self.assertFalse(app.selectedShow["progress"]["primaryPath"])
        self.assertFalse(app.selectedShow["restartLabel"])
        app.setLanguage("en")
        self.wait_for(lambda: not app.scanActive)
        QTest.qWait(60)
        self.find("text", "Not on disk")
        app.navigate("movie")
        QTest.qWait(60)
        self.click(self.find("objectName", "clear-missing"))
        self.click(self.find("objectName", "erase-watch-data"))
        self.find("text", "Watch history and progress will be permanently erased.")
        self.click(self.find("objectName", "cancel-removal"))
        app.openShow(key)
        QTest.qWait(60)
        self.click(self.find("objectName", "remove-movie"))
        self.assertFalse(self.find("objectName", "erase-watch-data").property("checked"))
        self.click(self.find("objectName", "confirm-removal"))
        self.wait_for(lambda: not app.scanActive)
        self.assertEqual(app.page, "movie")
        self.assertNotIn(key, app._by_id)
        self.assertTrue(other.is_file())
