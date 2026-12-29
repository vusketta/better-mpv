"""Превью кадров для таймлайна центра управления.

Приём повторяет thumbfast: отдельный скрытый процесс mpv без окна, звука и
пользовательского конфига декодирует один кадр в raw BGRA, а сервис
конвертирует его в маленький JPEG для QML. Основной плеер при этом не
перематывается и не приостанавливается. Помощник запускается лениво — только
при первом наведении на таймлайн — и завершается после простоя.
"""
from __future__ import annotations

import math
import os
import secrets
import subprocess
import stat
import threading
import time
from pathlib import Path
from typing import Any, Callable

from PySide6.QtGui import QImage

from player import IS_WINDOWS, MpvIpc, PlayerError, resolve_mpv_exe

THUMB_WIDTH = 320
THUMB_HEIGHT = 180
JPEG_QUALITY = 82
HELPER_IDLE = 20.0
WORKER_IDLE = 60.0
START_TIMEOUT = 10.0
SEEK_TIMEOUT = 6.0
FAIL_COOLDOWN = 20.0
MAX_PREVIEW_FILES = 4


class _ThumbError(Exception):
    pass


def helper_args(
    exe: str,
    path: str,
    start: float,
    pipe: str,
    output: Path,
    width: int = THUMB_WIDTH,
    height: int = THUMB_HEIGHT,
) -> list[str]:
    """Аргументы скрытого mpv-помощника (без пользовательского mpv.conf)."""
    vf = (
        f"scale=w={width}:h={height}:force_original_aspect_ratio=decrease,"
        f"pad=w={width}:h={height}:x=-1:y=-1,format=bgra"
    )
    return [
        exe,
        "--no-config",
        "--msg-level=all=no",
        "--idle=yes",
        "--pause",
        "--keep-open=always",
        "--really-quiet",
        "--no-terminal",
        "--load-scripts=no",
        "--osc=no",
        "--ytdl=no",
        "--load-stats-overlay=no",
        "--load-osd-console=no",
        "--load-auto-profiles=no",
        "--no-sub",
        "--no-audio",
        "--vid=auto",
        f"--start={max(0.0, float(start)):.3f}",
        "--hr-seek=yes",
        "--ytdl-format=worst",
        "--demuxer-readahead-secs=0",
        "--demuxer-max-bytes=128KiB",
        "--vd-lavc-skiploopfilter=all",
        "--vd-lavc-software-fallback=1",
        "--vd-lavc-fast",
        "--vd-lavc-threads=2",
        "--hwdec=no",
        "--vf=" + vf,
        "--sws-scaler=fast-bilinear",
        "--video-rotate=0",
        "--ovc=rawvideo",
        "--of=image2",
        "--ofopts=update=1",
        f"--o={output}",
        f"--input-ipc-server={pipe}",
        "--",
        path,
    ]


class _Helper:
    """Запущенный mpv-помощник и его файл сырого кадра."""

    def __init__(
        self,
        process: subprocess.Popen[bytes],
        ipc: MpvIpc,
        pipe: str,
        raw_path: Path,
        video_path: str,
        start_time: float,
        width: int,
        height: int,
    ):
        self.process = process
        self.ipc = ipc
        self.pipe = pipe
        self.raw_path = raw_path
        self.path = video_path
        self.width = width
        self.height = height
        self.expected = width * height * 4
        self.last_time = start_time
        self.last_mtime_ns = 0
        self.last_data: bytes | None = None

    def wait_first(self, timeout: float, closed: Callable[[], bool]) -> bytes:
        data = self._read_frame(None, timeout, closed)
        self.last_data = data
        return data

    def seek(self, position: float, timeout: float, closed: Callable[[], bool]) -> bytes:
        if self.last_data is not None and abs(position - self.last_time) < 0.04:
            return self.last_data
        before = self.last_mtime_ns
        try:
            response = self.ipc.send(["seek", f"{max(0.0, position):.3f}", "absolute+exact"], timeout=2.5)
        except PlayerError as exc:
            raise _ThumbError(f"seek failed: {exc}") from exc
        if response.get("error") not in (None, "success"):
            raise _ThumbError("seek rejected")
        data = self._read_frame(before, timeout, closed)
        self.last_time = position
        self.last_data = data
        return data

    def _read_frame(self, before_mtime_ns: int | None, timeout: float, closed: Callable[[], bool]) -> bytes:
        deadline = time.monotonic() + max(0.1, timeout)
        previous: bytes | None = None
        while time.monotonic() < deadline:
            if closed():
                raise _ThumbError("closed")
            if self.process.poll() is not None or self.ipc.closed.is_set():
                raise _ThumbError("helper stopped")
            try:
                info = os.stat(self.raw_path)
            except OSError:
                time.sleep(0.012)
                continue
            fresh = before_mtime_ns is None or info.st_mtime_ns != before_mtime_ns
            if fresh and info.st_size == self.expected:
                try:
                    data = self.raw_path.read_bytes()
                except OSError:
                    data = b""
                if len(data) == self.expected:
                    if previous == data:
                        self.last_mtime_ns = info.st_mtime_ns
                        return data
                    previous = data
                    time.sleep(0.008)
                    continue
            previous = None
            time.sleep(0.01)
        raise _ThumbError("frame timeout")

    def stop(self) -> bool:
        # This is our disposable, scriptless decoder, not the user's mpv.
        # Do not send a synchronous "quit" over a potentially wedged pipe.
        # Stop/reap the Popen first; its exit also releases blocked IPC.
        stopped = False
        try:
            if self.process.poll() is None:
                self.process.terminate()
            self.process.wait(timeout=1.0)
            stopped = True
        except (OSError, subprocess.TimeoutExpired):
            try:
                self.process.kill()
                self.process.wait(timeout=0.5)
                stopped = True
            except (OSError, subprocess.TimeoutExpired):
                pass
        try:
            self.ipc.close()
        except Exception:  # noqa: BLE001
            pass
        if stopped:
            try:
                self.raw_path.unlink()
            except OSError:
                pass
        return stopped

class ThumbnailService:
    """Очередь запросов превью (последний побеждает) и один mpv-помощник."""

    def __init__(
        self,
        control_dir: str | os.PathLike[str],
        mpv_exe: str | None = None,
        on_result: Callable[[dict[str, Any]], None] | None = None,
        logger: Any = None,
        *,
        width: int = THUMB_WIDTH,
        height: int = THUMB_HEIGHT,
        helper_idle: float = HELPER_IDLE,
        worker_idle: float = WORKER_IDLE,
        start_timeout: float = START_TIMEOUT,
        seek_timeout: float = SEEK_TIMEOUT,
        fail_cooldown: float = FAIL_COOLDOWN,
        preview_limit: int = MAX_PREVIEW_FILES,
    ):
        self._dir = Path(control_dir) / "thumbs"
        self.mpv_exe = str(mpv_exe or "")
        self._on_result = on_result
        self._logger = logger
        self.width = int(width)
        self.height = int(height)
        self.helper_idle = max(0.1, float(helper_idle))
        self.worker_idle = max(0.2, float(worker_idle))
        self.start_timeout = max(0.2, float(start_timeout))
        self.seek_timeout = max(0.2, float(seek_timeout))
        self.fail_cooldown = max(0.0, float(fail_cooldown))
        self.preview_limit = max(1, int(preview_limit))
        self._tag = f"{os.getpid()}_{secrets.token_hex(3)}"
        self._cond = threading.Condition()
        self._pending: tuple[str, float, int, int] | None = None
        self._request_generation = 0
        self._closed = False
        self._reset_requested = False
        self._worker: threading.Thread | None = None
        self._last_request_at = 0.0
        self._last_activity_at = 0.0
        self._cleaned_stale = False
        # Эти поля меняет только рабочий поток (кроме ссылок для shutdown).
        self._helper: _Helper | None = None
        self._last_result: tuple[str, float, str, Path] | None = None
        self._failed_until: dict[str, float] = {}
        self._seq = 0
        self._preview_files: list[Path] = []
        # Ссылки для безопасного завершения из другого потока.
        self._active_helper: _Helper | None = None
        self._starting_process: subprocess.Popen[bytes] | None = None

    # ------------------------------------------------------------------
    # Публичный интерфейс (поток GUI)
    # ------------------------------------------------------------------

    def request(self, path: str, position: float, token: int = 0) -> None:
        path = str(path or "")
        try:
            value = float(position)
        except (TypeError, ValueError):
            return
        if not path or "://" in path or not math.isfinite(value):
            self._deliver({"token": int(token or 0), "path": path, "time": 0.0, "url": "", "ok": False})
            return
        # Never touch a local/remote drive from the QML hover slot.
        # Validation and decoding share one replaceable background request.
        value = max(0.0, value)
        now = time.monotonic()
        with self._cond:
            if self._closed:
                return
            self._request_generation += 1
            self._pending = (path, value, int(token or 0), self._request_generation)
            self._last_request_at = now
            self._last_activity_at = now
            self._start_worker_locked()
            self._cond.notify_all()

    def _start_worker_locked(self):
        if self._worker is None:
            self._worker = threading.Thread(target=self._worker_loop, name="thumb-worker", daemon=True)
            self._worker.start()

    def _is_current(self, generation):
        with self._cond:
            return not self._closed and generation == self._request_generation

    def cancel(self, reset: bool = False) -> None:
        """Снять ожидающий запрос; reset — также забыть последний кадр и помощника."""
        with self._cond:
            self._request_generation += 1
            self._pending = None
            if reset:
                self._reset_requested = True
                self._cond.notify_all()

    def shutdown(self) -> None:
        with self._cond:
            if self._closed:
                return
            self._closed = True
            self._pending = None
            worker = self._worker
            starting = self._starting_process
            self._cond.notify_all()
        # Разблокировать ожидание IPC/кадра при выходе.
        if starting is not None:
            try:
                starting.terminate()
            except Exception:  # noqa: BLE001
                pass
        if worker is not None and worker.is_alive():
            worker.join(timeout=3.0)
        # Refresh references: the starter may already have handed off to a
        # helper, or the helper may be blocked in/failed stopping.
        with self._cond:
            active = self._active_helper
            starting = self._starting_process
        processes = []
        if active is not None:
            processes.append(getattr(active, "process", None))
        if starting is not None and starting not in processes:
            processes.append(starting)
        for process in processes:
            if process is not None:
                try:
                    if process.poll() is None:
                        process.kill()
                    process.wait(timeout=0.5)
                except (OSError, subprocess.TimeoutExpired):
                    self._warn_stop()
        # Killing the owned child breaks pending pipe I/O. Avoid waiting on
        # a pipe from the GUI shutdown path itself.
        if worker is not None and worker.is_alive():
            worker.join(timeout=0.5)
        if worker is None or not worker.is_alive():
            # A failed stop never erases ownership until successful reaping.
            with self._cond:
                active = self._active_helper
                starting = self._starting_process
                process = getattr(active, "process", None)
                if process is not None and process.poll() is not None:
                    self._active_helper = None
                if starting is not None and starting.poll() is not None:
                    self._starting_process = None
                safe = self._active_helper is None and self._starting_process is None
            if safe:
                self._cleanup_own_files()

    def _warn_stop(self):
        if self._logger is not None:
            try:
                self._logger.warning("thumbnail helper did not exit; retaining its owned process handle")
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Рабочий поток
    # ------------------------------------------------------------------

    def _worker_loop(self) -> None:
        try:
            while True:
                item: tuple[str, float, int, int] | None = None
                stop_helper: _Helper | None = None
                with self._cond:
                    if self._closed:
                        break
                    if self._active_helper is not None and self._helper is None:
                        # Previous terminate/kill did not complete. Retry
                        # only that owned child, never start another decoder
                        # over a live one.
                        stop_helper = self._active_helper
                    elif self._reset_requested:
                        self._reset_requested = False
                        self._last_result = None
                        if self._helper is not None:
                            stop_helper = self._helper
                            self._helper = None
                    elif self._pending is not None:
                        item = self._pending
                        self._pending = None
                    else:
                        now = time.monotonic()
                        if self._helper is not None and now - self._last_request_at >= self.helper_idle:
                            stop_helper = self._helper
                            self._helper = None
                        elif (
                            self._helper is None
                            and self._starting_process is None
                            and now - self._last_activity_at >= self.worker_idle
                        ):
                            break
                        else:
                            self._cond.wait(0.25)
                            continue
                if stop_helper is not None:
                    if not self._stop_helper(stop_helper):
                        with self._cond:
                            self._cond.wait(0.5)
                    continue
                if item is not None:
                    self._handle_request(item)
        finally:
            # Do not let a new worker take ownership until this worker
            # has finished stopping its own helper. Requests arriving during
            # retirement are handed to exactly one successor.
            try:
                self._drop_helper()
            finally:
                with self._cond:
                    if self._worker is threading.current_thread():
                        self._worker = None
                    if not self._closed and self._pending is not None:
                        self._start_worker_locked()
                    cleanup = (self._closed and self._active_helper is None
                               and self._starting_process is None)
                # If shutdown timed out while stat or decoding was in
                # flight, remove files only once that worker has finished.
                if cleanup:
                    self._cleanup_own_files()

    def _handle_request(self, item: tuple[str, float, int, int]) -> None:
        path, position, token, generation = item
        if not self._is_current(generation):
            return
        try:
            info = os.stat(path)
            valid_file = stat.S_ISREG(info.st_mode) and info.st_size > 0
        except (OSError, ValueError):
            valid_file = False
        # A newer request, cancellation or close may have happened while
        # the network/removable drive was answering stat().
        if not self._is_current(generation):
            return
        if not valid_file:
            self._deliver_current(generation, self._failure(token, path, position))
            return
        now = time.monotonic()
        if self._failed_until.get(path, 0.0) > now:
            self._deliver_current(generation, self._failure(token, path, position))
            return
        if (
            self._last_result is not None
            and self._last_result[0] == path
            and abs(self._last_result[1] - position) <= 0.05
            and self._last_result[3].is_file()
        ):
            self._deliver_current(generation, self._success(token, path, position, self._last_result[2]))
            return
        try:
            self._ensure_dirs()
            helper = self._helper
            if helper is not None and helper.path != path:
                if not self._drop_helper():
                    self._deliver_current(generation, self._failure(token, path, position))
                    return
                helper = None
            if helper is None:
                if not self._is_current(generation):
                    return
                helper = self._open_helper(path, position)
                with self._cond:
                    self._helper = helper
                    self._active_helper = helper
                if self._closed:
                    self._drop_helper()
                    return
                data = helper.wait_first(self.start_timeout, self._is_closed)
            else:
                if not self._is_current(generation):
                    return
                data = helper.seek(position, self.seek_timeout, self._is_closed)
            if data is None or not self._is_current(generation):
                return
            url, file_path = self._save_frame(data)
            self._last_result = (path, position, url, file_path)
            self._deliver_current(generation, self._success(token, path, position, url))
        except _ThumbError as exc:
            self._failed_until[path] = time.monotonic() + self.fail_cooldown
            self._drop_helper()
            if self._logger is not None:
                try:
                    self._logger.debug("thumbnail failed (%s @ %.1fs): %s", os.path.basename(path), position, exc)
                except Exception:  # noqa: BLE001
                    pass
            self._deliver_current(generation, self._failure(token, path, position))
        except Exception as exc:  # noqa: BLE001
            self._failed_until[path] = time.monotonic() + self.fail_cooldown
            self._drop_helper()
            if self._logger is not None:
                try:
                    self._logger.debug("thumbnail error: %s", exc)
                except Exception:  # noqa: BLE001
                    pass
            self._deliver_current(generation, self._failure(token, path, position))

    def _is_closed(self) -> bool:
        return self._closed

    def _deliver_current(self, generation, result):
        if self._is_current(generation):
            self._deliver(result)

    def _stop_helper(self, helper):
        # Keep the handle visible until stop completes, so shutdown can kill
        # a stuck owned process while its worker waits. Failure also retains
        # the handle and prevents another helper from starting.
        try:
            stopped = helper.stop() is not False
        except Exception:
            stopped = False
        if stopped:
            with self._cond:
                if self._active_helper is helper:
                    self._active_helper = None
        else:
            self._warn_stop()
        return stopped

    def _drop_helper(self) -> bool:
        helper = self._helper
        self._helper = None
        return self._stop_helper(helper) if helper is not None else True

    def _open_helper(self, path: str, start: float) -> _Helper:
        exe = resolve_mpv_exe(self.mpv_exe)
        pipe = self._new_pipe_name()
        raw_path = self._dir / f"raw_{self._tag}_{secrets.token_hex(3)}.bgra"
        args = helper_args(exe, path, start, pipe, raw_path, self.width, self.height)
        creationflags = 0
        if IS_WINDOWS:
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            process = subprocess.Popen(
                args,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
            )
        except OSError as exc:
            raise _ThumbError(f"mpv helper launch failed: {exc}") from exc
        ipc = MpvIpc(pipe, name="thumb")
        helper = _Helper(process, ipc, pipe, raw_path, path, start, self.width, self.height)
        try:
            with self._cond:
                self._starting_process = process
                if self._closed:
                    raise _ThumbError("closed")
            ipc.connect(timeout=4.0)
            with self._cond:
                if self._closed:
                    raise _ThumbError("closed")
                # Publish the helper before retiring _starting_process.
                self._active_helper = helper
            return helper
        except Exception as exc:
            with self._cond:
                self._active_helper = helper
            self._stop_helper(helper)
            if isinstance(exc, _ThumbError):
                raise
            raise _ThumbError(f"mpv helper ipc failed: {exc}") from exc
        finally:
            with self._cond:
                if self._starting_process is process:
                    self._starting_process = None

    def _new_pipe_name(self) -> str:
        token = secrets.token_hex(6)
        if IS_WINDOWS:
            return rf"\\.\pipe\better-mpv-thumb-{os.getpid()}-{token}"
        return str(self._dir / f"thumb-{os.getpid()}-{token}.sock")

    # ------------------------------------------------------------------
    # Файлы и результат
    # ------------------------------------------------------------------

    def _ensure_dirs(self) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        if self._cleaned_stale:
            return
        self._cleaned_stale = True
        try:
            now = time.time()
            for pattern in ("raw_*.bgra", "preview_*.jpg"):
                for stale in self._dir.glob(pattern):
                    try:
                        if now - stale.stat().st_mtime > 3600:
                            stale.unlink()
                    except OSError:
                        pass
        except OSError:
            pass

    def _save_frame(self, data: bytes) -> tuple[str, Path]:
        if len(data) != self.width * self.height * 4:
            raise _ThumbError("bad frame size")
        image = QImage(
            data, self.width, self.height, self.width * 4, QImage.Format.Format_ARGB32,
        ).copy()
        if image.isNull():
            raise _ThumbError("bad frame")
        self._ensure_dirs()
        self._seq += 1
        target = self._dir / f"preview_{self._tag}_{self._seq}.jpg"
        try:
            saved = image.save(str(target), "JPG", JPEG_QUALITY)
        except Exception as exc:  # noqa: BLE001
            raise _ThumbError(f"jpeg save failed: {exc}") from exc
        if not saved or not target.is_file():
            raise _ThumbError("jpeg save failed")
        self._preview_files.append(target)
        while len(self._preview_files) > self.preview_limit:
            old = self._preview_files.pop(0)
            try:
                old.unlink()
            except OSError:
                pass
        return target.as_uri(), target

    def _cleanup_own_files(self) -> None:
        files = list(self._preview_files)
        try:
            if self._dir.is_dir():
                files.extend(self._dir.glob(f"preview_{self._tag}_*.jpg"))
                files.extend(self._dir.glob(f"raw_{self._tag}_*.bgra"))
        except OSError:
            pass
        for path in files:
            try:
                path.unlink()
            except OSError:
                pass

    @staticmethod
    def _success(token: int, path: str, position: float, url: str) -> dict[str, Any]:
        return {"token": int(token), "path": path, "time": float(position), "url": url, "ok": True}

    @staticmethod
    def _failure(token: int, path: str, position: float) -> dict[str, Any]:
        return {"token": int(token), "path": path, "time": float(position), "url": "", "ok": False}

    def _deliver(self, result: dict[str, Any]) -> None:
        callback = self._on_result
        if callback is None:
            return
        try:
            callback(result)
        except Exception:  # noqa: BLE001
            pass
