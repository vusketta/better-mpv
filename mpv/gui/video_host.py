"""One native mpv child surface for the lifetime of the Qt Quick window."""
import ctypes
from ctypes import wintypes

from PySide6.QtCore import QEvent, QObject, QRect, Qt, QTimer, Slot
from PySide6.QtGui import QGuiApplication, QRegion, QWindow
from PySide6.QtQuick import QQuickWindow


class VideoHost(QObject):
    def __init__(self, window: QQuickWindow):
        super().__init__(window)
        self.window = window
        self._cursor = None
        self._hide = QTimer(self)
        self._hide.setSingleShot(True)
        self._hide.setInterval(2400)
        self._hide.timeout.connect(self._hide_controls)
        window.installEventFilter(self)
        self.surface = QWindow(window)
        self.surface.setFlags(Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
        self.surface.setGeometry(0, 0, 480, 270)
        self.handle = int(self.surface.winId()) & 0xFFFFFFFF
        if not self.handle:
            raise RuntimeError("Cannot create the embedded video surface")
        # Let the Qt Quick item underneath receive mouse gestures and focus.
        enable = ctypes.windll.user32.EnableWindow
        enable.argtypes = [wintypes.HWND, wintypes.BOOL]
        enable.restype = wintypes.BOOL
        enable(self.handle, False)
        self._last = None
        self._original_topmost = None
        window.afterAnimating.connect(self.sync)

    @Slot(bool, result=bool)
    def pinMiniPlayer(self, pinned):
        # Set only the z-order of the existing native window. Changing Qt window
        # flags can recreate the HWND and invalidate mpv's long-lived child.
        if not pinned and self._original_topmost is None:
            return True
        user32 = ctypes.windll.user32
        hwnd = int(self.window.winId())
        if not hwnd or not user32.IsWindow(wintypes.HWND(hwnd)):
            return False
        getter = user32.GetWindowLongW
        getter.argtypes = [wintypes.HWND, ctypes.c_int]
        getter.restype = ctypes.c_long
        original = bool(getter(hwnd, -20) & 0x8)  # GWL_EXSTYLE, WS_EX_TOPMOST
        topmost = pinned or bool(self._original_topmost)
        setter = user32.SetWindowPos
        setter.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                           ctypes.c_int, ctypes.c_int, wintypes.UINT]
        setter.restype = wintypes.BOOL
        # HWND_TOPMOST / HWND_NOTOPMOST; SWP_NOSIZE|NOMOVE|NOACTIVATE.
        def move(on):
            return bool(setter(hwnd, wintypes.HWND(-1 if on else -2), 0, 0, 0, 0, 0x13))

        def is_topmost():
            return bool(getter(hwnd, -20) & 0x8)

        if original != topmost:
            if not move(topmost):
                return False
            if is_topmost() != topmost:
                # A Qt window containing an mpv child can receive a successful
                # no-op. Normalize its own z-order band, then retry once.
                if not move(not topmost) or not move(topmost) or is_topmost() != topmost:
                    return False
        if pinned and self._original_topmost is None:
            self._original_topmost = original
        elif not pinned:
            self._original_topmost = None
        return True

    @Slot(result=QRect)
    def miniPlayerGeometry(self):
        area = self.window.screen().availableGeometry()
        w = min(480, max(320, area.width() - 24))
        h = min(316, max(200, area.height() - 60))
        return QRect(area.right() - w - 24, area.bottom() - h - 48, w, h)

    def _hide_controls(self):
        if (self.window.property("cinema") and not self.window.property("videoOverlay")
                and not self.window.property("speedMenuOpen")):
            if QGuiApplication.mouseButtons() & Qt.LeftButton:
                self._hide.start()
                return
            self.window.setProperty("controlsShown", False)

    def eventFilter(self, source, event):
        if event.type() in (QEvent.MouseMove, QEvent.MouseButtonPress, QEvent.MouseButtonRelease):
            if source.property("cinema"):
                pos = event.position().toPoint()
                if self._cursor != pos or event.type() != QEvent.MouseMove:
                    self._cursor = pos
                    source.setProperty("controlsShown", True)
                    self._hide.start()
        return False

    def sync(self):
        # Runs on the GUI thread after layout/scroll updates. Never call mpv
        # synchronously here: its child window needs this thread to pump events.
        win = self.window
        if (win.property("cinema") and win.property("controlsShown") and not win.property("videoOverlay")
                and not win.property("speedMenuOpen")):
            if not self._hide.isActive():
                self._hide.start()
        else:
            self._hide.stop()
            if not win.property("cinema"):
                self._cursor = None
        target = win.property("videoTarget")
        if not target or not win.isVisible() or not target.isVisible():
            self.surface.hide()
            self._last = None
            return
        rect = target.mapRectToScene(target.boundingRect()).toAlignedRect()
        clip = win.property("videoClip")
        visible = rect.intersected(clip.mapRectToScene(clip.boundingRect()).toAlignedRect())
        if visible.isEmpty():
            self.surface.hide()
            self._last = None
            return
        overlay = win.property("videoOverlay")
        cutout = overlay.mapRectToScene(overlay.boundingRect()).toAlignedRect() if overlay else None
        geometry = (rect, visible, cutout, win.devicePixelRatio())
        if geometry == self._last:
            return
        self._last = geometry
        if self.surface.geometry() != rect:
            self.surface.setGeometry(rect)
        # Native children ignore Flickable clipping. Crop, never rescale, at
        # the viewport edge and underneath the fullscreen transport controls.
        region = QRegion() if visible == rect else QRegion(visible.translated(-rect.topLeft()))
        if cutout:
            region = QRegion(visible).subtracted(QRegion(cutout)).translated(-rect.topLeft())
        self.surface.setMask(region)
        self.surface.show()
