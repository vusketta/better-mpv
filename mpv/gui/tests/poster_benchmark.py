"""Offline: measure the real library grid with local, deterministic image responses."""
import sys
import time
from pathlib import Path
from statistics import median
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import main  # Qt DLLs
from ui_fixture import WindowTests, walk, QImage, QTest
import tmdb


def run(case):
    app = case.app
    service = app.tmdb
    shows = list(app._built_by_id.values())
    case.window.resize(1400, 900)
    art = QImage(500, 750, QImage.Format_RGB32)
    source = case.root / "source.jpg"
    art.fill(0xff304cbe)
    if not art.save(str(source)):
        raise OSError('JPEG support required')
    data = source.read_bytes()
    downloads = []

    def download(url, target):
        downloads.append(url)
        target.write_bytes(data)
        return True

    def show_grid():
        app.navigate("stats")
        QTest.qWait(120)
        start = time.perf_counter()
        for show in shows:
            if not service.ensure_show(show):
                raise RuntimeError("Missing test metadata")
        app._reload_library(True)
        app.navigate("library")
        while time.perf_counter() - start < 8:
            case.qt.processEvents()
            cards = [item for item in walk(case.window.contentItem())
                     if item.objectName() == "poster-card" and item.mapToScene(item.boundingRect().center()).y() < 900]
            if cards and all(any(child.property("source") and child.isVisible()
                                 and child.property("source").toString().endswith(".jpg")
                                 for child in walk(card)) for card in cards):
                return round((time.perf_counter() - start) * 1000, 2)
            time.sleep(.005)
        raise AssertionError("Poster grid timed out")

    ids = {show["folder"]: index for index, show in enumerate(shows, 1)}
    with patch.object(service, "_token", return_value="offline"), \
            patch.object(service, "_mapping_for", return_value={}), \
            patch.object(service, "_search_show", side_effect=lambda name, *_: ids[name]), \
            patch.object(service, "_fetch_details", side_effect=lambda key, *_: {"poster_path": f"/{key}.jpg"}), \
            patch.object(service, "prefetch", return_value=False), \
            patch.object(tmdb, "_download_file", side_effect=download):
        first = show_grid()
        print("first_ms", first, len(downloads), service.cache_info(), flush=True)
        initial = service.cache_info()
        if len(downloads) != len(shows) or not shows:
            raise AssertionError("Unexpected cold download count")
        again = [show_grid() for _ in range(7)]
        print("warm_ms", again, median(again), len(downloads), service.cache_info(), flush=True)
        if len(downloads) != len(shows) or service.cache_info() != initial:
            raise AssertionError("Warm navigation should reuse cached images")
        with patch.object(service, "cached", wraps=service.cached) as cached:
            for show in shows:
                service.poster_file(show)
                service.backdrop_file(show)
            print("full metadata reads for image paths", cached.call_count)


if __name__ == "__main__":
    WindowTests.setUpClass()
    case = WindowTests()
    try:
        case.setUp()
        try:
            run(case)
        finally:
            case.tearDown()
    finally:
        case.doCleanups()
