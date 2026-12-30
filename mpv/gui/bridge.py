"""Qt-мост нативного центра управления: свойства, слоты и сигналы для QML.

Работает в UI-потоке Qt. Долгие операции (запуск/загрузка mpv, проверка API)
выполняются в фоновых потоках, результат возвращается через сигналы.
"""
from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass
import logging
import math
import os
from pathlib import Path
import secrets
import sqlite3
import threading
import time
from typing import Any

from PySide6.QtCore import Property, QDateTime, QObject, Qt, QTimer, QTimeZone, QUrl, Signal, Slot

from backup import BackupBusyError, BackupConflictError, BackupRecoveryError, BackupStore, write_atomic
import links
import card_links
import backlog
import storage_delete
import matching
import spoilers
import rating_heatmap
import viewmodel as vm
import release_calendar
from release_notifications import ReleaseAlerts
from release_discovery import Discovery
import anilist
from i18n import tr
from library_model import LibraryIndex, LibraryRows, card_at, catalog_kind, index_shows, update_episode_indices
from playback_bridge import PlaybackBridge
from config import APP_VERSION, load_settings, save_library_folders
from media import (
    MediaLibrary, clear_intro_skip_cache, library_kind, normalize_key,
)
from player import PlayerManager, default_state
from thumbs import ThumbnailService
from theme import DEFAULT_THEME, THEMES
from tmdb import MetadataService, ProviderError, probe_providers

LIST_PAGES = ("continue", "watchlist", "series", "anime", "movie", "recent", "library")
VALID_PAGES = LIST_PAGES + ("show", "player", "status", "history", "stats", "picks", "calendar", "storage", "settings")


def setup_logger(control_dir: str) -> logging.Logger:
    logger = logging.getLogger("better_mpv_native")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        try:
            handler.close()
        except Exception:  # noqa: BLE001
            pass
    try:
        os.makedirs(control_dir, exist_ok=True)
        log_path = os.path.join(control_dir, "native.log")
        try:
            if os.path.isfile(log_path) and os.path.getsize(log_path) > 1024 * 1024:
                backup = log_path + ".1"
                try:
                    os.remove(backup)
                except OSError:
                    pass
                os.replace(log_path, backup)
        except OSError:
            pass
        handler = logging.FileHandler(log_path, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
    except OSError:
        logger.addHandler(logging.NullHandler())
    return logger


@dataclass(frozen=True)
class _MetadataJob:
    number: int
    mode: str
    show_id: str
    identity: tuple
    raw: dict[str, Any]
    epoch: int
    query: str = ""
    tmdb_id: int = 0
    title: str = ""


class ControlBridge(PlaybackBridge):
    # --- сигналы свойств ---
    pageAboutToChange = Signal()
    pageChanged = Signal()
    navSectionChanged = Signal()
    searchChanged = Signal()
    headerChanged = Signal()
    continueShowsChanged = Signal()
    libraryShowsChanged = Signal()
    calendarChanged = Signal()
    calendarStatusChanged = Signal()
    animeResults = Signal(int, "QVariantList", bool)
    storageChanged = Signal()
    countsChanged = Signal()
    selectedShowChanged = Signal()
    thumbnailPreviewChanged = Signal()
    _thumbResult = Signal(object)
    statusChanged = Signal()
    metaChanged = Signal()
    titleSuggestionsReady = Signal(str, str, "QVariantList")
    backupRecoveryRequired = Signal(bool)
    _titleSuggestionsResult = Signal(int, int, str, str, object)
    metadataSearchReady = Signal(int, str, str, "QVariantList", str)
    metadataBindReady = Signal(int, str, bool, str)
    _metadataJobResult = Signal(object, object, str)
    loadingChanged = Signal()
    libraryErrorChanged = Signal()
    busyChanged = Signal()

    # --- события для QML ---
    toast = Signal(str, str)
    checksFinished = Signal(object)
    _scanFinished = Signal(object, object, str)
    _moviesChecked = Signal(object, bool, str)
    _statusFinished = Signal(object)
    _cacheFinished = Signal(str, str, object)
    rootsChanged = Signal()
    scanActiveChanged = Signal()

    def __init__(
        self,
        config_dir: str | None = None,
        state_dir: str | None = None,
        mpv_exe: str | None = None,
        extra_args: list[str] | None = None,
        logger: logging.Logger | None = None,
        parent: QObject | None = None,
        external_pipe: str | None = None,
    ):
        super().__init__(parent)
        from config import default_config_dir, default_state_dir

        config_path = os.path.abspath(config_dir) if config_dir else str(default_config_dir())
        state_path = os.path.abspath(state_dir) if state_dir else str(default_state_dir())
        self.settings = load_settings(config_path, state_path)
        self.logger = logger or setup_logger(self.settings["control_dir"])
        self.library = MediaLibrary(self.settings)
        self._init_personal()
        self.backups = BackupStore(self.journal, self.settings, guard=self._backup_quiescent,
                                   executable=mpv_exe, sync_journal=self._sync_backup_journal)
        self.tmdb = MetadataService(self.settings)
        self.player_manager = PlayerManager(
            self.settings, mpv_exe=mpv_exe, extra_args=[
                *(extra_args or []), "--script-opts=resume_last-auto_next=no",
                "--script=" + os.path.join(os.path.dirname(os.path.abspath(__file__)), "night_next.lua")
            ], logger=self.logger, external_pipe=external_pipe,
        )
        self._load_preferred_volume()
        self.started_at = time.time()
        self.checks: dict[str, Any] | None = None

        # Навигация
        self._page = "continue" if self.features["continuePage"] else "library"
        self._nav_section = self._return_page = self._page
        self._search = ""
        self._selected_id = ""
        self._header_title = tr("Продолжить просмотр") if self._page == "continue" else tr("Вся библиотека")
        self._header_subtitle = tr("Загрузка библиотеки…")

        # Данные
        self._built: dict[str, Any] | None = None
        self._library_snapshot = self._storage_snapshot = self._index_revision = None
        self._built_by_id: dict[str, dict[str, Any]] = {}
        self._all_views: list[dict[str, Any]] = []
        self._by_id: dict[str, dict[str, Any]] = {}
        self._continue_views: list[dict[str, Any]] = []
        self._library_views: list[dict[str, Any]] = []
        self._library_rows = LibraryRows(self)
        self._library_index = LibraryIndex()
        self._selected_view: dict[str, Any] = {}
        self._counts: dict[str, int] = {"continue": 0, "series": 0, "anime": 0, "movie": 0, "all": 0, "missing": 0}
        self._episode_index: dict[str, dict[str, Any]] = {}
        self._player_raw: dict[str, Any] = default_state()
        self._player_view: dict[str, Any] = vm.build_player_view(self._player_raw, {}, self.tmdb)
        self._rating_player_key = ""
        self._status: dict[str, Any] = {}
        self._thumbnail_preview: dict[str, Any] = {}
        self._thumb_seq = 0
        self._thumbs = ThumbnailService(
            self.settings["control_dir"], mpv_exe=mpv_exe or self.player_manager.mpv_exe or None,
            on_result=self._thumbResult.emit, logger=self.logger,
        )
        self._thumbResult.connect(self._on_thumb_result)
        self._media_title_lock = threading.Lock()
        self._media_title_apply_lock = threading.Lock()
        self._media_title_seq = 0
        self._media_title_sent: tuple[str, str] | None = None
        self._media_title_pending: tuple[str, str] | None = None
        self._title_suggestion_lock = threading.Lock()
        self._title_suggestion_number = 0
        self._title_suggestion_pending = None
        self._title_suggestion_running = False
        self._titleSuggestionsResult.connect(self._finish_title_suggestions, Qt.QueuedConnection)
        self._metadata_job_lock = threading.RLock()
        self._metadata_job_number = 0
        self._metadata_latest_job = None
        self._metadata_job_pending = {}
        self._metadata_job_running = {}
        self._metadataJobResult.connect(self._finish_metadata_job, Qt.QueuedConnection)

        # Флаги
        self._loading = True
        self._library_error = ""
        self._refresh_busy = False
        self._rescan_busy = False
        self._checks_busy = False
        self._cache_busy = ""
        self._player_busy = False
        self._player_busy_text = ""
        self._meta_fetching = False

        # Служебное
        self._last_meta_gen = -1
        self._progress_mtime = ()
        self._started = False
        self._timer: QTimer | None = None
        self._reload_timer: QTimer | None = None
        self._reconnect_running = False
        self._last_reconnect_probe = 0.0

        self.checksFinished.connect(self._on_checks_finished)
        self._init_playback_controls()
        self._async_scans = False
        self._scan_active = False
        self._scan_pending: set[str] = set()
        self._last_release_check = time.monotonic()
        self._scan_epoch = self.tmdb.cache_epoch
        self._scanFinished.connect(self._on_scan_finished)
        self._moviesChecked.connect(self._finish_movie_removal)
        self._view_sources: dict[str, dict[str, Any]] = {}
        self._view_generation = -1
        self._views_pending = False
        self._published_revisions = self.tmdb.revisions()
        self._cacheFinished.connect(self._finish_cache_clear)
        self._panel_source = self._player_view
        self._roots: list[dict[str, Any]] = []
        self._deletion: tuple[str, str, tuple[Path, ...], tuple[storage_delete.Video, ...]] | None = None
        self._status_active = False
        self._status_pending = False
        self._statusFinished.connect(self._on_status_finished)
        self._closing = False
        self.alerts = ReleaseAlerts(self)
        self._discovery = Discovery(self)
        self.anilist = anilist.Client(self)
        self.anilist.results.connect(self.animeResults)
        self.anilist.changed.connect(self.calendarChanged)
        # Provider queue transitions are independent of data arrival.
        self.anilist.statusChanged.connect(self.calendarStatusChanged)
        self.calendarChanged.connect(self.calendarStatusChanged)
        self.metaChanged.connect(self.calendarStatusChanged)
        self._calendar_next_refresh = 0.0
        self._calendar_refresh_cursor = 0
        self._anime_clock = QTimer(self)
        self._anime_clock.setInterval(30000)
        self._anime_clock.timeout.connect(self._check_anime)
        self._anime_time = None
        self._anime_check = 0
        self.optionsChanged.connect(self.calendarChanged)
        self.calendarChanged.connect(self._discovery.sync)

    # ------------------------------------------------------------------
    # Инициализация
    # ------------------------------------------------------------------

    def initialize(self) -> None:
        if self._started:
            return
        self._started = True

        self._reload_timer = QTimer(self)
        self._reload_timer.setSingleShot(True)
        self._reload_timer.timeout.connect(self._scheduled_reload)

        self._reload_library(force_scan=True, initial=True)

        self._timer = QTimer(self)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

        threading.Thread(target=self._reconnect_worker, name="native-reconnect", daemon=True).start()
        self._sync_player()

    def _reconnect_worker(self) -> None:
        try:
            if self.player_manager.try_reconnect():
                self.logger.info("reconnected to existing mpv")
        except Exception:  # noqa: BLE001
            self.logger.exception("reconnect failed")

    @Slot()
    def clearMpvOsd(self) -> None:
        """Убрать в mpv возможное зависшее OSD-сообщение (в фоне)."""
        if self._closing:
            return
        threading.Thread(target=self._clear_osd_worker, name="native-clear-osd", daemon=True).start()

    def _clear_osd_worker(self) -> None:
        try:
            self.player_manager.clear_osd()
        except Exception:  # noqa: BLE001
            pass

    def _probe_external_mpv(self) -> None:
        # Если центр открыт без mpv, а mpv появился позже (например, F9 в уже
        # запущенном вручную mpv открыл общий IPC-канал), подключаемся к нему.
        if self._closing or self._reconnect_running:
            return
        if self._player_raw.get("running"):
            return
        now = time.monotonic()
        if now - self._last_reconnect_probe < 1.0:
            return
        self._last_reconnect_probe = now
        self._reconnect_running = True
        threading.Thread(target=self._probe_reconnect_once, name="native-reconnect-probe", daemon=True).start()

    def _probe_reconnect_once(self) -> None:
        try:
            if not self._closing and self.player_manager.try_reconnect():
                self.logger.info("reconnected to existing mpv")
        except Exception as exc:  # noqa: BLE001
            try:
                self.logger.debug("reconnect probe: %s", exc)
            except Exception:  # noqa: BLE001
                pass
        finally:
            self._reconnect_running = False

    # ------------------------------------------------------------------
    # Qt properties
    # ------------------------------------------------------------------

    def _get_page(self) -> str:
        return self._page

    page = Property(str, _get_page, notify=pageChanged)

    def _get_nav_section(self) -> str:
        return self._nav_section

    navSection = Property(str, _get_nav_section, notify=navSectionChanged)

    def _get_search(self) -> str:
        return self._search

    search = Property(str, _get_search, notify=searchChanged)

    def _get_header_title(self) -> str:
        return self._header_title

    headerTitle = Property(str, _get_header_title, notify=headerChanged)

    def _get_header_subtitle(self) -> str:
        return self._header_subtitle

    headerSubtitle = Property(str, _get_header_subtitle, notify=headerChanged)

    def _get_continue_shows(self) -> list[dict[str, Any]]:
        return self._continue_views

    continueShows = Property("QVariantList", _get_continue_shows, notify=continueShowsChanged)

    def _get_library_shows(self) -> list[dict[str, Any]]:
        return self._library_views

    libraryShows = Property("QVariantList", _get_library_shows, notify=libraryShowsChanged)

    # Проекции для видимых строк. Полные модели доступны через прежние свойства.
    @Property(QObject, constant=True)
    def libraryRows(self) -> QObject:
        return self._library_rows

    @Property(int, notify=libraryShowsChanged)
    def librarySize(self) -> int:
        return len(self._library_views)

    @Slot(int, result="QVariantMap")
    def libraryCard(self, index: int) -> dict[str, Any]:
        return card_at(self._library_views, index)

    @Property("QVariantMap", notify=libraryShowsChanged)
    def searchPreview(self) -> dict[str, Any]:
        if self._nav_section == "library" and self._search.strip() and len(self._library_views) == 1:
            return card_at(self._library_views, 0)
        return {}

    @Property("QVariantMap", notify=continueShowsChanged)
    def latestCard(self) -> dict[str, Any]:
        return card_at(self._continue_views, 0)

    @Slot(int, result="QVariantMap")
    def continueCard(self, index: int) -> dict[str, Any]:
        return card_at(self._continue_views, index)

    @Property("QVariantMap", notify=selectedShowChanged)
    def selectedOverview(self) -> dict[str, Any]:
        show = self._selected_view.copy()
        if show:
            seasons = []
            for item in show["seasons"]:
                season = item.copy()
                season["rowCount"] = len(season.pop("episodes"))
                seasons.append(season)
            show["seasons"] = seasons
        return show

    @Slot(int, int, result="QVariantMap")
    def selectedEpisode(self, season_index: int, index: int) -> dict[str, Any]:
        seasons = self._selected_view.get("seasons") or []
        if not 0 <= season_index < len(seasons):
            return {}
        episodes = seasons[season_index]["episodes"]
        if not 0 <= index < len(episodes):
            return {}
        return spoilers.protected_episode(episodes[index], self._selected_view.get("kind"),
                                          self.features.get("spoilers"), self._revealed_spoilers)

    @Slot(int, int, result="QVariantMap")
    def selectedRatingHeatmap(self, season_offset: int, episode_offset: int) -> dict[str, Any]:
        raw = self._built_by_id.get(self._selected_id)
        if not raw or raw.get("kind") == "movie":
            return {}
        return rating_heatmap.matrix(raw, self._selected_view, self.tmdb, season_offset, episode_offset,
                                     self.features.get("spoilers"), self._revealed_spoilers)

    @Slot(int)
    def requestRatingHeatmap(self, season_offset: int) -> None:
        if not self.features.get("online", True):
            return
        raw = self._built_by_id.get(self._selected_id)
        if not raw or raw.get("kind") == "movie":
            return
        seasons = rating_heatmap.season_numbers(raw, self.tmdb.cached(raw))
        offset = max(0, season_offset)
        visible = seasons[offset:offset + rating_heatmap.SEASONS_PER_PAGE]
        if visible:
            self.tmdb.request_episode_ratings(raw, visible)

    @Property("QVariantMap", notify=thumbnailPreviewChanged)
    def thumbnailPreview(self) -> dict[str, Any]:
        """Последний готовый кадр для превью таймлайна."""
        return self._thumbnail_preview

    @Property("QVariantMap", notify=storageChanged)
    def storage(self):
        return vm.storage_report(self._built_by_id, self._by_id)

    @Slot(result="QVariantList")
    def missingMovies(self) -> list[dict[str, Any]]:
        return [{"id": view["id"], "title": view["displayTitle"]}
                for view in self._all_views if view["kind"] == "movie" and view.get("missing") and not view.get("offline")]

    @Slot("QStringList", bool)
    def removeMissingMovies(self, ids: list[str], erase: bool) -> None:
        keys = set(ids)
        if not keys or self._closing:
            return
        if self._scan_active:
            self.toast.emit(tr("Дождитесь завершения сканирования."), "error")
            return
        files = []
        for key in keys:
            movie = self._built_by_id.get(key)
            if not movie or not movie.get("missing") or movie.get("offline") or movie["kind"] != "movie":
                self.toast.emit(tr("Список файлов изменился. Проверьте его снова."), "error")
                return
            files.append((Path(movie["root"]), Path(movie["show_dir"])))
        # До записи результата в Qt не запускаем новый обход и не меняем корни.
        self._scan_active = True
        self.scanActiveChanged.emit()
        if self._async_scans:
            threading.Thread(target=self._check_missing_movies, args=(keys, files, erase),
                             name="check-missing-movies", daemon=True).start()
        else:
            self._check_missing_movies(keys, files, erase)

    def _check_missing_movies(self, keys: set[str], files: list[tuple[Path, Path]], erase: bool) -> None:
        error = ""
        try:
            if not storage_delete.confirm_missing_movies(files):
                error = tr("Список файлов изменился. Проверьте его снова.")
        except (OSError, ValueError):
            error = tr("Не удалось обновить библиотеку. Проверьте доступ к папкам.")
        if not self._closing:
            self._moviesChecked.emit(keys, erase, error)

    @Slot(object, bool, str)
    def _finish_movie_removal(self, keys: set[str], erase: bool, error: str) -> None:
        if self._closing:
            return
        try:
            if error:
                raise ValueError(error)
            self.journal.remove_movies(keys, erase)
        except (ValueError, sqlite3.Error) as exc:
            self.toast.emit(str(exc), "error")
        else:
            self.optionsChanged.emit()
            self.activityChanged.emit()
        self._scan_active = False
        self._reload_library(force_scan=True)
        if not self._async_scans:
            self.scanActiveChanged.emit()

    def _deletion_snapshot(self, key: str):
        show = self._built_by_id.get(key)
        if (self._page != "storage" or not show or show.get("missing")
                or self._player_busy or self._rescan_busy or self._scan_active):
            raise ValueError(tr("Обновите библиотеку и повторите попытку"))
        if not self.features.get("storage"):
            raise ValueError(tr("Хранилище отключено"))
        roots = tuple(Path(root) for root in self.settings["library_roots"])
        return roots, storage_delete.snapshot(show, roots, self._deletion_playing_path())

    def _deletion_playing_path(self):
        state = self.player_manager.state()
        return state.get("path") if state.get("running") and not state.get("idle") else None

    @Slot(str, result="QVariantMap")
    def prepareDeletion(self, key: str) -> dict[str, Any]:
        self._deletion = None
        try:
            roots, files = self._deletion_snapshot(key)
        except (OSError, RuntimeError, ValueError) as exc:
            self.toast.emit(str(exc), "error")
            return {}
        token = secrets.token_hex(16)
        self._deletion = (token, key, roots, files)
        show = self._by_id[key]
        return {"token": token, "title": show["displayTitle"], "kind": show["kind"],
                "files": [str(file.path) for file in files],
                "amount": vm.fmt_bytes(sum(file.size for file in files))}

    @Slot()
    def cancelDeletion(self) -> None:
        self._deletion = None

    @Slot(str)
    def confirmDeletion(self, token: str) -> None:
        pending, self._deletion = self._deletion, None
        if not pending or pending[0] != token:
            return
        _, key, roots, files = pending
        deleted = 0
        kind = "success"
        try:
            if self._deletion_snapshot(key) != (roots, files):
                raise ValueError(tr("Список файлов изменился. Проверьте его снова."))
            show = self._built_by_id[key]
            with self.journal.retain_movie(show) if show["kind"] == "movie" else nullcontext():
                for file in files:
                    if storage_delete.inspect_video(file.path, roots) != file:
                        raise ValueError(tr("Файл изменился. Проверьте список снова."))
                    storage_delete.check_playing(file.path, self._deletion_playing_path())
                    storage_delete.recycle(file.path)
                    deleted += 1
        except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
            kind = "error"
            message = tr("В корзине: {} из {}. {}").format(deleted, len(files), exc)
        else:
            message = tr("Перемещено в корзину: {}").format(deleted)
        if self._async_scans:
            self._request_scan("deletion")
        else:
            self._reload_library(force_scan=True)
        self.toast.emit(message, kind)
        if deleted and self._page == "storage":
            self.storageChanged.emit()

    @Property("QVariantList", notify=rootsChanged)
    def libraryRoots(self) -> list[dict[str, Any]]:
        return self._roots

    @Property(bool, notify=scanActiveChanged)
    def scanActive(self) -> bool:
        return self._scan_active

    @Slot(result="QVariantList")
    def configuredFolders(self) -> list[dict[str, Any]]:
        # Настройки доступны даже до первого успешного сканирования.
        scanned = {row["path"]: row for row in self._roots}
        return [
            {"path": path, "kind": library_kind(path, self.settings["library_kinds"]),
             "missing": scanned.get(path, {}).get("exists") is False}
            for path in self.settings["library_roots"]
        ]

    @Slot(str, result=QUrl)
    def folderUrl(self, path: str) -> QUrl:
        return QUrl.fromLocalFile(path)

    @Slot(QUrl, result="QVariantMap")
    def selectedFolder(self, url: QUrl) -> dict[str, Any]:
        if not url.isLocalFile() or not url.toLocalFile():
            return {}
        path = os.path.normpath(url.toLocalFile())
        return {"path": path, "kind": library_kind(path, self.settings["library_kinds"]), "missing": False}

    @Slot("QVariantList", result=str)
    def saveLibraryFolders(self, folders: list[dict[str, str]]) -> str:
        if self._scan_active:
            return tr('Дождитесь завершения сканирования.')
        try:
            save_library_folders(self.settings, folders)
        except UnicodeError:
            return tr('Не удалось прочитать или записать resume_last.conf в кодировке UTF-8.')
        except ValueError as exc:
            return str(exc)
        except OSError as exc:
            return tr('Не удалось сохранить resume_last.conf. {}').format(exc.strerror or exc)
        self.rescan()
        return ""

    @Property("QVariantMap", notify=statusChanged)
    def statusOverview(self) -> dict[str, Any]:
        result = self._status.copy()
        if result.get("intro_skip"):
            intro = result["intro_skip"].copy()
            intro["entriesCount"] = len(intro.pop("entries"))
            result["intro_skip"] = intro
        return result

    @Slot(int, result="QVariantMap")
    def introEntry(self, index: int) -> dict[str, Any]:
        entries = self._status.get("intro_skip", {}).get("entries", [])
        return entries[index] if 0 <= index < len(entries) else {}

    def _get_counts(self) -> dict[str, int]:
        return self._counts

    counts = Property("QVariantMap", _get_counts, notify=countsChanged)

    def _get_selected_show(self) -> dict[str, Any]:
        return self._selected_view

    selectedShow = Property("QVariantMap", _get_selected_show, notify=selectedShowChanged)

    def _get_status(self) -> dict[str, Any]:
        return self._status

    status = Property("QVariantMap", _get_status, notify=statusChanged)

    def _get_meta_fetching(self) -> bool:
        return self._meta_fetching

    metaFetching = Property(bool, _get_meta_fetching, notify=metaChanged)

    def _get_loading(self) -> bool:
        return self._loading

    loading = Property(bool, _get_loading, notify=loadingChanged)

    def _get_library_error(self) -> str:
        return self._library_error

    libraryError = Property(str, _get_library_error, notify=libraryErrorChanged)

    def _get_refresh_busy(self) -> bool:
        return self._refresh_busy

    refreshBusy = Property(bool, _get_refresh_busy, notify=busyChanged)

    def _get_rescan_busy(self) -> bool:
        return self._rescan_busy

    rescanBusy = Property(bool, _get_rescan_busy, notify=busyChanged)

    def _get_checks_busy(self) -> bool:
        return self._checks_busy

    checksBusy = Property(bool, _get_checks_busy, notify=busyChanged)

    def _get_cache_busy(self) -> str:
        return self._cache_busy

    cacheBusy = Property(str, _get_cache_busy, notify=busyChanged)

    def _get_player_busy(self) -> bool:
        return self._player_busy

    playerBusy = Property(bool, _get_player_busy, notify=busyChanged)

    def _get_busy_text(self) -> str:
        return self._player_busy_text

    busyText = Property(str, _get_busy_text, notify=busyChanged)

    def _get_version(self) -> str:
        return APP_VERSION

    version = Property(str, _get_version, constant=True)

    # ------------------------------------------------------------------
    # Загрузка и пересборка библиотеки
    # ------------------------------------------------------------------

    def _file_mtime(self) -> tuple:
        stamps = []
        for key in ("resume_state_file", "resume_legacy_state_file"):
            path = self.settings.get(key)
            if path:
                try:
                    info = os.stat(path)
                    stamps.append((info.st_mtime_ns, info.st_size))
                except OSError:
                    stamps.append(None)
        return tuple(stamps)

    def _build_episode_index(self, built: dict[str, Any]) -> None:
        self._set_episode_index(*self._updated_indices(built))

    def _updated_indices(self, built: dict[str, Any]) -> tuple[dict, dict]:
        # A partial scan may remove a path without changing the set of show IDs.
        if not self._built_by_id or built.get("catalog_revision") != self._index_revision:
            return index_shows(built)
        return update_episode_indices(built, self._built_by_id, self._episode_index)

    def _set_episode_index(self, by_id: dict[str, Any], index: dict[str, Any]) -> None:
        self._built_by_id = by_id
        self._episode_index = index
        self._index_revision = self._library_snapshot

    def _updated_views(self, built: dict[str, Any], generation: int) -> list[dict[str, Any]]:
        # Фоновый проход читает предыдущий опубликованный снимок целиком.
        sources, views = self._view_sources, self._by_id
        same_meta = self._view_generation == generation
        check_keys = False
        if not same_meta:
            epoch, revisions = self.tmdb.revisions()
            old_epoch, old_revisions = self._published_revisions
            check_keys = epoch == old_epoch and revisions != old_revisions
        result = []
        for show in built["shows"]:
            key = show["id"]
            reuse = same_meta
            if not reuse and check_keys:
                meta_key = self.tmdb.cache_key(show)
                reuse = revisions.get(meta_key) == old_revisions.get(meta_key)
            if reuse and sources.get(key) is show and key in views:
                result.append(views[key])
            else:
                result.append(vm.build_show_card(show, self.tmdb))
        return result

    def enable_async_scans(self) -> None:
        """Сканировать вне потока GUI, публиковать снимки только в потоке Qt."""
        self._async_scans = True

    def _request_scan(self, reason: str) -> None:
        if self._closing:
            return
        self._scan_pending.add(reason)
        self._scan_epoch = self.tmdb.cache_epoch
        self._start_pending_scan()

    def _start_pending_scan(self) -> None:
        if self._scan_active:
            return
        # Один проход за раз. Повторные запросы объединяются, принудительный
        # пересмотр папок имеет приоритет над обновлением прогресса.
        reasons, self._scan_pending = self._scan_pending, set()
        self._scan_active = True
        self.scanActiveChanged.emit()
        threading.Thread(
            target=self._scan_worker, args=(reasons, self._scan_epoch), name="native-scan", daemon=True,
        ).start()

    def _scan_worker(self, reasons: set[str], epoch: int) -> None:
        result = None
        error = ""
        try:
            if reasons == {"metadata"}:
                # The catalog is stable until this worker releases the scan slot.
                generation = self.tmdb.generation
                result = generation  # Identify the failed generation if preparation raises.
                views = self._updated_views(self._built, generation)
                # Only the open title needs episodes. Navigation may change the
                # selection while we read cached stills, so carry the card identity.
                selected_id = self._selected_id
                prepared = None
                if selected_id:
                    card = next((v for v in views if v["id"] == selected_id), None)
                    if card and card is not self._by_id.get(selected_id):
                        prepared = card, self._show_details(card)
                if not self._closing:
                    self._scanFinished.emit(reasons, (generation, views, prepared), "")
                return
            mtime = self._file_mtime()
            if "folders" in reasons:
                self.library.expire_scan()
            if reasons <= {"progress", "changes"}:
                built = self.library.build(reuse_scan=True)
            else:
                built = self.library.build(force_scan=bool(reasons & {"initial", "rescan", "deletion", "language"}))
            # Progress saves reuse the raw scan. Explicit edits still prefetch new titles.
            only_position = (reasons == {"progress"} and self._built is not None
                             and built.get("catalog_revision") == self._library_snapshot)
            if not self._closing and self.features["online"] and not only_position:
                shows = built.get("shows") or []
                if reasons == {"folders"}:
                    shows = [s for s in shows if s["id"] not in self._built_by_id]
                elif reasons == {"releases"}:
                    shows = [s for s in shows if self._by_id.get(s["id"], {}).get("ongoing")]
                if shows or reasons != {"folders"}:
                    self.tmdb.prefetch(shows, expected_epoch=epoch)
            generation = self.tmdb.generation
            views = self._updated_views(built, generation)
            result = built, views, mtime, generation, self._updated_indices(built), epoch
        except Exception as exc:
            self.logger.exception("library scan failed")
            error = tr("Не удалось обновить библиотеку. Проверьте доступ к папкам.")
        if not self._closing:
            self._scanFinished.emit(reasons, result, error)

    @Slot(object, object, str)
    def _on_scan_finished(self, reasons: set[str], result: Any, error: str) -> None:
        if self._closing:
            return
        if error and reasons == {"metadata"}:
            # Keep the last published library intact. Retry on the next change
            # or explicit refresh, not on every player timer tick.
            self._last_meta_gen = max(self._last_meta_gen, result)
        elif error:
            self._library_error = error
            self.libraryErrorChanged.emit()
            self.toast.emit(error, "error")
        elif reasons == {"metadata"}:
            generation, views, prepared = result
            # A newer override, cache reset or locale switch wins. The next tick
            # picks up any newer generation that hasn't already been published.
            if generation == self.tmdb.generation and "language" not in self._scan_pending:
                self._last_meta_gen = generation
                self._publish_views(views, prepared=prepared)
                self._refresh_player_view()
                if self._page == "status":
                    self._refresh_status()
        else:
            built, views, mtime, generation, indices, epoch = result
            previous_generation = self._last_meta_gen
            self._install_library(built)
            self._set_episode_index(*indices)
            self._request_current_episode_ratings(self._player_raw)
            self._prefetch_metadata(built)
            # Во время сканирования могли записать новый прогресс или постер.
            if mtime != self._progress_mtime:
                self._scan_pending.add("progress")
            if (generation != self.tmdb.generation and
                    (self._timer is None or epoch != self.tmdb.cache_epoch or generation < previous_generation)):
                # Never bring back cleared artwork or overwrite an explicit edit.
                self._rebuild_views_only()
            else:
                # More downloads may finish during a scan. Publish the prepared rows
                # now and let the next timer tick process the remaining revisions.
                self._last_meta_gen = generation
                self._publish_views(views)
            self._refresh_player_view()
            if "refresh" in reasons:
                self._sync_player()
            if self._page == "status" or "rescan" in reasons or ("refresh" in reasons and self._status):
                self._refresh_status()

        if "initial" in reasons:
            self._loading = False
            self.loadingChanged.emit()
            self._update_header(force=True)
        self._finish_refresh(reasons, bool(error))
        if not error and not self._scan_pending:
            self._sync_manual_entries()
        self._scan_active = False
        if self._scan_pending:
            self._start_pending_scan()
        else:
            self.scanActiveChanged.emit()

    def _reload_library(self, force_scan: bool = False, initial: bool = False) -> None:
        if self._async_scans:
            self._request_scan("initial" if initial else "rescan" if force_scan else "changes")
            return
        try:
            built = self.library.build(force_scan=force_scan)
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("library build failed")
            self._library_error = tr("Не удалось обновить библиотеку. Проверьте доступ к папкам.")
            self._loading = False
            self.loadingChanged.emit()
            self.libraryErrorChanged.emit()
            if not initial:
                self.toast.emit(self._library_error, "error")
            return
        self._install_library(built)
        self._finish_synchronous_scan(built, initial)

    def _install_library(self, built: dict[str, Any]) -> None:
        self._last_scan = max(self._last_scan, self.library.last_scan_finished)
        self._built = built
        self._library_snapshot = built.get("catalog_revision")
        self._views_pending = True
        roots = built.get("roots") or []
        if roots != self._roots:
            self._roots = roots
            self.rootsChanged.emit()
        if self._library_error:
            self._library_error = ""
            self.libraryErrorChanged.emit()

    def _finish_synchronous_scan(self, built: dict[str, Any], initial: bool) -> None:
        self._build_episode_index(built)
        self._request_current_episode_ratings(self._player_raw)
        self._prefetch_metadata(built)
        self._finish_library_reload(initial)
        self._sync_manual_entries()

    def _prefetch_metadata(self, built: dict[str, Any]) -> None:
        self._progress_mtime = self._file_mtime()

        gen_before = self.tmdb.generation
        if self._async_scans:
            # В оконном режиме проверка файлов уже выполнена в _scan_worker.
            self._sync_metadata_state(gen_before)
            return
        if self.features["online"]:
            self.tmdb.prefetch(built.get("shows") or [])
        self._sync_metadata_state(gen_before)

    def _sync_metadata_state(self, gen_before: int) -> None:
        self._last_meta_gen = gen_before
        fetching_now = self.tmdb.is_fetching()
        if fetching_now != self._meta_fetching:
            self._meta_fetching = fetching_now
            self.metaChanged.emit()

    def _language_changed(self) -> None:
        if self._player_raw.get("connected"):
            self._command("language")
        self._view_sources = {}
        self._update_header(force=True)
        self._refresh_player_view()
        self.activityChanged.emit()
        self.storageChanged.emit()
        if self._status or self._status_active:
            self._refresh_status()
        # A fresh scan also regenerates season names and cached movie labels.
        if self._async_scans:
            self._request_scan("language")
        else:
            self._reload_library(force_scan=True)

    def _finish_library_reload(self, initial: bool) -> None:
        self._rebuild_views_only()
        self._refresh_player_view()
        if initial:
            self._loading = False
            self.loadingChanged.emit()
            self._update_header(force=True)

        # Если метаданные успели обновиться, пока мы строили представления,
        # ближайший tick сам пересоберёт списки (по generation).

    def _rebuild_views_only(self) -> None:
        if self._built is None:
            return
        if self._view_sources and (self._views_pending or self._async_scans):
            self._publish_views(self._updated_views(self._built, self.tmdb.generation))
            return
        views = [vm.build_show_card(show, self.tmdb) for show in self._built.get("shows") or []]
        self._publish_views(views)

    def _calendar_progress_changed(self, previous):
        # Within the same catalog and metadata revision only start/finish transitions
        # affect calendar rows. Check each episode, including moves between episodes
        # that leave the aggregate counts unchanged.
        if previous.keys() != self._built_by_id.keys():
            return True
        for key, show in self._built_by_id.items():
            old = previous[key]
            if old is show:
                continue
            if show.get("manual") or old.get("linked_id") != show.get("linked_id"):
                return True
            for a, b in zip(old["episodes"], show["episodes"]):
                before, after = a.get("progress") or {}, b.get("progress") or {}
                if (bool(before.get("finished")) != bool(after.get("finished")) or
                        ((before.get("position") or 0) > 0) != ((after.get("position") or 0) > 0)):
                    return True
        return False

    def _publish_views(self, views: list[dict[str, Any]], *, prepared=None) -> None:
        self._views_pending = False
        storage_dirty = self._view_generation != self._last_meta_gen or self._storage_snapshot != self._library_snapshot
        previous = self._view_sources
        self._storage_snapshot = self._library_snapshot
        self._view_sources = self._built_by_id
        if self._view_generation != self._last_meta_gen:
            revisions = self.tmdb.revisions()
            if self.tmdb.generation == self._last_meta_gen:
                self._published_revisions = revisions
            self._view_generation = self._last_meta_gen
        if len(views) == len(self._all_views) and all(a is b for a, b in zip(views, self._all_views)):
            self._update_header()
            return
        refresh_activity = self._page in ("history", "stats") and (
            self._by_id.keys() != self._built_by_id.keys() or any(
                self._by_id[v["id"]].get(field) != v.get(field)
                for v in views for field in ("posterUrl", "backdropUrl", "displayTitle")))
        self._all_views = views
        facets = dict(genre=sorted({g for v in views for g in v["genres"]}),
                      year=sorted({v["yearText"] for v in views if v["yearText"]}, reverse=True))
        if self._facets != facets:
            self._facets = facets
            self.filtersChanged.emit()
        previous_selected = self._by_id.get(self._selected_id)
        self._by_id = {view["id"]: view for view in views}
        aliases = {v["linkedId"]: v["id"] for v in views if v.get("linkedId")}
        # Learn stable aliases before an updated catalogue row can disappear,
        # even when the Recommendations screen has never been opened.
        self._learn_hidden_pick_aliases(aliases)
        if self.journal.options.get("anime_links"):
            self._check_anime()
        if storage_dirty or self._calendar_progress_changed(previous):
            self.calendarChanged.emit()
        if aliases != getattr(self, "_linked_ids", {}):
            self._linked_ids = aliases
            self.optionsChanged.emit()
        if storage_dirty:
            self.storageChanged.emit()
        if refresh_activity:
            self.activityChanged.emit()
        continuing = [view for view in views if view["canContinue"]]
        if len(continuing) != len(self._continue_views) or any(
                a is not b for a, b in zip(continuing, self._continue_views)):
            self._continue_views = continuing
            self.continueShowsChanged.emit()

        series_count = sum(1 for view in views if catalog_kind(view) == "series")
        anime_count = sum(1 for view in views if catalog_kind(view) == "anime")
        counts = {
            "continue": len(self._continue_views),
            "series": series_count,
            "anime": anime_count,
            "movie": sum(1 for view in views if catalog_kind(view) == "movie"),
            "missing": sum(1 for view in views if view["kind"] == "movie" and view.get("missing") and not view.get("offline")),
            "all": len(views),
        }
        if counts != self._counts:
            self._counts = counts
            self.countsChanged.emit()

        if self._selected_id:
            selected = self._by_id.get(self._selected_id, {})
            if prepared and selected is prepared[0]:
                self._selected_view = prepared[1]
            elif selected is not previous_selected:
                prior = None
                # Only a new progress snapshot can reuse episode details. An
                # explicit rebuild of the same source must reread the rating cache.
                if (not storage_dirty and self._selected_id in previous
                        and previous[self._selected_id] is not self._built_by_id.get(self._selected_id)
                        and self._selected_view.get("id") == self._selected_id):
                    prior = previous[self._selected_id], self._selected_view
                self._selected_view = self._show_details(selected, previous=prior)
            if not selected and self._page == "show":
                # Сериал исчез из библиотеки — возвращаемся на список.
                target = self._return_page if self._return_page in LIST_PAGES + ("player", "history", "stats", "picks", "calendar", "storage") else "continue"
                self._selected_id = ""
                self._set_page_internal(target)
            if selected is not previous_selected:
                self.selectedShowChanged.emit()

        self._recompute_library_views()
        self._update_header()

    def _sync_manual_entries(self):
        if self.tmdb.is_fetching():
            return
        pairs = matching.matches(self._built_by_id.values(), self._link_metadata)
        if pairs:
            self._attach_entries(pairs)

    @Property(QObject, constant=True)
    def discovery(self):
        return self._discovery

    @Slot()
    def testNotification(self):
        if self.alerts.enabled():
            self.alerts.message.emit("BetterMPV", tr("Проверка уведомлений Windows"))

    def animeIds(self):
        links = self.journal.options.get("anime_links", {})
        return {link["media"] for show in self._built_by_id.values()
                if (link := release_calendar.link_for(show, links))}

    def _check_anime(self, force=False):
        ids = self.animeIds()
        if not ids:
            self._anime_clock.stop()
            return
        if not self._anime_clock.isActive():
            self._anime_clock.start()
        if force or time.monotonic() >= self._anime_check:
            self._anime_check = time.monotonic() + 1800
            self.anilist.refresh(ids, force)
        now = time.time()
        clock = (bytes(QTimeZone.systemTimeZoneId()), QDateTime.currentDateTime().date(),
                 sum(t <= now for item in self.anilist.cache.values() for t in item["times"].values()))
        if self._anime_time != clock:
            self._anime_time = clock
            self.calendarChanged.emit()

    @Slot(str, result=int)
    def searchAnime(self, text):
        if self.features["online"] and text.strip():
            return self.anilist.find(text.strip()[:200])
        return 0

    @Slot(str, "QVariantMap", result=bool)
    def bindAnime(self, key, link):
        show = self._built_by_id.get(key)
        # QML passes Number fields through QVariantMap as doubles.
        link = {k: int(v) if type(v) is float and v.is_integer() else v for k, v in link.items()}
        if not show or show.get("kind") != "anime" or (link and not release_calendar.valid_link(link)):
            return False
        return self._store_anime_link(key, show.get("linked_id"), link)

    def _store_anime_link(self, key, linked_id, link):
        links = dict(self.journal.options.get("anime_links", {}))
        for alias in (key, linked_id):
            if alias:
                if link:
                    links[alias] = link
                else:
                    links.pop(alias, None)
        if not self._save("anime_links", links):
            return False
        self._anime_check = 0
        self._check_anime()
        self.calendarChanged.emit()
        return True

    def _release_rows(self, shows, *, detail=False):
        zone = QTimeZone.systemTimeZone()
        return release_calendar.rows(shows, self._by_id, self.tmdb.cached,
                                     local_time=lambda t: QDateTime.fromSecsSinceEpoch(int(t), zone).toPython(),
                                     options=self.journal.options, cache=self.anilist.cache,
                                     failed=self.anilist.failed, detail=detail)

    @Property("QVariantList", notify=calendarChanged)
    def calendarRows(self):
        return self._release_rows(self._built_by_id)

    @Slot(str, result="QVariantMap")
    def releaseInfo(self, key):
        show = self._built_by_id.get(key)
        if not show or show.get("kind") not in ("series", "anime"):
            return {}
        meta = self.tmdb.cached(show) or {}
        link = release_calendar.link_for(show, self.journal.options.get("anime_links")) or {}
        return dict(tracked=bool(release_calendar.interest_reason(show, meta, self.journal.options,
                                                                  view=self._by_id.get(key))),
                    rows=self._release_rows({key: show}, detail=True), anime=show.get("kind") == "anime",
                    link=link, animeError=link.get("media") in self.anilist.failed,
                    query=meta.get("original_title") or meta.get("title") or show.get("folder") or "",
                    season=meta.get("next_season") or meta.get("last_season") or 1,
                    ended=meta.get("status") in ("Ended", "Canceled"),
                    matched=bool(meta.get("tmdb_id")))

    @Slot(str, bool, result=bool)
    def setReleaseTracking(self, key, enabled):
        show = self._built_by_id.get(key)
        if not show or show.get("kind") not in ("series", "anime"):
            return False
        preferences = dict(self.journal.options.get("release_tracking", {}))
        for alias in release_calendar.tracking_keys(show, self.tmdb.cached(show) or {},
                                                     self.journal.options.get("anime_links")):
            preferences[alias] = enabled
        return self._save("release_tracking", preferences)

    def _calendar_candidates(self):
        options = release_calendar.interest_options(self.journal.options)
        return [s for s in self._built_by_id.values() if s.get("kind") in ("series", "anime")
                and (meta := self.tmdb.cached(s) or {}).get("status") not in ("Ended", "Canceled")
                and release_calendar.interest_reason(s, meta, options,
                                                     view=self._by_id.get(s.get("id")))]

    @Property("QVariantMap", notify=calendarStatusChanged)
    def calendarStatus(self):
        """For the personal calendar only; a marked title may have no dated rows."""
        candidates = self._calendar_candidates()
        now = time.time()
        today = QDateTime.currentDateTime().date().toPython().isoformat()
        upcoming = {r["showId"] for r in self._release_rows({s["id"]: s for s in candidates})
                    if r.get("day") and (r.get("timestamp", 0) > now
                       or (not r.get("timestamp") and r["day"] >= today and not r.get("aired")))}
        states = {kind: dict(tracked=0, undated=0, loading=False, errors=0)
                  for kind in ("series", "anime")}
        links = self.journal.options.get("anime_links") or {}
        working = self.anilist.working
        for show in candidates:
            entry = states[show["kind"]]
            entry["tracked"] += 1
            if show["id"] not in upcoming:
                entry["undated"] += 1
            meta = self.tmdb.cached(show) or {}
            tmdb = self.tmdb.calendar_work_state(show)
            link = release_calendar.link_for(show, links)
            entry["loading"] = entry["loading"] or bool(tmdb.get("loading") or (link and working))
            if meta.get("schedule_error") or tmdb.get("failed") or (link and link["media"] in self.anilist.failed):
                entry["errors"] += 1
        return states

    @Slot()
    def refreshCalendarIfNeeded(self):
        # Calendar page entry and its visible timer run ordinary, TTL-aware work.
        # Rotate a bounded batch rather than making every navigation a force refresh.
        if not self.features["online"] or time.monotonic() < self._calendar_next_refresh:
            self.calendarStatusChanged.emit()
            return
        self._calendar_next_refresh = time.monotonic() + 300
        self._check_anime()
        shows = [s for s in self._calendar_candidates() if self.tmdb.needs_refresh(s)]
        shows.sort(key=lambda s: s["id"])
        if shows:
            start = self._calendar_refresh_cursor % len(shows)
            batch = (shows[start:] + shows[:start])[:24]
            self._calendar_refresh_cursor = start + len(batch)
            self.tmdb.prefetch(batch)
        self.calendarStatusChanged.emit()

    @Slot()
    def refreshCalendar(self):
        if self.features["online"]:
            self._calendar_next_refresh = time.monotonic() + 300
            shows = self._calendar_candidates()
            self._check_anime(force=True)
            if not self.tmdb.prefetch(shows, force=True) and not self.animeIds():
                self.toast.emit(tr("Нет тайтлов для обновления или не настроен TMDB"), "info")
            self.calendarStatusChanged.emit()

    def _link_metadata(self, show):
        meta = self.tmdb.cached(show) or {}
        override = self.tmdb.override_info(show)["tmdbId"]
        if override:
            return dict(meta, tmdb_id=override)
        if not meta.get("tmdb_id") and card_links.pick_identity(show):
            return dict(meta, tmdb_id=card_links.pick_identity(show))
        return meta

    def _attach_entries(self, pairs):
        try:
            self.journal.attach_manual(pairs, self._built_by_id)
        except (sqlite3.Error, ValueError):
            self.toast.emit(tr("Не удалось сохранить запись"), "error")
            return False
        if self._selected_id in pairs:
            self._selected_id = pairs[self._selected_id][0]
        self._reload_library()
        self.toast.emit(tr("Связано с файлами библиотеки") + f": {len(pairs)}", "success")
        return True

    @Slot(str, result="QVariantList")
    def linkCandidates(self, entry):
        source = self._built_by_id.get(entry, {})
        if not source.get("manual") or source.get("pending_link"):
            return []
        reserved = {s.get("pending_link") for s in self._built_by_id.values()}
        return [dict(key=s["id"], title=self._by_id[s["id"]]["displayTitle"], path=s["show_dir"])
                for s in self._built_by_id.values()
                if s["kind"] == source["kind"] and not s.get("manual") and not s.get("linked_id")
                and s["id"] not in reserved
                and not s.get("missing") and not s.get("offline")
                and any(not e.get("missing") for e in s["episodes"])]

    @Slot(str, str, result=bool)
    def linkManual(self, entry, target):
        if self._scan_active or not any(c["key"] == target for c in self.linkCandidates(entry)):
            self.toast.emit(tr("Обновите библиотеку и повторите попытку"), "error")
            return False
        return self._attach_entries({entry: (target, "manual")})

    @Slot(str, result=bool)
    def unlinkManual(self, entry):
        if self._scan_active:
            return False
        try:
            self.journal.detach_manual(entry)
        except sqlite3.Error:
            self.toast.emit(tr("Не удалось сохранить запись"), "error")
            return False
        self._selected_id = entry
        self._reload_library()
        return True

    def _recompute_library_views(self) -> None:
        # A progress or metadata update can reach the retained grid during details.
        page = self._return_page if self._page == "show" else self._page
        views = self._library_index.select(self._all_views, page, self._search)
        if page == "watchlist":
            saved = self.watchlist
            kind = self.watchlistKind
            views = [v for v in views if v["id"] in saved and (kind == "all" or catalog_kind(v) == kind)]
            if self.watchlistSort == "priority":
                priorities = self.watchlistPriorities
                views.sort(key=lambda v: -backlog.rank(priorities.get(v["id"], backlog.DEFAULT)))
        else:
            views = self._filter_library(views)
        if page == "recent":
            # Never sort the index in place: it is shared by subsequent searches.
            views = sorted(views, key=lambda v: -v["added"])
        self._library_views = views
        self._library_rows.update_rows(views)
        self.libraryShowsChanged.emit()

    def _scheduled_reload(self) -> None:
        if self._async_scans:
            self._request_scan("progress")
            return
        self._reload_library(force_scan=False)
        if self._page == "status":
            self._refresh_status()

    def _schedule_library_reload(self, delay_ms: int = 500) -> None:
        if self._closing:
            return
        if self._reload_timer is not None:
            self._reload_timer.start(max(0, int(delay_ms)))

    def _refresh_player_view(self) -> None:
        view = spoilers.protected_player(
            vm.build_player_view(self._player_raw, self._episode_index, self.tmdb),
            self._episode_index, self.features.get("spoilers"), self._revealed_spoilers)
        if view != self._player_view:
            self._player_view = view
            self.playerChanged.emit()
            self._update_header()
            self._sync_media_title()

    def _desired_media_title(self) -> tuple[str, str]:
        """Реальное название для mpv: «Сериал · S02E08 · Название серии»."""
        path = self._playing_path()
        if not path:
            return "", ""
        current = self._player_view.get("current") or {}
        if not isinstance(current, dict) or not current.get("inLibrary"):
            return "", ""
        if not self._same_path(path, str(current.get("path") or "")):
            return "", ""
        show_title = str(current.get("showTitle") or "").strip()
        if not show_title:
            return "", ""
        if current.get("kind") == "movie":
            title = show_title
            year = str(current.get("yearText") or "").strip()
            if year and year not in title:
                title = f"{title} ({year})"
            return path, title
        parts = [show_title]
        label = str(current.get("label") or "").strip()
        if label:
            parts.append(label)
        episode_title = str(current.get("episodeTitle") or "").strip()
        if episode_title:
            parts.append(episode_title)
        return path, " · ".join(parts)

    def _sync_media_title(self, force: bool = False) -> None:
        if self._closing:
            return
        job = self._desired_media_title()
        path, title = job
        if not path or not title:
            return
        with self._media_title_lock:
            if self._closing:
                return
            if not force and (job == self._media_title_sent or job == self._media_title_pending):
                return
            self._media_title_seq += 1
            seq = self._media_title_seq
            self._media_title_pending = job
        threading.Thread(
            target=self._apply_media_title, args=(job, seq), name="native-media-title", daemon=True,
        ).start()

    def _apply_media_title(self, job: tuple[str, str], seq: int) -> None:
        path, title = job
        ok = False
        with self._media_title_apply_lock:
            with self._media_title_lock:
                if self._closing or seq != self._media_title_seq:
                    return
            try:
                ok = self.player_manager.set_media_title(path, title)
            except Exception:  # noqa: BLE001
                ok = False
            with self._media_title_lock:
                if self._closing or seq != self._media_title_seq:
                    return
                if self._media_title_pending == job:
                    self._media_title_pending = None
                if ok:
                    self._media_title_sent = job
                else:
                    try:
                        self.logger.debug("media title was not applied for %s", os.path.basename(path))
                    except Exception:  # noqa: BLE001
                        pass

    # ------------------------------------------------------------------
    # Оценки эпизодов TMDB (фоновая загрузка по запросу)
    # ------------------------------------------------------------------

    def _show_seasons(self, raw: dict[str, Any]) -> list[int]:
        seasons: list[int] = []
        for ep in raw.get("episodes") or []:
            if not isinstance(ep, dict):
                continue
            try:
                season = int(ep.get("season") or 0)
            except (TypeError, ValueError):
                continue
            if season not in seasons:
                seasons.append(season)
        if not seasons:
            for info in raw.get("seasons") or []:
                if not isinstance(info, dict):
                    continue
                try:
                    season = int(info.get("season") or 0)
                except (TypeError, ValueError):
                    continue
                if season not in seasons:
                    seasons.append(season)
        return seasons

    def _preferred_season(self, raw: dict[str, Any]) -> int | None:
        target = None
        progress = raw.get("progress") or {}
        if isinstance(progress, dict) and progress.get("active_season") is not None:
            target = progress.get("active_season")
        current = self._player_view.get("current") or {}
        if current and current.get("showId") == raw.get("id") and current.get("season") is not None:
            target = current.get("season")
        if target is None:
            return None
        try:
            return int(target)
        except (TypeError, ValueError):
            return None

    def _request_show_ratings(self, show_id: str, preferred_season: int | None = None) -> None:
        if not self.features.get("online", True):
            return
        raw = self._built_by_id.get(show_id)
        if not raw:
            return
        seasons = self._show_seasons(raw)
        if preferred_season is not None:
            try:
                season = int(preferred_season)
            except (TypeError, ValueError):
                season = None
            if season is not None and season in seasons:
                seasons.remove(season)
                seasons.insert(0, season)
        if not seasons:
            return
        try:
            self.tmdb.request_episode_ratings(raw, seasons[:1])
        except Exception:  # noqa: BLE001
            self.logger.exception("episode ratings request failed")

    def _request_current_episode_ratings(self, raw: dict[str, Any]) -> None:
        if not self.features.get("online", True):
            return
        if not raw.get("running") or raw.get("idle"):
            self._rating_player_key = ""
            return
        path = str(raw.get("path") or "")
        key = normalize_key(path) if path else ""
        if not key or key == self._rating_player_key:
            return
        hit = self._episode_index.get(key)
        if not hit:
            return
        self._rating_player_key = key
        show = hit.get("show")
        ep = hit.get("episode") or {}
        if not isinstance(show, dict) or not show:
            return
        try:
            season = int(ep.get("season") or 0)
            self.tmdb.request_episode_ratings(show, [season], priority=True)
        except Exception:  # noqa: BLE001
            self.logger.exception("episode rating request failed")

    # ------------------------------------------------------------------
    # Периодическая синхронизация
    # ------------------------------------------------------------------

    def _tick(self) -> None:
        if self._closing:
            return
        self._sync_player()
        self._probe_external_mpv()
        self._observe_playback()
        if (self._async_scans and self.features["online"] and not self._scan_active
                and time.monotonic() - self._last_release_check >= 3600):
            self._last_release_check = time.monotonic()
            if any(view.get("ongoing") for view in self._all_views):
                self._request_scan("releases")
        if (self._async_scans and self.features["autoScan"] and not self._scan_active and self.settings["library_roots"]
                and time.monotonic() - self._last_scan >= 30):
            self._last_scan = time.monotonic()
            self._request_scan("folders")
        # Остановленный плеер не требует частых проверок. Во время запуска,
        # воспроизведения и получения постеров сохраняем прежний интервал.
        if self._timer is not None:
            active = self._player_raw.get("running") or self._player_busy or self._meta_fetching
            interval = 150 if active else 600
            if interval != self._timer.interval():
                self._timer.setInterval(interval)
        # Метаданные TMDB (фоновая загрузка постеров/описаний)
        gen_now = self.tmdb.generation
        fetching_now = self.tmdb.is_fetching()
        fetching_changed = fetching_now != self._meta_fetching
        if fetching_changed:
            self._meta_fetching = fetching_now
            self.metaChanged.emit()
        if self._built is not None and gen_now != self._last_meta_gen:
            if self._async_scans and self._timer is not None:
                # An in-flight library scan already incorporates fresh metadata.
                if not self._scan_active:
                    self._request_scan("metadata")
            else:
                self._last_meta_gen = gen_now
                self._rebuild_views_only()
                self._refresh_player_view()
                if not self._scan_active:
                    self._sync_manual_entries()
                if self._page == "status":
                    self._refresh_status()
        elif fetching_changed and self._built is not None:
            if not fetching_now and not self._scan_active:
                self._sync_manual_entries()
            if self._page == "status":
                self._refresh_status()
        # Изменение watch_progress.json (mpv сохраняет каждые 2 с)
        mtime = self._file_mtime()
        if mtime != self._progress_mtime:
            self._progress_mtime = mtime
            self._schedule_library_reload(120)

    def _update_time_only(self, raw: dict[str, Any]) -> bool:
        if raw.get("position") == self._player_raw.get("position"):
            return False
        previous = self._player_raw.copy()
        previous["position"] = raw.get("position")
        if previous != raw:
            return False
        self._player_raw = raw
        self._player_view = vm.with_position(self._player_view, raw.get("position"))
        self._panel_source = self._player_view
        self.playerChanged.emit()
        return True

    def _sync_player(self, remember_volume: bool = False) -> None:
        try:
            raw = self.player_manager.state()
        except Exception:  # noqa: BLE001
            return
        self._remember_player_volume(raw, remember_volume)
        if raw == self._player_raw:
            return
        if self._update_time_only(raw):
            return
        old_playing_path = self._player_raw.get("path") if (self._player_raw.get("running") and not self._player_raw.get("idle")) else ""
        old_idle = self._player_raw.get("idle")
        old_paused = self._player_raw.get("paused")
        old_running = bool(self._player_raw.get("running"))
        self._player_raw = raw
        self._player_view = spoilers.protected_player(
            vm.build_player_view(raw, self._episode_index, self.tmdb),
            self._episode_index, self.features.get("spoilers"), self._revealed_spoilers)
        self.playerChanged.emit()
        self._update_header()
        self._request_current_episode_ratings(raw)
        new_playing_path = raw.get("path") if (raw.get("running") and not raw.get("idle")) else ""
        playing_changed = old_playing_path != new_playing_path or old_running != bool(raw.get("running"))
        if not self._same_path(old_playing_path, new_playing_path):
            self._reset_thumbnail()
        if playing_changed:
            self._sync_media_title(force=True)
        else:
            self._sync_media_title()
        if playing_changed:
            self._discard_commands_for_media_change(bool(raw.get("running")), old_playing_path)
            self._schedule_library_reload(600)
        if self._page == "status" and old_running != bool(raw.get("running")):
            self._refresh_status()
        elif self._page == "status" and (old_idle != raw.get("idle") or old_paused != raw.get("paused")):
            self._refresh_status()

    def _update_header(self, force: bool = False) -> None:
        title = self._header_title
        subtitle = self._header_subtitle
        built = self._built
        views = self._all_views
        total = len(views)

        if self._page == "continue":
            title = tr("Продолжить просмотр")
            if built is None:
                subtitle = tr("Загрузка библиотеки…")
                if self._library_error and not self._loading:
                    subtitle = tr("Ошибка загрузки библиотеки")
            else:
                n = len(self._continue_views)
                subtitle = tr("Начато: {} · В библиотеке: {}").format(n, total)
        elif self._page in ("series", "anime"):
            title = tr("Сериалы") if self._page == "series" else tr("Аниме")
            query = self._search.strip()
            if query:
                subtitle = tr("Поиск «{}» · найдено {}").format(query, len(self._library_views))
            else:
                count = self._counts[self._page]
                episodes = sum(v["episodeCount"] for v in views if v["kind"] == self._page)
                films = sum(1 for v in views if catalog_kind(v) == self._page and v["kind"] == "movie")
                if films:
                    subtitle = tr("Тайтлов: {} · Фильмов: {} · Серий: {}").format(count, films, episodes)
                else:
                    subtitle = tr("{} {} · {} {} в библиотеке").format(
                        count, vm.plural(count, tr('сериал'), tr('сериала'), tr('сериалов')),
                        episodes, vm.plural(episodes, tr('серия'), tr('серии'), tr('серий')))
        elif self._page == "movie":
            title, subtitle = tr("Фильмы"), tr("В библиотеке: {}").format(self._counts['movie'])
        elif self._page == "recent":
            title, subtitle = tr("Недавно добавлено"), tr("По дате добавления фильма или последней серии")
        elif self._page == "settings":
            title, subtitle = tr("Настройки"), tr("Изменения сохраняются на этом устройстве")
        elif self._page == "storage":
            title, subtitle = tr("Хранилище"), tr("Размер видео в доступных папках библиотеки")
        elif self._page == "watchlist":
            title, subtitle = tr("Отложено"), tr("Найдено: {}").format(len(self._library_views))
        elif self._page == "library":
            title = tr("Вся библиотека")
            query = self._search.strip()
            if query:
                subtitle = tr("Поиск «{}» · найдено {}").format(query, len(self._library_views))
            else:
                episodes = int((built or {}).get("episode_count") or 0)
                subtitle = tr("В библиотеке: {}  ·  Видеофайлов: {}").format(total, episodes)
        elif self._page == "picks":
            title, subtitle = tr("Рекомендации"), ""
        elif self._page == "history":
            title, subtitle = tr("История просмотра"), tr("По дням · первый запуск и общее время просмотра")
        elif self._page == "calendar":
            title, subtitle = tr("Календарь"), tr("Личные и связанные релизы · Местное время")
        elif self._page == "stats":
            title, subtitle = tr("Статистика"), tr("Время просмотра без пауз и перемоток")
        elif self._page == "show":
            selected = self._selected_view
            if selected:
                title = selected.get("displayTitle") or selected.get("folder") or tr("Сериал")
                parts = [tr(selected.get("kindLabel") or "Сериал")]
                original = str(selected.get("originalTitle") or "").strip()
                if original and original != title:
                    parts.append(original)
                year = str(selected.get("yearText") or "").strip()
                if year:
                    parts.append(year)
                subtitle = " · ".join(p for p in parts if p)
            else:
                title = tr("Сериал")
                subtitle = ""
        elif self._page == "player":
            title = tr("Сейчас в плеере")
            p = self._player_view
            current = p.get("current")
            if p.get("playerState") == "playing" and current:
                show = str(current.get("showTitle") or "").strip()
                sub = str(current.get("subtitle") or "").strip()
                if not sub:
                    sub = str(current.get("filename") or "").strip()
                subtitle = f"{show} · {sub}".strip(" ·") if sub and sub != show else show
            elif p.get("running"):
                subtitle = tr("mpv запущен, файл не открыт")
            else:
                subtitle = tr("mpv не запущен")
        elif self._page == "status":
            title = tr("Статус и кэш")
            subtitle = tr("Библиотека, доступность API, постеры и таймкоды Intro Skip")

        if self._filters and self._page in ("series", "anime", "movie", "recent", "library"):
            subtitle = tr("Найдено: {}").format(len(self._library_views))
        if force or title != self._header_title or subtitle != self._header_subtitle:
            self._header_title = title
            self._header_subtitle = subtitle
            self.headerChanged.emit()

    # ------------------------------------------------------------------
    # Навигация и поиск
    # ------------------------------------------------------------------

    def _set_page_internal(self, page: str) -> None:
        if page not in VALID_PAGES:
            page = "continue"
        if page != "storage":
            self.cancelDeletion()
        old_page = self._page
        old_nav = self._nav_section
        if page != old_page:
            self.pageAboutToChange.emit()
        self._page = page
        if page in LIST_PAGES:
            self._nav_section = page
        elif page in ("player", "status", "history", "stats", "picks", "calendar", "storage", "settings"):
            self._nav_section = page
        elif page == "show":
            self._nav_section = self._return_page if self._return_page in LIST_PAGES else ""
            if self._return_page in ("library", "player", "status", "history", "stats", "picks", "calendar", "storage", "settings"):
                self._nav_section = self._return_page
        if page != old_page:
            self.pageChanged.emit()
        if self._nav_section != old_nav:
            self.navSectionChanged.emit()

    @Slot(str)
    def navigate(self, page: str) -> None:
        if page not in LIST_PAGES + ("player", "status", "history", "stats", "picks", "calendar", "storage", "settings"):
            return
        if page in ("history", "stats"):
            if self.journal.flush():
                self.activityChanged.emit()
            self._ingest_watch_time()
        if self._search:
            self._search = ""
            self.searchChanged.emit()
        if page in LIST_PAGES:
            self._return_page = page
        if page == "player":
            if self._selected_id or self._selected_view:
                self._selected_id = ""
                self._selected_view = {}
                self.selectedShowChanged.emit()
        elif self._page == "show":
            self._leave_show()
        self._set_page_internal(page)
        if page in LIST_PAGES:
            self._recompute_library_views()
        if page == "player":
            self._sync_player()
        if page == "status":
            self._refresh_status()
        self._update_header()

    def _leave_show(self) -> None:
        self._selected_id = ""
        self._selected_view = {}
        self.selectedShowChanged.emit()

    def _show_details(self, card: dict[str, Any], *, previous=None) -> dict[str, Any]:
        if not card:
            return {}
        raw = self._built_by_id[card["id"]]
        return dict(card, seasons=vm.build_seasons(raw, self.tmdb, previous=previous))

    @Slot(str)
    def openShow(self, show_id: str) -> None:
        view = self._by_id.get(show_id)
        if not view:
            return
        if self._page in LIST_PAGES:
            self._return_page = self._page
        elif self._page in ("player", "status", "history", "stats", "picks", "calendar", "storage", "settings"):
            self._return_page = self._page
        self._selected_id = show_id
        self._selected_view = self._show_details(view)
        self.selectedShowChanged.emit()
        self._set_page_internal("show")
        self._update_header()
        raw = self._built_by_id.get(show_id)
        if raw:
            self._request_show_ratings(show_id, self._preferred_season(raw))

    @Slot()
    def openCurrentShow(self) -> None:
        current = self._player_view.get("current")
        show_id = current.get("showId") if current else ""
        if not show_id or show_id not in self._by_id:
            return
        self._return_page = "player"
        self._selected_id = show_id
        self._selected_view = self._show_details(self._by_id[show_id])
        self.selectedShowChanged.emit()
        self._set_page_internal("show")
        self._update_header()
        raw = self._built_by_id.get(show_id)
        if raw:
            self._request_show_ratings(show_id, self._preferred_season(raw))

    @Slot(int)
    def requestSeasonRatings(self, season: int) -> None:
        """Приоритетно запросить оценки выбранного сезона на странице сериала."""
        if not self.features.get("online", True):
            return
        raw = self._built_by_id.get(self._selected_id)
        if not raw:
            return
        try:
            season_number = int(season)
        except (TypeError, ValueError):
            return
        try:
            self.tmdb.request_episode_ratings(raw, [season_number], priority=True)
        except Exception:  # noqa: BLE001
            self.logger.exception("episode ratings request failed")

    @Slot()
    def goBack(self) -> None:
        target = self._return_page
        if target not in LIST_PAGES + ("player", "status", "history", "stats", "picks", "calendar", "storage", "settings"):
            target = "continue"
        self._selected_id = ""
        self._selected_view = {}
        # Detach the detail page before notifying bindings about the cleared selection.
        self._set_page_internal(target)
        self.selectedShowChanged.emit()
        if target in LIST_PAGES:
            self._recompute_library_views()
        if target == "status":
            self._refresh_status()
        if target == "player":
            self._sync_player()
        self._update_header()

    @Slot(str)
    def setSearch(self, text: str) -> None:
        text = str(text or "")
        if text == self._search:
            return
        self._search = text
        self.searchChanged.emit()
        if text.strip() and self._page not in ("library", "movie", "recent", "watchlist"):
            self._return_page = "library"
            self._selected_id = ""
            self._selected_view = {}
            self.selectedShowChanged.emit()
            self._set_page_internal("library")
        if self._page in LIST_PAGES:
            self._recompute_library_views()
        self._update_header()

    @Slot()
    def clearSearch(self) -> None:
        if not self._search:
            return
        self._search = ""
        self.searchChanged.emit()
        if self._page in LIST_PAGES:
            self._recompute_library_views()
        self._update_header()

    # ------------------------------------------------------------------
    # Внешний поиск RuTracker (открывается в системном браузере)
    # ------------------------------------------------------------------

    def _open_tracker_url(self, url: str) -> bool:
        try:
            opened = links.open_url(url)
        except Exception:  # noqa: BLE001
            self.logger.exception("cannot open tracker search in browser")
            opened = False
        if not opened:
            self.toast.emit(tr("Не удалось открыть браузер"), "error")
        return bool(opened)

    @Slot(str, result=bool)
    def openTrackerSearch(self, query: str) -> bool:
        """Открыть поиск RuTracker по произвольному запросу (пустой — форма поиска)."""
        return self._open_tracker_url(links.rutracker_search_url(query))

    @Slot(str, result=bool)
    def openTrackerForShow(self, show_id: str) -> bool:
        """Открыть поиск RuTracker по реальному названию фильма/сериала/аниме."""
        return self.openTrackerSearch(self._tracker_show_query(show_id))

    @Slot(result=bool)
    def openTrackerForCurrent(self) -> bool:
        """Открыть поиск RuTracker по текущему Playing-элементу (или его названию)."""
        return self.openTrackerSearch(self._tracker_current_query())

    def _search_for_view(self, view, provider, *, card=False):
        if not view:
            return ""
        raw = self._built_by_id.get(view["id"]) or {}
        link = release_calendar.link_for(raw, self.journal.options.get("anime_links"))
        record = self.anilist.cache.get(str(link["media"])) if link else None
        bound = record.get("titles") if isinstance(record, dict) else None
        query, fallback = card_links.search_query(view, provider, card=card, bound=bound)
        if fallback == "empty":
            self.toast.emit(tr("Перевод названия не найден. Введите запрос на сайте."), "info")
        elif fallback == "alternate":
            self.toast.emit(tr("Перевод названия не найден. Используется доступное название."), "info")
        return query

    def _tracker_show_query(self, show_id: str, provider="rutracker") -> str:
        return self._search_for_view(self._by_id.get(str(show_id or "")), provider)

    def _tracker_current_query(self, provider="rutracker") -> str:
        current = self._player_view.get("current") or {}
        if not isinstance(current, dict):
            return ""
        show_id = current.get("showId")
        if show_id and show_id in self._by_id:
            return self._tracker_show_query(show_id, provider)
        if current.get("inLibrary"):
            title = current.get("showTitle") or current.get("episodeTitle")
        elif "://" not in str(current.get("path") or ""):
            title = current.get("episodeTitle") or current.get("showTitle")
        else:
            return ""
        query = str(title or "")
        return "" if "://" in query else query

    @Slot(str, result=bool)
    def openPirateBaySearch(self, query: str) -> bool:
        """Открыть поиск The Pirate Bay по запросу (пустой — форма поиска)."""
        return self._open_tracker_url(links.piratebay_search_url(query))

    @Slot(str, result=bool)
    def openPirateBayForShow(self, show_id: str) -> bool:
        query = self._tracker_show_query(show_id, "piratebay")
        return self.openPirateBaySearch(query if links.clean_query(query) else "")

    @Slot(result=bool)
    def openPirateBayForCurrent(self) -> bool:
        query = self._tracker_current_query("piratebay")
        return self.openPirateBaySearch(query if links.clean_query(query) else "")

    @Slot(str, result="QVariantMap")
    def titleLinkInfo(self, show_id: str) -> dict[str, Any]:
        view = self._by_id.get(str(show_id or ""))
        if not view:
            return {}
        custom = card_links.custom_url(view, self.journal.options)
        return {"customUrl": custom, "defaultSource": self.downloadSource,
                "tmdbAvailable": bool(card_links.tmdb_url(view, links.clean_query))}

    @Slot(str, result=bool)
    def openTitleTmdb(self, show_id: str) -> bool:
        view = self._by_id.get(str(show_id or ""))
        url = card_links.tmdb_url(view, links.clean_query) if view else ""
        return self._open_tracker_url(url) if url else False

    def _title_link_view(self, show_id: str) -> dict[str, Any]:
        view = self._by_id.get(str(show_id or "")) or {}
        # Explicit opening/editing uses the latest manual URL even if a background
        # library scan has not yet published its refreshed card.
        manual = card_links.manual_key(view)
        if manual:
            entry = self.journal.manual_entry(manual)
            if entry is not None:
                return dict(view, manualUrl=entry.get("url") or "")
        return view

    @Slot(str, result=str)
    def titleDownloadUrl(self, show_id: str) -> str:
        return card_links.custom_url(self._title_link_view(show_id), self.journal.options)

    @Slot(str, result=bool)
    def openTitleDownload(self, show_id: str) -> bool:
        view = self._title_link_view(show_id)
        if not view:
            return False
        custom = card_links.custom_url(view, self.journal.options)
        if custom:
            return self._open_tracker_url(custom)
        query = self._search_for_view(view, self.downloadSource, card=True)
        factory = links.rutracker_search_url if self.downloadSource == "rutracker" else links.piratebay_search_url
        return self._open_tracker_url(factory(query))

    @Slot(str, str, result=bool)
    def setTitleDownloadUrl(self, show_id: str, url: str) -> bool:
        view = self._by_id.get(str(show_id or ""))
        if not view:
            return False
        target = card_links.web_url(url)
        if target is None:
            self.toast.emit(tr('Укажите корректную ссылку http(s)://…'), "error")
            return False
        try:
            manual = card_links.manual_key(view)
            if manual:
                if not self.journal.set_manual_download_url(manual, target):
                    return False
                self._reload_library()
            else:
                keys = card_links.scanned_keys(view)
                if not keys:
                    return False
                saved = card_links.saved_links(self.journal.options)
                for key in keys[1:]:
                    saved.pop(key, None)
                saved[keys[0]] = target
                self.journal.save(card_links.PREFERENCES, saved)
        except sqlite3.Error:
            self.toast.emit(tr('Не удалось сохранить ссылку'), "error")
            return False
        self._download_revision += 1
        self.optionsChanged.emit()
        return True

    @Slot(str, result="QVariantMap")
    def metadataInfo(self, show_id: str) -> dict[str, Any]:
        raw = self._built_by_id.get(str(show_id or ""))
        if not isinstance(raw, dict):
            return {}
        view = self._by_id.get(str(show_id or "")) or {}
        info = self.tmdb.override_info(raw)
        info["displayTitle"] = str(view.get("displayTitle") or raw.get("folder") or "")
        info["kind"] = str(view.get("kind") or raw.get("kind") or "")
        info["kindLabel"] = str(view.get("kindLabel") or "")
        return info

    @staticmethod
    def _metadata_identity(raw):
        # Progress changes can replace the dict while preserving the title.
        # A renamed/replaced/relinked title must not receive an old request.
        if not isinstance(raw, dict):
            return ()
        return tuple(raw.get(key) for key in ("id", "kind", "folder", "title", "show_dir",
                                              "linked_id", "manual_url", "manual"))

    def _metadata_job_matches(self, job):
        # No service lock or disk access under this bridge lock. The service
        # validates its epoch/revision separately at the actual commit point.
        with self._metadata_job_lock:
            return (not self._closing and self._metadata_latest_job is job
                    and self._metadata_identity(self._built_by_id.get(job.show_id)) == job.identity)

    @Slot()
    @Slot(int)
    def cancelMetadataRequests(self, number=0):
        with self._metadata_job_lock:
            if number and (self._metadata_latest_job is None or self._metadata_latest_job.number != number):
                return
            self._metadata_latest_job = None
            self._metadata_job_pending.clear()

    def _submit_metadata_job(self, mode, show_id, *, query="", tmdb_id=0, title=""):
        show_id = str(show_id or "")
        raw = self._built_by_id.get(show_id)
        identity = self._metadata_identity(raw)
        if not identity or self._closing:
            return 0
        epoch = self.tmdb.cache_epoch
        with self._metadata_job_lock:
            previous = self._metadata_latest_job
            if (previous is not None and
                    (previous.mode, previous.show_id, previous.identity, previous.epoch,
                     previous.query, previous.tmdb_id, previous.title) ==
                    (mode, show_id, identity, epoch, query, tmdb_id, title)):
                return previous.number
            self._metadata_job_number += 1
            job = _MetadataJob(self._metadata_job_number, mode, show_id, identity,
                               raw, epoch, query, tmdb_id, title)
            self._metadata_latest_job = job
            self._metadata_job_pending.clear()
            self._metadata_job_pending[mode] = job
            self._start_metadata_worker_locked(mode)
            return job.number

    def _start_metadata_worker_locked(self, mode):
        running = self._metadata_job_running.get(mode, 0)
        # One stale provider search may still be blocked in urllib. A second
        # bounded search slot permits a new query; bindings are serialized.
        if self._closing or running >= (2 if mode == "search" else 1):
            return
        self._metadata_job_running[mode] = running + 1
        threading.Thread(target=self._metadata_job_worker, args=(mode,),
                         name="metadata-" + mode, daemon=True).start()

    @Slot(str, str, result=int)
    def requestMetadataSearch(self, show_id, query):
        query = str(query or "").strip()[:200]
        return self._submit_metadata_job("search", show_id, query=query) if query else 0

    @Slot(str, int, str, result=int)
    def requestMetadataBind(self, show_id, tmdb_id, title):
        if tmdb_id <= 0:
            return 0
        return self._submit_metadata_job("bind", show_id, tmdb_id=tmdb_id, title=str(title or "").strip()[:200])

    def _metadata_job_worker(self, mode):
        try:
            while True:
                with self._metadata_job_lock:
                    job = self._metadata_job_pending.pop(mode, None)
                    if job is None or self._closing:
                        return
                error = ""
                result = None
                fallback = ("Не удалось выполнить поиск в TMDB" if mode == "search" else
                            "Не удалось обновить метаданные")
                try:
                    if not self._metadata_job_matches(job) or self.tmdb.cache_epoch != job.epoch:
                        raise ProviderError(tr(fallback))
                    if mode == "search":
                        result = self.tmdb.search_titles(
                            job.query, str(job.raw.get("kind") or "series"),
                            should_continue=lambda: self._metadata_job_matches(job)
                            and self.tmdb.cache_epoch == job.epoch)
                    else:
                        prepared = self.tmdb.prepare_override(
                            job.raw, job.tmdb_id, job.title, expected_epoch=job.epoch,
                            should_continue=lambda: self._metadata_job_matches(job))
                        self.tmdb.commit_override(prepared, authorize=lambda: self._metadata_job_matches(job))
                        result = True
                except ProviderError as exc:
                    error = str(exc) or tr(fallback)
                except Exception as exc:
                    self.logger.warning("metadata job failed (%s)", type(exc).__name__)
                    error = tr(fallback)
                with self._metadata_job_lock:
                    latest = self._metadata_latest_job is job and not self._closing
                if latest:
                    try:
                        self._metadataJobResult.emit(job, result, error)
                    except RuntimeError:
                        return
        finally:
            # Atomically retire; a request arriving while this thread exits
            # must not be stranded in the replaceable pending slot.
            with self._metadata_job_lock:
                running = self._metadata_job_running[mode] - 1
                if running:
                    self._metadata_job_running[mode] = running
                else:
                    self._metadata_job_running.pop(mode, None)
                if mode in self._metadata_job_pending:
                    self._start_metadata_worker_locked(mode)

    @Slot(object, object, str)
    def _finish_metadata_job(self, job, result, error):
        with self._metadata_job_lock:
            if self._closing or self._metadata_latest_job is not job:
                return
            same_title = self._metadata_job_matches(job)
            self._metadata_latest_job = None
        if not same_title or self.tmdb.cache_epoch != job.epoch:
            error = tr("Не удалось выполнить поиск в TMDB" if job.mode == "search" else
                       "Не удалось обновить метаданные")
            result = None
        if job.mode == "search":
            self.metadataSearchReady.emit(job.number, job.show_id, job.query, result or [], error)
        else:
            success = bool(result) and not error
            if success:
                self._apply_metadata_bind(job.show_id)
            self.metadataBindReady.emit(job.number, job.show_id, success, error)

    def _apply_metadata_bind(self, show_id):
        self._sync_metadata_state(self.tmdb.generation)
        self._rebuild_views_only()
        self._refresh_player_view()
        self._request_show_ratings(show_id)
        self.toast.emit(tr('Метаданные обновлены'), "success")

    @Slot(str, str, result="QVariantList")
    def searchMetadata(self, show_id: str, query: str) -> list[dict[str, Any]]:
        raw = self._built_by_id.get(str(show_id or ""))
        if not isinstance(raw, dict):
            return []
        try:
            return self.tmdb.search_titles(query, str(raw.get("kind") or "series"))
        except ProviderError as exc:
            self.toast.emit(str(exc) or tr('Не удалось выполнить поиск в TMDB'), "error")
        except Exception:  # noqa: BLE001
            self.logger.exception("metadata search failed")
            self.toast.emit(tr('Не удалось выполнить поиск в TMDB'), "error")
        return []

    @Slot(str, int, str, result=bool)
    def bindMetadata(self, show_id: str, tmdb_id: int, title: str) -> bool:
        raw = self._built_by_id.get(str(show_id or ""))
        if not isinstance(raw, dict):
            return False
        self.cancelMetadataRequests()
        try:
            self.tmdb.bind_override(raw, tmdb_id, title)
        except ProviderError as exc:
            self.toast.emit(str(exc) or tr('Не удалось обновить метаданные'), "error")
            return False
        except Exception:  # noqa: BLE001
            self.logger.exception("metadata bind failed")
            self.toast.emit(tr('Не удалось обновить метаданные'), "error")
            return False
        self._apply_metadata_bind(show_id)
        return True

    @Slot(str, str, result=bool)
    def saveMetadataTitle(self, show_id: str, title: str) -> bool:
        raw = self._built_by_id.get(str(show_id or ""))
        if not isinstance(raw, dict):
            return False
        self.cancelMetadataRequests()
        try:
            self.tmdb.set_override_title(raw, title)
        except ProviderError as exc:
            self.toast.emit(str(exc) or tr('Не удалось сохранить название'), "error")
            return False
        except Exception:  # noqa: BLE001
            self.logger.exception("metadata title save failed")
            self.toast.emit(tr('Не удалось сохранить название'), "error")
            return False
        self._sync_metadata_state(self.tmdb.generation)
        self._rebuild_views_only()
        self._refresh_player_view()
        self.toast.emit(tr('Название сохранено') if str(title or "").strip() else tr('Название сброшено'), "success")
        return True

    @Slot(str, result=bool)
    def resetMetadata(self, show_id: str) -> bool:
        raw = self._built_by_id.get(str(show_id or ""))
        if not isinstance(raw, dict):
            return False
        self.cancelMetadataRequests()
        try:
            self.tmdb.clear_override(raw)
        except ProviderError as exc:
            self.toast.emit(str(exc) or tr('Не удалось сбросить привязку'), "error")
            return False
        except Exception:  # noqa: BLE001
            self.logger.exception("metadata reset failed")
            self.toast.emit(tr('Не удалось сбросить привязку'), "error")
            return False
        self._sync_metadata_state(self.tmdb.generation)
        self._rebuild_views_only()
        self._refresh_player_view()
        self.tmdb.prefetch([raw])
        self._sync_metadata_state(self.tmdb.generation)
        self.toast.emit(tr('Привязка метаданных сброшена'), "success")
        return True

    def _local_title_suggestions(self, query: str, kind: str) -> list[dict[str, Any]]:
        needle = query.casefold()
        matches = []
        seen = set()
        for view in self._all_views:
            if str(view.get("kind") or "") != kind:
                continue
            title = str(view.get("displayTitle") or view.get("folder") or "").strip()
            key = title.casefold()
            if not title or key in seen or needle not in key:
                continue
            seen.add(key)
            matches.append({
                "title": title,
                "year": str(view.get("yearText") or ""),
                "originalTitle": str(view.get("originalTitle") or ""),
                "source": "library",
            })
        matches.sort(key=lambda item: (0 if item["title"].casefold().startswith(needle) else 1,
                                       item["title"].casefold()))
        return matches[:4]

    @Slot(str, str)
    def requestTitleSuggestions(self, query: str, kind: str) -> None:
        query = str(query or "").strip()
        kind = str(kind or "series")
        if kind not in ("series", "anime", "movie"):
            kind = "series"
        with self._title_suggestion_lock:
            self._title_suggestion_number += 1
            number = self._title_suggestion_number
            self._title_suggestion_pending = None
        if self._closing:
            return
        if not query:
            self.titleSuggestionsReady.emit("", kind, [])
            return
        local = self._local_title_suggestions(query, kind)
        self.titleSuggestionsReady.emit(query, kind, list(local))
        # The merged list has four slots, with local matches first.
        if len(query) < 2 or len(local) >= 4 or not self.features["online"]:
            return
        with self._title_suggestion_lock:
            if number != self._title_suggestion_number or self._closing or not self.features["online"]:
                return
            self._title_suggestion_pending = (number, self.tmdb.cache_epoch, query, kind, local)
            if self._title_suggestion_running:
                return
            self._title_suggestion_running = True
            threading.Thread(target=self._title_suggestions_worker,
                             name="title-suggestions", daemon=True).start()

    def _title_suggestions_worker(self) -> None:
        # A slow provider never creates a thread per keystroke. Keep at most
        # one active call and one replaceable request for the latest input.
        while True:
            with self._title_suggestion_lock:
                job = self._title_suggestion_pending
                self._title_suggestion_pending = None
                if job is None or self._closing:
                    self._title_suggestion_running = False
                    return
            number, epoch, query, kind, local = job
            if (number != self._title_suggestion_number or not self.features["online"]
                    or epoch != self.tmdb.cache_epoch):
                continue
            try:
                remote = self.tmdb.search_titles(query, kind)
                merged = []
                seen = set()
                for item in list(local) + list(remote or []):
                    if not isinstance(item, dict):
                        continue
                    title = str(item.get("title") or "").strip()
                    key = title.casefold()
                    if not title or key in seen:
                        continue
                    seen.add(key)
                    merged.append({
                        "title": title,
                        "year": str(item.get("year") or ""),
                        "originalTitle": str(item.get("originalTitle") or ""),
                        "source": str(item.get("source") or "tmdb"),
                    })
                    if len(merged) >= 4:
                        break
                if merged != local and not self._closing:
                    self._titleSuggestionsResult.emit(number, epoch, query, kind, merged)
            except Exception:  # Provider or QObject teardown must not strand the worker.
                continue

    @Slot(int, int, str, str, object)
    def _finish_title_suggestions(self, number, epoch, query, kind, items):
        if (not self._closing and number == self._title_suggestion_number
                and self.features["online"] and epoch == self.tmdb.cache_epoch):
            self.titleSuggestionsReady.emit(query, kind, items)

    @staticmethod
    def _manual_url(raw: str) -> str | None:
        return card_links.web_url(raw, allow_bare=True)

    @Slot(str, result="QVariantMap")
    def manualEntry(self, entry_id: str) -> dict[str, Any]:
        return self.journal.manual_entry(str(entry_id or "")) or {}

    @Slot(str, str, str, str, bool, result=str)
    def saveManualEntry(self, entry_id: str, kind: str, title: str, url: str, watched: bool) -> str:
        return self._save_manual_entry(entry_id, kind, title, url, watched)

    @Slot(str, str, str, bool, result=str)
    def saveBacklogEntry(self, kind: str, title: str, url: str, watched: bool) -> str:
        return self._save_manual_entry("", kind, title, url, watched, bookmark=True)

    def _save_manual_entry(self, entry_id, kind, title, url, watched, bookmark=False):
        kind = str(kind or "").strip().lower()
        if kind not in ("series", "anime", "movie"):
            self.toast.emit(tr('Выберите тип записи'), "error")
            return ""
        title = str(title or "").strip()
        if not title:
            self.toast.emit(tr('Введите название'), "error")
            return ""
        title = title[:200]
        target_url = self._manual_url(url)
        if target_url is None:
            self.toast.emit(tr('Укажите корректную ссылку http(s)://…'), "error")
            return ""
        entry_id = str(entry_id or "").strip()
        is_update = bool(entry_id and self.journal.manual_entry(entry_id))
        try:
            if is_update:
                self.journal.save_manual(entry_id, kind, title, target_url, bool(watched))
            else:
                # Reuse an exact existing manual title rather than overwriting its watch state or URL.
                existing = [entry for entry in self.journal.manual_entries()
                            if entry["kind"] == kind and entry["title"].casefold() == title.casefold()] if bookmark else []
                if len(existing) > 1:
                    self.toast.emit(tr('Найдено несколько записей. Выберите нужную в библиотеке.'), "error")
                    return ""
                if len(existing) == 1:
                    entry_id = existing[0]["id"]
                    key = getattr(self, "_linked_ids", {}).get(entry_id, entry_id)
                    if key not in self.watchlist:
                        if not self._save("watchlist", [*self.journal.options.get("watchlist", []), entry_id]):
                            return ""
                    self._refresh_watchlist()
                    self.toast.emit(tr('Запись уже в библиотеке. Ссылка и прогресс сохранены.'), "success")
                    return entry_id
                entry_id = self.journal.add_manual(kind, title, target_url, bool(watched), bookmark=bookmark)
        except sqlite3.Error:
            self.logger.exception("manual entry save failed")
            self.toast.emit(tr('Не удалось сохранить запись'), "error")
            return ""
        if bookmark:
            self.optionsChanged.emit()
        self._reload_library()
        self.toast.emit(tr('Запись обновлена') if is_update else
                        tr('Добавлено в отложенное') if bookmark else tr('Добавлено в библиотеку'), "success")
        return entry_id

    @Slot(str, result=bool)
    def deleteManualEntry(self, entry_id: str) -> bool:
        try:
            removed = self.journal.delete_manual(str(entry_id or ""))
        except sqlite3.Error:
            self.logger.exception("manual entry delete failed")
            self.toast.emit(tr('Не удалось удалить запись'), "error")
            return False
        if not removed:
            return False
        self.optionsChanged.emit()
        self._reload_library()
        self.toast.emit(tr('Удалено из библиотеки'), "success")
        return True

    @Slot(str, result=bool)
    def openManualUrl(self, entry_id: str) -> bool:
        entry = self.journal.manual_entry(str(entry_id or "")) or {}
        url = card_links.web_url(entry.get("url"))
        if not url:
            self.toast.emit(tr('Ссылка не указана'), "error")
            return False
        if not links.open_url(url):
            self.toast.emit(tr('Не удалось открыть ссылку'), "error")
            return False
        return True

    @staticmethod
    def _local_export_path(path: str) -> str:
        text = str(path or "").strip()
        if not text:
            return ""
        url = QUrl(text)
        if url.isLocalFile():
            text = url.toLocalFile()
        elif text.lower().startswith("file:"):
            return ""
        return os.path.abspath(os.path.expanduser(text))

    def _backup_quiescent(self) -> bool:
        # A player with idle playback still holds the whole Lua state in memory.
        if (self._closing or self._scan_active or self._player_busy or self._command_active
                or self._pending_commands or self._player_raw.get("running")
                or self._player_raw.get("connected") or self._deletion):
            return False
        manager = self.player_manager
        if not manager._lock.acquire(blocking=False):
            return False
        try:
            process, ipc = manager._process, manager._ipc
            return (process is None or process.poll() is not None) and (ipc is None or ipc.closed.is_set())
        finally:
            manager._lock.release()

    def _sync_backup_journal(self) -> None:
        # Never consume unread events against an unbuilt/stale episode index.
        if self._built is None or self._scan_active:
            raise BackupBusyError("Wait for the library scan before making a copy")
        # Include the last playable session and complete ledger lines written
        # just before mpv closed. Record/progress flags still govern ingestion.
        self.journal.flush()
        def cursor():
            with self.journal.db() as db:
                return db.execute("SELECT offset,ino,tail FROM ledger_state WHERE path=?",
                                  (str(self.journal.ledger_path),)).fetchone()
        for _ in range(32):
            before = cursor()
            self.journal.ingest_ledger(self._resolve_watch_time,
                                       record=bool(self.features.get("record", True)),
                                       progress=bool(self.features.get("progress", True)))
            if cursor() == before:
                return
        raise ValueError("Too many pending watch-time events; retry after background synchronization")

    def _block_backup_recovery(self, committed=False):
        # A durable pending marker prevents safe library/ledger writes until
        # startup reconciliation. Do not flush, terminate an unrelated player,
        # or continue scanning an uncertain profile in this process.
        self._closing = True
        if self._library_rows.posters:
            self._library_rows.posters.stop()
        if self._timer is not None:
            self._timer.stop()
        if self._reload_timer is not None:
            self._reload_timer.stop()
        self.backupRecoveryRequired.emit(bool(committed))

    @Slot(str, result=bool)
    def exportBackup(self, path: str) -> bool:
        try:
            self.backups.export(self._local_export_path(path))
        except BackupBusyError:
            self.toast.emit(tr("Дождитесь завершения обновления библиотеки перед созданием копии."), "error")
            return False
        except BackupRecoveryError as exc:
            self._block_backup_recovery(exc.committed)
            return False
        except (OSError, sqlite3.Error, ValueError, TypeError, OverflowError, RecursionError):
            self.logger.exception("backup export failed")
            self.toast.emit(tr("Не удалось сохранить копию. Проверьте путь и ограничения размера."), "error")
            return False
        self.toast.emit(tr("Резервная копия сохранена"), "success")
        return True

    @Slot(str, result=str)
    def previewBackup(self, path):
        try:
            counts = self.backups.preview(self._local_export_path(path))
        except BackupRecoveryError as exc:
            self._block_backup_recovery(exc.committed)
            return ""
        except BackupConflictError as exc:
            self.toast.emit(tr("В копии {} записей прогресса не соответствуют текущим файлам. Обновите библиотеку и проверьте копию.").format(exc.count), "error")
            return ""
        except (OSError, sqlite3.Error, ValueError, TypeError, OverflowError, RecursionError):
            self.toast.emit(tr("Не удалось прочитать резервную копию"), "error")
            return ""
        return tr("Коллекции: {} · Прогресс: {} · Сеансы: {} · Ручные записи: {}").format(*counts)

    @Slot(str, result=bool)
    def importBackup(self, path: str) -> bool:
        try:
            self.backups.restore(self._local_export_path(path))
        except BackupRecoveryError as exc:
            self._block_backup_recovery(exc.committed)
            return False
        except BackupBusyError:
            self.toast.emit(tr("Закройте все экземпляры mpv и дождитесь завершения обновления библиотеки."), "error")
            return False
        except BackupConflictError as exc:
            self.toast.emit(tr("В копии {} записей прогресса не соответствуют текущим файлам. Обновите библиотеку и проверьте копию.").format(exc.count), "error")
            return False
        except (OSError, sqlite3.Error, ValueError, TypeError, OverflowError, RecursionError):
            self.logger.exception("backup import failed")
            self.toast.emit(tr("Не удалось восстановить данные из резервной копии"), "error")
            return False
        try:
            self._restore_backup_state()
        except Exception:  # noqa: BLE001
            self.logger.exception("backup state apply failed")
            self._block_backup_recovery(True)
            return False
        self.toast.emit(tr("Данные восстановлены"), "success")
        return True

    @Slot(str, result=bool)
    def exportStatisticsCsv(self, path: str) -> bool:
        target = self._local_export_path(path)
        error = tr('Не удалось сохранить статистику в CSV. Проверьте путь и права доступа.')
        try:
            if not target:
                raise ValueError("Не указан путь для CSV")
            text = self.journal.stats_csv(self._by_id)
            write_atomic(target, text.encode("utf-8"))
        except (OSError, sqlite3.Error, ValueError, TypeError):
            self.logger.exception("statistics CSV export failed: %s", target)
            self.toast.emit(error, "error")
            return False
        self.toast.emit(tr('Статистика экспортирована в CSV'), "success")
        return True

    def _restore_backup_state(self) -> None:
        self._load_preferred_volume()
        self._discovery.cancel()
        self.anilist.invalidate()
        self._anime_check = 0
        self.calendarChanged.emit()
        saved = self.journal.options
        saved_features = saved.get("features") if isinstance(saved.get("features"), dict) else {}
        features = {name: bool(saved_features.get(name, default))
                    for name, default in self._defaults.items()}
        self.settings["features"] = features
        self._revealed_spoilers.clear()
        self._refresh_spoilers()
        self._download_revision += 1
        theme_id = saved.get("theme") if isinstance(saved.get("theme"), str) else DEFAULT_THEME
        self._theme.set_theme(theme_id if theme_id in THEMES else DEFAULT_THEME)
        self._filters = {}
        self._facets = {}
        self._track_path = ""
        self._reset_series_tracks(invalidate=True)
        self._style_path = ""
        self._level_path = ""
        self._history_limit = 100
        self._history_from = ""
        self._history_to = ""
        self._history_kind = "all"
        # Do not keep a cached pre-restore JSON snapshot on a failed or delayed read.
        self.library.invalidate()
        self.tmdb.allow_downloads(features.get("online", True))
        self._check_anime()
        self._apply_style()
        self._sync_levels(self._player_raw)
        self._update_plan()
        self.optionsChanged.emit()
        self.filtersChanged.emit()
        self.activityChanged.emit()
        self._reload_library(force_scan=True)

    # ------------------------------------------------------------------
    # Действия с библиотекой
    # ------------------------------------------------------------------

    @Slot()
    def manualRefresh(self) -> None:
        self._refresh_library(force_scan=False)

    @Slot()
    def rescan(self) -> None:
        self._refresh_library(force_scan=True)

    def _refresh_library(self, *, force_scan: bool) -> None:
        if force_scan:
            if self._rescan_busy:
                return
            self._rescan_busy = True
        else:
            if self._refresh_busy:
                return
            self._refresh_busy = True
        self.busyChanged.emit()
        if self._async_scans:
            self._request_scan("rescan" if force_scan else "refresh")
            return
        error = True
        try:
            self._reload_library(force_scan=force_scan)
            if not force_scan:
                self._sync_player()
            if force_scan or self._status:
                self._refresh_status()
            error = bool(self._library_error)
        finally:
            self._finish_refresh({"rescan" if force_scan else "refresh"}, error)

    def _finish_refresh(self, reasons: set[str], error: bool) -> None:
        if "refresh" in reasons or "rescan" in reasons:
            if "refresh" in reasons:
                self._refresh_busy = False
            if "rescan" in reasons:
                self._rescan_busy = False
            self.busyChanged.emit()
            if not error:
                message = tr('Библиотека пересканирована') if "rescan" in reasons else tr('Данные обновлены')
                self.toast.emit(message, "success")

    @Slot(str)
    def clearCache(self, target: str) -> None:
        if self._cache_busy:
            return
        target = str(target or "").strip().lower()
        if target not in ("intro_skip", "posters", "all"):
            return
        if target in ("posters", "all"):
            self.cancelPicks()
            if self._picks_engine is not None:
                self._picks_engine.forget_cache()
        self._cache_busy = target
        self.busyChanged.emit()
        if self._async_scans:
            threading.Thread(target=self._clear_worker, args=(target,), name="native-cache", daemon=True).start()
        else:
            self._clear_worker(target)

    def _clear_worker(self, target: str) -> None:
        error = ""
        removed = []
        try:
            removed = self._remove_cache_files(target)
        except Exception:
            self.logger.exception("cache cleanup failed")
            error = tr('Не удалось очистить кэш. Проверьте права доступа и занятость файлов.')
        if not self._closing:
            self._cacheFinished.emit(target, error, removed)

    def _remove_cache_files(self, target: str) -> list[str]:
        cleared: list[str] = []
        if target in ("posters", "all") and self._library_rows.posters:
            self._library_rows.posters.stop()
        if target in ("intro_skip", "all"):
            clear_intro_skip_cache(self.settings["intro_cache_file"])
            cleared.append("intro_skip")
        if target in ("posters", "all"):
            self.tmdb.clear_cache()
        return cleared

    @Slot(str, str, object)
    def _finish_cache_clear(self, target: str, error: str, cleared: list[str]) -> None:
        if self._closing:
            return
        if error:
            # При частичной очистке всё равно перечитываем фактическое состояние.
            self._refresh_after_cache_clear(target)
            self.toast.emit(error, "error")
            return
        if target in ("posters", "all"):
            cleared.append("posters")
        self.logger.info("cache cleared: %s", ",".join(cleared))
        self._refresh_after_cache_clear(target)
        self._cache_success(target)

    def _refresh_after_cache_clear(self, target: str) -> None:
        if target in ("posters", "all"):
            # Перерисовать карточки без немедленной повторной загрузки с TMDB.
            if self._library_rows.posters:
                from grid_posters import GridPosters
                self._library_rows.posters = GridPosters(self.tmdb.image_dir)
            self._sync_metadata_state(self.tmdb.generation)
            self._rebuild_views_only()
            self._refresh_player_view()
        self._refresh_status()
        self._cache_busy = ""
        self.busyChanged.emit()

    def _cache_success(self, target: str) -> None:
        if target == "intro_skip":
            self.toast.emit(tr('Кэш Intro Skip очищен'), "success")
        elif target == "posters":
            self.toast.emit(tr('Кэш постеров и метаданных очищен'), "success")
        else:
            self.toast.emit(tr('Кэши очищены'), "success")

    @Slot()
    def checkApis(self) -> None:
        if self._checks_busy:
            return
        self._checks_busy = True
        self.busyChanged.emit()
        threading.Thread(target=self._check_worker, name="native-api-check", daemon=True).start()

    def _check_worker(self) -> None:
        try:
            result = probe_providers(self.tmdb)
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("api check failed")
            result = {"checked_at": int(time.time()), "providers": {}, "error": str(exc)}
        if self._closing:
            return
        self.checksFinished.emit(result)

    def _on_checks_finished(self, result: dict[str, Any]) -> None:
        self.checks = result
        self._checks_busy = False
        self.busyChanged.emit()
        self._refresh_status()
        providers = (result or {}).get("providers") or {}
        all_ok = bool(providers) and all(bool(item.get("ok")) for item in providers.values() if isinstance(item, dict))
        if all_ok:
            self.toast.emit(tr('Все API доступны'), "success")
        else:
            self.toast.emit(tr('Проверка завершена — есть замечания'), "info")

    # ------------------------------------------------------------------
    # Статус
    # ------------------------------------------------------------------

    def _refresh_status(self) -> None:
        if self._built is None:
            return
        if self._async_scans:
            if self._closing:
                return
            if self._status_active:
                self._status_pending = True
                return
            self._status_active = True
            threading.Thread(target=self._status_worker, name="native-status", daemon=True).start()
            return
        self._on_status_finished(self._build_status())

    def _status_worker(self) -> None:
        status = self._build_status()
        if not self._closing:
            self._statusFinished.emit(status)

    def _build_status(self) -> dict[str, Any] | None:
        try:
            status = vm.build_status_view(
                settings=self.settings,
                built=self._built,
                tmdb=self.tmdb,
                player_state=self.player_manager.state(),
                checks=self.checks,
                started_at=self.started_at,
            )
        except Exception:  # noqa: BLE001
            self.logger.exception("status build failed")
            return None
        return status

    @Slot(object)
    def _on_status_finished(self, status: dict[str, Any] | None) -> None:
        self._status_active = False
        if self._closing:
            return
        if self._status_pending:
            self._status_pending = False
            self._refresh_status()
        if status is None:
            self.toast.emit(tr('Не удалось прочитать статус и кэш'), "error")
            return
        self._status = status
        self.statusChanged.emit()

    def _playing_path(self) -> str:
        raw = self._player_raw
        if not raw.get("running") or raw.get("idle"):
            return ""
        path = raw.get("path")
        if not isinstance(path, str) or not path or "://" in path:
            return ""
        return path

    def _reset_thumbnail(self) -> None:
        self._thumb_seq += 1
        try:
            self._thumbs.cancel(reset=True)
        except Exception:  # noqa: BLE001
            pass
        if self._thumbnail_preview:
            self._thumbnail_preview = {}
            self.thumbnailPreviewChanged.emit()

    @Slot(float, result=int)
    def requestThumbnail(self, position: float) -> int:
        """Запросить кадр для превью таймлайна; возвращает токен запроса."""
        if self._closing:
            return 0
        path = self._playing_path()
        if not path:
            return 0
        try:
            value = float(position)
        except (TypeError, ValueError):
            return 0
        if not math.isfinite(value):
            return 0
        try:
            duration = max(0.0, float(self._player_raw.get("duration") or 0.0))
        except (TypeError, ValueError):
            duration = 0.0
        value = max(0.0, value)
        if duration > 0:
            # У самого конца файла точный seek в duration может не дать кадра.
            value = min(value, max(0.0, duration - 0.1))
        self._thumb_seq += 1
        token = self._thumb_seq
        self._thumbs.request(path, value, token)
        return token

    @Slot()
    def cancelThumbnail(self) -> None:
        """Отменить ожидающий кадр (курсор ушёл с таймлайна)."""
        self._thumb_seq += 1
        try:
            self._thumbs.cancel()
        except Exception:  # noqa: BLE001
            pass

    @Slot(object)
    def _on_thumb_result(self, result: Any) -> None:
        if self._closing or not isinstance(result, dict):
            return
        token = result.get("token")
        if not isinstance(token, int) or token != self._thumb_seq:
            return
        path = self._playing_path()
        if not path or not self._same_path(path, str(result.get("path") or "")):
            return
        url = str(result.get("url") or "")
        ok = bool(result.get("ok")) and bool(url)
        try:
            position = float(result.get("time") or 0.0)
        except (TypeError, ValueError):
            position = 0.0
        preview = {"token": token, "time": position, "url": url if ok else "", "ok": ok}
        if preview != self._thumbnail_preview:
            self._thumbnail_preview = preview
            self.thumbnailPreviewChanged.emit()

    @Slot()
    def shutdown(self) -> None:
        """Закрытие окна: встроенный mpv завершается, отдельный сеанс F9 остаётся."""
        if self._closing:
            return
        self._closing = True
        self.cancelMetadataRequests()
        if self._library_rows.posters:
            self._library_rows.posters.stop()
        with self._title_suggestion_lock:
            self._title_suggestion_number += 1
            self._title_suggestion_pending = None
        self.alerts.pending.stop()
        self._discovery.cancel()
        if self._picks_engine is not None:
            self._picks_engine.close()
        self.anilist.invalidate()
        self._anime_clock.stop()

        self.tmdb.allow_downloads(False)
        self.tmdb.flush_cache()
        self._thumb_seq += 1
        with self._media_title_lock:
            self._media_title_seq += 1
            self._media_title_pending = None
        try:
            self._thumbs.shutdown()
        except Exception:  # noqa: BLE001
            self.logger.exception("thumbnail shutdown failed")
        self._thumbnail_preview = {}
        try:
            self.journal.flush()
        except Exception:
            self.logger.exception("Cannot save session")
        self._clear_pending_commands()
        if self._reload_timer is not None:
            self._reload_timer.stop()
        try:
            if self._timer is not None:
                self._timer.stop()
            self.player_manager.shutdown(terminate=False)
        except Exception:  # noqa: BLE001
            pass
