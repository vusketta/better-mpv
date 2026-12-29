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
    anime = folder / "demo-anime"
    images = state / "control_center" / "cache" / "images"
    for path in (series, anime, movies, images, config / "script-opts"):
        path.mkdir(parents=True, exist_ok=True)
    (config / "script-opts" / "resume_last.conf").write_text(
        "library_roots=" + ",".join(map(str, (series, anime, movies))) + "\n"
        "# better-mpv:library_kinds=" + json.dumps({str(series): "series", str(anime): "anime", str(movies): "movie"}) + "\n",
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
        ("Last Lighthouse", "Демо: Последний маяк", "series", 8.4,
         "Хранитель островного маяка находит загадочные письма.", "#244361", "#f0b672"),
        ("Observatory Road", "Демо: Дорога в обсерваторию", "series", 8.1,
         "Молодые инженеры строят телескоп в горах.", "#34304b", "#ddc691"),
        ("Forest Archive", "Демо: Лесной архив", "series", 7.7,
         "Архивист отправляется в забытый посёлок.", "#274631", "#b3cfa4"),
        ("Rain Theatre", "Демо: Театр дождя", "series", 8.8,
         "Труппа готовит спектакль в городе, где никогда не прекращается дождь.", "#3e3056", "#d9b0c9"),
        ("Orbit Eight", "Демо: Восьмая орбита", "series", 8.0,
         "Спасатели исследуют заброшенную станцию.", "#193a52", "#76c6e7"),
        ("Paper Mountains", "Демо: Бумажные горы", "series", 7.4,
         "Картографы находят дорогу, которой нет на карте.", "#4e392b", "#f0c482"),
        ("Dream Circuit", "Демо: Контур сна", "series", 8.5,
         "Устройство позволяет исследовать общие сны.", "#462959", "#e7a9d8"),
        ("Harbor of Clouds", "Демо: Гавань облаков", "series", 7.9,
         "Воздушный порт становится домом непохожих людей.", "#243f51", "#c5e0dc"),
        ("Midnight Transit", "Демо: Полуночный экспресс", "series", 8.3,
         "Каждая остановка ночного поезда хранит новую загадку.", "#29424a", "#f2ae76"),
        ("Garden of Signals", "Демо: Сад сигналов", "series", 7.6,
         "В заброшенном ботаническом саду просыпается старая сеть.", "#254931", "#bdda99"),
        ("Copper Sky", "Демо: Медное небо", "series", 8.2,
         "Механики учатся управлять городом на краю пустыни.", "#543b37", "#e5aa81"),
        ("Lantern City", "Демо: Город фонарей", "anime", 8.7,
         "Курьер доставляет письма по светящимся улицам.", "#5a3540", "#ffc088"),
        ("Wind Cartographer", "Демо: Картограф ветра", "anime", 8.2,
         "Два друга рисуют атлас воздушных течений.", "#325168", "#bee2e9"),
        ("Glass Moon", "Демо: Стеклянная луна", "anime", 8.0,
         "Ночной поезд отправляется к вымышленной Луне.", "#3d2c57", "#dba9f1"),
        ("Tea and Comets", "Демо: Чай и кометы", "anime", 7.8,
         "Тихая чайная открывается на перекрёстке миров.", "#513b2c", "#e7c68e"),
        ("Cloud Garden", "Демо: Сад над облаками", "anime", 8.4,
         "Садовники заботятся о летающих островах.", "#315443", "#c6e0a1"),
        ("Silver Harbor", "Демо: Серебряная гавань", "anime", 7.5,
         "Путешественники знакомятся с морским городом.", "#254255", "#9adce1"),
        ("Paper Wings", "Демо: Бумажные крылья", "anime", 8.1,
         "Изобретатели готовятся к гонке воздушных кораблей.", "#563248", "#f2c99a"),
        ("Quiet Constellation", "Демо: Тихое созвездие", "anime", 8.3,
         "Школьный астрономический клуб обнаруживает новый сигнал.", "#303550", "#b6c4ee"),
        ("City of Seasons", "Демо: Город времён года", "anime", 7.9,
         "В каждом районе города царит своё время года.", "#4c4845", "#e6ce85"),
        ("Map of Tides", "Демо: Карта приливов", "anime", 7.7,
         "Команда путешествует между островами на паруснике.", "#24534e", "#b4e1c8"),
        ("Northbound", "Демо: На север", "movie", 8.0,
         "Старые друзья возвращаются в родной город.", "#2c4458", "#c0dbec"),
        ("Amber Window", "Демо: Янтарное окно", "movie", 8.6,
         "Реставратор находит необычный рисунок.", "#55362c", "#f6ca88"),
        ("The Last Letter", "Демо: Последнее письмо", "movie", 7.8,
         "Письмо меняет маршрут маленькой экспедиции.", "#293a51", "#d0b4de"),
        ("Under Glass", "Демо: Под стеклом", "movie", 8.1,
         "Учёные исследуют зимний сад под куполом.", "#244d44", "#afe6bc"),
        ("Copper Road", "Демо: Медная дорога", "movie", 7.6,
         "Герои ищут старую железнодорожную станцию.", "#563e34", "#ddb290"),
        ("Night Orchestra", "Демо: Ночная мастерская", "movie", 7.9,
         "Мастера восстанавливают необычные часы.", "#38314b", "#c3a9d4"),
    )
    metadata, ratings = {}, {}
    first_episode = None
    for index, (name, title, kind, score, overview, dark, accent) in enumerate(samples):
        if kind in ("series", "anime"):
            target = (anime if kind == "anime" else series) / name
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
        # Shift the geometric motif, not the poster's footprint.
        offset = (index * 23) % 93
        if index % 3 == 0:
            painter.drawEllipse(78, 70 + offset, 162, 162)
            painter.setBrush(QColor(dark))
            painter.drawEllipse(118, 100 + offset, 122, 122)
        elif index % 3 == 1:
            for j in range(5):
                h = 70 + ((index * 29 + j * 41) % 145)
                painter.drawRect(26 + j * 60, 305 - h, 37, h)
        else:
            for j in range(5):
                painter.drawEllipse(35+j*42, 75+((offset+j*32)%180), 35+j*6, 35+j*6)
        painter.setBrush(QColor(accent))
        painter.drawRect(20, 320, 280, 5)
        painter.drawRect(20, 348, 108 + (index * 13) % 120, 4)
        painter.end()
        if not picture.save(str(images / file_name)):
            raise RuntimeError("Could not save an offline demo poster")
        genres = (["Фантастика", "Драма"], ["Детектив", "Триллер"], ["Драма", "Приключения"],
                  ["Комедия", "Фэнтези"], ["Приключения", "Фантастика"], ["Драма", "Мелодрама"])
        metadata[key] = {"title": title, "original_title": name, "overview": overview,
                         "year": 2025 - index % 6, "rating": score, "genres": genres[index % len(genres)],
                         "poster_file": file_name, "updated": now, "votes": 300,
                         "media_type": "movie" if kind == "movie" else "tv",
                         "tmdb_id": 990000001 + index, "season_numbers": [1, 2] if index == 0 else [1]}
        if index == 0:
            metadata[key].update(ongoing=True, status="Returning Series", schedule={"2": {"7": release_day}})
            ratings[key] = {"tmdb_id": metadata[key]["tmdb_id"], "seasons": {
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
            first = set()
            expected = []
            def picks_ready(number, rows, error, next_page):
                if not expected or number != expected[-1] or error:
                    return
                identities = {row["identity"] for row in rows}
                if not identities or len(identities) != len(rows):
                    main.QGuiApplication.quit()
                    return
                if not first:
                    if not next_page:
                        main.QGuiApplication.quit()
                        return
                    first.update(identities)
                    expected.append(bridge.requestPicks(False, "series", 1))
                else:
                    if first.isdisjoint(identities):
                        ready.append(True)
                    main.QGuiApplication.quit()
            bridge.picksReady.connect(picks_ready)
            def poll():
                sample = next((view for view in bridge._all_views if view.get("displayTitle") == DEMO_SERIES_TITLE), None)
                if sample and sample.get("posterUrl"):
                    bridge.openShow(sample["id"])
                    if any(cell.get("state") == "rated"
                           for row in bridge.selectedRatingHeatmap(0, 0).get("rows", [])
                           for cell in row.get("cells", [])):
                        expected.append(bridge.requestPicks(False, "series", 1))
                        return
                main.QTimer.singleShot(60, poll)
            main.QTimer.singleShot(80, poll)
            main.QTimer.singleShot(12000, main.QGuiApplication.quit)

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
        print("PASS isolated preview, fictional posters, episode heatmap and non-repeating recommendations, disposable profile")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke-test", action="store_true", help="open offscreen and close automatically")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="bettermpv-preview-", ignore_cleanup_errors=True) as tmp:
        raise SystemExit(preview(Path(tmp), args.smoke_test))
