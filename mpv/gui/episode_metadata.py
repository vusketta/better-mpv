"""Normalize season metadata without touching network, files, service state or the clock."""
from typing import Any

import series_status
from config import parse_float, parse_int


def clean_title(value: Any) -> str:
    """Нормализовать название эпизода; пустые и N/A не считаются названием."""
    if not isinstance(value, str):
        return ""
    text = " ".join(value.replace("\x00", " ").split())
    if not text or text.upper() in ("N/A", "NONE", "NULL"):
        return ""
    return text[:200]


def omdb_rows(listed: list) -> dict[str, Any]:
    episodes: dict[str, dict[str, Any]] = {}
    unrated: list[int] = []
    for item in listed:
        if not isinstance(item, dict):
            continue
        try:
            number = int(str(item.get("Episode") or "").strip())
        except (TypeError, ValueError):
            continue
        if number <= 0:
            continue
        entry: dict[str, Any] = {}
        title = clean_title(item.get("Title"))
        if title:
            entry["title"] = title
        rating = parse_float(str(item.get("imdbRating") or "").replace(",", "."), -1.0)
        if 0 < rating <= 10:
            votes_text = str(item.get("imdbVotes") or "").replace(",", "").strip()
            votes = max(0, parse_int(votes_text, 0)) if votes_text and votes_text.upper() != "N/A" else 0
            entry.update({
                "rating": round(rating, 1), "votes": votes, "source": "IMDb",
            })
        else:
            unrated.append(number)
        if entry:
            episodes[str(number)] = entry
    return {"episodes": episodes, "unrated": unrated}


def _tmdb_episode_title(item: dict[str, Any], clean) -> str:
    for field in ("name", "original_name"):
        title = clean(item.get(field))
        if title:
            return title
    return ""


def tmdb_episode_titles(listed: list, *, clean=clean_title) -> tuple[list[dict[str, Any]], dict[int, str], set[int]]:
    """Keep ordered provider rows, last duplicate title and the existing EN fallback trigger."""
    raw_episodes = [item for item in listed if isinstance(item, dict)]
    titles: dict[int, str] = {}
    for item in raw_episodes:
        number = parse_int(item.get("episode_number"), 0)
        if number > 0:
            titles[number] = _tmdb_episode_title(item, clean)
    missing = {
        number for item in raw_episodes
        for number in (parse_int(item.get("episode_number"), 0),)
        if number > 0 and "name" in item and not clean(item.get("name"))
        and not titles.get(number)
    }
    return raw_episodes, titles, missing


def tmdb_english_titles(listed: list, titles: dict[int, str], missing: set[int], *, clean=clean_title) -> dict[int, str]:
    """Fill only requested missing titles; the first nonempty EN duplicate wins."""
    result = dict(titles)
    for item in listed:
        if not isinstance(item, dict):
            continue
        number = parse_int(item.get("episode_number"), 0)
        if number in missing and not result.get(number):
            result[number] = _tmdb_episode_title(item, clean)
    return result


def tmdb_episode_rows(raw_episodes: list[dict[str, Any]], titles: dict[int, str]) -> dict[str, dict[str, Any]]:
    """Project votes, ratings and still paths from the original localized rows only."""
    episodes: dict[str, dict[str, Any]] = {}
    for item in raw_episodes:
        number = parse_int(item.get("episode_number"), 0)
        if number <= 0:
            continue
        entry: dict[str, Any] = {"still_path": str(item.get("still_path") or "")}
        title = titles.get(number) or ""
        if title:
            entry["title"] = title
        rating = parse_float(item.get("vote_average"), -1.0)
        votes = max(0, parse_int(item.get("vote_count"), 0))
        if 0 < rating <= 10 and votes > 0:
            entry["rating"] = round(rating, 1)
            entry["votes"] = votes
        episodes[str(number)] = entry
    return episodes


def tmdb_episode_roster(raw_episodes: list[dict[str, Any]]) -> dict[str, str]:
    """Preserve provider numbers and dates, including unknown dates; never invent episodes."""
    return {str(parse_int(item.get("episode_number"), 0)): series_status.air_date(item.get("air_date"))
            for item in raw_episodes if parse_int(item.get("episode_number"), 0) > 0}


def tmdb_still_jobs(tmdb_id: int, season: int, episodes: dict[str, Any],
                    only: list[int] | None = None) -> list[tuple[str, str, str]]:
    """Select still download work without reading files or touching service state."""
    if tmdb_id <= 0 or not episodes:
        return []
    wanted = {int(x) for x in (only or []) if int(x) > 0}
    jobs: list[tuple[str, str, str]] = []
    for raw_number, item in episodes.items():
        if not isinstance(item, dict):
            continue
        still_path = str(item.get("still_path") or "")
        if not still_path.startswith("/"):
            continue
        number = parse_int(raw_number, 0)
        if number <= 0 or (wanted and number not in wanted):
            continue
        filename = f"still_{int(tmdb_id)}_{int(season)}_{number}.jpg"
        jobs.append((str(number), still_path, filename))
    return jobs

def merge_ratings(omdb_result: dict | None, tmdb_data: dict | None, *, imdb_id: str,
                  stills: dict[str, str], local_episodes: list[int], tmdb_expected: bool,
                  updated: int) -> dict[str, Any] | None:
    """Prefer IMDb scores, supplement TMDB titles/roster, attach only preselected stills."""
    tmdb_loaded = tmdb_data is not None
    tmdb_eps = (tmdb_data or {}).get("episodes") or {}
    roster = (tmdb_data or {}).get("roster")
    tmdb_checked = tmdb_loaded or not tmdb_expected
    if omdb_result is not None:
        episodes: dict[str, dict[str, Any]] = {}
        for raw_number, raw_item in (omdb_result.get("episodes") or {}).items():
            if isinstance(raw_item, dict):
                episodes[str(raw_number)] = dict(raw_item)
        for number in omdb_result.get("unrated") or []:
            episodes.setdefault(str(number), {})
        # Сохраняем IMDb, дополняем отсутствующие оценки для известных серий.
        needed = set(local_episodes) | set(omdb_result.get("unrated") or [])
        if isinstance(roster, dict):
            needed.update(parse_int(number, 0) for number in roster)
        for raw_number, item in tmdb_eps.items():
            if not isinstance(item, dict):
                continue
            number = parse_int(raw_number, 0)
            if number <= 0:
                continue
            episode_key = str(number)
            entry = episodes.get(episode_key)
            if not isinstance(entry, dict):
                entry = {}
            title = clean_title(item.get("title"))
            if title:
                entry["title"] = title
            current_rating = parse_float(entry.get("rating"), -1.0) if entry else -1.0
            if not (0 < current_rating <= 10) and number in needed and item.get("rating"):
                entry.update({
                    "rating": item["rating"],
                    "votes": int(item.get("votes") or 0),
                    "source": "TMDB",
                })
            if entry:
                episodes[episode_key] = entry
        for number, filename in stills.items():
            entry = episodes.get(str(number))
            if not isinstance(entry, dict):
                entry = {}
                episodes[str(number)] = entry
            entry["still"] = filename
        return {
            "updated": updated, "episodes": episodes,
            "source": "omdb", "imdb_id": imdb_id,
            "stills_checked": tmdb_checked, "titles_checked": tmdb_checked,
            **({"roster": roster} if isinstance(roster, dict) else {}),
        }
    if tmdb_loaded:
        episodes = {}
        for number, item in tmdb_eps.items():
            if not isinstance(item, dict):
                continue
            entry: dict[str, Any] = {}
            title = clean_title(item.get("title"))
            if title:
                entry["title"] = title
            if item.get("rating"):
                entry.update(rating=item["rating"], votes=int(item.get("votes") or 0), source="TMDB")
            if number in stills:
                entry["still"] = stills[number]
            if entry:
                episodes[str(number)] = entry
        if episodes or isinstance(roster, dict):
            return {
                "updated": updated, "episodes": episodes, "source": "tmdb",
                "imdb_id": imdb_id, "stills_checked": True, "titles_checked": True,
                **({"roster": roster} if isinstance(roster, dict) else {}),
            }
    return None

def season_list(seasons: Any) -> list[int]:
    if isinstance(seasons, (int, float, str)):
        seasons = [seasons]
    result: list[int] = []
    for value in seasons or []:
        if isinstance(value, bool):
            continue
        try:
            season = int(value)
        except (TypeError, ValueError):
            continue
        if season < 0 or season in result:
            continue
        result.append(season)
    return result

def rating(raw):
    rating = parse_float(raw.get("rating"), -1.0)
    if not (0 < rating <= 10):
        return None
    return {"rating": round(rating, 1), "votes": max(0, parse_int(raw.get("votes"), 0)),
            "source": str(raw.get("source") or "TMDB")}

def local_episode_map(show: dict[str, Any]) -> dict[int, list[int]]:
    result: dict[int, list[int]] = {}
    for ep in show.get("episodes") or []:
        if not isinstance(ep, dict):
            continue
        try:
            season = int(ep.get("season") or 0)
            episode = int(ep.get("episode") or 0)
        except (TypeError, ValueError):
            continue
        if season < 0 or episode <= 0:
            continue
        numbers = result.setdefault(season, [])
        if episode not in numbers:
            numbers.append(episode)
    return result

def valid_imdb_id(value: Any) -> str:
    text = str(value or "").strip()
    if len(text) > 2 and text[:2] == "tt" and text[2:].isdigit():
        return text
    return ""
