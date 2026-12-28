"""Disposable, completely separate preview of the development checkout."""
from __future__ import annotations

import argparse
from datetime import date, timedelta
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import uuid
import urllib.error
import urllib.request


class OfflineMetadata(urllib.request.BaseHandler):
    """Deny catalog HTTP requests in this preview process, including keyless APIs."""
    handler_order = 100

    def http_open(self, request):
        raise urllib.error.URLError("Catalog access is disabled in the offline preview")

    https_open = http_open


DEMO_SERIES_TITLE = "Демо: Атлас звёзд"


def seed_demo(folder: Path, config: Path, state: Path, journal) -> None:
    """Create fictional metadata and empty test filenames only inside this profile."""
    from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter
    from tmdb import normalize_title

    series = folder / "demo-series"
    movies = folder / "demo-movies"
    images = state / "control_center" / "cache" / "images"
    for path in (series, movies, images, config / "script-opts"):
        path.mkdir(parents=True, exist_ok=True)
    (config / "script-opts" / "resume_last.conf").write_text(
        "library_roots=" + str(series) + "," + str(movies) + "\n"
        "# better-mpv:library_kinds=" + json.dumps({str(series): "series", str(movies): "movie"}) + "\n",
        encoding="utf-8",
    )
    journal.add_manual("movie", "Демо: Северный маяк", watched=True)
    journal.add_manual("series", "Демо: Письма из обсерватории", bookmark=True)
    journal.add_manual("anime", "Демо: Город над облаками", bookmark=True)
    journal.save_options({
        "features": {"online": False, "autoScan": False, "intro": False,
                     "notifyRelease": False, "notifyMove": False, "notifyFile": False},
        "favoriteGenres": ["Фантастика", "Драма"],
    })
    now = int(time.time())
    release_day = (date.today() + timedelta(days=4)).isoformat()
    samples = (
        ("Atlas of Stars", DEMO_SERIES_TITLE, "series", 8.6,
         "Путешествие исследователей по далёким мирам и тайнам ночного неба.", "#15334f", "#e7a764"),
        ("Arctic Signal", "Демо: Сигнал с севера", "series", 8.2,
         "Радиоинженер на полярной станции находит неизвестный сигнал.", "#234e65", "#99ddd9"),
        ("City of Glass", "Демо: Стеклянный город", "series", 7.8,
         "Архитектор пытается разгадать историю города, который исчезает ночью.", "#402d5f", "#c5a5ef"),
        ("Quiet Horizon", "Демо: Тихий горизонт", "series", 7.5,
         "Команда старого корабля отправляется в своё последнее путешествие.", "#234b43", "#d9c386"),
        ("Light Beyond", "Демо: Свет за горизонтом", "movie", 8.7,
         "Инженер находит необычный способ вернуться домой.", "#23415e", "#f0ac62"),
        ("Echo Station", "Демо: Станция эха", "movie", 8.3,
         "Исследователи сохраняют архив звуков далёкой планеты.", "#344e38", "#b9d985"),
        ("River of Time", "Демо: Река времени", "movie", 7.9,
         "Вымышленная история о городе и его загадочных часах.", "#482e55", "#cf9cbe"),
    )
    metadata, ratings = {}, {}
    first_episode = None
    for index, (name, title, kind, score, overview, dark, accent) in enumerate(samples):
        if kind == "series":
            target = series / name
            target.mkdir()
            seasons = 2 if index == 0 else 1
            for season in range(1, seasons + 1):
                for episode in range(1, 7 if index == 0 else 3):
                    path = target / f"S{season:02}E{episode:02}.mkv"
                    path.touch()
                    if index == 0 and season == 1 and episode == 1:
                        first_episode = path
            key = normalize_title(name)
        else:
            (movies / (name + ".mkv")).touch()
            key = "movie:" + normalize_title(name)
        # A purely geometric offline demo poster, not real provider artwork.
        file_name = f"demo-poster-{index}.png"
        picture = QImage(320, 480, QImage.Format_RGB32)
        gradient = QLinearGradient(0, 0, 320, 480)
        gradient.setColorAt(0, QColor(dark))
        gradient.setColorAt(1, QColor("#10151d"))
        painter = QPainter(picture)
        painter.fillRect(picture.rect(), gradient)
        painter.setPen(QColor(accent))
        painter.setBrush(QColor(accent))
        painter.drawEllipse(78, 70 + 13 * index, 162, 162)
        painter.setBrush(QColor(dark))
        painter.drawEllipse(118, 100 + 13 * index, 122, 122)
        painter.drawRect(20, 320, 280, 5)
        painter.drawRect(20, 348, 168 - 10 * index, 4)
        painter.end()
        if not picture.save(str(images / file_name)):
            raise RuntimeError("Could not save an offline demo poster")
        metadata[key] = {"title": title, "original_title": name, "overview": overview,
                         "year": 2025, "rating": score, "genres": ["Фантастика", "Драма"],
                         "poster_file": file_name, "updated": now, "votes": 300,
                         "tmdb_id": 990000001 + index, "season_numbers": [1, 2] if index == 0 else [1]}
        if index == 0:
            metadata[key].update(ongoing=True, status="Returning Series", schedule={"2": {"7": release_day}})
            ratings[key] = {"seasons": {
                str(season): {"updated": now, "source": "tmdb",
                              "roster": {str(e): "2025-01-01" for e in range(1, 7)}
                                        | ({"7": release_day} if season == 2 else {}),
                              "episodes": {str(e): {"rating": score, "votes": 10 + e, "source": "TMDB"}
                                           for e, score in enumerate((8.5, 6.4, 9.2, 7.6, 8.8, 9.5), 1)}}
                for season in (1, 2)}}
    (images.parent / "metadata.json").write_text(json.dumps({
        "version": 1, "shows": metadata, "episode_ratings": ratings,
    }, ensure_ascii=False), encoding="utf-8")
    if first_episode:
        (state / "watch_progress.json").write_text(json.dumps({"entries": {
            "demo": {"path": str(first_episode), "position": 60, "duration": 900, "updated": now}
        }}), encoding="utf-8")


def preview(folder: Path, smoke: bool) -> int:
    config = folder / "config"
    state = folder / "state"
    config.mkdir()
    state.mkdir()
    # Do this before importing Qt or the app: neither their default paths nor
    # their optional metadata credentials should point to the running release.
    os.environ.update(
        APPDATA=str(folder / "roaming"), LOCALAPPDATA=str(folder / "local"),
        XDG_CONFIG_HOME=str(folder / "config-home"), XDG_STATE_HOME=str(state),
        XDG_CACHE_HOME=str(folder / "cache"), MPV_HOME=str(config),
        TMDB_BEARER_TOKEN="", OMDB_API_KEY="", QML_DISABLE_DISK_CACHE="1",
    )
    urllib.request.install_opener(urllib.request.build_opener(OfflineMetadata()))
    if smoke:
        os.environ.update(QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mpv" / "gui"))
    import main
    from journal import Journal
    from player import PlayerError, PlayerManager

    def no_demo_playback(*args, **kwargs):
        raise PlayerError("В демоверсии нет настоящих видеофайлов")

    PlayerManager.launch = no_demo_playback

    main.SERVER_NAME = "better_mpv_preview_" + uuid.uuid4().hex
    main.EXTERNAL_IPC_PIPE = None  # never connect to the production F9/mpv pipe
    main.APP_NAME = "BetterMPV Preview"
    main.APP_DISPLAY_NAME = "BetterMPV · Предпросмотр"
    main.APP_USER_MODEL_ID = "BetterMPV.IsolatedPreview"
    journal = Journal(state / "control_center")
    seed_demo(folder, config, state, journal)
    if smoke:
        original_initialize = main.ControlBridge.initialize
        ready = []

        def initialize(bridge):
            original_initialize(bridge)
            def poll():
                sample = next((view for view in bridge._all_views if view.get("displayTitle") == DEMO_SERIES_TITLE), None)
                if sample and sample.get("posterUrl"):
                    bridge.openShow(sample["id"])
                    if any(cell.get("state") == "rated"
                           for row in bridge.selectedRatingHeatmap(0, 0).get("rows", [])
                           for cell in row.get("cells", [])):
                        ready.append(True)
                        main.QGuiApplication.quit()
                        return
                main.QTimer.singleShot(60, poll)
            main.QTimer.singleShot(80, poll)
            main.QTimer.singleShot(8500, main.QGuiApplication.quit)

        main.ControlBridge.initialize = initialize
    result = main.main([
        "--config-dir", str(config), "--state-dir", str(state),
        "--mpv-arg=--no-config", "--mpv-arg=--load-scripts=no",
        "--mpv-arg=--no-save-position-on-quit",
    ])
    if smoke:
        log = (state / "control_center" / "native.log").read_text(encoding="utf-8")
        if result or not ready or "QML window created:" not in log or len(journal.manual_entries()) != 3:
            raise RuntimeError("The isolated preview did not open with its sample titles.")
        print("PASS isolated preview, fictional poster and episode heatmap, disposable profile")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke-test", action="store_true", help="open offscreen and close automatically")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="bettermpv-preview-", ignore_cleanup_errors=True) as tmp:
        raise SystemExit(preview(Path(tmp), args.smoke_test))
