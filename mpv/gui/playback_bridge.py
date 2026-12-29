"""Qt playback controls and lifecycle, separated from library/status orchestration.

ControlBridge supplies the existing player manager, library snapshots, journal,
busy/closing state, and hooks for state synchronization and library reloads.
This class owns command queue policy and playback-facing Qt slots/signals, so
QML keeps the same API and worker completion still returns to the UI thread.
"""
from __future__ import annotations

from collections import deque
import os
import threading
from typing import Any

from PySide6.QtCore import Property, Signal, Slot

from i18n import tr
from media import end_threshold, normalize_key
from personal import PersonalBridge
from player import FILE_ACTIONS, PlayerError, PlayerManager, StaleTrackError
import spoilers

CommandParams = dict[str, Any]
PendingCommand = tuple[str, CommandParams, str | None]


class PlaybackBridge(PersonalBridge):
    player_manager: PlayerManager
    _player_raw: dict[str, Any]
    _player_view: dict[str, Any]
    _player_busy: bool
    _closing: bool

    playerChanged = Signal()
    playFileReady = Signal()
    playFinished = Signal(bool, str)
    quitFinished = Signal()
    _commandFinished = Signal(str, str)
    _pictureConfirmed = Signal(str, str, object)
    _seriesTrackConfirmed = Signal(str, object, object)
    playerPanelChanged = Signal()
    slidersReset = Signal()

    def _init_playback_controls(self) -> None:
        self.playFileReady.connect(self._show_play_page)
        self.playFinished.connect(self._on_play_finished)
        self.quitFinished.connect(self._on_quit_finished)
        self._commandFinished.connect(self._on_command_finished)
        self._pictureConfirmed.connect(self._save_picture_preference)
        self._seriesTrackConfirmed.connect(self._save_confirmed_series_track)
        self._pending_commands: deque[PendingCommand] = deque()
        self._command_active = False
        self._release_speed_when_idle = False
        self._quit_failed = False
        self._async_commands = False
        self.playerChanged.connect(self._notify_panel)
        self.busyChanged.connect(self._discard_obsolete_commands)

    def _clear_pending_commands(self) -> None:
        self._pending_commands.clear()

    def _discard_commands_for_media_change(self, running: bool, old_path: str | None) -> None:
        if not running:
            self._clear_pending_commands()
        elif old_path:
            self._pending_commands = deque(
                cmd for cmd in self._pending_commands if cmd[0] not in FILE_ACTIONS
            )

    @Property("QVariantMap", notify=playerChanged)
    def playbackSummary(self) -> dict[str, Any]:
        return {k: self._player_view.get(k) for k in ("running", "connected", "paused", "idle", "current")}

    @Property("QVariantMap", notify=playerChanged)
    def playerTime(self) -> dict[str, Any]:
        return {key: self._player_view[key] for key in ("position", "positionText", "duration")}

    @Property(bool, notify=playerPanelChanged)
    def embeddedVideo(self) -> bool:
        return bool(self._player_raw.get("embedded") and self._player_raw.get("path")
                    and not self._player_raw.get("idle") and self._player_raw.get("running"))

    @Slot(str)
    def videoKey(self, key: str) -> None:
        if not self.embeddedVideo:
            return
        if key in {"h-down", "h-up"}:
            self._command("keydown" if key == "h-down" else "keyup", {"key": "h"})
        elif key in {"Ctrl+t", "b", "F6", "F7", "F8", "ENTER", "ESC", "UP", "DOWN",
                                           "LEFT", "RIGHT", "m", "j", "v", "a", "s", "[", "]"}:
            self._command("keypress", {"key": key})

    @Property("QVariantMap", notify=playerPanelChanged)
    def playerPanel(self) -> dict[str, Any]:
        return {key: value for key, value in self._player_view.items()
                if key not in ("tracks", "position", "positionText", "remainingText")}

    @Property("QVariantMap", notify=playerPanelChanged)
    def playerIndicator(self) -> dict[str, Any]:
        return self.playbackSummary

    def _notify_panel(self) -> None:
        # Изменение времени не перестраивает обложку, меню и дорожки.
        if self._panel_source is not self._player_view:
            self._panel_source = self._player_view
            self.playerPanelChanged.emit()

    def _get_player(self) -> dict[str, Any]:
        return self._player_view

    player = Property("QVariantMap", _get_player, notify=playerChanged)

    def _load_preferred_volume(self) -> None:
        value = self.journal.options.get("player_volume")
        self.player_manager.preferred_volume = (float(value) if
            type(value) in (int, float) and 0 <= value <= 200 else None)

    def _remember_player_volume(self, raw: dict[str, Any], confirmed_action: bool) -> None:
        value = raw.get("volume")
        if not raw.get("connected") or not raw.get("volume_confirmed") or type(value) not in (int, float):
            return
        if not 0 <= value <= 200:
            return
        previous = self._player_raw
        changed = (previous.get("connected") and previous.get("pid") == raw.get("pid")
                   and previous.get("volume_confirmed") and previous.get("volume") != value)
        if (confirmed_action or changed) and self.journal.options.get("player_volume") != value:
            if self._save("player_volume", value):
                self.player_manager.preferred_volume = float(value)

    # ------------------------------------------------------------------
    # Плеер
    # ------------------------------------------------------------------

    def _resume_target(self, path: str) -> tuple[float, dict[str, Any] | None]:
        hit = self._episode_index.get(normalize_key(path))
        if not hit:
            return 0.0, None
        ep = hit["episode"]
        pr = ep.get("progress")
        threshold = end_threshold(self.settings)
        position = 0.0
        if pr:
            dur = float(pr.get("duration") or 0.0)
            pos = float(pr.get("position") or 0.0)
            if not pr.get("finished") and not (dur > 0 and pos >= dur - threshold):
                position = max(0.0, pos)
        return position, hit

    def _validate_play(self, path: str, show_id: str | None) -> tuple[str, float, str] | None:
        path = str(path or "")
        if not path:
            self.toast.emit(tr('Не указан видеофайл'), "error")
            return None
        hit = self._episode_index.get(normalize_key(path))
        if not hit:
            self.toast.emit(tr('Видео не найдено в библиотеке'), "error")
            return None
        if show_id and hit["show"]["id"] != show_id:
            self.toast.emit(tr('Файл не относится к выбранному видео'), "error")
            return None
        if hit["show"].get("offline"):
            self.toast.emit(tr("Видеофайл недоступен. Подключите диск и обновите библиотеку."), "error")
            return None
        actual = hit["episode"]["path"]
        position, _ = self._resume_target(actual)
        return actual, position, hit["show"]["id"]

    def _start_play(self, actual_path: str, position: float, show_id: str) -> None:
        if self._player_busy:
            return
        self._player_busy = True
        self._style_path = self._level_path = ""
        self._picture_session = None
        self._player_busy_text = tr('Открываю видео…')
        self.busyChanged.emit()
        threading.Thread(
            target=self._play_worker, args=(actual_path, self.resume_start(position), show_id),
            name="native-player-play", daemon=True,
        ).start()

    @Slot()
    def _show_play_page(self) -> None:
        if self._closing:
            return
        self._selected_id = ""
        self._selected_view = {}
        self.selectedShowChanged.emit()
        self._set_page_internal("player")
        self._update_header()

    def _play_worker(self, path: str, position: float, show_id: str) -> None:
        try:
            available = os.path.isfile(path)
            if self._closing:
                return
            if not available:
                self.playFinished.emit(False, tr("Видеофайл недоступен. Подключите диск и обновите библиотеку."))
                return
            self.playFileReady.emit()
            self.logger.info("play request: %s @ %.3f", os.path.basename(path), position)
            self.player_manager.play(path, position)
            if self._closing:
                return
            self.playFinished.emit(True, "")
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("play failed")
            if self._closing:
                return
            self.playFinished.emit(False, str(exc) or tr('Не удалось открыть видео'))

    @Slot(bool, str)
    def _on_play_finished(self, ok: bool, message: str) -> None:
        self._player_busy = False
        self._player_busy_text = ""
        self.busyChanged.emit()
        self._sync_player()
        self._sync_media_title(force=True)
        if not ok:
            self.toast.emit(message or tr('Не удалось открыть видео'), "error")
        self._schedule_library_reload(650)
        if self._page == "status":
            self._refresh_status()

    @Slot(result="QVariantList")
    def playbackEpisodes(self) -> list[dict[str, Any]]:
        current = self._player_view.get("current") or {}
        show = self._by_id.get(current.get("showId"))
        if not show or show["kind"] == "movie":
            return []
        details = self._selected_view if show["id"] == self._selected_id else self._show_details(show)
        rows = (spoilers.protected_episode(ep, show["kind"], self.features.get("spoilers"),
                                            self._revealed_spoilers)
                for season in details["seasons"] for ep in season["episodes"])
        return [{key: ep.get(key) for key in ("path", "label", "episodeTitle", "filename",
                                              "finished", "missing", "offline")}
                for ep in rows]

    @Slot(str)
    def playShow(self, show_id: str) -> None:
        if self._player_busy:
            return
        show = self._built_by_id.get(show_id)
        if not show:
            return
        p = show.get("progress")
        if p:
            path = p.get("resume_path") or ""
        else:
            episodes = show.get("episodes") or []
            path = next((ep["path"] for ep in episodes if not ep.get("missing")), "")
        validated = self._validate_play(path, show_id)
        if validated:
            actual, position, sid = validated
            self._start_play(actual, position, sid)

    @Slot(str)
    def playShowNext(self, show_id: str) -> None:
        if self._player_busy:
            return
        show = self._built_by_id.get(show_id)
        if not show:
            return
        p = show.get("progress") or {}
        path = p.get("next_path") or ""
        validated = self._validate_play(path, show_id)
        if validated:
            actual, position, sid = validated
            self._start_play(actual, position, sid)

    @Slot(str, str, bool)
    def playEpisode(self, path: str, show_id: str, restart: bool) -> None:
        if self._player_busy:
            return
        validated = self._validate_play(path, show_id)
        if not validated:
            return
        actual, position, sid = validated
        if restart:
            position = 0.0
        self._start_play(actual, position, sid)

    @Slot()
    def launchPlayer(self) -> None:
        if self._player_busy:
            return
        self._player_busy = True
        self._player_busy_text = tr('Запускаю mpv…')
        self.busyChanged.emit()
        threading.Thread(target=self._launch_worker, name="native-player-launch", daemon=True).start()

    def _launch_worker(self) -> None:
        try:
            self.player_manager.launch()
            if self._closing:
                return
            self.playFinished.emit(True, "")
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("launch failed")
            if self._closing:
                return
            self.playFinished.emit(False, str(exc) or tr('Не удалось запустить mpv'))

    @Slot()
    def quitMpv(self) -> None:
        if self._player_busy:
            return
        self._player_busy = True
        self._player_busy_text = tr('Закрываю mpv…')
        self.busyChanged.emit()
        threading.Thread(target=self._quit_worker, name="native-player-quit", daemon=True).start()

    def _quit_worker(self) -> None:
        self._quit_failed = False
        try:
            self.player_manager.quit()
        except Exception:  # noqa: BLE001
            self._quit_failed = True
            self.logger.exception("quit failed")
        if self._closing:
            return
        self.quitFinished.emit()

    def _on_quit_finished(self) -> None:
        self._player_busy = False
        self._player_busy_text = ""
        self.busyChanged.emit()
        self._sync_player()
        if self._quit_failed or self._player_raw.get("running"):
            self.toast.emit(tr('Не удалось закрыть mpv'), "error")
            return
        self.toast.emit(tr('mpv закрыт'), "success")
        if self._page == "player":
            # QML перерисует страницу по playerState; заголовок обновляем сразу.
            self._update_header()
        self._schedule_library_reload(300)

    def enable_async_commands(self) -> None:
        """Для GUI с циклом событий. Прямые вызовы без GUI остаются синхронными."""
        self._async_commands = True

    def _discard_obsolete_commands(self) -> None:
        if self._player_busy:
            # При смене файла или закрытии не переносим команды на новый файл.
            self._clear_pending_commands()
        elif self._release_speed_when_idle:
            self._release_speed_when_idle = False
            self._command("speed_hold_end")

    def _enqueue_command(self, action: str, params: CommandParams) -> None:
        # Только абсолютные позиции и громкость можно заменить более свежим значением.
        if action in ("seek", "volume", "sub_delay") and self._pending_commands and self._pending_commands[-1][0] == action:
            self._pending_commands.pop()
        self._pending_commands.append((action, params, self._command_path(action)))
        self._run_next_command()

    def _run_next_command(self) -> None:
        if self._command_active or self._closing or not self._pending_commands:
            return
        self._command_active = True
        threading.Thread(
            target=self._command_worker, args=self._pending_commands.popleft(),
            name="native-player-command", daemon=True,
        ).start()

    def _command_path(self, action: str) -> str | None:
        return (self._player_raw.get("path") or "") if action in FILE_ACTIONS else None

    def _command_worker(self, action: str, params: CommandParams, expected_path: str | None) -> None:
        if self._closing:
            return
        if self._player_busy or (action in ("series_track", "series_restore_tracks")
                                 and params.get("epoch") != self._series_epoch):
            self._commandFinished.emit(action, "")
            return
        error = ""
        try:
            result = self.player_manager.command(action, params, expected_path=expected_path)
            self._confirm_picture(action, params, expected_path, result)
            if action == "series_track" and expected_path:
                self._seriesTrackConfirmed.emit(expected_path, params, result)
        except StaleTrackError as exc:
            if action != "series_restore_tracks":
                error = str(exc)
        except Exception as exc:
            self.logger.exception("player command failed: %s", action)
            error = str(exc) or tr('Команда не выполнена')
        if not self._closing:
            self._commandFinished.emit(action, error)

    @Slot(str, str)
    def _on_command_finished(self, action: str, error: str) -> None:
        self._command_active = False
        if self._closing or self._player_busy:
            return
        if error:
            self.toast.emit(error, "error")
        self._sync_player(remember_volume=not error and action == "volume")
        if error and action in ("seek", "volume"):
            self.slidersReset.emit()
        if not error and action in ("seek", "seek_by", "next_episode", "audio", "subtitle", "series_track"):
            self._schedule_library_reload(500 if action == "next_episode" else 900)
        self._run_next_command()

    def _command(self, action: str, params: CommandParams | None = None) -> None:
        if self._player_busy:
            return
        if self._async_commands:
            if not self._closing:
                self._enqueue_command(action, params or {})
            return
        try:
            expected_path = self._command_path(action)
            result = self.player_manager.command(action, params or {}, expected_path=expected_path)
            self._confirm_picture(action, params or {}, expected_path, result)
            if action == "series_track" and expected_path:
                self._seriesTrackConfirmed.emit(expected_path, params or {}, result)
        except StaleTrackError as exc:
            if action != "series_restore_tracks":
                self.toast.emit(str(exc), "error")
            return
        except PlayerError as exc:
            self.toast.emit(str(exc) or tr('Команда не выполнена'), "error")
            return
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("player command failed: %s", action)
            self.toast.emit(str(exc) or tr('Команда не выполнена'), "error")
            return
        self._sync_player(remember_volume=action == "volume")
        if action in ("seek", "seek_by", "next_episode", "audio", "subtitle", "series_track"):
            self._schedule_library_reload(900 if action != "next_episode" else 500)

    @Slot()
    def togglePause(self) -> None:
        self._command("play_pause")

    @Slot(float)
    def seek(self, position: float) -> None:
        self._command("seek", {"position": float(position)})

    @Slot(float)
    def seekBy(self, delta: float) -> None:
        self._command("seek_by", {"delta": float(delta)})

    @Slot(float)
    def setSpeed(self, value: float) -> None:
        self._command("speed", {"value": float(value)})

    @Slot(bool)
    def holdSpeed(self, held: bool) -> None:
        if not held and self._player_busy:
            self._release_speed_when_idle = True
        elif self.embeddedVideo or not held:
            self._command("speed_hold_start" if held else "speed_hold_end")

    @Slot(float)
    def setVolume(self, value: float) -> None:
        self._command("volume", {"value": float(value)})

    @Slot()
    def toggleMute(self) -> None:
        self._command("mute_toggle")

    def _confirm_picture(self, action: str, params: CommandParams,
                         expected_path: str | None, result: Any) -> None:
        # Called from the IPC worker as well as synchronous tests. Store only
        # an explicit action that actually reached the same video and was confirmed.
        if (not params.get("remember") or not expected_path or not isinstance(result, dict)
                or not self._same_path(expected_path, result.get("path"))):
            return
        if action == "picture_preset" and result.get("picturePreset") == params.get("preset"):
            self._pictureConfirmed.emit(expected_path, "preset", params["preset"])
        elif action == "picture_deband" and result.get("pictureDeband") is params.get("enabled"):
            self._pictureConfirmed.emit(expected_path, "deband", params["enabled"])

    @Slot(str)
    def setPicturePreset(self, preset: str) -> None:
        if preset in ("off", "soft", "sharp", "upscale"):
            self._command("picture_preset", {"preset": preset, "remember": True})

    @Slot(bool)
    def setPictureDeband(self, enabled: bool) -> None:
        self._command("picture_deband", {"enabled": enabled, "remember": True})

    @Slot(int)
    def selectAudio(self, track_id: int) -> None:
        params = self._series_selection("audio", int(track_id))
        if params is not None:
            if params:
                self._command("series_track", params)
            return
        self._remember_selected("audio", track_id)
        self._command("audio", {"id": int(track_id)})

    @Slot(str)
    def selectSubtitle(self, raw_id: str) -> None:
        text = str(raw_id)
        if text in ("no", "off", "", "0"):
            track_id = "no"
        else:
            try:
                track_id = int(text)
            except ValueError:
                return
        params = self._series_selection("sub", track_id)
        if params is not None:
            if params:
                self._command("series_track", params)
            return
        self._remember_selected("sub", text)
        self._command("subtitle", {"id": track_id})

    @Slot()
    def toggleSubtitles(self) -> None:
        params = self._series_selection("visibility")
        if params is not None:
            if params:
                self._command("series_track", params)
            return
        self._command("subtitles_toggle")

    @Slot(str)
    def playerAction(self, command: str) -> None:
        if command in ("blur", "night", "sleep"):
            self._command(command)

    @Slot()
    def skipAccept(self) -> None:
        self._command("skip_accept")

    @Slot()
    def skipCancel(self) -> None:
        self._command("skip_cancel")

    @Slot()
    def nextEpisode(self) -> None:
        self._command("next_episode")
        self._schedule_library_reload(700)

    @staticmethod
    def _same_path(first: str | None, second: str | None) -> bool:
        first = str(first or "")
        second = str(second or "")
        if not first or not second:
            return first == second
        return os.path.normcase(os.path.normpath(first)) == os.path.normcase(os.path.normpath(second))
