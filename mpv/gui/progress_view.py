"""Presentation model for resume actions, episode progress and playback durations."""
from __future__ import annotations

from typing import Any

from i18n import tr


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
