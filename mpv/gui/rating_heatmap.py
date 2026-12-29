"""Bounded episode-score grid using actual cached episode and local progress facts."""
from datetime import date
import math

import spoilers
from series_status import air_date

SEASONS_PER_PAGE = 5
EPISODES_PER_PAGE = 8


def number(value, default=0):
    try:
        if isinstance(value, bool):
            return default
        return int(value)
    except (ValueError, TypeError, OverflowError):
        return default


def season_numbers(raw, meta):
    local = {number(row.get("season"), -1) for row in raw.get("seasons") or []
             if isinstance(row, dict)}
    remote = {number(value, -1) for value in (meta or {}).get("season_numbers") or []}
    # TMDB season 0 contains specials, not the regular episode run. Exclude
    # it from the chart's shared projection and request list only; playback
    # and other episode metadata consumers retain their own season roster.
    return sorted(value for value in (local | remote) if value > 0)


def matrix(raw, view, metadata, season_offset=0, episode_offset=0,
           spoiler_guard=False, revealed=(), today=None):
    today = today or date.today().isoformat()
    seasons = season_numbers(raw, metadata.cached(raw))
    last_season_offset = max(0, ((len(seasons) - 1) // SEASONS_PER_PAGE) * SEASONS_PER_PAGE)
    season_offset = min(last_season_offset, max(0, number(season_offset)))
    visible = seasons[season_offset:season_offset + SEASONS_PER_PAGE]
    local = {}
    for group in view.get("seasons") or []:
        season = number(group.get("season"), -1)
        if season not in visible:
            continue
        local[season] = {number(item.get("episode")): item for item in group.get("episodes") or []
                         if number(item.get("episode")) > 0}
    # A standalone manual entry has an explicit whole-title watch mark.
    # A linked entry retains the historical manual mark, but its local
    # per-episode progress remains independent. Likewise, "completed" for
    # local files can be true even before the full remote roster is known.
    whole_manual = bool(raw.get("manual") and raw.get("manual_watched"))

    def reveal_rating(season, index):
        if not spoiler_guard or whole_manual:
            return True
        item = local.get(season, {}).get(index)
        return bool(item and item.get("path") and
                    not spoilers.hidden(item, view.get("kind"), True, revealed))

    facts = {season: metadata.episode_season_snapshot(raw, season) for season in visible}
    max_episode = max((number(value) for season in visible
                       for value in (set(local.get(season, {}))
                                     | set(facts[season].get("episodes") or {})
                                     | set(facts[season].get("roster") or {}))), default=0)
    # A season with no discovered episodes has no invented rows.
    last_episode_offset = max(0, ((max_episode - 1) // EPISODES_PER_PAGE) * EPISODES_PER_PAGE)
    episode_offset = min(last_episode_offset, max(0, number(episode_offset)))
    rows = []
    for index in range(episode_offset + 1, min(max_episode + 1, episode_offset + EPISODES_PER_PAGE + 1)):
        cells = []
        for season in visible:
            key = str(index)
            cached = facts[season]
            entry = (cached.get("episodes") or {}).get(key)
            roster = cached.get("roster")
            local_episode = local.get(season, {}).get(index)
            known = entry is not None or (isinstance(roster, dict) and key in roster)
            day = air_date(roster.get(key)) if isinstance(roster, dict) else ""
            if day and day > today:
                cell = {"state": "future", "date": day}
            elif (known or local_episode) and not reveal_rating(season, index):
                cell = {"state": "hidden"}
            elif isinstance(entry, dict):
                score = entry.get("rating")
                if isinstance(score, (int, float)) and not isinstance(score, bool) and math.isfinite(score) and 0 < score <= 10:
                    cell = {"state": "rated", "rating": float(score), "text": f"{score:.1f}",
                            "source": entry.get("source") or "TMDB", "votes": number(entry.get("votes"))}
                else:
                    cell = {"state": "unrated"}
            elif known:
                cell = {"state": "unrated"}
            elif isinstance(roster, dict) and local_episode is None:
                cell = {"state": "absent"}
            else:
                cell = {"state": "unknown"}
            cells.append(cell)
        rows.append({"episode": index, "cells": cells})
    # Season averages use all cached, valid aired ratings, not merely the
    # visible page. An aggregate is safe only when every contributing score
    # passes the same visibility rule as its individual cell.
    averages = []
    for season in visible:
        scores = []
        cached = facts[season]
        roster = cached.get("roster") or {}
        for key, entry in (cached.get("episodes") or {}).items():
            index = number(key)
            if index <= 0 or not isinstance(entry, dict):
                continue
            day = air_date(roster.get(key)) if isinstance(roster, dict) else ""
            score = entry.get("rating")
            if (day and day > today) or isinstance(score, bool):
                continue
            if isinstance(score, (int, float)) and math.isfinite(score) and 0 < score <= 10:
                if not reveal_rating(season, index):
                    scores = []
                    break
                scores.append(float(score))
        if scores:
            average = sum(scores) / len(scores)
            averages.append({"rating": average, "text": f"{average:.1f}", "count": len(scores)})
        else:
            averages.append({})
    return {"seasons": visible, "rows": rows, "seasonAverages": averages, "seasonCount": len(seasons),
            "seasonOffset": season_offset, "episodeOffset": episode_offset,
            "episodeCount": max_episode}
