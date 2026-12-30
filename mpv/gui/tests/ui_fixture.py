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
        app.libraryRows.install_posters(self.engine, app.tmdb.image_dir)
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
