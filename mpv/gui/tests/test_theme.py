"""Checks for the selectable colour themes ("Тема" in Settings)."""
import logging
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path

from theme import DEFAULT_THEME, THEMES, ThemeBackend, _mix

HERE = Path(__file__).resolve().parent
QML = HERE.parent / "qml"


def luminance(color: str) -> float:
    color = color.lstrip("#")
    channels = [int(color[index:index + 2], 16) / 255 for index in (0, 2, 4)]

    def linear(value: float) -> float:
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4

    red, green, blue = (linear(value) for value in channels)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(first: str, second: str) -> float:
    a, b = luminance(first), luminance(second)
    high, low = max(a, b), min(a, b)
    return (high + 0.05) / (low + 0.05)


def colour_keys() -> set[str]:
    """Include the window's cached palette as well as direct backend reads."""
    pattern = re.compile(r"(?:app\.theme\.colors|win\.themeColors)\.([A-Za-z_][A-Za-z0-9_]*)")
    keys: set[str] = set()
    for path in QML.rglob("*.qml"):
        keys.update(pattern.findall(path.read_text(encoding="utf-8")))
    return keys


class ThemeCatalogTests(unittest.TestCase):
    def test_builtin_themes_are_complete(self):
        self.assertEqual(DEFAULT_THEME, "amber")
        self.assertGreaterEqual(len(THEMES), 8)
        for expected in ("amber", "cinema", "graphite", "midnight", "opencode", "vscode", "discord",
                         "intellij", "tokyonight", "catppuccin", "dracula", "nord", "onedark"):
            self.assertIn(expected, THEMES)
        required = {
            "bg", "side", "panel", "panelAlt", "raised", "raisedHover", "line", "ink", "ink2",
            "muted", "accent", "accentHover", "accentInk", "green", "danger", "gold",
            "hover", "faint", "tagBg", "track", "selected", "selectedBorder", "info",
            "overlay", "tint", "accentBorder", "greenTint", "greenBorder", "dangerTint",
            "dangerBorder", "goldTint", "goldBorder", "infoTint", "infoBorder", "tintSoft",
            "transparent",
        }
        names = set()
        for theme_id, entry in THEMES.items():
            self.assertTrue(entry["name"] and entry["description"], theme_id)
            self.assertNotIn(entry["name"], names, theme_id)
            names.add(entry["name"])
            colors = entry["colors"]
            self.assertTrue(required <= set(colors), f"{theme_id}: {required - set(colors)}")
            for key, value in colors.items():
                self.assertRegex(value, r"^#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$", f"{theme_id}.{key}")
            self.assertEqual(len(entry["chart"]), 7, theme_id)
            sky = entry["sky"]
            self.assertEqual(len(sky["stops"]), 7, theme_id)
            self.assertEqual(len(sky["hills"]), 4, theme_id)
            self.assertEqual(sky["stops"][0], colors["bg"], theme_id)
            self.assertEqual(sky["window"], colors["gold"], theme_id)

    def test_qml_colour_tokens_exist_in_every_theme(self):
        used = colour_keys()
        self.assertGreater(len(used), 25)
        for theme_id, entry in THEMES.items():
            missing = used - set(entry["colors"])
            self.assertFalse(missing, f"{theme_id}: {sorted(missing)}")
        self.assertIn("gold", used)
        self.assertIn("selected", used)

    def test_contrast_passes_in_every_theme(self):
        # All body/accent text pairs used in the UI keep WCAG AA contrast (>= 4.5).
        pairs = [
            ("ink", "bg", 7.0), ("ink2", "panel", 6.5), ("ink", "selected", 4.5),
            ("muted", "panel", 4.5), ("muted", "panelAlt", 4.5), ("muted", "raised", 4.5),
            ("accent", "bg", 4.5), ("accent", "panel", 4.5), ("accent", "selected", 4.5),
            ("accentInk", "accent", 4.5), ("accentInk", "accentHover", 4.5),
            ("green", "bg", 4.5), ("danger", "bg", 4.5), ("gold", "tagBg", 4.5),
            ("danger", "panel", 4.5), ("danger", "panelAlt", 4.5),
            ("green", "panel", 4.5), ("green", "panelAlt", 4.5),
            ("gold", "panel", 4.5), ("gold", "panelAlt", 4.5),
            ("info", "panel", 4.5),
        ]
        for theme_id, entry in THEMES.items():
            colors = entry["colors"]
            # Sidebar active item: accent text over 15% accent tint on the sidebar.
            hover_tint = _mix(colors["side"], colors["accent"], 0.15)
            checks = [(fg, bg, minimum, colors[fg], colors[bg]) for fg, bg, minimum in pairs]
            checks.append(("accent", "tintSide", 4.5, colors["accent"], hover_tint))
            for fg, bg, minimum, first, second in checks:
                ratio = contrast(first, second)
                self.assertGreaterEqual(round(ratio, 2), minimum, f"{theme_id}: {fg} on {bg} = {ratio:.2f}")

    def test_graphite_is_the_previous_graphite_palette(self):
        palette = THEMES["graphite"]["colors"]
        expected = {
            "bg": "#16171b", "side": "#1b1c21", "panel": "#212329", "panelAlt": "#1a1b20",
            "raised": "#2a2d36", "raisedHover": "#363a46", "ink": "#f2f3f5",
            "ink2": "#d7dae2", "muted": "#9aa2b1", "accent": "#7b8cff",
            "accentHover": "#98a7ff", "accentInk": "#0f1117", "green": "#4fd18b",
            "danger": "#ff6b76", "gold": "#f0b232", "selected": "#252c48",
            "selectedBorder": "#8b9bff", "tagBg": "#191b20", "track": "#343846",
        }
        for key, value in expected.items():
            self.assertEqual(palette[key], value, key)

    def test_qml_uses_theme_tokens_instead_of_old_literals(self):
        for path in sorted(QML.rglob("*.qml")):
            text = path.read_text(encoding="utf-8")
            lowered = text.lower()
            for literal in ("#f216171b", "#e016171b", "#b316171b", "#8c0b0c0f", "#990c0d11", "#303957"):
                self.assertNotIn(literal, lowered, f"{path.name}: leftover {literal}")
        storage = (QML / "StoragePage.qml").read_text(encoding="utf-8")
        self.assertIn("app.theme.chartInks", storage)
        self.assertNotIn("'#7b8cff'", storage)
        stats = (QML / "StatsPage.qml").read_text(encoding="utf-8")
        self.assertNotIn("#5865f2", stats.lower())
        night = (QML / "NightSky.qml").read_text(encoding="utf-8")
        self.assertIn("app.theme.sky", night)
        self.assertNotIn("#324b80", night.lower())
        subtitles = (QML / "Subtitles.qml").read_text(encoding="utf-8")
        # Реальные цвета субтитров остаются неизменными.
        self.assertIn("'#FFF1AD'", subtitles)


class ThemeBackendTests(unittest.TestCase):
    def test_set_theme_emits_changes_and_falls_back(self):
        backend = ThemeBackend("discord")
        self.assertEqual(backend.themeId, "discord")
        self.assertEqual(backend.themeName, "Discord")
        self.assertEqual(backend.colors["bg"], THEMES["discord"]["colors"]["bg"])
        seen = []
        backend.changed.connect(lambda: seen.append(backend.themeId))
        self.assertFalse(backend.setTheme("discord"))
        self.assertTrue(backend.setTheme("opencode"))
        self.assertEqual(seen, ["opencode"])
        self.assertEqual(backend.sky["stops"][0], THEMES["opencode"]["colors"]["bg"])
        self.assertFalse(backend.setTheme("missing"))
        self.assertFalse(backend.setTheme(""))
        self.assertEqual(backend.themeId, "opencode")
        fallback = ThemeBackend("unknown-id")
        self.assertEqual(fallback.themeId, DEFAULT_THEME)
        self.assertEqual(ThemeBackend(None).themeId, DEFAULT_THEME)
        listing = backend.themes
        self.assertEqual([row["id"] for row in listing], list(THEMES))
        for row in listing:
            for key in ("name", "description", "bg", "side", "panel", "raised", "accent", "ink", "muted", "green", "gold"):
                self.assertTrue(row[key], f"{row['id']}.{key}")
        self.assertEqual(backend.chartInks, THEMES["opencode"]["chart"])

    def test_theme_choice_persists_in_journal(self):
        from bridge import ControlBridge

        with tempfile.TemporaryDirectory() as tmp:
            bridge = ControlBridge(tmp, tmp, logger=logging.getLogger("test-theme"))
            self.assertEqual(bridge.theme.themeId, DEFAULT_THEME)
            self.assertTrue(bridge.setTheme("nord"))
            self.assertEqual(bridge.theme.themeId, "nord")
            self.assertFalse(bridge.setTheme("nord"))
            self.assertFalse(bridge.setTheme("missing"))
            bridge.shutdown()

            again = ControlBridge(tmp, tmp, logger=logging.getLogger("test-theme"))
            self.assertEqual(again.theme.themeId, "nord")
            self.assertEqual(again.theme.colors["bg"], THEMES["nord"]["colors"]["bg"])
            # Повреждённое значение в журнале не ломает запуск.
            again.journal.save("theme", {"broken": True})
            again.shutdown()
            repaired = ControlBridge(tmp, tmp, logger=logging.getLogger("test-theme"))
            self.assertEqual(repaired.theme.themeId, DEFAULT_THEME)
            repaired.shutdown()
            db = sqlite3.connect(Path(tmp) / "control_center" / "viewing.sqlite3")
            try:
                rows = dict(db.execute("SELECT name, value FROM options").fetchall())
            finally:
                db.close()
            self.assertIn("theme", rows)


if __name__ == "__main__":
    unittest.main()
