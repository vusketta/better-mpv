"""Native z-order contract of the mini-player, without a desktop window."""

import types
import unittest
from unittest.mock import Mock, patch

import ctypes
from PySide6.QtCore import QRect

from video_host import VideoHost


class PictureInPictureNativeTests(unittest.TestCase):
    def make_host(self):
        return types.SimpleNamespace(
            window=types.SimpleNamespace(winId=lambda: 1234),
            _original_topmost=None,
        )

    def native(self, initial=False, ignore=()):
        style = [initial]
        calls = []

        def move(hwnd, target, x, y, w, h, flags):
            self.assertEqual((hwnd, x, y, w, h, flags), (1234, 0, 0, 0, 0, 0x13))
            self.assertIn(target.value, (ctypes.c_void_p(-1).value, ctypes.c_void_p(-2).value))
            on = target.value == ctypes.c_void_p(-1).value
            calls.append(on)
            if len(calls) not in ignore:
                style[0] = on
            return True

        api = types.SimpleNamespace(IsWindow=Mock(return_value=True),
                                    GetWindowLongW=Mock(side_effect=lambda *args: 8 if style[0] else 0),
                                    SetWindowPos=Mock(side_effect=move))
        return api, style, calls

    def test_pin_rechecks_after_native_resize_and_restores_original_band(self):
        for initially_pinned in (False, True):
            with self.subTest(initially_pinned=initially_pinned):
                host = self.make_host()
                api, style, calls = self.native(initially_pinned)
                with patch.object(ctypes.windll, "user32", api):
                    self.assertTrue(VideoHost.pinMiniPlayer(host, True))
                    self.assertTrue(style[0])
                    style[0] = False  # Qt changed the native band during relayout.
                    self.assertTrue(VideoHost.pinMiniPlayer(host, True))
                    self.assertEqual(host._original_topmost, initially_pinned)
                    self.assertTrue(style[0])
                    self.assertTrue(VideoHost.pinMiniPlayer(host, False))
                    self.assertEqual(style[0], initially_pinned)
                    self.assertIsNone(host._original_topmost)

    def test_successful_noop_is_retried_and_failure_is_not_reported_as_pinned(self):
        for ignored, expected in (((1,), True), ((1, 3), False)):
            with self.subTest(ignored=ignored):
                host = self.make_host()
                api, style, calls = self.native(ignore=ignored)
                with patch.object(ctypes.windll, "user32", api):
                    self.assertEqual(VideoHost.pinMiniPlayer(host, True), expected)
                    self.assertEqual(calls, [True, False, True])
                    self.assertEqual(style[0], expected)
                    self.assertIs(host._original_topmost, False if expected else None)

    def test_failed_pin_is_not_recorded(self):
        host = self.make_host()
        user32 = types.SimpleNamespace(
            IsWindow=Mock(return_value=True),
            GetWindowLongW=Mock(return_value=0),
            SetWindowPos=Mock(return_value=False),
        )
        with patch.object(ctypes.windll, "user32", user32):
            self.assertFalse(VideoHost.pinMiniPlayer(host, True))
            self.assertIsNone(host._original_topmost)
            self.assertTrue(VideoHost.pinMiniPlayer(host, False))
        user32.SetWindowPos.assert_called_once()

    def test_geometry_uses_current_monitor_including_negative_origin(self):
        screen = types.SimpleNamespace(availableGeometry=lambda: QRect(-1920, 0, 1920, 1040))
        host = types.SimpleNamespace(window=types.SimpleNamespace(screen=lambda: screen))
        rect = VideoHost.miniPlayerGeometry(host)
        self.assertEqual(rect.width(), 480)
        self.assertEqual(rect.height(), 316)
        self.assertTrue(screen.availableGeometry().contains(rect))
        self.assertLess(rect.right(), 0)
