"""Headless Qt interaction checks. No external mpv, network or user media."""
import json
import logging
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

os.environ.update(QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
if "WINDIR" in os.environ:
    os.environ.setdefault("QT_QPA_FONTDIR", str(Path(os.environ["WINDIR"]) / "Fonts"))

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, Qt, QUrl, qInstallMessageHandler
from PySide6.QtGui import QGuiApplication, QImage
from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine, QQmlExpression
from PySide6.QtQuick import QQuickItem
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest

from bridge import ControlBridge
from media import normalize_key
from player import default_state


def walk(item: QQuickItem):
    if item.isVisible():
        yield item
        for child in item.childItems():
            yield from walk(child)


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        QQuickStyle.setStyle("Basic")
        cls.qt = QGuiApplication.instance() or QGuiApplication(["test"])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.messages = []
        previous = qInstallMessageHandler(lambda level, context, message: self.messages.append(message))
        self.addCleanup(qInstallMessageHandler, previous)
        self.root = Path(tmp.name).resolve(strict=True)
        self.app = app = ControlBridge(str(self.root), str(self.root), logger=logging.getLogger("test"))
        app.tmdb._token = lambda: ""
        app.player_manager.try_reconnect = lambda: False

        class NoopThumbs:
            def request(self, path, position, token):
                pass

            def cancel(self, reset=False):
                pass

            def shutdown(self):
                pass

        app._thumbs = NoopThumbs()
        folder = self.root / "Series"
        app.settings["library_roots"] = [str(folder)]
        for i in range(18):
            show = folder / f"Sample {i:02}"
            show.mkdir(parents=True)
            for season in range(1, 3):
                (show / f"S{season:02}E01.mkv").touch()
        self.first = str(folder / "Sample 00" / "S01E01.mkv")
        self.second = str(folder / "Sample 00" / "S02E01.mkv")
        Path(app.settings["resume_state_file"]).write_text(json.dumps({
            "entries": {"a": {"path": self.first, "position": 60, "duration": 900}}
        }), encoding="utf-8")
        self.raw = dict(default_state(), running=True, connected=True, idle=False,
                        path=self.first.upper().replace("\\", "/"), duration=900, position=60, volume=35)
        app.player_manager.state = lambda: self.raw.copy()
        self.commands = []
        app.player_manager.command = lambda name, params, **kw: self.commands.append((name, params))
        app._reload_library(True, True)
        app._sync_player()
        self.engine = QQmlApplicationEngine()
        self.engine.rootContext().setContextProperty("app", app)
        self.engine.load(QUrl.fromLocalFile(str(Path(__file__).resolve().parents[1] / "qml" / "Main.qml")))
        self.assertTrue(self.engine.rootObjects(), self.messages)
        self.window = self.engine.rootObjects()[0]
        self.window.resize(1020, min(700, self.window.minimumHeight()))
        QTest.qWait(40)

    def tearDown(self):
        self.window.close()
        self.engine.deleteLater()
        self.qt.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertFalse(self.messages, self.messages[:4])

    def find(self, key, value):
        for item in walk(self.window.contentItem()):
            try:
                if item.property(key) == value:
                    return item
            except RuntimeError:
                continue
        self.fail(f"Missing visible {key}={value!r} on {self.app.page}")

    def click(self, item):
        point = item.mapToScene(item.boundingRect().center()).toPoint()
        QTest.mouseClick(self.window, Qt.LeftButton, Qt.NoModifier, point)
        QTest.qWait(35)

    def wait_for(self, condition):
        deadline = time.monotonic() + 4
        while not condition():
            self.assertLess(time.monotonic(), deadline)
            # Release the GIL for Python workers, then deliver queued Qt signals.
            time.sleep(0.01)
            self.qt.processEvents()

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

    def test_theme_picker_changes_theme_live_and_saves(self):
        app = self.app
        self.assertEqual(app.theme.themeId, "cinema")
        self.click(self.find("section", "settings"))
        self.click(self.find("objectName", "settings-tab-3"))
        card = self.find("objectName", "theme-cinema")
        self.assertTrue(card.property("active"))
        self.click(self.find("objectName", "theme-discord"))
        self.assertEqual(app.theme.themeId, "discord")
        self.assertEqual(app.journal.options.get("theme"), "discord")
        self.assertEqual(self.window.property("color").name(), "#313338")
        self.assertTrue(self.find("objectName", "theme-discord").property("active"))
        self.assertFalse(self.find("objectName", "theme-cinema").property("active"))
        self.click(self.find("objectName", "theme-opencode"))
        self.assertEqual(app.theme.themeId, "opencode")
        self.assertEqual(self.window.property("color").name(), "#0f0f10")
        self.assertEqual(app.theme.sky["stops"][0], "#0f0f10")
        self.assertEqual(app.theme.chartInks[0], "#ff8a3d")
        self.click(self.find("objectName", "theme-graphite"))
        self.assertEqual(app.theme.themeId, "graphite")
        self.assertEqual(app.journal.options.get("theme"), "graphite")
        self.assertFalse(app.setTheme("missing"))
        # Все встроенные темы доступны в виде карточек выбора.
        names = [item.property("objectName") for item in walk(self.window.contentItem())
                 if str(item.property("objectName") or "").startswith("theme-")]
        self.assertEqual(len(names), len(app.theme.themes))
        self.assertIn("theme-midnight", names)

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
            focused("theme-cinema")
            key(Qt.Key_Right)
            focused("theme-graphite")
            key(Qt.Key_Left)
            key(Qt.Key_Up)
            focused("settings-tab-3")
            if lang == "en":
                self.find("text", "Cinema poster")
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

    def test_settings_toggles_and_subtitle_preview(self):
        app = self.app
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
        self.click(self.find("text", "Свой стиль субтитров"))
        self.assertFalse(app.features["custom"])
        self.click(self.find("text", "Данные"))
        self.click(self.find("text", "Автоматический поиск файлов"))
        self.assertFalse(app.features["autoScan"])
        self.click(self.find("text", "Записывать историю и статистику"))
        self.assertFalse(app.features["record"])
        self.click(self.find("text", "Интерфейс"))
        self.click(self.find("text", "Раздел «История»"))
        self.assertFalse(app.features["history"])
        self.assertFalse(any(i.property("glyph") == "schedule" for i in walk(self.window.contentItem())))
        self.click(self.find("text", "Раздел «История»"))
        self.click(self.find("section", "history"))

    def test_movie_and_storage_pages(self):
        app = self.app
        self.click(self.find("section", "movie"))
        self.click(self.find("text", "Папки библиотеки"))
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
        self.click(self.find("text", "По разрешению"))
        self.find("text", "1080p")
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

    def test_library_folder_picker_and_cancel(self):
        self.app.navigate("library")
        QTest.qWait(30)
        self.click(self.find("text", "Папки библиотеки"))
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
        self.click(self.find("text", "Папки библиотеки"))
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
        self.click(self.find("text", "Папки библиотеки"))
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
        self.click(self.find("text", "Папки библиотеки"))
        self.assertEqual(self.find("path", str(other)).property("kind"), "anime")
        editor.applySelection(-1, QUrl.fromLocalFile(str(other)))
        QTest.qWait(40)
        self.click(self.find("text", "Сохранить"))
        self.assertTrue(editor.property("visible"))
        self.assertIn("уже есть", editor.property("error"))
        self.click(self.find("text", "Отмена"))
        self.click(self.find("text", "Папки библиотеки"))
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
            self.click(self.find("text", "Папки библиотеки"))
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

    def test_slider_recovers_after_rejected_command_with_unchanged_state(self):
        self.app.navigate("player")
        QTest.qWait(30)
        def reject(*args, **kwargs):
            raise RuntimeError("rejected")
        self.app.player_manager.command = reject
        self.app.enable_async_commands()
        for maximum, expected in ((900, 60), (100, 35)):
            slider = self.find("to", maximum)
            with self.assertLogs("test", level="ERROR"):
                self.click(slider)
                self.wait_for(lambda: not self.app._command_active)
            self.assertEqual(slider.property("value"), expected)

    def test_volume_above_100_and_unknown_duration(self):
        self.raw.update(volume=125, duration=0)
        self.app.navigate("player")
        QTest.qWait(30)
        self.find("text", "125%")
        slider = self.find("dragPath", "")
        self.assertFalse(slider.isEnabled())
        self.assertEqual(slider.property("value"), 0)

    def test_sliders_update_immediately_when_range_grows(self):
        self.app.navigate("player")
        QTest.qWait(30)
        for duration, position, volume in [(0, 0, 35), (1600, 1300, 145), (1800, 1630, 180)]:
            self.raw.update(duration=duration, position=position, volume=volume, paused=True)
            self.app._sync_player()
            QTest.qWait(20)
            self.assertEqual(self.find("stepSize", 0.1).property("value"), position)
            self.assertEqual(self.find("stepSize", 1).property("value"), volume)

    def test_current_episode_and_season(self):
        self.app.navigate("player")
        self.app.openCurrentShow()
        QTest.qWait(50)
        self.assertEqual(self.app.navSection, "player")
        self.find("isCurrent", True)
        self.click(self.find("text", "Сезон 2  0/1"))
        self.app._reload_library(True)
        QTest.qWait(50)
        self.find("season", 2)
        self.assertEqual(self.app.selectedEpisode(1, 0)["path"], self.second)

    def test_position_only_and_cross_file_drag(self):
        self.app.navigate("player")
        QTest.qWait(30)
        panel_changes = []
        self.app.playerPanelChanged.connect(lambda: panel_changes.append(True))
        for i in range(1, 41):
            self.raw["position"] = i
            self.app._sync_player()
        slider = self.find("to", 900)
        self.assertEqual(slider.property("value"), 40)
        self.assertEqual(self.app.player["remainingText"], "−14:20")
        self.assertFalse(panel_changes)
        point = slider.mapToScene(QPointF(slider.width() * 0.6, slider.height() / 2)).toPoint()
        QTest.mousePress(self.window, Qt.LeftButton, Qt.NoModifier, point)
        self.assertTrue(slider.property("pressed"))
        self.raw.update(position=5, path=self.second)
        self.app._sync_player()
        QTest.mouseRelease(self.window, Qt.LeftButton, Qt.NoModifier, point)
        self.assertFalse(self.commands)
        self.assertEqual(slider.property("value"), 5)

    def test_delayed_cache_clear_is_nonblocking(self):
        self.app.enable_async_scans()
        entered, release = threading.Event(), threading.Event()
        calls = []

        def delayed():
            calls.append(True)
            entered.set()
            release.wait(2)

        self.app.tmdb.clear_cache = delayed
        self.app.clearCache("posters")
        self.assertTrue(entered.wait(1))
        self.assertTrue(self.app.cacheBusy)
        self.app.clearCache("posters")
        self.app.navigate("library")
        self.assertEqual(self.app.page, "library")
        release.set()
        self.wait_for(lambda: not (self.app.cacheBusy or self.app._scan_active or self.app._status_active))
        self.assertEqual(len(calls), 1)

    def test_file_switch_discards_pending_seek(self):
        started, release = threading.Event(), threading.Event()

        def command(name, params, *, expected_path):
            if name == "next_episode":
                self.assertEqual(expected_path, self.raw["path"])
            self.commands.append((name, params))
            started.set()
            release.wait(2)

        self.app.player_manager.command = command
        self.app.enable_async_commands()
        self.app.nextEpisode()
        self.assertTrue(started.wait(1))
        self.app.seek(50)
        self.app.selectAudio(2)
        self.app.setVolume(35)
        self.app.setVolume(70)
        self.raw["path"] = self.second
        release.set()
        self.wait_for(lambda: not self.app._command_active)
        self.assertEqual(self.commands, [("next_episode", {}), ("volume", {"value": 70})])

    def test_drag_commits_once_on_release(self):
        self.app.navigate("player")
        QTest.qWait(40)
        for maximum, action in [(900, "seek"), (100, "volume")]:
            slider = self.find("to", maximum)
            point = slider.mapToScene(QPointF(slider.width() * 0.7, slider.height() / 2)).toPoint()
            QTest.mousePress(self.window, Qt.LeftButton, Qt.NoModifier, point)
            value = slider.property("value")
            self.raw.update(position=100, volume=10)
            self.app._sync_player()
            self.assertEqual(slider.property("value"), value)
            self.assertFalse(self.commands)
            QTest.mouseRelease(self.window, Qt.LeftButton, Qt.NoModifier, point)
            self.assertEqual(len(self.commands), 1)
            self.assertEqual(self.commands.pop()[0], action)

    def test_timeline_hover_thumbnail_preview(self):
        app = self.app

        class FakeThumbs:
            def __init__(self):
                self.requests = []
                self.cancels = []

            def request(self, path, position, token):
                self.requests.append((path, position, token))

            def cancel(self, reset=False):
                self.cancels.append(bool(reset))

            def shutdown(self):
                pass

        fake = FakeThumbs()
        app._thumbs = fake
        preview_png = Path(self.first).parents[2] / "preview.jpg"
        frame = QImage(32, 18, QImage.Format.Format_RGB32)
        frame.fill(Qt.black)
        self.assertTrue(frame.save(str(preview_png), "JPG"))
        preview_url = QUrl.fromLocalFile(str(preview_png)).toString()
        app.navigate("player")
        QTest.qWait(40)
        slider = self.find("stepSize", 0.1)
        card = self.window.findChild(QObject, "seekPreview")
        self.assertIsNotNone(card)
        self.assertFalse(card.isVisible())
        point = slider.mapToScene(QPointF(slider.width() * 0.5, slider.height() / 2)).toPoint()
        QTest.mouseMove(self.window, point)
        self.wait_for(lambda: bool(fake.requests))
        path, position, token = fake.requests[-1]
        self.assertGreater(token, 0)
        self.assertAlmostEqual(position, 450.0, delta=25.0, msg=str(fake.requests))
        self.assertTrue(card.isVisible())
        image = self.window.findChild(QObject, "seekPreviewImage")
        # Пока кадр в пути, курсор сдвинулся: новый запрос ждёт ответа на первый,
        # а после ответа автоматически запрашивается кадр для новой позиции.
        before = len(fake.requests)
        point2 = slider.mapToScene(QPointF(slider.width() * 0.7, slider.height() / 2)).toPoint()
        QTest.mouseMove(self.window, point2)
        QTest.qWait(130)
        self.assertEqual(len(fake.requests), before)
        app._thumbResult.emit({"token": token, "path": path, "time": position,
                               "url": preview_url, "ok": True})
        QTest.qWait(25)
        self.assertEqual(app.thumbnailPreview["token"], token)
        self.assertTrue(app.thumbnailPreview["ok"])
        self.assertEqual(image.property("source").toString(), "")
        self.wait_for(lambda: len(fake.requests) > before)
        path2, position2, token_latest = fake.requests[-1]
        self.assertGreater(token_latest, token)
        self.assertAlmostEqual(position2, 630.0, delta=30.0, msg=str(fake.requests))
        app._thumbResult.emit({"token": token_latest, "path": path2, "time": position2,
                               "url": preview_url, "ok": True})
        QTest.qWait(25)
        self.assertEqual(image.property("source").toString(), preview_url)
        self.wait_for(lambda: bool(image.property("visible")))
        self.assertTrue(card.isVisible())
        QTest.mouseMove(self.window, QPoint(6, 6))
        self.wait_for(lambda: bool(fake.cancels))
        QTest.qWait(20)
        self.assertFalse(card.isVisible())
        # Смена файла сбрасывает превью и отбрасывает устаревший ответ.
        token2 = app.requestThumbnail(300.0)
        self.assertGreater(token2, 0)
        app._thumbResult.emit({"token": token2, "path": self.raw["path"], "time": 300.0,
                               "url": preview_url, "ok": True})
        self.assertTrue(app.thumbnailPreview["ok"])
        self.raw["path"] = self.second
        app._sync_player()
        self.assertEqual(app.thumbnailPreview, {})
        self.assertIn(True, fake.cancels)
        app._thumbResult.emit({"token": token2, "path": self.second, "time": 300.0,
                               "url": preview_url, "ok": True})
        self.assertEqual(app.thumbnailPreview, {})

    def test_grid_at_end_after_history_change(self):
        self.app.navigate("library")
        QTest.qWait(40)
        grid = self.find("reuseItems", True)
        grid.positionViewAtEnd()
        QTest.qWait(40)
        end = grid.property("contentY")
        self.assertGreater(end, 0)
        history = Path(self.app.settings["resume_state_file"])
        history.write_text('{"entries":[]}', encoding="utf-8")
        self.app._reload_library()
        QTest.qWait(40)
        self.assertAlmostEqual(grid.property("contentY"), end, delta=2)
        self.assertEqual(self.app.counts["continue"], 0)
        self.click(self.find("title", "Sample 17"))
        self.assertEqual(self.app.selectedShow["folder"], "Sample 17")

    def test_track_changes_and_disabled_overlay(self):
        self.raw.update(tracks=[{"id": 2, "type": "audio", "lang": "ru", "title": "First"},
                                {"id": 4, "type": "sub", "lang": "en", "selected": True}])
        self.app.navigate("player")
        QTest.qWait(40)
        self.raw["tracks"] = [{"id": 3, "type": "audio", "lang": "en", "title": "Second"},
                              {"id": 4, "type": "sub", "lang": "en", "selected": True}]
        self.app._sync_player()
        QTest.qWait(40)
        self.click(self.find("text", "EN · Second"))
        self.click(self.find("text", "Выкл"))
        self.assertEqual(self.commands, [("audio", {"id": 3}), ("subtitle", {"id": "no"})])
        self.app._player_busy = True
        self.app.busyChanged.emit()
        self.click(self.find("section", "library"))
        self.assertEqual(self.app.page, "player")

    def test_embedded_keys_and_countdown(self):
        self.raw.update(embedded=True, night={"seconds": 0})
        self.app._sync_player()
        self.app.navigate("player")
        QTest.qWait(70)
        self.window.requestActivate()
        QTest.qWait(30)
        self.commands.clear()
        QTest.keyClick(self.window, Qt.Key_F11)
        QTest.qWait(40)
        self.assertTrue(self.window.property("cinema"))
        QTest.keyPress(self.window, Qt.Key_H)
        QTest.keyRelease(self.window, Qt.Key_H)
        QTest.keyClick(self.window, Qt.Key_Escape)
        QTest.qWait(50)
        self.assertFalse(self.window.property("cinema"))
        QTest.keyClick(self.window, Qt.Key_B)
        self.assertEqual([cmd for cmd in self.commands if cmd[0].startswith("key")],
                         [("keydown", {"key": "h"}), ("keyup", {"key": "h"}),
                          ("keypress", {"key": "b"})])
        self.raw.update(idle=True, path="", night={"seconds": 7, "label": "S02E01"})
        self.app._sync_player()
        self.app._observe_playback()
        QTest.qWait(40)
        QTest.keyClick(self.window, Qt.Key_Escape)
        QTest.keyClick(self.window, Qt.Key_Return)
        self.assertEqual(self.commands[-2:], [("night-cancel", {}), ("night-play", {})])

    def test_embedded_tracks_expand_from_transport(self):
        self.raw.update(embedded=True, tracks=[
            {"id": 2, "type": "audio", "lang": "ru", "title": "First"},
            {"id": 4, "type": "sub", "lang": "en", "selected": True},
        ])
        self.app._sync_player()
        self.app.navigate("player")
        video = self.find("objectName", "videoSlot")
        for width, height in ((1020, 700), (1400, 900)):
            self.window.resize(width, height)
            QTest.qWait(40)
            self.assertAlmostEqual(video.width() / video.height(), 16 / 9, delta=0.02)
        tracks = self.find("objectName", "video-tracks")
        picker = self.window.findChild(QObject, "embeddedTrackPicker")
        self.assertIsNotNone(picker)
        self.assertFalse(picker.isVisible())
        self.click(tracks)
        self.assertTrue(picker.isVisible())

    def test_failed_quit_is_reported(self):
        self.app.navigate("player")
        errors = []
        self.app.toast.connect(lambda message, kind: errors.append(kind))
        self.app.player_manager.quit = lambda: None
        self.app.quitMpv()
        self.wait_for(lambda: not self.app.playerBusy)
        self.assertEqual(errors, ["error"])

    def test_playback_commands_and_season_deletion(self):
        app = self.app
        app.openShow(app.latestCard["id"])
        QTest.qWait(50)
        play = []
        app._start_play = lambda path, position, key: play.append((path, position))
        app.playShow(app.latestCard["id"])
        app.playShowNext(app.latestCard["id"])
        app.playEpisode(self.first, app.latestCard["id"], True)
        self.assertEqual(play, [(self.first, 60), (self.second, 0), (self.first, 0)])
        self.click(self.find("text", "Сезон 2  0/1"))
        Path(self.second).unlink()
        app._reload_library(True)
        QTest.qWait(40)
        self.find("season", 1)
        self.assertEqual(app.selectedEpisode(1, 0), {})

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
            name = "showExternalSearch" if app.page == "show" else "libraryExternalSearch"
            self.click(self.find("objectName", name))

        with patch("links.open_url", side_effect=lambda url: calls.append(url) or True):
            app.navigate("continue")
            QTest.qWait(50)
            menu()
            QTest.keyClick(self.window, Qt.Key_Escape)
            QTest.qWait(50)
            self.assertFalse(calls)
            menu()
            self.click(self.find("text", "RuTracker"))
            self.assertEqual(calls, ["https://rutracker.org/forum/tracker.php"])
            app.setSearch("Матрица")
            QTest.qWait(50)
            menu()
            QTest.keyClick(self.window, Qt.Key_Down)
            QTest.keyClick(self.window, Qt.Key_Space)
            QTest.qWait(50)
            self.assertEqual(parse_qs(urlparse(calls[-1]).query)["q"], ["Матрица"])
            app.clearSearch()
            show_id = app.latestCard["id"]
            key = app.tmdb.cache_key(app._built_by_id[show_id])
            app.tmdb._meta["shows"][key] = {"title": "Настоящее шоу", "updated": int(time.time())}
            app._rebuild_views_only()
            app.openShow(show_id)
            QTest.qWait(60)
            menu()
            self.click(self.find("text", "RuTracker"))
            self.assertEqual(parse_qs(urlparse(calls[-1]).query)["nm"], ["Настоящее шоу"])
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
        self.assertEqual(label.property("maximumLineCount"), 1)
        self.wait_for(lambda: label.width() > 0)
        self.assertTrue(label.property("truncated"))
        elides_right = QQmlExpression(QQmlEngine.contextForObject(label), label, "elide === Text.ElideRight")
        self.assertTrue(elides_right.evaluate()[0], elides_right.error().toString())
        self.click(card)
        self.wait_for(lambda: app.page == "show")
        self.assertEqual(app.selectedOverview["id"], entry_id)
        self.assertEqual(app.selectedOverview["displayTitle"], title)

    def test_external_search_layout_and_language(self):
        app = self.app
        app.navigate("library")
        for width, height, language in ((1020, 700, "ru"), (1400, 900, "en")):
            self.window.resize(width, height)
            app.setLanguage(language)
            QTest.qWait(120)
            button = self.find("objectName", "libraryExternalSearch")
            self.assertEqual(button.property("text"), "" if width == 1020 else "Search the web")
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
            ("objectName", "libraryExternalSearch"),
            ("placeholderText", "Поиск по библиотеке"),
            ("hint", "Обновить данные"),
        )
        for page in ("continue", "recent", "movie", "series", "anime", "library"):
            app.navigate(page)
            QTest.qWait(100)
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
            self.click(self.find("text", "Выбрать"))
            QTest.qWait(50)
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

    def test_manual_library_entries_ui(self):
        app = self.app
        app.navigate("library")
        QTest.qWait(50)
        self.click(self.find("objectName", "manual-add"))
        QTest.qWait(50)
        title = self.find("placeholderText", "Название")
        title.setProperty("text", "Ручной сериал")
        url = self.find("placeholderText", "Ссылка для установки (необязательно)")
        url.setProperty("text", "example.com/install")
        self.click(self.find("text", "Добавить"))
        self.wait_for(lambda: len(app.journal.manual_entries()) == 1)
        entry_id = app.journal.manual_entries()[0]["id"]
        self.assertEqual(app.counts["all"], 19)

        app.setSearch("Ручной")
        QTest.qWait(50)
        card = next(item for item in walk(self.window.contentItem())
                    if item.property("objectName") == "poster-card")
        self.assertEqual(card.property("show")["id"], entry_id)
        self.click(card)
        QTest.qWait(50)
        self.assertEqual(app.page, "show")
        self.assertTrue(app.selectedOverview["manual"])
        self.assertEqual(app.selectedOverview["displayTitle"], "Ручной сериал")

        calls = []
        with patch("links.open_url", side_effect=lambda link: calls.append(link) or True):
            self.click(self.find("text", "Открыть ссылку"))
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
        self.click(self.find("objectName", "manual-add"))
        QTest.qWait(40)
        field = self.find("placeholderText", "Название")
        field.forceActiveFocus()
        QTest.qWait(30)
        QTest.keyClick(self.window, Qt.Key_I)
        QTest.keyClick(self.window, Qt.Key_G)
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
        self.assertNotIn(key, app._built_by_id)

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
