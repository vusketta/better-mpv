#!/usr/bin/env python3
"""Нативный центр управления better-mpv: PySide6 + Qt Quick (QML).

Запускается по F9 из mpv (через pythonw из .venv проекта) или вручную:
    .venv\\Scripts\\pythonw.exe mpv\\gui\\main.py
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

# До создания QGuiApplication: единый лёгкий стиль Controls (всё оформление — наше).
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

# QML-плагины Qt Quick ищут зависимые DLL (Qt6Quick.dll и др.) через PATH.
# PySide6 добавляет свои каталоги в DLL search path, но для плагинов этого мало,
# поэтому явно добавляем каталог PySide6 в PATH и add_dll_directory.
import PySide6 as _PySide6  # noqa: E402

_PYSIDE_DIR = Path(_PySide6.__file__).resolve().parent
os.environ["PATH"] = str(_PYSIDE_DIR) + os.pathsep + os.environ.get("PATH", "")
try:
    os.add_dll_directory(str(_PYSIDE_DIR))
except (AttributeError, OSError):
    pass

from PySide6.QtCore import QDir, QLockFile, QLibraryInfo, QLocale, QTimer, QTranslator, QUrl, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QIcon  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon  # noqa: E402
from PySide6.QtNetwork import QLocalServer, QLocalSocket  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402
from PySide6.QtQuick import QQuickWindow  # noqa: E402
from PySide6.QtQuickControls2 import QQuickStyle  # noqa: E402

import i18n
from i18n import tr
from config import default_config_dir, default_state_dir
from bridge import ControlBridge  # noqa: E402
from backup import BackupRecoveryError  # noqa: E402
from player import EXTERNAL_IPC_PIPE  # noqa: E402

SERVER_NAME = "better_mpv_control_center_native_v1"
QML_DIR = HERE / "qml"
ASSETS_DIR = HERE / "assets"
ICON_PATH = ASSETS_DIR / "better-mpv.ico"
APP_NAME = "BetterMPV"
APP_DISPLAY_NAME = "BetterMPV — Центр управления"
APP_USER_MODEL_ID = "BetterMPV.Center"


def _set_windows_app_user_model_id() -> None:
    """Отдельная группа на панели задач и собственное имя/иконка для окна."""
    if os.name != "nt":
        return
    try:
        shell32 = ctypes.windll.shell32
        shell32.SetCurrentProcessExplicitAppUserModelID.argtypes = [ctypes.c_wchar_p]
        shell32.SetCurrentProcessExplicitAppUserModelID.restype = ctypes.c_long
        shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:  # noqa: BLE001
        pass


def load_window_icon() -> QIcon:
    """Иконка приложения из assets (многоразмерный .ico, резервно PNG)."""
    if ICON_PATH.is_file():
        icon = QIcon(str(ICON_PATH))
        if not icon.isNull():
            return icon
    fallback = QIcon()
    for size in (256, 128, 64, 48, 32, 24, 16):
        path = ASSETS_DIR / f"better-mpv-{size}.png"
        if path.is_file():
            fallback.addFile(str(path))
    if not fallback.isNull():
        return fallback
    preview = ASSETS_DIR / "better-mpv.png"
    return QIcon(str(preview)) if preview.is_file() else QIcon()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=tr("BetterMPV — центр управления"))
    parser.add_argument("--config-dir", default=None, help="папка конфигурации mpv (по умолчанию %%APPDATA%%\\mpv)")
    parser.add_argument("--state-dir", default=None, help="папка состояния mpv (по умолчанию %%LOCALAPPDATA%%\\mpv)")
    parser.add_argument("--mpv-exe", default=None, help="путь к mpv.exe")
    parser.add_argument("--mpv-arg", action="append", default=[], help="дополнительный аргумент запуска mpv (можно несколько)")
    parser.add_argument("--external-pipe", default=None, metavar="PIPE",
                        help=tr("Внешний IPC mpv для отдельного профиля (необязательно)"))
    return parser.parse_args(argv)


def _profile_path(value) -> str:
    return os.path.normcase(str(Path(value).expanduser().resolve()))


def profile_launch_context(args: argparse.Namespace) -> tuple[str, str | None, bool]:
    # One center per state database; custom profiles never probe the default player.
    default_state = _profile_path(default_state_dir())
    default_config = _profile_path(default_config_dir())
    state = _profile_path(args.state_dir or default_state)
    config = _profile_path(args.config_dir or default_config)
    digest = hashlib.sha256(state.encode("utf-8", errors="surrogatepass")).hexdigest()[:24]
    name = f"{SERVER_NAME}-{digest}"
    # The canonical name depends only on the actual state path, even if a
    # caller changed LOCALAPPDATA to make that path the process's default.
    # The ordinary F9/desktop launcher additionally retains the old alias.
    # An explicitly supplied alternate profile may attach only to a pipe the
    # caller explicitly chose, or its own saved/owned instance.
    external = args.external_pipe
    if external is None and state == default_state and config == default_config:
        external = EXTERNAL_IPC_PIPE
    return name, external or None, state == default_state


def activate_existing(name: str | None = None) -> bool:
    socket = QLocalSocket()
    socket.connectToServer(name or SERVER_NAME)
    if not socket.waitForConnected(350):
        return False
    try:
        socket.write(b"activate\n")
        socket.flush()
        socket.waitForBytesWritten(350)
    except Exception:  # noqa: BLE001
        pass
    socket.disconnectFromServer()
    return True


def activate_existing_for(timeout_s: float = 3.0, name: str | None = None) -> bool:
    """Несколько попыток активации: главный экземпляр мог ещё не успеть
    поднять QLocalServer, пока сам запускается."""
    deadline = time.monotonic() + max(0.0, timeout_s)
    while True:
        if activate_existing(name):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.08)


class InstanceGuard:
    """Право открыть окно центра есть только у одного процесса.

    На Windows используется именованный мьютекс ядра: он живёт всё время
    работы окна и автоматически освобождается при завершении процесса (даже
    аварийном), поэтому зависших lock-файлов не возникает. На остальных ОС —
    QLockFile, удерживаемый до конца работы приложения.
    """

    ERROR_ALREADY_EXISTS = 183

    def __init__(self, name: str):
        self.name = name
        self.primary = False
        self._handle = None
        self._kernel32 = None
        self._lock: QLockFile | None = None

    def acquire(self) -> bool:
        if os.name == "nt":
            try:
                kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
                kernel32.CreateMutexW.restype = ctypes.c_void_p
                ctypes.set_last_error(0)
                handle = kernel32.CreateMutexW(None, False, "Local\\better_mpv_center_" + self.name)
                err = ctypes.get_last_error()
                if handle:
                    self._kernel32 = kernel32
                    self._handle = handle
                    self.primary = err != self.ERROR_ALREADY_EXISTS
                    return self.primary
            except Exception:  # noqa: BLE001
                pass
        self._lock = QLockFile(QDir.temp().filePath(self.name + ".lock"))
        self.primary = bool(self._lock.tryLock(0))
        return self.primary

    def release(self) -> None:
        if self._handle is not None:
            try:
                self._kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
                self._kernel32.CloseHandle.restype = ctypes.c_bool
                self._kernel32.CloseHandle(self._handle)
            except Exception:  # noqa: BLE001
                pass
            self._handle = None
        if self._lock is not None:
            try:
                if self._lock.isLocked():
                    self._lock.unlock()
            except Exception:  # noqa: BLE001
                pass
            self._lock = None
        self.primary = False


def _run_center(app: QGuiApplication, args: argparse.Namespace, local_servers: list[QLocalServer],
                external_pipe: str | None) -> int:
    if os.path.isdir(QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        translator = QTranslator(app)
        if translator.load("qtbase_ru", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
            app.installTranslator(translator)

    try:
        bridge = ControlBridge(
            config_dir=args.config_dir,
            state_dir=args.state_dir,
            mpv_exe=args.mpv_exe,
            extra_args=args.mpv_arg,
            external_pipe=external_pipe,
        )
    except BackupRecoveryError:
        QMessageBox.critical(None, APP_NAME, tr(
            "Незавершённое восстановление. Закройте все экземпляры mpv и запустите BetterMPV снова. "
            "Если ошибка повторится, исходные файлы сохранены в control_center/backups/restore-*."
        ))
        return 1
    bridge.enable_async_commands()
    bridge.enable_async_scans()

    def backup_recovery_required(committed):
        detail = tr("Данные из копии применены, но для безопасного завершения требуется перезапуск.") if committed else tr(
            "Незавершённое восстановление. Исходные файлы сохранены в control_center/backups/restore-*.")
        QMessageBox.critical(None, APP_NAME, detail + "\n" + tr(
            "Закройте все экземпляры mpv и запустите BetterMPV снова."))
        app.quit()

    bridge.backupRecoveryRequired.connect(backup_recovery_required)
    bridge.logger.info("native control center starting (config=%s, state=%s)",
                       bridge.settings["config_dir"], bridge.settings["state_dir"])

    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("app", bridge)

    def on_warnings(warnings) -> None:
        for warning in warnings or []:
            try:
                bridge.logger.warning("QML: %s", warning.toString())
            except Exception:  # noqa: BLE001
                pass

    try:
        engine.warnings.connect(on_warnings)
    except Exception:  # noqa: BLE001
        pass

    main_qml = QML_DIR / "Main.qml"
    engine.load(QUrl.fromLocalFile(str(main_qml)))
    roots = engine.rootObjects()
    if not roots:
        bridge.logger.error("failed to load %s", main_qml)
        bridge.shutdown()
        return 1
    window = roots[0]
    if isinstance(window, QQuickWindow):
        try:
            def update_app_name() -> None:
                QLocale.setDefault(QLocale(bridge.languageId))
                app.setApplicationDisplayName(tr(APP_DISPLAY_NAME))

            bridge.languageChanged.connect(update_app_name)
            update_app_name()
            icon = load_window_icon()
            if not icon.isNull():
                window.setIcon(icon)
        except Exception:  # noqa: BLE001
            pass
        bridge.logger.info("QML window created: %sx%s", window.width(), window.height())
        if sys.platform == "win32" and app.platformName() == "windows":
            try:
                from video_host import VideoHost

                video = VideoHost(window)
                window.setProperty("miniController", video)
                bridge.player_manager.video_handle = video.handle
            except Exception:  # noqa: BLE001
                bridge.logger.exception("embedded video surface unavailable")
    # Keep the tray icon only while a notification channel is enabled.
    tray = QSystemTrayIcon(app.windowIcon(), bridge)
    tray.setToolTip(APP_NAME)

    def sync_tray() -> None:
        tray.setVisible(bool(bridge.alerts.enabled()) and app.platformName() == "windows"
                        and tray.isSystemTrayAvailable() and tray.supportsMessages())

    def send_notification(title, body):
        sync_tray()
        if tray.isVisible():
            tray.showMessage(title, body, QSystemTrayIcon.MessageIcon.Information)
        else:
            bridge.toast.emit(tr("Уведомления Windows недоступны") + " · " + body, "info")

    def activate_window():
        if isinstance(window, QQuickWindow):
            if window.visibility() == QQuickWindow.Visibility.Minimized:
                window.showNormal()
            window.raise_()
            window.requestActivate()

    tray.messageClicked.connect(activate_window)
    tray.activated.connect(lambda reason: activate_window() if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
    bridge.alerts.message.connect(send_notification)
    bridge.optionsChanged.connect(sync_tray)
    app.aboutToQuit.connect(tray.hide)
    sync_tray()
    bridge.initialize()

    # Локальный сервер для повторного F9: поднимает уже открытое окно.
    def on_new_connection(local_server: QLocalServer) -> None:
        while local_server.hasPendingConnections():
            conn = local_server.nextPendingConnection()
            # Для активации достаточно самого соединения.
            conn.disconnectFromServer()
            conn.deleteLater()
        try:
            activate_window()
        except Exception:  # noqa: BLE001
            pass
        QTimer.singleShot(1700, bridge.clearMpvOsd)

    for local_server in local_servers:
        local_server.newConnection.connect(lambda server=local_server: on_new_connection(server))
        if local_server.hasPendingConnections():
            QTimer.singleShot(0, lambda server=local_server: on_new_connection(server))
    # Первый запуск тоже мог быть из mpv со старым open_gui.lua (долгое OSD).
    QTimer.singleShot(1700, bridge.clearMpvOsd)

    started = time.time()

    def on_about_to_quit() -> None:
        try:
            bridge.logger.info("native control center stopped (uptime %.1fs)", time.time() - started)
            bridge.shutdown()
        except Exception:  # noqa: BLE001
            pass

    app.aboutToQuit.connect(on_about_to_quit)
    return int(app.exec())


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.config_dir:
        args.config_dir = str(Path(args.config_dir).expanduser().resolve())
    if args.state_dir:
        args.state_dir = str(Path(args.state_dir).expanduser().resolve())
    i18n.set_language(i18n.read_preference(Path(args.state_dir or default_state_dir()) / "control_center"))
    server_name, external_pipe, legacy_alias = profile_launch_context(args)
    _set_windows_app_user_model_id()
    # Все элементы управления стилизуются вручную, поэтому нужен стиль Basic,
    # а не нативный Windows-стиль (он запрещает кастомизацию background/handle).
    QQuickStyle.setStyle("Basic")
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    try:
        QLocale.setDefault(QLocale(i18n.language()))
    except Exception:  # noqa: BLE001
        pass

    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    app.setApplicationDisplayName(tr(APP_DISPLAY_NAME))
    try:
        app.setDesktopFileName(APP_NAME)
    except Exception:  # noqa: BLE001
        pass
    icon = load_window_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)

    # Право открыть окно есть только у одного процесса. Вторичные запуски
    # (сколько бы раз ни нажали F9) никогда не создают окно: они только
    # активируют уже работающий центр.
    guard = InstanceGuard(server_name)
    if not guard.acquire():
        guard.release()
        activate_existing_for(3.0, server_name)
        return 0

    legacy_guard = None
    local_servers = []
    try:
        # Older BetterMPV versions used the unscoped guard for the normal
        # profile. Hold that guard too, so old F9/desktop launches remain
        # compatible while the normal profile changes to a canonical lock.
        if legacy_alias:
            legacy_guard = InstanceGuard(SERVER_NAME)
            if not legacy_guard.acquire():
                activate_existing_for(3.0, SERVER_NAME)
                return 0
        names = (server_name, SERVER_NAME) if legacy_alias else (server_name,)
        for name in names:
            local_server = QLocalServer(app)
            local_servers.append(local_server)
            # The corresponding guard is held, so only this process may
            # remove a stale local server of the same name.
            QLocalServer.removeServer(name)
            if not local_server.listen(name):
                sys.stderr.write(f"cannot listen on local server {name}: {local_server.errorString()}\n")
                return 1
        return _run_center(app, args, local_servers, external_pipe)
    finally:
        for local_server in local_servers:
            try:
                local_server.close()
            except Exception:  # noqa: BLE001
                pass
        if legacy_guard is not None:
            legacy_guard.release()
        guard.release()


if __name__ == "__main__":
    sys.exit(main())
