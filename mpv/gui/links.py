"""Внешние ссылки центра управления: поиск RuTracker и The Pirate Bay в браузере.

Никакой загрузки или встроенного браузера: формируется обычная https-ссылка
на страницу поиска rutracker.org и открывается средствами ОС.
"""
from __future__ import annotations

from urllib.parse import urlencode

from card_links import web_url

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices

RUTRACKER_SEARCH_URL = "https://rutracker.org/forum/tracker.php"
PIRATEBAY_SEARCH_URL = "https://thepiratebay.org/search.php"
MAX_QUERY_LENGTH = 200


def clean_query(value: object) -> str:
    """Убрать переводы строк/лишние пробелы и ограничить длину запроса."""
    text = str(value or "").replace("\x00", " ")
    if "://" in text or "\\" in text or text.startswith("/"):
        return ""
    return " ".join(text.split())[:MAX_QUERY_LENGTH].strip()


def rutracker_search_url(query: object = "") -> str:
    """URL поиска RuTracker; пустой запрос открывает форму поиска трекера."""
    text = clean_query(query)
    if not text:
        return RUTRACKER_SEARCH_URL
    return RUTRACKER_SEARCH_URL + "?" + urlencode({"nm": text})


def piratebay_search_url(query: object = "") -> str:
    """URL поиска The Pirate Bay; пустой запрос открывает форму поиска."""
    text = clean_query(query)
    if not text:
        return PIRATEBAY_SEARCH_URL
    return PIRATEBAY_SEARCH_URL + "?" + urlencode({"q": text})


def open_url(url: str) -> bool:
    """Открыть ссылку в браузере по умолчанию."""
    safe = web_url(url)
    if not safe:
        return False
    try:
        return bool(QDesktopServices.openUrl(QUrl(safe)))
    except Exception:  # noqa: BLE001
        return False
