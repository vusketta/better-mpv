"""Преобразование данных бэкенда в удобные для QML структуры.

Чистые функции без Qt: их можно тестировать отдельно от интерфейса.
"""
from __future__ import annotations

from functools import lru_cache
import os
import re
import time
from pathlib import Path
from typing import Any

from config import APP_NAME, APP_VERSION, INTRO_DEFAULTS, parse_int
from i18n import language, tr
import card_links
import series_status
import spoilers
from media import (
    episode_label, file_basename, is_url, parse_episode_info, read_intro_skip_cache,
)

KIND_LABELS = {
    "opening": "Опенинг",
    "recap": "Рекап",
    "ending": "Титры",
    "preview": "Превью",
}


# ---------------------------------------------------------------------------
# Форматирование
# ---------------------------------------------------------------------------

def fmt_time(seconds: Any) -> str:
    total = max(0, int(float(seconds or 0)))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h > 0 else f"{m}:{s:02d}"


def fmt_human(seconds: Any) -> str:
    total = max(0, int(float(seconds or 0)))
    if total < 60:
        return tr("меньше минуты")
    mins = int(round(total / 60.0))
    if mins < 60:
        return tr('{} мин').format(mins)
    h, m = divmod(mins, 60)
    return tr('{} ч {} мин').format(h, m) if m else tr('{} ч').format(h)


def fmt_bytes(value: Any) -> str:
    size = max(0.0, float(value or 0))
    if size < 1024:
        return tr('{} Б').format(int(size))
    units = (tr("КБ"), tr("МБ"), tr("ГБ"), tr("ТБ"))
    for index, unit in enumerate(units):
        size /= 1024.0
        if size < 1024 or index == len(units) - 1:
            return f"{round(size)} {unit}" if size >= 10 else f"{size:.1f} {unit}"
    return tr('{:.1f} ГБ').format(size)


def rel_time(timestamp: Any) -> str:
    ts = float(timestamp or 0)
    if ts <= 0:
        return "—"
    diff = max(0.0, time.time() - ts)
    if diff < 60:
        return tr("только что")
    if diff < 3600:
        return tr('{} мин назад').format(int(diff // 60))
    if diff < 86400:
        return tr('{} ч назад').format(int(diff // 3600))
    if diff < 2 * 86400:
        return tr("вчера")
    return time.strftime("%d.%m.%Y", time.localtime(ts))


def plural(count: Any, one: str, few: str, many: str) -> str:
    n = abs(int(count or 0))
    if language() == "en":
        return tr(one if n == 1 else many)
    n10, n100 = n % 10, n % 100
    if n10 == 1 and n100 != 11:
        return one
    if 2 <= n10 <= 4 and not (12 <= n100 <= 14):
        return few
    return many


def hue_for(value: Any) -> int:
    text = str(value or "")
    acc = 0
    for index, ch in enumerate(text):
        acc = (acc * 31 + ord(ch) + index * 17) % 3600
    return acc % 360


def initials(title: Any) -> str:
    words = str(title or "?").split()
    if not words:
        return "?"
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[1][0]).upper()


def local_file_url(path: Any) -> str:
    if not path:
        return ""
    try:
        p = Path(path)
        if not p.is_file():
            return ""
        return p.resolve().as_uri()
    except (OSError, ValueError):
        return ""


def kind_label(kind: Any) -> str:
    return tr(KIND_LABELS.get(str(kind or ""), "Фрагмент"))


def lang_label(lang: Any, external: bool = False, track_type: str = "audio") -> str:
    text = str(lang or "").strip()
    mapping = {
        "rus": "RU", "ru": "RU", "eng": "EN", "en": "EN", "jpn": "JP", "ja": "JP",
        "jpa": "JP", "ukr": "UK", "uk": "UK", "ger": "DE", "deu": "DE", "fra": "FR",
        "fre": "FR", "spa": "ES", "esp": "ES", "ita": "IT", "por": "PT", "pol": "PL",
        "zho": "ZH", "chi": "ZH", "kor": "KO", "und": "—",
    }
    lower = text.lower()
    if lower in mapping:
        return mapping[lower]
    if text:
        return text.upper()[:3]
    if external:
        return "EXT"
    return "AUD" if track_type == "audio" else "SUB"


# ---------------------------------------------------------------------------
# Прогресс и серии
# ---------------------------------------------------------------------------

def _episode_by_path(show: dict[str, Any], path: Any) -> dict[str, Any] | None:
    if not path:
        return None
    for ep in show.get("episodes") or []:
        if ep.get("path") == path:
            return ep
    return None


def build_progress_model(show: dict[str, Any]) -> dict[str, Any] | None:
    p = show.get("progress")
    if not p:
        return None

    active_label = tr(p["active_label"])
    active_path = p["active_path"]
    active_season = p.get("active_season") or 0
    next_path = p.get("next_path")
    next_label = tr(p.get("next_label"))
    resume_kind = p["resume_kind"]
    resume_path = p["resume_path"]
    resume_position = float(p.get("resume_position") or 0)
    position = float(p.get("position") or 0)
    duration = float(p.get("duration") or 0)
    percent = max(0.0, min(1.0, float(p.get("percent") or 0)))
    percent_int = int(round(percent * 100))
    remaining = max(0.0, float(p.get("remaining") or 0))
    finished = bool(p.get("finished"))
    finished_count = int(p.get("finished_count") or 0)
    if not finished:
        percent_int = min(percent_int, 99)

    next_ep = _episode_by_path(show, next_path) if next_path else None

    primary_label = tr('Смотреть · {}').format(active_label)
    primary_path = resume_path or active_path
    primary_kind = "start"
    short_primary = tr('Смотреть')
    status_line = tr('Не начато · {}').format(active_label)
    caption = tr('Серия ещё не начата')
    percent_bar = 0
    bar_green = False
    remaining_seconds = 0.0
    show_next = False
    restart_label = ""
    restart_path = ""
    card_status = tr('{} · не начато').format(active_label)

    if resume_kind == "continue":
        primary_kind = "continue"
        short_primary = tr('Продолжить')
        primary_label = tr('Продолжить · {}').format(active_label)
        primary_path = resume_path or active_path
        percent_bar = percent_int
        bar_green = False
        caption = tr('{} из {}').format(fmt_time(position), fmt_time(duration))
        remaining_seconds = remaining
        status_line = tr('Осталось {} · {} из {}').format(fmt_human(remaining), fmt_time(position), fmt_time(duration)) if remaining > 0 else tr('{} из {}').format(fmt_time(position), fmt_time(duration))
        show_next = bool(next_path)
        restart_label = tr('Начать сначала')
        restart_path = active_path
        card_status = f"{active_label} · {percent_int}%" if position > 0 else tr('{} · не начато').format(active_label)
    elif resume_kind == "unavailable":
        primary_label = tr('Смотреть · {}').format(next_label) if next_label else tr('Смотреть')
        primary_path = resume_path
        active = _episode_by_path(show, active_path)
        reason = tr('Папка недоступна') if active and active.get("offline") else tr('Нет на диске')
        card_status = status_line = caption = f"{active_label} · {reason}"
        percent_bar = percent_int
    elif resume_kind == "next":
        primary_kind = "next"
        short_primary = tr('Следующая серия')
        target_progress = next_ep.get("progress") if next_ep else None
        partial = bool(target_progress and not target_progress.get("finished") and float(target_progress.get("position") or 0) > 0)
        restart_label = tr('Пересмотреть {}').format(active_label)
        restart_path = active_path
        if partial:
            dur = float(target_progress.get("duration") or 0)
            pos = float(target_progress.get("position") or 0)
            rem = max(0.0, dur - pos)
            pct = min(99, int(round(max(0.0, min(1.0, float(target_progress.get("percent") or 0))) * 100)))
            primary_label = tr('Продолжить · {}').format(next_label)
            primary_path = next_ep["path"]
            percent_bar = pct
            bar_green = False
            caption = tr('{} из {}').format(fmt_time(pos), fmt_time(dur))
            remaining_seconds = rem
            status_line = tr('{} досмотрена · осталось {}').format(active_label, fmt_human(rem))
            card_status = tr('{} досмотрена · далее {}').format(active_label, next_label)
        else:
            primary_label = tr('Следующая серия · {}').format(next_label)
            primary_path = resume_path or (next_ep["path"] if next_ep else active_path)
            percent_bar = 100
            bar_green = True
            caption = tr('{} досмотрена · далее {}').format(active_label, next_label)
            remaining_seconds = 0.0
            status_line = tr('{} досмотрена · далее {}').format(active_label, next_label)
            card_status = tr('{} досмотрена · далее {}').format(active_label, next_label)
    elif resume_kind == "restart":
        primary_kind = "restart"
        short_primary = tr('Сначала')
        primary_label = tr('Смотреть сначала · {}').format(active_label)
        primary_path = resume_path or active_path
        percent_bar = 100
        bar_green = True
        caption = status_line = card_status = tr("Все доступные серии просмотрены")
        remaining_seconds = 0.0

    if resume_kind == "continue" and duration <= 0:
        caption = fmt_time(position)
        status_line = tr('Продолжить с {}').format(caption)
        card_status = f"{active_label} · {caption}"

    if finished and resume_kind != "next" and resume_kind != "restart":
        bar_green = True
        percent_bar = 100
    if resume_kind == "next" and not show_next and percent_bar == 0:
        bar_green = True
        percent_bar = 100

    if remaining_seconds > 0:
        remaining_label = tr('осталось {}').format(fmt_human(remaining_seconds))
    else:
        remaining_label = f"{percent_bar}%"
        if resume_kind == "continue" and duration <= 0:
            remaining_label = tr('Длительность неизвестна')

    return {
        "activePath": active_path,
        "activeLabel": active_label,
        "activeSeason": active_season,
        "position": position,
        "duration": duration,
        "percent": percent,
        "percentInt": percent_int,
        "finished": finished,
        "finishedCount": finished_count,
        "remaining": remaining,
        "remainingSeconds": remaining_seconds,
        "resumeKind": resume_kind,
        "resumePath": resume_path,
        "resumePosition": resume_position,
        "nextPath": next_path or "",
        "nextLabel": next_label or "",
        "primaryKind": primary_kind,
        "primaryLabel": primary_label,
        "primaryPath": primary_path or "",
        "shortPrimary": short_primary,
        "statusLine": status_line,
        "cardStatus": card_status,
        "caption": caption,
        "remainingLabel": remaining_label,
        "percentBar": percent_bar,
        "barGreen": bar_green,
        "showNext": show_next,
        "restartLabel": restart_label,
        "restartPath": restart_path,
        "positionText": fmt_time(position),
        "durationText": fmt_time(duration),
    }


def _episode_title(tmdb: Any, show: Any, season: Any, episode: Any) -> str:
    """Название эпизода из кэша метаданных (TMDB/OMDb), если оно уже загружено."""
    if tmdb is None or not isinstance(show, dict) or not show:
        return ""
    try:
        return str(tmdb.episode_title(show, season, episode) or "")
    except Exception:  # noqa: BLE001
        return ""


def _episode_still_url(tmdb: Any, show: Any, season: Any, episode: Any) -> str:
    """Ссылка на скачанную миниатюру эпизода (кадр TMDB), если она есть."""
    if tmdb is None or not isinstance(show, dict) or not show:
        return ""
    try:
        path = tmdb.still_file(show, season, episode)
    except Exception:  # noqa: BLE001
        path = None
    return local_file_url(path) if path is not None else ""


def _episode_rating_fields(tmdb: Any, show: Any, season: Any, episode: Any) -> dict[str, Any]:
    """Оценка эпизода из кэша TMDB (без сетевых запросов)."""
    info = None
    if tmdb is not None and isinstance(show, dict) and show:
        try:
            info = tmdb.episode_rating(show, season, episode)
        except Exception:  # noqa: BLE001
            info = None
    if not isinstance(info, dict):
        return {"hasRating": False, "rating": 0.0, "ratingText": "", "ratingVotes": 0, "ratingSource": ""}
    rating = info.get("rating")
    if isinstance(rating, bool) or not isinstance(rating, (int, float)) or not (0 < float(rating) <= 10):
        return {"hasRating": False, "rating": 0.0, "ratingText": "", "ratingVotes": 0, "ratingSource": ""}
    votes = max(0, int(info.get("votes") or 0))
    source = str(info.get("source") or "TMDB").strip() or "TMDB"
    value = round(float(rating), 1)
    return {
        "hasRating": True, "rating": value, "ratingText": f"{value:.1f}",
        "ratingVotes": votes, "ratingSource": source,
    }


def build_episode_view(ep: dict[str, Any], index: int) -> dict[str, Any]:
    pr = ep.get("progress")
    number = int(ep.get("episode") or 0) or (index + 1)
    finished = bool(pr and pr.get("finished"))
    partial = bool(pr and not finished and float(pr.get("position") or 0) > 0)
    percent = float(pr.get("percent") or 0) if pr else 0.0
    percent_int = int(round(max(0.0, min(1.0, percent)) * 100))
    pos = float(pr.get("position") or 0) if pr else 0.0
    dur = float(pr.get("duration") or 0) if pr else 0.0

    if finished:
        state = "done"
        state_label = tr('Просмотрено')
        button_label = tr('Смотреть')
        action_restart = True
        progress_percent = 100
        progress_text = tr('Просмотрено')
    elif partial:
        percent_int = min(percent_int, 99)
        state = "partial"
        state_label = f"{percent_int}%"
        button_label = tr('Продолжить')
        action_restart = False
        progress_percent = percent_int
        progress_text = f"{fmt_time(pos)} / {fmt_time(dur)}" if dur > 0 else ""
        if dur <= 0:
            progress_text = fmt_time(pos)
            state_label = tr('Начато')
    else:
        state = "idle"
        state_label = tr('Не начато')
        button_label = tr('Смотреть')
        action_restart = True
        progress_percent = 0
        progress_text = ""

    return {
        "id": ep["id"],
        "path": ep["path"],
        "filename": ep["filename"],
        "season": int(ep.get("season") or 0),
        "episode": int(ep.get("episode") or 0),
        "label": tr(ep["label"]),
        "numberText": f"{number:02d}",
        "hasProgress": bool(pr),
        "finished": finished,
        "partial": partial,
        "percentInt": percent_int,
        "state": state,
        "stateLabel": state_label,
        "buttonLabel": button_label,
        "actionRestart": action_restart,
        "progressPercent": progress_percent,
        "progressText": progress_text,
        "green": finished,
        "hasRating": False,
        "rating": 0.0,
        "ratingText": "",
        "ratingVotes": 0,
        "ratingSource": "",
        "stillUrl": "",
        "episodeTitle": "",
    }


@lru_cache(maxsize=16384)
def quality_labels(name):
    labels = set()
    for match in re.finditer(r"(?<!\d)(2160|1440|1080|720|576|480)(?:[pi]|(?!\d))|(?<![a-z0-9])4k(?![a-z0-9])", name, re.I):
        labels.add((match.group(1) or "2160") + "p")
    return frozenset(labels)


def build_seasons(show: dict[str, Any], tmdb: Any) -> list[dict[str, Any]]:
    # Серии по сезонам
    is_movie = show.get("kind") == "movie"
    episode_views: list[dict[str, Any]] = []
    for idx, ep in enumerate(show.get("episodes") or []):
        view = build_episode_view(ep, idx)
        view.update(missing=bool(ep.get("missing")), offline=bool(ep.get("offline")))
        view.update(_episode_rating_fields(tmdb, show, view["season"], view["episode"]))
        view["stillUrl"] = _episode_still_url(tmdb, show, view["season"], view["episode"])
        if not is_movie:
            view["episodeTitle"] = _episode_title(tmdb, show, view["season"], view["episode"])
        episode_views.append(view)

    seasons: list[dict[str, Any]] = []
    for season_info in show.get("seasons") or []:
        season_number = int(season_info.get("season") or 0)
        eps = [ep for ep in episode_views if ep["season"] == season_number]
        label = tr(season_info.get("label") or "") or tr("Сезон {}").format(season_number)
        if language() == "en" and label.startswith("Сезон "):
            label = "Season " + label[len("Сезон "):]
        seasons.append({
            "season": season_number,
            "label": label,
            "episodeCount": int(season_info.get("episode_count") or len(eps)),
            "watchedCount": int(season_info.get("watched_count") or 0),
            "progressText": f"{int(season_info.get('watched_count') or 0)}/{int(season_info.get('episode_count') or len(eps))}",
            "episodes": eps,
        })

    return seasons


def build_show_view(show: dict[str, Any], tmdb: Any) -> dict[str, Any]:
    return dict(build_show_card(show, tmdb), seasons=build_seasons(show, tmdb))


def build_show_card(show: dict[str, Any], tmdb: Any) -> dict[str, Any]:
    title = show.get("folder") or ""
    entry = tmdb.cached(show) if tmdb is not None else None
    meta = entry or {}

    if meta:
        display_title = str(meta.get("title") or title)
        original_title = str(meta.get("original_title") or "")
        overview = str(meta.get("overview") or "")
        year = meta.get("year")
        rating = meta.get("rating")
        genres = [str(g) for g in (meta.get("genres") or []) if g]
        meta_available = True
    else:
        display_title = title
        original_title = ""
        overview = ""
        year = None
        rating = None
        genres = []
        meta_available = False

    poster_url = local_file_url(tmdb.poster_file(show)) if tmdb is not None else ""
    backdrop_url = local_file_url(tmdb.backdrop_file(show)) if tmdb is not None else ""

    progress = build_progress_model(show)
    episodes = show.get("episodes") or []
    first_ep = next((ep for ep in episodes if not ep.get("missing")), None)

    if progress:
        primary_label = progress["primaryLabel"]
        primary_path = progress["primaryPath"]
        restart_label = progress["restartLabel"]
        restart_path = progress["restartPath"]
    else:
        first_label = tr(first_ep["label"]) if first_ep else ""
        primary_label = tr('Смотреть · {}').format(first_label) if first_label else tr('Смотреть')
        primary_path = first_ep["path"] if first_ep else ""
        restart_label = ""
        restart_path = ""

    movie = show.get("kind") == "movie"
    if movie:
        primary_label = tr('Смотреть')
        if progress:
            primary_label = tr('Смотреть сначала') if progress["finished"] else tr('Продолжить')
            progress.update(primaryLabel=primary_label, restartLabel="" if progress["finished"] else tr('Сначала'),
                            cardStatus=tr('Просмотрено') if progress["finished"] else tr('{}% фильма').format(progress['percentInt']),
                            caption=tr('Просмотрено') if progress["finished"] else progress["caption"],
                            statusLine=tr('Просмотрено') if progress["finished"] else progress["statusLine"])
    # Prefer the last episode for equal timestamps, as in the full episode view.
    newest_index = max(reversed(range(len(episodes))), key=lambda i: episodes[i].get("added", 0), default=-1)
    newest = episodes[newest_index] if newest_index >= 0 else {}
    newest_label = (spoilers.safe_label(dict(newest, numberText=f"{newest_index + 1:02d}"))
                    if newest and not movie else "")
    newest_title = _episode_title(tmdb, show, newest.get("season"), newest.get("episode")) if newest and not movie else ""
    if movie:
        restart_label = progress["restartLabel"] if progress else ""
    missing = bool(show.get("missing"))
    if missing:
        primary_path = restart_path = restart_label = ""
        if progress:
            progress.update(primaryPath="", restartPath="", restartLabel="", showNext=False)
    episode_count = int(show.get("episode_count") or len(episodes))
    season_count = len(show.get("seasons") or [])
    rating_text = f"{float(rating):.1f}" if isinstance(rating, (int, float)) and rating else ""
    year_text = str(year) if year else ""
    manual = bool(show.get("manual"))
    manual_watched = bool(show.get("manual_watched"))
    manual_url = str(show.get("manual_url") or "")
    if manual:
        progress = None
        primary_label = ""
        primary_path = ""
        restart_label = ""
        restart_path = ""
        episode_count = 1
        season_count = 0
        episode_count_text = tr('Без файла')
        season_count_text = ""
        watched_count = 1 if manual_watched else 0
        has_progress = manual_watched
    else:
        episode_count_text = (tr('Фильм') if movie else
                              f"{episode_count} {plural(episode_count, 'серия', 'серии', 'серий')}")
        season_count_text = f"{season_count} {plural(season_count, 'сезон', 'сезона', 'сезонов')}"
        watched_count = int(show.get("watched_count") or 0)
        has_progress = progress is not None

    status = {"completed": bool(episode_count and watched_count == episode_count)}
    if not movie and not manual:
        status = series_status.classify(show, meta)
        series_status.describe(progress, status)
        has_progress = has_progress or bool(show.get("linked_id") and manual_watched)
    can_continue = (has_progress and not missing and not manual and not show.get("offline")
                    and not status["completed"] and any(
                        not e.get("missing") and not (e.get("progress") or {}).get("finished")
                        for e in show.get("episodes") or []))
    return {
        **status,
        "canContinue": can_continue,
        "id": show["id"],
        "folder": title,
        "kind": show.get("kind") or "series",
        "missing": missing,
        "offline": bool(show.get("offline")),
        "kindLabel": {"movie": tr('Фильм'), "anime": tr('Аниме')}.get(show.get("kind"), tr('Сериал')),
        "displayTitle": display_title,
        "originalTitle": original_title,
        "overview": overview,
        "metaAvailable": meta_available,
        "tmdbId": max(0, parse_int(meta.get("tmdb_id"), 0)) or card_links.pick_identity(show),
        "tmdbType": (meta.get("media_type") if meta.get("media_type") in ("movie", "tv")
                     else "movie" if movie else "tv"),
        "year": int(year) if year else 0,
        "yearText": year_text,
        "hasYear": bool(year_text),
        "rating": float(rating) if isinstance(rating, (int, float)) else 0.0,
        "ratingText": rating_text,
        "hasRating": bool(rating_text),
        "genres": genres,
        "genresText": " · ".join(genres[:2]),
        "posterUrl": poster_url,
        "backdropUrl": backdrop_url,
        "hue": hue_for(show.get("id") or title),
        "initials": initials(display_title),
        "hasPoster": bool(poster_url),
        "hasBackdrop": bool(backdrop_url),
        "episodeCount": episode_count,
        "added": show.get("added", 0),
        "newestLabel": newest.get("label", ""),
        "newestTitle": newest_title,
        "newestSpoilerLabel": newest_label,
        "newestUnfinished": bool(newest and not movie and not spoilers.finished(newest)),
        "addedText": time.strftime("%d.%m.%Y", time.localtime(show["added"])) if show.get("added") else "",
        "episodeCountText": episode_count_text,
        "seasonCount": season_count,
        "seasonCountText": season_count_text,
        "watchedCount": watched_count,
        "startedCount": int(show.get("started_count") or 0),
        "hasProgress": has_progress,
        "updated": float(show.get("updated") or 0),
        "progress": progress,
        "primaryLabel": primary_label,
        "primaryPath": primary_path,
        "restartLabel": restart_label,
        "restartPath": restart_path,
        "manual": manual,
        "linkedId": show.get("linked_id", ""),
        "availableWatched": bool(show.get("linked_id")) and all(
            (ep.get("progress") or {}).get("finished") for ep in show["episodes"] if not ep.get("missing")),
        "manualTitle": show.get("manual_title", ""),
        "pendingLink": show.get("pending_link", ""),
        "manualUrl": manual_url,
        "manualWatched": manual_watched,
        "manualStatus": tr('Просмотрено') if manual_watched else tr('Не просмотрено'),
    }


# ---------------------------------------------------------------------------
# Плеер
# ---------------------------------------------------------------------------

def _track_view(track: dict[str, Any], index: int) -> dict[str, Any]:
    ttype = track.get("type") or "audio"
    lang = track.get("lang") or ""
    external = bool(track.get("external"))
    codec = str(track.get("codec") or "").upper()
    parts = []
    if codec:
        parts.append(codec)
    if external:
        parts.append(tr('внешняя'))
    if track.get("default"):
        parts.append(tr('по умолчанию'))
    if track.get("forced"):
        parts.append("forced")
    name = track.get("title") or tr('Дорожка {}').format(index + 1)
    return {
        "id": track.get("id"),
        "type": ttype,
        "lang": lang,
        "langLabel": lang_label(lang, external, ttype),
        "title": track.get("title") or "",
        "name": name,
        "note": " · ".join(parts) if parts else (tr('Аудио') if ttype == "audio" else tr('Субтитры')),
        "selected": bool(track.get("selected")),
        "external": external,
        "default": bool(track.get("default")),
        "forced": bool(track.get("forced")),
    }


def with_position(view: dict[str, Any], value: Any) -> dict[str, Any]:
    """Сохранить текущие дорожки и метаданные при изменении только позиции."""
    position = float(value or 0)
    remaining = max(0.0, view["duration"] - position)
    return dict(view, position=position, positionText=fmt_time(position),
                remainingText=f"−{fmt_time(remaining)}")


def build_player_view(raw: dict[str, Any], episode_index: dict[str, dict[str, Any]], tmdb: Any) -> dict[str, Any]:
    """episode_index: normalized path -> {show, episode, next} из MediaLibrary."""
    player = dict(raw)
    running = bool(raw.get("running"))
    idle = bool(raw.get("idle"))
    path = str(raw.get("path") or "")
    playing = running and not idle and bool(path)
    player["playerState"] = "playing" if playing else ("idle" if running else "stopped")
    player["hasCurrent"] = playing
    player["current"] = None
    player["audioTracks"] = []
    player["subTracks"] = []
    player["subsAnySelected"] = False
    player["nextAvailable"] = False
    player["nextLabel"] = ""
    player["nextPath"] = ""
    player["skipActive"] = bool(raw.get("intro_skip_active"))
    player["skipKind"] = str(raw.get("intro_skip_kind") or "")
    player["skipText"] = tr("Найден фрагмент: {} — пропустить?").format(kind_label(raw.get('intro_skip_kind'))) if raw.get("intro_skip_active") else ""
    player["blurOn"] = bool(raw.get("vf_active"))
    player["levelsOn"] = bool(raw.get("levels"))
    player["delay"] = raw.get("delay", 0)
    player["nightOn"] = bool(raw.get("af_night"))
    player["sleepActive"] = bool(raw.get("sleep_active"))
    player["sleepRemaining"] = int(raw.get("sleep_remaining") or 0)
    player["sleepText"] = fmt_time(raw.get("sleep_remaining") or 0) if raw.get("sleep_active") else tr("выкл")
    volume = max(0.0, float(raw.get("volume") or 0.0))
    volume_int = int(round(volume))
    player["volumeInt"] = volume_int
    player["volumeText"] = f"{volume_int}%"
    player["muted"] = bool(raw.get("mute")) or volume_int <= 0
    player["position"] = float(raw.get("position") or 0.0)
    player["duration"] = float(raw.get("duration") or 0.0)
    player["positionText"] = fmt_time(player["position"])
    remaining = max(0.0, player["duration"] - player["position"])
    # В плеере показываем остаток до конца (как в uosc/веб-версии).
    player["remainingText"] = f"−{fmt_time(remaining)}"
    player["durationText"] = fmt_time(player["duration"])
    player["paused"] = bool(raw.get("paused"))

    # Дорожки
    raw_tracks = raw.get("tracks") or []
    audio_raw = [t for t in raw_tracks if isinstance(t, dict) and t.get("type") == "audio"]
    sub_raw = [t for t in raw_tracks if isinstance(t, dict) and t.get("type") == "sub"]
    player["audioTracks"] = [_track_view(t, i) for i, t in enumerate(audio_raw)]
    player["subTracks"] = [_track_view(t, i) for i, t in enumerate(sub_raw)]
    player["subsAnySelected"] = any(t["selected"] for t in player["subTracks"])
    player["subVisibility"] = bool(raw.get("sub_visibility"))
    player["playlistCount"] = int(raw.get("playlist_count") or 0)
    player["playlistPos"] = int(raw.get("playlist_pos") if raw.get("playlist_pos") is not None else -1)

    if not playing:
        return player

    # Текущая серия
    key = path.replace("\\", "/").lower()
    hit = episode_index.get(key)
    current: dict[str, Any] = {
        "path": path,
        "filename": raw.get("filename") or file_basename(path),
        "showId": "",
        "showTitle": "",
        "folder": "",
        "kind": "series",
        "kindLabel": "",
        "label": "",
        "season": 0,
        "episodeNumber": 0,
        "inLibrary": False,
        "posterUrl": "",
        "backdropUrl": "",
        "hue": hue_for(path),
        "initials": "",
        "next": None,
        "hasRating": False,
        "rating": 0.0,
        "ratingText": "",
        "ratingVotes": 0,
        "ratingSource": "",
        "stillUrl": "",
        "episodeTitle": "",
        "originalTitle": "",
        "yearText": "",
        "hasYear": False,
        "metaAvailable": False,
        "subtitle": "",
    }
    if hit:
        show = hit["show"]
        ep = hit["episode"]
        next_ep = hit.get("next")
        entry = tmdb.cached(show) if tmdb is not None else None
        meta = entry or {}
        kind = show.get("kind") or "series"
        kind_label = tr({"movie": "Фильм", "anime": "Аниме"}.get(kind, "Сериал"))
        movie = kind == "movie"
        title = str(meta.get("title") or show["folder"])
        original_title = str(meta.get("original_title") or "") if entry else ""
        raw_year = meta.get("year") if entry else None
        year_text = ""
        if isinstance(raw_year, (int, float)) and not isinstance(raw_year, bool) and raw_year:
            year_text = str(int(raw_year))
        elif isinstance(raw_year, str) and raw_year.strip().isdigit():
            year_text = raw_year.strip()
        filename = str(raw.get("filename") or file_basename(path))
        episode_title = "" if movie else _episode_title(tmdb, show, ep.get("season"), ep.get("episode"))
        if movie:
            if entry:
                subtitle = f"{kind_label} · {year_text}" if year_text else kind_label
            else:
                subtitle = f"{kind_label} · {filename}" if filename else kind_label
        else:
            parts = [tr(str(ep.get("label") or ""))]
            if episode_title:
                parts.append(episode_title)
            elif filename:
                parts.append(filename)
            subtitle = " · ".join(p for p in parts if p)
        poster_url = local_file_url(tmdb.poster_file(show)) if tmdb is not None else ""
        backdrop_url = local_file_url(tmdb.backdrop_file(show)) if tmdb is not None else ""
        next_info = None
        next_full = ""
        if next_ep:
            next_title = _episode_title(tmdb, show, next_ep.get("season"), next_ep.get("episode"))
            next_code = tr(str(next_ep.get("label") or ""))
            next_full = (f"{next_code} · {next_title}" if next_title and next_code
                         else (next_title or next_code))
            next_info = {
                "path": next_ep["path"],
                "label": next_code,
                "title": next_title,
                "filename": next_ep["filename"],
            }
        current.update({
            "showId": show["id"],
            "showTitle": title,
            "folder": show["folder"],
            "kind": kind,
            "kindLabel": kind_label,
            "label": tr(ep["label"]),
            "season": int(ep.get("season") or 0),
            "episodeNumber": int(ep.get("episode") or 0),
            "inLibrary": True,
            "posterUrl": poster_url,
            "backdropUrl": backdrop_url,
            "hue": hue_for(show["id"]),
            "initials": initials(title),
            "next": next_info,
            "episodeTitle": episode_title,
            "originalTitle": original_title,
            "yearText": year_text,
            "hasYear": bool(year_text),
            "metaAvailable": bool(entry),
            "subtitle": subtitle,
        })
        current.update(_episode_rating_fields(
            tmdb, show, int(ep.get("season") or 0), int(ep.get("episode") or 0),
        ))
        current["stillUrl"] = _episode_still_url(
            tmdb, show, int(ep.get("season") or 0), int(ep.get("episode") or 0),
        )
        player["nextAvailable"] = bool(next_info)
        player["nextLabel"] = next_full if next_info else ""
        player["nextPath"] = next_info["path"] if next_info else ""
    elif not is_url(path):
        info = parse_episode_info(path)
        title = info.get("title") or file_basename(info.get("show_dir") or "")
        label = episode_label(info, path)
        filename = str(raw.get("filename") or file_basename(path))
        current.update({
            "showTitle": title,
            "label": label,
            "season": int(info.get("season") or 0),
            "episodeNumber": int(info.get("episode") or 0),
            "initials": initials(title),
            "subtitle": " · ".join(p for p in (label, filename) if p),
        })
    else:
        title = raw.get("media_title") or path
        subtitle = str(raw.get("filename") or current["filename"] or path)
        current.update({"showTitle": title, "initials": initials(title), "subtitle": subtitle})

    player["current"] = current
    return player


# ---------------------------------------------------------------------------
# Статус и API
# ---------------------------------------------------------------------------

PROVIDERS = [
    ("tmdb", "TMDB", 'Постеры, описания, рейтинги'),
    ("theintrodb", "TheIntroDB", 'Таймкоды опенингов и титров сериалов'),
    ("aniskip", "AniSkip", 'Таймкоды опенингов и титров аниме'),
]


def build_providers(checks: dict[str, Any] | None) -> tuple[list[dict[str, Any]], str]:
    providers = (checks or {}).get("providers") if isinstance(checks, dict) else None
    result: list[dict[str, Any]] = []
    for key, name, source in PROVIDERS:
        purpose = tr(source)
        item = (providers or {}).get(key)
        if not isinstance(item, dict):
            result.append({
                "key": key,
                "name": name,
                "purpose": purpose,
                "checked": False,
                "ok": False,
                "warn": False,
                "dot": "",
                "badge": "",
                "badgeClass": "",
                "label": tr('Не проверено'),
                "detailText": purpose,
                "latencyText": "",
            })
            continue
        ok = bool(item.get("ok"))
        warn = item.get("status") == "no_token"
        detail = str(item.get("detail") or "")
        latency = int(item.get("latency_ms") or 0)
        result.append({
            "key": key,
            "name": name,
            "purpose": purpose,
            "checked": True,
            "ok": ok,
            "warn": warn,
            "dot": "ok" if ok else ("warn" if warn else "bad"),
            "badgeClass": "ok" if ok else ("warn" if warn else "bad"),
            "label": tr(item.get("label") or ('Доступен' if ok else 'Ошибка')),
            "detailText": f"{purpose} · {detail}" if detail else purpose,
            "latencyText": tr('{} мс').format(latency) if latency > 0 else "",
        })
    checked_text = tr('TMDB, TheIntroDB и AniSkip')
    if isinstance(checks, dict) and checks.get("checked_at"):
        checked_text = tr('Проверено {}').format(rel_time(checks.get('checked_at')))
    return result, checked_text


def build_intro_entries(cache: dict[str, Any]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for item in cache.get("entries") or []:
        found = item["intervals_count"] > 0 and not item["empty"]
        intervals = []
        for interval in item.get("intervals") or []:
            kind = interval.get("kind") or ""
            intervals.append({
                "kind": kind,
                "label": interval.get("label") or kind_label(kind),
                "text": f"{tr(interval.get('label') or '') or kind_label(kind)} {fmt_time(interval.get('start'))}–{fmt_time(interval.get('end'))}",
            })
        status_label = tr('Найдено') if found else (tr('Нет данных') if item.get("status") == "not_found" else tr('Пусто'))
        entries.append({
            "key": item["key"],
            "source": item["source"],
            "sourceIsAniSkip": item["source"] == "AniSkip",
            "label": item["label"],
            "found": found,
            "statusLabel": status_label,
            "updatedText": rel_time(item.get("updated")),
            "intervals": intervals,
            "intervalsText": " · ".join(i["text"] for i in intervals),
            "intervalsCount": len(intervals),
        })
    return entries


def build_status_view(
    *,
    settings: dict[str, Any],
    built: dict[str, Any],
    tmdb: Any,
    player_state: dict[str, Any],
    checks: dict[str, Any] | None,
    started_at: float,
    engine_label: str = "PySide6 6.12 · Qt Quick",
) -> dict[str, Any]:
    built_shows = built.get("shows") or []
    roots = []
    for root in built.get("roots") or []:
        roots.append({
            "path": root.get("path") or "",
            "exists": bool(root.get("exists")),
            "kind": root.get("kind") or "series",
            "showCount": int(root.get("show_count") or 0),
            "episodeCount": int(root.get("episode_count") or 0),
        })
    progress = built.get("progress") or {}
    progress_parts = [tr('источник: {}').format(progress.get('source') or '—')]
    if progress.get("relocated_count"):
        progress_parts.append(tr('перенесено: {}').format(int(progress['relocated_count'])))
    if progress.get("unresolved"):
        progress_parts.append(tr('не найдено: {}').format(int(progress['unresolved'])))

    meta_info = tmdb.cache_info()
    meta_pending = sum(1 for show in built_shows if tmdb.needs_refresh(show))
    intro_cfg = settings.get("intro") or {}
    intro_cache = read_intro_skip_cache(settings.get("intro_cache_file") or "")
    intro_entries = build_intro_entries(intro_cache)
    countdown_ms = parse_int(intro_cfg.get("countdown_ms"), int(INTRO_DEFAULTS["countdown_ms"]))
    countdown_s = max(0, countdown_ms) / 1000.0
    mode = str(intro_cfg.get("mode") or "auto")
    mode_label = tr('auto · отсчёт {:g} с').format(countdown_s) if mode != "prompt" else tr('prompt · только Enter')
    categories = [c.strip() for c in str(intro_cfg.get("skip_categories") or "").replace(";", ",").split(",") if c.strip()]
    enabled = str(intro_cfg.get("enabled") or "yes").strip().lower() in ("yes", "true", "1", "on")

    providers, checks_text = build_providers(checks)
    provider_map = {p["key"]: p for p in providers}

    running = bool(player_state.get("running"))
    idle = bool(player_state.get("idle"))
    player_label = tr('не запущен') if not running else (tr('запущен · idle') if idle else tr('воспроизводит'))
    if running and not idle and player_state.get("paused"):
        player_label = tr('на паузе')
    player_ok = running

    uptime = max(0.0, time.time() - started_at)
    series_count = sum(1 for s in built_shows if s.get("kind") == "series")
    movies = sum(1 for s in built_shows if s.get("kind") == "movie")
    anime_count = sum(1 for s in built_shows if s.get("kind") == "anime")
    show_count = len(built_shows)
    episode_count = sum(int(s.get("episode_count") or 0) for s in built_shows if s.get("kind") != "movie")

    return {
        "app": {
            "name": APP_NAME,
            "version": APP_VERSION,
            "engine": engine_label,
            "pid": os.getpid(),
            "uptimeText": fmt_human(uptime),
            "configDir": settings.get("config_dir") or "",
            "stateDir": settings.get("state_dir") or "",
        },
        "library": {
            "roots": roots,
            "showCount": show_count,
            "showCountText": tr('Фильмов: {} · Серий: {}').format(movies, episode_count) if movies else f"{show_count} {plural(show_count, 'сериал', 'сериала', 'сериалов')} · {episode_count} {plural(episode_count, 'серия', 'серии', 'серий')}",
            "episodeCount": episode_count,
            "seriesCount": series_count, "movieCount": movies,
            "animeCount": anime_count,
            "countsText": tr('Сериалы: {} · Аниме: {}').format(series_count, anime_count),
            "progressText": tr('Прогресс: ') + " · ".join(progress_parts),
            "scannedText": tr('Скан: {}').format(rel_time(built.get('scanned_at'))),
        },
        "meta": {
            "metadataEntries": meta_info["metadata_entries"],
            "metadataText": tr('{} {} в кэше').format(meta_info['metadata_entries'], plural(meta_info['metadata_entries'], 'запись', 'записи', 'записей')),
            "imageFiles": meta_info["image_files"],
            "imageBytes": meta_info["image_bytes"],
            "imagesText": f"{meta_info['image_files']} {plural(meta_info['image_files'], 'файл', 'файла', 'файлов')} · {fmt_bytes(meta_info['image_bytes'])}",
            "tokenPresent": bool(tmdb._token()),
            "pending": meta_pending,
            "pendingText": f"{meta_pending}" + (tr(' · загружаю…') if tmdb.is_fetching() else ""),
            "cacheDir": str(tmdb.cache_dir),
        },
        "intro_skip": {
            "enabled": enabled,
            "enabledLabel": tr('включён') if enabled else tr('выключен'),
            "modeLabel": mode_label,
            "categoriesText": ", ".join(categories) or "—",
            "exists": bool(intro_cache.get("exists")),
            "size": int(intro_cache.get("size") or 0),
            "sizeText": fmt_bytes(intro_cache.get("size") or 0) if intro_cache.get("exists") else tr('файла ещё нет'),
            "cacheFile": intro_cache.get("path") or "",
            "entries": intro_entries,
            "entriesCount": len(intro_entries),
            "entriesText": f"{len(intro_entries)} {plural(len(intro_entries), 'запись', 'записи', 'записей')}",
            "empty": not intro_entries,
        },
        "player": {
            "running": running,
            "idle": idle,
            "ok": player_ok,
            "label": player_label,
        },
        "providers": providers,
        "checksCheckedText": checks_text,
        "providersAllOk": all(p["ok"] for p in providers),
        "note": tr('Папки библиотеки сохраняются в script-opts\\resume_last.conf. Токен TMDB хранится в intro_skip\\.env и в интерфейс не передаётся.'),
    }
 

def storage_report(shows, views):
    """Logical video bytes, excluding duplicate paths and non-media cache files."""
    groups = {"movie": tr("Фильмы"), "series": tr("Сериалы"), "anime": tr("Аниме")}
    totals = dict.fromkeys(groups, 0)
    quality = {}
    seen, rows = set(), []
    unavailable = 0
    for key, show in shows.items():
        if show.get("missing"):
            continue
        by_season = {}
        size = count = 0
        for ep in show["episodes"]:
            if ep.get("missing"):
                continue
            path = ep["path"].replace(chr(92), "/").casefold()
            if path in seen:
                continue
            seen.add(path)
            count += 1
            if ep.get("bytes") is None:
                unavailable += 1
                continue
            amount = ep["bytes"]
            size += amount
            season = ep["season"]
            by_season[season] = by_season.get(season, 0) + amount
            labels = quality_labels(ep["filename"]) or quality_labels(show["folder"])
            label = next(iter(labels)) if len(labels) == 1 else tr("Без метки")
            quality[label] = quality.get(label, 0) + amount
        if not count:
            continue
        totals[show["kind"]] += size
        view = views.get(key, {})
        seasons = [f'{("Season " + s["label"][len("Сезон "):]) if language() == "en" and s["label"].startswith("Сезон ") else (tr(s["label"]) if language() == "en" else s["label"])}   {fmt_bytes(by_season[s["season"]])}' for s in show["seasons"]
                   if s["season"] in by_season and show["kind"] != "movie"]
        rows.append(dict(key=key, title=view.get("displayTitle", show["folder"]), size=size,
                         kind=show["kind"], label=groups[show["kind"]], poster=view.get("backdropUrl") or view.get("posterUrl", ""),
                         amount=fmt_bytes(size), count=count, seasons=seasons))
    rows.sort(key=lambda r: (-r["size"], r["title"].casefold()))
    total = sum(totals.values())
    for row in rows:
        row["fraction"] = row.pop("size") / max(1, total)
    def segments(values):
        return [dict(label=groups.get(k, k), amount=fmt_bytes(n), fraction=n/max(1, total))
                for k, n in values.items()]
    return dict(total=fmt_bytes(total), files=len(seen), unavailable=unavailable,
                groups=segments(totals), qualities=segments(dict(sorted(quality.items(), key=lambda p: -p[1]))),
                rows=rows)
