"""Pure QML-facing projections; no Qt objects, worker state, or provider I/O.

The bridge keeps ownership of state snapshots, scheduling, and notifications.
Translation and catalog helpers are injected to use the exact active locale
and existing application semantics.
"""
from __future__ import annotations

from typing import Any


def local_title_suggestions(views, query: str, kind: str) -> list[dict[str, Any]]:
    needle = query.casefold()
    matches = []
    seen = set()
    for view in views:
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


def merge_title_suggestions(local, remote) -> list[dict[str, Any]]:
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
    return merged


def selected_overview(selected: dict[str, Any]) -> dict[str, Any]:
    show = selected.copy()
    if show:
        seasons = []
        for item in show["seasons"]:
            season = item.copy()
            season["rowCount"] = len(season.pop("episodes"))
            seasons.append(season)
        show["seasons"] = seasons
    return show


def page_header(*, page, previous_title, previous_subtitle, built, views,
                library_error, loading, continue_views, search, library_views,
                counts, selected_view, player_view, filters, tr, plural, catalog_kind):
    title = previous_title
    subtitle = previous_subtitle
    total = len(views)

    if page == "continue":
        title = tr("Продолжить просмотр")
        if built is None:
            subtitle = tr("Загрузка библиотеки…")
            if library_error and not loading:
                subtitle = tr("Ошибка загрузки библиотеки")
        else:
            n = len(continue_views)
            subtitle = tr("Начато: {} · В библиотеке: {}").format(n, total)
    elif page in ("series", "anime"):
        title = tr("Сериалы") if page == "series" else tr("Аниме")
        query = search.strip()
        if query:
            subtitle = tr("Поиск «{}» · найдено {}").format(query, len(library_views))
        else:
            count = counts[page]
            episodes = sum(v["episodeCount"] for v in views if v["kind"] == page)
            films = sum(1 for v in views if catalog_kind(v) == page and v["kind"] == "movie")
            if films:
                subtitle = tr("Тайтлов: {} · Фильмов: {} · Серий: {}").format(count, films, episodes)
            else:
                subtitle = tr("{} {} · {} {} в библиотеке").format(
                    count, plural(count, tr('сериал'), tr('сериала'), tr('сериалов')),
                    episodes, plural(episodes, tr('серия'), tr('серии'), tr('серий')))
    elif page == "movie":
        title, subtitle = tr("Фильмы"), tr("В библиотеке: {}").format(counts['movie'])
    elif page == "recent":
        title, subtitle = tr("Недавно добавлено"), tr("По дате добавления фильма или последней серии")
    elif page == "settings":
        title, subtitle = tr("Настройки"), tr("Изменения сохраняются на этом устройстве")
    elif page == "storage":
        title, subtitle = tr("Хранилище"), tr("Размер видео в доступных папках библиотеки")
    elif page == "watchlist":
        title, subtitle = tr("Отложено"), tr("Найдено: {}").format(len(library_views))
    elif page == "library":
        title = tr("Вся библиотека")
        query = search.strip()
        if query:
            subtitle = tr("Поиск «{}» · найдено {}").format(query, len(library_views))
        else:
            episodes = int((built or {}).get("episode_count") or 0)
            subtitle = tr("В библиотеке: {}  ·  Видеофайлов: {}").format(total, episodes)
    elif page == "picks":
        title, subtitle = tr("Рекомендации"), ""
    elif page == "history":
        title, subtitle = tr("История просмотра"), tr("По дням · первый запуск и общее время просмотра")
    elif page == "calendar":
        title, subtitle = tr("Календарь"), tr("Личные и связанные релизы · Местное время")
    elif page == "stats":
        title, subtitle = tr("Статистика"), tr("Время просмотра без пауз и перемоток")
    elif page == "show":
        selected = selected_view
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
    elif page == "player":
        title = tr("Сейчас в плеере")
        p = player_view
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
    elif page == "status":
        title = tr("Статус и кэш")
        subtitle = tr("Библиотека, доступность API, постеры и таймкоды Intro Skip")

    if filters and page in ("series", "anime", "movie", "recent", "library"):
        subtitle = tr("Найдено: {}").format(len(library_views))
    return title, subtitle
