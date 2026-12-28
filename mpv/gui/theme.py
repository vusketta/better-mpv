"""Цветовые темы нативного центра управления.

Палитры вдохновлены OpenCode, Discord, IntelliJ IDEA и VSCode; выбор темы
применяется сразу и сохраняется в SQLite-журнале (viewing.sqlite3).
"""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import Property, QObject, Signal, Slot

DEFAULT_THEME = "amber"


def _rgb(value: str) -> tuple[int, int, int]:
    text = str(value).lstrip("#")
    if len(text) == 8:
        text = text[2:]
    return int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)


def _hex(red: int, green: int, blue: int) -> str:
    return f"#{max(0, min(255, red)):02x}{max(0, min(255, green)):02x}{max(0, min(255, blue)):02x}"


def _mix(first: str, second: str, amount: float) -> str:
    r1, g1, b1 = _rgb(first)
    r2, g2, b2 = _rgb(second)
    t = max(0.0, min(1.0, float(amount)))
    return _hex(round(r1 + (r2 - r1) * t), round(g1 + (g2 - g1) * t), round(b1 + (b2 - b1) * t))


def _rgba(color: str, alpha: int) -> str:
    red, green, blue = _rgb(color)
    return f"#{max(0, min(255, int(alpha))):02x}{red:02x}{green:02x}{blue:02x}"


def _make_sky(colors: dict[str, str]) -> dict[str, Any]:
    """Ночной пейзаж NightSky, выведенный из палитры темы."""
    bg = colors["bg"]
    accent = colors["accent"]
    ink = colors["ink"]
    gold = colors["gold"]
    panel = colors["panel"]
    upper = _mix(bg, accent, 0.14)
    mid = _mix(bg, accent, 0.45)
    horizon = _mix(accent, ink, 0.50)
    twilight = _mix(bg, accent, 0.35)
    lower = _mix(bg, accent, 0.11)
    forest = _mix(bg, "#000000", 0.40)
    return {
        "stops": [bg, upper, mid, horizon, twilight, lower, bg],
        "glow": _mix(accent, ink, 0.72),
        "glowMid": _rgba(_mix(accent, ink, 0.30), 0x80),
        "glowOut": _rgba(accent, 0x00),
        "cloud": _rgba(_mix(accent, ink, 0.5), 0x55),
        "streak": _rgba(_mix(ink, accent, 0.25), 0x90),
        "moonTop": _mix("#ffffff", accent, 0.14),
        "moonBottom": _mix(ink, accent, 0.35),
        "hills": [
            _mix(bg, accent, 0.58),
            _mix(bg, accent, 0.44),
            _mix(bg, accent, 0.30),
            _mix(bg, panel, 0.60),
        ],
        "reflectLight": _mix(accent, ink, 0.45),
        "reflectDark": _mix(bg, accent, 0.16),
        "path": _mix(accent, ink, 0.72),
        "forest": forest,
        "window": gold,
        "windowGlow": _rgba(gold, 0x80),
        "vignette": bg,
        "vignetteSoft": _rgba(bg, 0x77),
        "vignetteClear": _rgba(bg, 0x00),
        "vignetteStrong": _rgba(bg, 0xf5),
    }


def _palette(
    *,
    bg: str,
    side: str,
    panel: str,
    panel_alt: str,
    raised: str,
    raised_hover: str,
    ink: str,
    ink2: str,
    muted: str,
    accent: str,
    accent_hover: str,
    accent_ink: str,
    green: str,
    danger: str,
    gold: str,
    selected: str,
    selected_border: str,
    tag_bg: str,
    track: str,
    hover: str,
    info: str | None = None,
    faint: str | None = None,
    overlay: str | None = None,
    line: str | None = None,
    chart: list[str] | None = None,
) -> dict[str, Any]:
    colors: dict[str, str] = {
        "bg": bg, "side": side, "panel": panel, "panelAlt": panel_alt,
        "raised": raised, "raisedHover": raised_hover, "ink": ink, "ink2": ink2,
        "muted": muted, "accent": accent, "accentHover": accent_hover,
        "accentInk": accent_ink, "green": green, "danger": danger, "gold": gold,
        "hover": hover, "faint": faint or muted, "tagBg": tag_bg, "track": track,
        "selected": selected, "selectedBorder": selected_border,
        "info": info or accent, "line": line or _mix(raised, ink, 0.16),
        "overlay": overlay or _rgba(_mix(bg, "#000000", 0.5), 0x99),
    }
    colors.update({
        "tint": _rgba(accent, 0x26),
        "accentBorder": _rgba(accent, 0x77),
        "greenTint": _rgba(green, 0x26),
        "greenBorder": _rgba(green, 0x77),
        "dangerTint": _rgba(danger, 0x26),
        "dangerBorder": _rgba(danger, 0x77),
        "goldTint": _rgba(gold, 0x26),
        "goldBorder": _rgba(gold, 0x77),
        "infoTint": _rgba(info or accent, 0x26),
        "infoBorder": _rgba(info or accent, 0x77),
        "tintSoft": _rgba(accent, 0x14),
        "transparent": "#00000000",
    })
    return {
        "colors": colors,
        "chart": list(chart or [
            accent, green, gold, info or accent, _mix(accent, "#ffffff", 0.35),
            danger, muted,
        ]),
        "sky": _make_sky(colors),
    }


def _theme(name: str, description: str, palette: dict[str, Any]) -> dict[str, Any]:
    return {"name": name, "description": description, **palette}


THEMES: dict[str, dict[str, Any]] = {
    "amber": _theme(
        "Amber",
        "Тёплый графит с янтарным акцентом",
        _palette(
            bg="#100f13", side="#100f13", panel="#1d1b21", panel_alt="#18171c",
            raised="#2c2931", raised_hover="#403b45", ink="#f8f6fa", ink2="#dedbe2",
            muted="#bdb9c4", accent="#ffc078", accent_hover="#ffd6a8", accent_ink="#19140f",
            green="#7ddcaa", danger="#ff928c", gold="#ffd184", selected="#392d24",
            selected_border="#ffc078", tag_bg="#242128", track="#49444f",
            hover="#312d35", info="#9dccff", faint="#aaa4b2", line="#353339",
            overlay="#ad08070a",
            chart=["#ffc078", "#c4acff", "#9dccff", "#7ddcaa", "#ff928c", "#e7a7cd", "#bdb9c4"],
        ),
    ),
    "cinema": _theme(
        "Киноафиша",
        "Тёплая бумага, синяя типографская краска и крупный Oswald в духе киноплаката",
        _palette(
            bg="#f9f6ef", side="#f9f6ef", panel="#fffcf6", panel_alt="#f0ede5",
            raised="#e4dfd5", raised_hover="#d1ccc1", ink="#1d1b19", ink2="#45433e",
            muted="#625e58", accent="#3745a4", accent_hover="#253281", accent_ink="#ffffff",
            green="#226749", danger="#a93622", gold="#8a5a00", selected="#e4e6f5",
            selected_border="#3745a4", tag_bg="#eeebe3", track="#d7d3ca",
            hover="#e5e6f4", info="#3745a4", faint="#625e58", line="#c9c4bb",
            overlay="#801a1917",
            chart=["#3745a4", "#2f7d6a", "#c25a3e", "#7a88d6", "#a25b87", "#a8740f", "#68645e"],
        ),
    ),
    "graphite": _theme(
        "Графит",
        "Нейтральные поверхности и индиго-акцент в духе VSCode, Discord и IntelliJ",
        _palette(
            bg="#16171b", side="#1b1c21", panel="#212329", panel_alt="#1a1b20",
            raised="#2a2d36", raised_hover="#363a46", ink="#f2f3f5", ink2="#d7dae2",
            muted="#9aa2b1", accent="#7b8cff", accent_hover="#98a7ff", accent_ink="#0f1117",
            green="#4fd18b", danger="#ff6b76", gold="#f0b232", selected="#252c48",
            selected_border="#8b9bff", tag_bg="#191b20", track="#343846",
            hover="#2e313b", info="#6cb6ff", faint="#7f8796",
        ),
    ),
    "discord": _theme(
        "Discord",
        "Тёмно-серые панели и яркий blurple-акцент",
        _palette(
            bg="#313338", side="#2b2d31", panel="#383a40", panel_alt="#2b2d31",
            raised="#404249", raised_hover="#4e5058", ink="#f2f3f5", ink2="#dbdee1",
            muted="#b5bac1", accent="#a3acff", accent_hover="#bcc3ff", accent_ink="#101120",
            green="#4ade80", danger="#ff8585", gold="#f0b232", selected="#2c3354",
            selected_border="#a3acff", tag_bg="#2b2d31", track="#4e5058",
            hover="#3f4147", info="#6cb6ff", faint="#949ba4",
            overlay="#990c0d10",
        ),
    ),
    "opencode": _theme(
        "OpenCode",
        "Почти чёрный графит с тёплым оранжевым акцентом",
        _palette(
            bg="#0f0f10", side="#141416", panel="#1b1b1e", panel_alt="#121214",
            raised="#27272b", raised_hover="#34343a", ink="#f5f5f4", ink2="#d6d6d2",
            muted="#a6a6a0", accent="#ff8a3d", accent_hover="#ffa261", accent_ink="#1a0e05",
            green="#86d98a", danger="#ff6b6b", gold="#ffd166", selected="#3b2a1d",
            selected_border="#ff9a55", tag_bg="#121214", track="#34343a",
            hover="#2a2a2f", info="#6cb6ff", faint="#7d7d76",
        ),
    ),
    "vscode": _theme(
        "VSCode Dark+",
        "Нейтрально-серые панели и синий акцент редактора",
        _palette(
            bg="#1e1e1e", side="#252526", panel="#2d2d30", panel_alt="#1b1b1c",
            raised="#3a3a3d", raised_hover="#4a4a4f", ink="#e7e7e7", ink2="#cccccc",
            muted="#aaaaaa", accent="#4daafc", accent_hover="#6cb6ff", accent_ink="#07121e",
            green="#89d185", danger="#f57474", gold="#d7ba7d", selected="#1f3d5c",
            selected_border="#4daafc", tag_bg="#252526", track="#3a3a3d",
            hover="#2f2f33", info="#4daafc", faint="#7a7a7a",
            chart=["#4daafc", "#89d185", "#d7ba7d", "#c586c0", "#ce9178", "#f14c4c", "#9d9d9d"],
        ),
    ),
    "intellij": _theme(
        "IntelliJ IDEA",
        "Графитовые поверхности и яркий синий акцент JetBrains",
        _palette(
            bg="#1e1f22", side="#2b2d30", panel="#2b2d30", panel_alt="#1e1f22",
            raised="#393b40", raised_hover="#43454a", ink="#dfe1e5", ink2="#ced0d6",
            muted="#a6a9b2", accent="#79adff", accent_hover="#94bcff", accent_ink="#08111f",
            green="#5fc77a", danger="#f76878", gold="#e5a239", selected="#22314d",
            selected_border="#79adff", tag_bg="#1e1f22", track="#43454a",
            hover="#32353a", info="#79adff", faint="#7f838c",
            overlay="#990c0d10",
        ),
    ),
    "tokyonight": _theme(
        "Tokyo Night",
        "Глубокий синий фон и неоновые сине-голубые акценты",
        _palette(
            bg="#1a1b26", side="#16161e", panel="#24283b", panel_alt="#1f2335",
            raised="#2f3549", raised_hover="#3b4261", ink="#c0caf5", ink2="#a9b1d6",
            muted="#9aa3c7", accent="#7aa2f7", accent_hover="#9ab8ff", accent_ink="#0d1020",
            green="#9ece6a", danger="#f7768e", gold="#e0af68", selected="#283457",
            selected_border="#7aa2f7", tag_bg="#1f2335", track="#3b4261",
            hover="#2c3147", info="#7dcfff", faint="#6c7394",
            chart=["#7aa2f7", "#9ece6a", "#e0af68", "#7dcfff", "#bb9af7", "#f7768e", "#8992b8"],
        ),
    ),
    "catppuccin": _theme(
        "Catppuccin Mocha",
        "Мягкие пастельные тона и сиренево-розовый акцент",
        _palette(
            bg="#1e1e2e", side="#181825", panel="#313244", panel_alt="#24273a",
            raised="#45475a", raised_hover="#585b70", ink="#cdd6f4", ink2="#bac2de",
            muted="#b3b9d2", accent="#cba6f7", accent_hover="#dcc2ff", accent_ink="#1e1e2e",
            green="#a6e3a1", danger="#f38ba8", gold="#f9e2af", selected="#3e4265",
            selected_border="#cba6f7", tag_bg="#181825", track="#585b70",
            hover="#3b3d52", info="#89b4fa", faint="#7f849c",
            chart=["#cba6f7", "#a6e3a1", "#f9e2af", "#89b4fa", "#f5c2e7", "#f38ba8", "#a6adc8"],
        ),
    ),
    "dracula": _theme(
        "Dracula",
        "Тёмный фиолетово-серый фон и неоновые акценты",
        _palette(
            bg="#282a36", side="#21222c", panel="#343746", panel_alt="#2b2d3a",
            raised="#44475a", raised_hover="#56596f", ink="#f8f8f2", ink2="#d8d9e0",
            muted="#b6b9cb", accent="#c9a6ff", accent_hover="#dac2ff", accent_ink="#1f1b2e",
            green="#50fa7b", danger="#ff7878", gold="#f1fa8c", selected="#363a52",
            selected_border="#c9a6ff", tag_bg="#21222c", track="#56596f",
            hover="#3a3d50", info="#8be9fd", faint="#7f8296",
            chart=["#c9a6ff", "#50fa7b", "#f1fa8c", "#8be9fd", "#ff79c6", "#ff5555", "#a8abbd"],
        ),
    ),
    "nord": _theme(
        "Nord",
        "Холодные арктические сине-серые тона и ледяной акцент",
        _palette(
            bg="#2e3440", side="#272c36", panel="#3b4252", panel_alt="#343b48",
            raised="#434c5e", raised_hover="#4f5a6e", ink="#eceff4", ink2="#d8dee9",
            muted="#b4bfd0", accent="#8fcddd", accent_hover="#a9dce9", accent_ink="#16212b",
            green="#a3be8c", danger="#ff9098", gold="#ebcb8b", selected="#35455b",
            selected_border="#8fcddd", tag_bg="#2e3440", track="#4f5a6e",
            hover="#3c4556", info="#88c0d0", faint="#8f9bb0",
            chart=["#8fcddd", "#a3be8c", "#ebcb8b", "#81a1c1", "#b48ead", "#ff7b85", "#b4bfd0"],
        ),
    ),
    "onedark": _theme(
        "One Dark",
        "Классическая палитра Atom One Dark с синим акцентом",
        _palette(
            bg="#282c34", side="#21252b", panel="#2f343e", panel_alt="#21252b",
            raised="#3b4048", raised_hover="#4a505b", ink="#dcdfe4", ink2="#c8cdd6",
            muted="#aab2c0", accent="#82aaff", accent_hover="#a0bfff", accent_ink="#0e131e",
            green="#98c379", danger="#ff6b7a", gold="#e5c07b", selected="#333d52",
            selected_border="#82aaff", tag_bg="#21252b", track="#4a505b",
            hover="#353b45", info="#61afef", faint="#7f8794",
            chart=["#82aaff", "#98c379", "#e5c07b", "#61afef", "#c678dd", "#ff6b7a", "#aab2c0"],
        ),
    ),
    "midnight": _theme(
        "Ночной сеанс",
        "Исходная тёмно-синяя палитра с сиреневым акцентом и мятным успехом",
        _palette(
            bg="#0d1122", side="#101528", panel="#191f37", panel_alt="#141a30",
            raised="#28314e", raised_hover="#343c60", ink="#f3f4ff", ink2="#d4daf3",
            muted="#a9b4d0", accent="#ced1ff", accent_hover="#e7e8ff", accent_ink="#0d1122",
            green="#68d6bb", danger="#ff9aa7", gold="#f2c14e", selected="#41476f",
            selected_border="#a3a9ed", tag_bg="#141a30", track="#343c60",
            hover="#343c60", info="#9cc4ff", faint="#a9b4d0",
            chart=["#b5b4ff", "#68d6bb", "#ffb9a2", "#90c4ff", "#ddabd7", "#f2d594", "#a9b4d0"],
        ),
    ),
    "light": _theme(
        "Светлая",
        "Дневная светлая тема с бумажным фоном и глубоким синим акцентом",
        _palette(
            bg="#f9f6ef", side="#f9f6ef", panel="#fffcf6", panel_alt="#f0ede5",
            raised="#e4dfd5", raised_hover="#d1ccc1", ink="#1d1b19", ink2="#45433e",
            muted="#655f58", accent="#3745a4", accent_hover="#253281", accent_ink="#ffffff",
            green="#226749", danger="#a93622", gold="#825109", selected="#e4e6f5",
            selected_border="#3745a4", tag_bg="#eeebe3", track="#d7d3ca", hover="#e5e6f4",
            info="#3745a4", faint="#655f58", overlay="#801a1917", line="#c9c4bb",
            chart=["#419481", "#cd684e", "#97a1de", "#a25b87", "#d2a443", "#6e879e", "#8a7a68"],
        ),
    ),
    "dark": _theme(
        "Тёмная",
        "Ночная тёмная тема с графитовым фоном и лавандовым акцентом",
        _palette(
            bg="#14151b", side="#101116", panel="#1d1f28", panel_alt="#232631",
            raised="#30333f", raised_hover="#595e70", ink="#f6f1e7", ink2="#d3d1cf",
            muted="#abaebb", accent="#a9b5ff", accent_hover="#c7ceff", accent_ink="#10132a",
            green="#89d8af", danger="#ff9988", gold="#e3b862", selected="#2a304b",
            selected_border="#737fc8", tag_bg="#303340", track="#424553", hover="#2a304b",
            info="#a9b5ff", faint="#9299b6", overlay="#ae070810", line="#454956",
            chart=["#67bfaa", "#f59378", "#7786cf", "#ce90b6", "#e3b862", "#8ea6b8", "#b7a98a"],
        ),
    ),
}


class ThemeBackend(QObject):
    """Реактивный держатель текущей палитры для QML (`app.theme`)."""

    changed = Signal()

    def __init__(self, theme_id: str = DEFAULT_THEME, parent: QObject | None = None):
        super().__init__(parent)
        if not isinstance(theme_id, str) or theme_id not in THEMES:
            theme_id = DEFAULT_THEME
        self._id = theme_id
        self._sync()

    def _sync(self) -> None:
        entry = THEMES[self._id]
        self._colors = dict(entry["colors"])
        self._sky = dict(entry["sky"])
        self._chart = list(entry["chart"])

    @Property(str, notify=changed)
    def themeId(self) -> str:
        return self._id

    @Property(str, notify=changed)
    def themeName(self) -> str:
        return THEMES[self._id]["name"]

    @Property("QVariantMap", notify=changed)
    def colors(self) -> dict[str, str]:
        return self._colors

    @Property("QVariantMap", notify=changed)
    def sky(self) -> dict[str, Any]:
        return self._sky

    @Property("QVariantList", notify=changed)
    def chartInks(self) -> list[str]:
        return list(self._chart)

    @Property("QVariantList", notify=changed)
    def themes(self) -> list[dict[str, str]]:
        result = []
        for theme_id, entry in THEMES.items():
            colors = entry["colors"]
            result.append({
                "id": theme_id,
                "name": entry["name"],
                "description": entry["description"],
                "bg": colors["bg"],
                "side": colors["side"],
                "panel": colors["panel"],
                "raised": colors["raised"],
                "accent": colors["accent"],
                "ink": colors["ink"],
                "muted": colors["muted"],
                "green": colors["green"],
                "gold": colors["gold"],
            })
        return result

    def set_theme(self, theme_id: str) -> bool:
        theme_id = str(theme_id or "").strip()
        if theme_id not in THEMES or theme_id == self._id:
            return False
        self._id = theme_id
        self._sync()
        self.changed.emit()
        return True

    @Slot(str, result=bool)
    def setTheme(self, theme_id: str) -> bool:
        return self.set_theme(theme_id)
