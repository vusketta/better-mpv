"""Встроенный плеер, поиск на The Pirate Bay и полнота перевода."""
from __future__ import annotations

import logging
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlparse

import i18n
import links
from bridge import ControlBridge
from player import PlayerError, PlayerManager


class PirateBayLinksTests(unittest.TestCase):
    def test_url_uses_q_and_rejects_unsafe_prefixes(self):
        self.assertEqual(links.piratebay_search_url(""), links.PIRATEBAY_SEARCH_URL)
        url = links.piratebay_search_url("  Игра\nПрестолов  ")
        query = parse_qs(urlparse(url).query)
        self.assertEqual(urlparse(url).netloc, "thepiratebay.org")
        self.assertEqual(query.get("q"), ["Игра Престолов"])
        for unsafe in ("https://evil.test/x", "ftp://evil", r"a\\b", "/absolute/path"):
            self.assertEqual(links.piratebay_search_url(unsafe), links.PIRATEBAY_SEARCH_URL)
        self.assertLessEqual(urlparse(links.piratebay_search_url("а" * 500)).query.count("q="), 1)

    def test_open_url_handles_service_failure(self):
        fake = Mock()
        fake.openUrl.return_value = False
        with patch("links.QDesktopServices", fake):
            self.assertFalse(links.open_url("https://thepiratebay.org/"))


class EmbeddedPlayerTests(unittest.TestCase):
    def setUp(self):
        self.player = PlayerManager(
            {"control_dir": tempfile.gettempdir(), "comfort": {"night_filter_label": "test"}}
        )
        self.ipc = Mock()
        self.addCleanup(self.player.shutdown)

    def test_embedded_flags_and_handle_validation(self):
        args = self.player._build_args("mpv", "isolated")
        self.assertNotIn("--wid=42", args)
        self.player.video_handle = 42
        args = self.player._build_args("mpv", "isolated")
        self.assertIn("--wid=42", args)
        self.assertIn("--fullscreen=no", args)
        self.assertIn("--osc=no", args)
        self.assertIn("--input-cursor=no", args)
        self.assertIn("--input-vo-keyboard=no", args)
        for invalid in (0, -1, 0x100000000, True, "42"):
            self.player.video_handle = invalid
            with self.assertRaises(PlayerError):
                self.player._build_args("mpv", "isolated")

    def test_embedded_state_dispatch_and_subtitles(self):
        self.player.video_handle = 42
        self.player._process = Mock()
        self.player._process.poll.return_value = 0
        ipc = Mock()
        ipc.get_properties.return_value = {
            "pid": 1, "path": None, "idle-active": True, "pause": True,
            "duration": 0, "time-pos": 0, "volume": 100, "mute": False,
            "media-title": "", "track-list": [], "playlist-count": 1, "playlist-pos": 0,
        }
        state = self.player._query_state(ipc)
        self.assertTrue(state["embedded"])
        self.player._dispatch(self.ipc, "keypress", {"key": "LEFT"})
        self.ipc.command.assert_called_with(["keypress", "LEFT"])
        self.player._dispatch(self.ipc, "subtitle", {"id": 2})
        self.ipc.command.assert_any_call(["set_property", "sid", 2])
        self.ipc.command.assert_any_call(["set_property", "sub-visibility", True])

    def test_embedded_shutdown_quits_only_embedded_child(self):
        self.player.video_handle = 42
        self.player._process = object()
        self.player._ipc = Mock()
        self.player.quit = Mock()
        self.player._detach()
        self.player.quit.assert_called_once()
        self.player.video_handle = None
        self.player.quit.reset_mock()
        self.player._process = None
        self.player._detach()
        self.player.quit.assert_not_called()


class TrackerAndLanguageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve(strict=True)
        self.app = ControlBridge(str(self.root), str(self.root), logger=logging.getLogger("test"))
        self.addCleanup(self.app.shutdown)
        self.calls = []
        patcher = patch("links.open_url", side_effect=lambda url: self.calls.append(url) or True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_piratebay_slots_preserve_rutracker(self):
        self.app.openPirateBaySearch("  Матрица  ")
        self.app.openPirateBaySearch("")
        self.app.openTrackerSearch("Матрица")
        self.assertEqual(parse_qs(urlparse(self.calls[0]).query).get("q"), ["Матрица"])
        self.assertEqual(self.calls[1], links.PIRATEBAY_SEARCH_URL)
        self.assertEqual(parse_qs(urlparse(self.calls[2]).query).get("nm"), ["Матрица"])

    def test_embedded_flag_and_keys_require_embedded_video(self):
        self.assertFalse(self.app.embeddedVideo)
        self.app._command = Mock()
        self.app.videoKey("F11")
        self.app._command.assert_not_called()
        self.app._player_raw = {
            "embedded": True, "path": "/video.mkv", "idle": False, "running": True,
        }
        self.assertTrue(self.app.embeddedVideo)
        self.app.videoKey("LEFT")
        self.app._command.assert_called_once_with("keypress", {"key": "LEFT"})

    def test_qml_translation_keys_and_format_fields(self):
        import ast
        import re
        import string
        qml = Path(__file__).resolve().parents[1] / "qml"
        for path in qml.glob("*.qml"):
            source = path.read_text(encoding="utf-8")
            for literal in re.findall(r"""(?:tr\(|translations\[)\s*('[^']*'|"[^"]*")""", source):
                key = ast.literal_eval(literal)
                if re.search("[А-Яа-яЁё]", key):
                    self.assertTrue(i18n.ENGLISH.get(key), f'{path.name}: {key!r}')
        formatter = string.Formatter()
        def fields(text):
            return sorted((name, spec) for _, name, spec, _ in formatter.parse(text) if name is not None)
        for key, translation in i18n.ENGLISH.items():
            if "{" in key or "{" in translation:
                self.assertEqual(fields(key), fields(translation), key)

    def test_english_catalog_covers_embedded_and_tracker_strings(self):
        keys = [
            "The Pirate Bay", "Назад на 10 с",
            "Аудио и субтитры", "Аудиодорожки не найдены", "Искать в интернете",
            "Настройки и действия", "Скрыть настройки",
            "Подготовка видео", "Сбросить фильтр",
        ]
        for key in keys:
            self.assertIsInstance(i18n.ENGLISH.get(key), str, key)
            self.assertTrue(i18n.ENGLISH[key], key)
        old = i18n.language()
        try:
            i18n.set_language("en")
            self.assertEqual(i18n.tr("The Pirate Bay"), "The Pirate Bay")
            self.assertEqual(i18n.tr("Аудиодорожки не найдены"), "No audio tracks found")
            i18n.set_language("ru")
            self.assertEqual(i18n.tr("Аудиодорожки не найдены"), "Аудиодорожки не найдены")
        finally:
            i18n.set_language(old)


if __name__ == "__main__":
    unittest.main()
