"""Pure playback and metadata projections used by the Qt bridge.

The bridge still owns the player snapshot, provider requests, locks, request
identity/epoch fencing, and delivery of all Qt signals. This module does not
perform I/O or modify any source records.
"""
from __future__ import annotations

from typing import Any


def desired_media_title(path: str, current, same_path) -> tuple[str, str]:
    if not isinstance(current, dict) or not current.get("inLibrary"):
        return "", ""
    if not same_path(path, str(current.get("path") or "")):
        return "", ""
    show_title = str(current.get("showTitle") or "").strip()
    if not show_title:
        return "", ""
    if current.get("kind") == "movie":
        title = show_title
        year = str(current.get("yearText") or "").strip()
        if year and year not in title:
            title = f"{title} ({year})"
        return path, title
    parts = [show_title]
    label = str(current.get("label") or "").strip()
    if label:
        parts.append(label)
    episode_title = str(current.get("episodeTitle") or "").strip()
    if episode_title:
        parts.append(episode_title)
    return path, " · ".join(parts)


def show_seasons(raw: dict[str, Any]) -> list[int]:
    seasons: list[int] = []
    for ep in raw.get("episodes") or []:
        if not isinstance(ep, dict):
            continue
        try:
            season = int(ep.get("season") or 0)
        except (TypeError, ValueError):
            continue
        if season not in seasons:
            seasons.append(season)
    if not seasons:
        for info in raw.get("seasons") or []:
            if not isinstance(info, dict):
                continue
            try:
                season = int(info.get("season") or 0)
            except (TypeError, ValueError):
                continue
            if season not in seasons:
                seasons.append(season)
    return seasons


def preferred_season(raw: dict[str, Any], player_view) -> int | None:
    target = None
    progress = raw.get("progress") or {}
    if isinstance(progress, dict) and progress.get("active_season") is not None:
        target = progress.get("active_season")
    current = player_view.get("current") or {}
    if current and current.get("showId") == raw.get("id") and current.get("season") is not None:
        target = current.get("season")
    if target is None:
        return None
    try:
        return int(target)
    except (TypeError, ValueError):
        return None


def metadata_identity(raw):
    # Progress changes can replace the dict while preserving the title.
    # A renamed/replaced/relinked title must not receive an old request.
    if not isinstance(raw, dict):
        return ()
    return tuple(raw.get(key) for key in ("id", "kind", "folder", "title", "show_dir",
                                          "linked_id", "manual_url", "manual"))


def playing_path(raw) -> str:
    if not raw.get("running") or raw.get("idle"):
        return ""
    path = raw.get("path")
    if not isinstance(path, str) or not path or "://" in path:
        return ""
    return path
