"""Run from mpv/gui. For scrolling use --scroll [--native] [--heavy] [--fast | --wheel]."""
import json
import logging
import os
import random
from pathlib import Path
import statistics
import sys
import tempfile
import time

os.environ.update(QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", QT_SCALE_FACTOR="1")
NATIVE_SCROLL = "--scroll" in sys.argv and "--native" in sys.argv
if NATIVE_SCROLL:
    os.environ["QT_QPA_PLATFORM"] = "windows"
    os.environ.pop("QT_QUICK_BACKEND")
if "WINDIR" in os.environ:
    os.environ.setdefault("QT_QPA_FONTDIR", str(Path(os.environ["WINDIR"]) / "Fonts"))

from PySide6.QtCore import QEvent, QEventLoop, QPoint, Qt, QTimer, QUrl, qInstallMessageHandler
from PySide6.QtGui import QGuiApplication, QFont, QImage
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent
from PySide6.QtQuick import QQuickItem, QQuickWindow
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest

sys.path.insert(0, str(Path.cwd()))
import main  # Configure PySide6 DLL search on Windows.
from bridge import ControlBridge


def pump():
    for _ in range(3):
        QGuiApplication.processEvents()


def sample(label, operation, repeats=9):
    results = []
    for _ in range(repeats):
        start = time.perf_counter()
        operation()
        pump()
        results.append(1000 * (time.perf_counter() - start))
    print(f"{label:30s} {statistics.median(results):8.2f} ms  n={repeats}")


def make_bridge(tmp):
    app = ControlBridge(tmp, tmp, logger=logging.getLogger("offline"))
    app.settings["library_roots"] = []
    app.tmdb._token = lambda: ""
    app.tmdb._omdb_key = lambda: ""
    app.tmdb.prefetch = lambda shows: False
    app.player_manager.try_reconnect = lambda: False
    return app


def disk_test(tmp):
    app = make_bridge(tmp)
    root = Path(tmp) / "Series"
    app.settings["library_roots"] = [str(root)]
    for n in range(75):
        for season in range(1, 4):
            folder = root / f"Test {n}" / f"Season {season}"
            folder.mkdir(parents=True)
            for episode in range(1, 21):
                (folder / f"Test S{season:02}E{episode:02}.mkv").touch()
    app._reload_library(True, True)

    def automatic():
        app.library._raw_time = 0
        app._reload_library()
        assert app._built["episode_count"] == 4500

    sample("Expired scan, 4500 files", automatic, 5)
    sample("Forced scan, 4500 files", lambda: app._reload_library(True), 5)

    def add_episode():
        number = app._built["episode_count"] - 4500 + 21
        (root / "Test 0" / "Season 1" / f"Test S01E{number:02}.mkv").touch()
        app.library.expire_scan()
        app._reload_library()
        assert app._built["episode_count"] == 4500 + number - 20

    sample("Disk scan + one new episode", add_episode, 5)
    app.shutdown()


def navigation_test(app, window):
    """Include a rendered frame in each sample, even for consecutive actions."""
    window.resize(1400, 900)
    app.navigate("library")
    QTest.qWait(260)

    def grid():
        # Also works against earlier versions without the library-grid object name.
        return next(item for item in window.findChildren(QQuickItem)
                    if item.isVisible() and item.property("columns") and item.property("cellHeight"))

    def frame():
        pump()
        if window.grabWindow().isNull():
            raise RuntimeError("No window frame")
        # processEvents alone would accumulate discarded Loader pages across runs.
        QGuiApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def measure(actions, repeats, prepare=None):
        samples = {label: [] for label in actions}
        for _ in range(repeats):
            if prepare:
                prepare()
            for label, action in actions.items():
                start = time.perf_counter()
                action()
                frame()
                samples[label].append(1000 * (time.perf_counter() - start))
        for label, times in samples.items():
            print(f"{label:30s} {statistics.median(times):8.2f} ms  n={repeats}")

    view = grid()
    row = view.property("cellHeight")
    if "--posters" in sys.argv:
        def subtree(item):
            yield item
            for child in item.childItems():
                yield from subtree(child)
        card = next(item for item in subtree(view) if item.objectName() == "poster-card")
        print("First card items", sum(1 for _ in subtree(card)))
    measure({"Scroll one row": lambda: view.setProperty("contentY", view.property("contentY") + row)}, 14)
    view.setProperty("contentY", 0)
    QTest.qWait(90)
    if "--posters" in sys.argv:
        # Include the more expensive frames that bring a new row into view.
        times = []
        for step in range(1, 121):
            start = time.perf_counter()
            view.setProperty("contentY", row * step / 10)
            frame()
            times.append(1000 * (time.perf_counter() - start))
        p95 = statistics.quantiles(times, n=100, method="inclusive")[94]
        print(f"{'Scroll 1/10 row':30s} {statistics.median(times):8.2f} ms  n=120  p95={p95:.2f} ms")
        view.setProperty("contentY", 0)
        QTest.qWait(90)
    measure({"All results": lambda: app.setSearch("test"),
             "Narrow search": lambda: app.setSearch("001"),
             "Empty search": lambda: app.setSearch("zz"),
             "Clear search": app.clearSearch}, 9)
    field = next(item for item in window.findChildren(QQuickItem)
                 if item.isVisible() and item.property("placeholderText") == "Поиск по библиотеке")

    def type_query():
        field.forceActiveFocus()
        for key in (Qt.Key_0, Qt.Key_0, Qt.Key_1, Qt.Key_2):
            QTest.keyClick(window, key)
        deadline = time.perf_counter() + 2
        while app.search != "0012":
            if time.perf_counter() >= deadline:
                raise RuntimeError("Search did not finish")
            QTest.qWait(1)

    def clear_query():
        assert app.search == "0012" and app.librarySize == 1
        app.clearSearch()

    measure({"Type 0012 in one burst": type_query, "Clear single match": clear_query}, 9)
    measure({"Open 24 episodes": lambda: app.openShow("1"), "Back to library": app.goBack,
             "Series": lambda: app.navigate("series"), "Library": lambda: app.navigate("library")}, 7)
    measure({"Open 500 episodes": lambda: app.openShow("0"), "Back from 500": app.goBack}, 7)

    def scroll_and_open():
        grid().setProperty("contentY", row * 6)
        frame()
        app.openShow("42")
        frame()

    measure({"Back after scrolling": app.goBack}, 7, scroll_and_open)


def update_test(app, shows, entries, history):
    """Time from a scan request or metadata tick through Qt publication, excluding input setup."""
    app.enable_async_scans()
    app._timer = QTimer(app)  # Drive the normal timer handler explicitly, without launching mpv.
    app._probe_external_mpv = lambda: None
    app.tmdb.prefetch = lambda *args, **kwargs: False

    def run(label, prepare, action, verify):
        elapsed, longest = [], []
        QTest.qWait(120)
        for i in range(9):
            prepare(i)
            start = time.perf_counter()
            action()
            peak = time.perf_counter() - start
            while True:
                before = time.perf_counter()
                pump()
                now = time.perf_counter()
                peak = max(peak, now - before)
                if not app.scanActive:
                    break
                if now - start > 10:
                    raise RuntimeError(label)
                time.sleep(.001)
            assert not app.libraryError and verify(i), label
            elapsed.append(1000 * (now - start))
            longest.append(1000 * peak)
        print(f"{label:30s} {statistics.median(elapsed):8.2f} ms  "
              f"max GUI step {statistics.median(longest):7.2f} ms  n=9")

    def progress(i):
        entries["0"]["position"] += 5
        history.write_text(json.dumps({"entries": entries}), encoding="utf-8")

    def scan():
        app._request_scan("progress")

    def updated(i):
        return app._by_id["0"]["progress"]["position"] == entries["0"]["position"]

    run("Home position", progress, scan, updated)
    app.navigate("library")
    run("Library position", progress, scan, updated)
    app.openShow("1")
    run("Other title open", progress, scan, updated)
    app.goBack()
    app.openShow("0")
    run("500 episodes position", progress, scan, updated)

    def metadata(i):
        app.tmdb._fetch_metadata = lambda *_: {"title": f"Updated {i}", "tmdb_id": 42, "media_type": "tv"}
        app.tmdb.ensure_show(shows[0], force=True)

    run("500 episodes metadata", metadata, app._tick,
        lambda i: app.selectedOverview["displayTitle"] == f"Updated {i}")
    app.goBack()

    def replace(i):
        # Simulate the scanner returning a new list with one changed folder.
        episode = dict(shows[1]["episodes"][0], path=f"group1/new-{i}.mkv")
        changed = dict(shows[1], episodes=[episode, *shows[1]["episodes"][1:]])
        catalog = [shows[0], changed, *shows[2:]]
        app.library._raw_scan = lambda force=False: dict(shows=catalog, roots=[], episode_count=4076)

    run("One folder changed", replace, lambda: app._request_scan("folders"),
        lambda i: app._built_by_id["1"]["episodes"][0]["path"] == f"group1/new-{i}.mkv")


def scroll_posters(app):
    # Separate local URLs prevent Qt from sharing one decoded texture across the grid.
    width = 500 if "--heavy" in sys.argv else 128
    raw = random.Random(487).randbytes(width * width * 6)
    image = QImage(raw, width, width * 3 // 2, QImage.Format_RGB32)
    image = image.scaled(500, 750, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    folder = app.tmdb.image_dir
    folder.mkdir(parents=True, exist_ok=True)
    views = []
    for i, view in enumerate(app._all_views):
        path = folder / f"poster_{i}.jpg"
        if i == 0:
            assert image.save(str(path), "JPEG", 78)
            data = path.read_bytes()
        else:
            path.write_bytes(data)
        views.append(dict(view, posterUrl=path.as_uri(), hasPoster=True))
    print("JPEG bytes", len(data), flush=True)
    app._publish_views(views)


def scroll_test(app, engine, window):
    window.resize(1400, 900)
    app.navigate("library")
    QTest.qWait(750)
    grid = window.findChild(QQuickItem, "library-grid")
    assert grid and grid.isVisible()
    component = QQmlComponent(engine, QUrl.fromLocalFile(str(Path(__file__).resolve().with_name("ScrollProbe.qml"))))
    assert component.isReady(), component.errors()
    probe = component.createWithInitialProperties({"grid": grid, "speed": 0.3 if "--fast" in sys.argv else 0.1})
    assert probe, component.errors()
    assert grid.property("contentHeight") > grid.height() + 160 * probe.property("speed") * grid.property("cellHeight")
    wheel = "--wheel" in sys.argv
    if wheel:
        pos = grid.mapToScene(grid.boundingRect().center())
        probe.setProperty("wheelMode", True)
        probe.wheelTick.connect(lambda delta: QTest.wheelEvent(window, pos, QPoint(0, delta)))
    print(window.rendererInterface().graphicsApi().name, "columns", grid.property("columns"),
          "wheel lines" if wheel else "rows/frame",
          QGuiApplication.styleHints().wheelScrollLines() if wheel else probe.property("speed"), flush=True)
    loop = QEventLoop()
    probe.finished.connect(loop.quit)
    timeout = QTimer()
    timeout.setSingleShot(True)
    timeout.timeout.connect(loop.quit)
    for label in ("first", "return"):
        start = grid.property("contentY")
        timeout.start(20000)
        probe.beginRun(label == "return")
        loop.exec()
        timeout.stop()
        rows = probe.property("samples").toVariant()
        assert len(rows) == 160, (len(rows), errors[:3])
        times, late, visible, positions = zip(*rows)
        if wheel:
            steps = [b - a for a, b in zip((start, *positions), positions)]
            assert abs(sum(steps)) > 1, "wheel events did not reach grid"
            print(f"wheel distance={sum(steps):.1f} px max_step={max(map(abs, steps)):.1f} px "
                  f"moving={sum(abs(d) > 0.1 for d in steps[:150])}/150 "
                  f"first_motion={next(i for i, d in enumerate(steps, 1) if abs(d) > 0.1)}")
        p95 = statistics.quantiles(times, n=100, method="inclusive")[94]
        print(f"{label}: median={statistics.median(times):.2f} ms p95={p95:.2f} ms "
              f">25ms={sum(t > 25 for t in times)} late_frames={sum(n > 0 for n in late)}/{len(rows)} "
              f"missing={sum(late)}/{sum(visible)} ({sum(late)/sum(visible):.2%}) "
              f"long_steps={[i for i, t in enumerate(times, 1) if t > 25]}", flush=True)
        QTest.qWait(750)
    probe.deleteLater()


def ui_test(tmp):
    app = make_bridge(tmp)
    shows, entries = [], {}
    for i in range(400 if "--scroll" in sys.argv else 150):
        count = 500 if i == 0 else 24
        episodes = [
            dict(path=f"group{i}/{j}.mkv", id=f"{i}-{j}", filename=f"{j}.mkv",
                 label=f"S01E{j:02}", season=1, episode=j)
            for j in range(1, count + 1)
        ]
        season = dict(season=1, episode_count=count, started_count=0, watched_count=0)
        shows.append(dict(id=str(i), folder=f"Test {i:04}", kind="anime" if i % 2 else "series",
                          show_dir=str(i), root="", episode_count=count, seasons=[season], episodes=episodes))
        if i < 50:
            entries[str(i)] = dict(path=episodes[0]["path"], duration=1200, position=230, updated=900-i)
    app.library._raw_scan = lambda force=False: dict(shows=shows, roots=[], episode_count=4076)
    if "--updates" in sys.argv:
        episodes = {str(n): dict(title=f"Серия {n}", rating=7.5, votes=100) for n in range(1, 501)}
        app.tmdb._meta["episode_ratings"][app.tmdb.cache_key(shows[0])] = {
            "tmdb_id": 42, "seasons": {"1": {"episodes": episodes}}}
        assert app.tmdb.episode_title(shows[0], 1, 500) == "Серия 500"
    history = Path(app.settings["resume_state_file"])

    def progress():
        entries["0"]["position"] += 12
        history.write_text(json.dumps({"entries": entries}), encoding="utf-8")
        app._reload_library()

    def search():
        app.setSearch("001")
        pump()
        app.clearSearch()

    progress()
    app._reload_library(True, True)
    if "--scroll" in sys.argv:
        scroll_posters(app)
    elif "--posters" in sys.argv:
        image = QImage(500, 750, QImage.Format_RGB32)
        app.tmdb.image_dir.mkdir(parents=True, exist_ok=True)
        views = []
        for i, view in enumerate(app._all_views):
            poster = app.tmdb.image_dir / f"poster_{i}.jpg"
            image.fill(0xff000000 | ((i * 1103515245) & 0xffffff))
            if not image.save(str(poster)):
                raise RuntimeError("JPEG support required")
            views.append(dict(view, posterUrl=poster.as_uri(), hasPoster=True))
        app._publish_views(views)
    engine = QQmlApplicationEngine()
    if hasattr(app.libraryRows, "install_posters"):  # Allow comparisons with older checkouts.
        app.libraryRows.install_posters(engine, app.tmdb.image_dir)
    if NATIVE_SCROLL:
        engine.setInitialProperties(dict(x=-25000, y=-25000, flags=Qt.Tool | Qt.FramelessWindowHint
                                         | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput))
    engine.rootContext().setContextProperty("app", app)
    engine.load(QUrl.fromLocalFile(str(Path.cwd() / "qml" / "Main.qml")))
    assert engine.rootObjects(), errors[:4]
    window = engine.rootObjects()[0]
    assert isinstance(window, QQuickWindow)
    QTest.qWait(260)
    if any(flag in sys.argv for flag in ("--updates", "--navigation", "--posters", "--scroll")):
        if "--scroll" in sys.argv:
            scroll_test(app, engine, window)
        elif "--updates" in sys.argv:
            update_test(app, shows, entries, history)
        else:
            navigation_test(app, window)
        window.close()
        engine.deleteLater()
        QGuiApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        app.shutdown()
        return
    sample("Home progress", progress)
    app.navigate("library")
    QTest.qWait(260)
    sample("Library progress", progress)
    sample("Search + clear", search)
    assert app.librarySize == 150
    app.openShow("0")
    QTest.qWait(260)
    sample("500 episode progress", progress)
    assert app.selectedShow["progress"]["position"] == entries["0"]["position"]
    raw = app.player_manager.state()
    raw.update(running=True, connected=True, idle=False, path=entries["0"]["path"],
               duration=1200, position=120, volume=55,
               tracks=[dict(id=i, type="sub" if i > 5 else "audio", title=str(i)) for i in range(1, 17)])
    app.player_manager.state = lambda: raw.copy()
    app.navigate("player")
    QTest.qWait(260)

    def playback():
        for _ in range(40):
            raw["position"] += 0.25
            app._sync_player()
            pump()
        assert app.player["position"] == raw["position"]

    sample("40 playback updates", playback)
    window.close()
    engine.deleteLater()
    QGuiApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def large_test(tmp):
    """Measure data preparation independently of screen painting and disk I/O."""
    import random
    app = make_bridge(tmp)
    try:
        # Backup export must not consume ledger events before a catalog is
        # installed. Initialize the real empty temporary catalog outside the
        # timed operations; do not mock away the production safety check.
        app._reload_library(True, True)
        assert not app.scanActive and app._built is not None
        views = [dict(id=str(n), displayTitle=f"Show {n:05}", folder=f"Series {n:05}",
                      originalTitle=f"Original {n:05}", kind="series", kindLabel="Series",
                      added=n) for n in range(20000)]
        random.Random(42).shuffle(views)
        app._page = "library"

        def publish():
            app._all_views = views.copy()
            app._recompute_library_views()

        sample("New snapshot, 20000 cards", publish, 5)

        def search():
            for query, count in (("original 12345", 1), ("", len(views))):
                app._search = query
                app._recompute_library_views()
                assert app.librarySize == count

        def cold_search():
            publish()
            search()

        sample("New snapshot + search + clear", cold_search, 5)
        sample("Search + clear, 20000 cards", search, 7)
        app.journal.save("collections", {"Benchmark": [v["id"] for v in views[:10000]]})
        payload = app.journal.backup_data()
        sample("Validate 10000 members", lambda: app.journal.validate_backup(payload), 5)
        target = Path(tmp) / "benchmark.json"
        sample("Export 10000 members", lambda: app.backups.export(target), 5)
        sample("Preview 10000 members", lambda: app.backups.preview(target), 5)
        assert app.backups.preview(target)[0] == 1
    finally:
        app.shutdown()


if __name__ == "__main__":
    QQuickStyle.setStyle("Basic")
    qt = QGuiApplication(["benchmark"])
    qt.setFont(QFont("Segoe UI", 10))
    errors = []
    qInstallMessageHandler(lambda level, context, message: errors.append(message))
    if "--large" in sys.argv:
        with tempfile.TemporaryDirectory() as tmp:
            large_test(tmp)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            ui_test(tmp)
    if "--disk" in sys.argv:
        with tempfile.TemporaryDirectory() as tmp:
            disk_test(tmp)
    assert not errors, errors[:4]
