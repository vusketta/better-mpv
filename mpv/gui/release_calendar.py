"""Personal TMDB and AniList calendar. Only exact, unique local matches can be played."""
from datetime import datetime
import time

import series_status as status


FIELDS = ("media", "first", "season", "episode", "localSeason", "localEpisode")


def valid_link(link):
    return (isinstance(link, dict) and set(link) == set(FIELDS)
            and all(type(link[k]) is int and 0 < link[k] <= (2147483647 if k == "media" else 99999)
                    for k in FIELDS))


def link_for(show, links):
    if show.get("kind") == "anime" and links:
        return links.get(show["id"]) or links.get(show.get("linked_id"))
    return None


def local_pair(pair, link):
    if link and pair[0] == link["season"] and pair[1] >= link["episode"]:
        return link["localSeason"], link["localEpisode"] + pair[1] - link["episode"]
    return pair


def tracking_keys(show, meta):
    """Prefer the TMDB series, then a linked manual record or local library ID."""
    if status.number(meta.get("tmdb_id")):
        yield f"tv:{meta['tmdb_id']}"
    if show.get("linked_id"):
        yield show["linked_id"]
    yield show["id"]


def tracked(show, meta, preferences):
    return next((preferences[key] for key in tracking_keys(show, meta) if key in preferences), True)


def rows(shows, views, cached, preferences=None, *, links=None, cache=None, failed=(), now=None,
         local_time=datetime.fromtimestamp):
    now = time.time() if now is None else now
    today = local_time(now).date().isoformat()
    result = []
    for key, show in shows.items():
        if key not in views or show.get("kind") not in ("series", "anime"):
            continue
        meta = cached(show) or {}
        if preferences and not tracked(show, meta, preferences):
            continue
        link = link_for(show, links)
        active = status.ongoing(meta) or bool(link)
        if not active and not meta.get("schedule"):
            continue
        view = views[key]
        dates = {}
        schedule = meta.get("schedule")
        for season, episodes in (schedule if isinstance(schedule, dict) else {}).items():
            if not isinstance(episodes, dict):
                continue
            for number, day in episodes.items():
                if (all(len(str(n)) <= 5 and str(n).isdecimal() and int(n) > 0 for n in (season, number))
                        and status.air_date(day)):
                    dates[int(season), int(number)] = status.air_date(day)
        last = status.episode(meta, "last")
        for prefix in ("last", "next") if active else ("last",):
            pair = status.episode(meta, prefix)
            day = status.air_date(meta.get(prefix + "_air_date"))
            if pair and day:
                dates[pair] = day

        precise = {}
        if link:
            times = (cache or {}).get(str(link["media"]), {}).get("times", {})
            for number, stamp in times.items():
                delta = int(number) - link["first"]
                if delta < 0:
                    continue
                pair = link["season"], link["episode"] + delta
                instant = local_time(stamp)
                dates[pair] = instant.date().isoformat()
                precise[pair] = stamp
        local = {}
        for ep in show.get("episodes") or []:
            if not status.SPECIAL.search(ep.get("filename") or ""):
                pair = ep.get("season"), ep.get("episode")
                local.setdefault(pair, []).append(ep)
        base = dict(showId=key, title=view["displayTitle"], poster=view["posterUrl"],
                    kind=show["kind"], tmdbId=status.number(meta.get("tmdb_id")),
                    animeId=link["media"] if link else 0,
                    stale=bool(meta.get("schedule_error") or (link and link["media"] in failed)))
        for pair, day in dates.items():
            target = local_pair(pair, link)
            # Absolute numbering can otherwise expose one file for two seasons.
            collision = (link and pair == target and pair[0] == link["localSeason"]
                         and (pair[0] != link["season"] or pair[1] < link["episode"])
                         and pair[1] >= link["localEpisode"])
            items = [] if collision else local.get(target, [])
            if len(items) > 1:
                items = [e for e in items if e.get("path") and not e.get("missing") and not e.get("offline")]
            stamp = precise.get(pair)
            clock = local_time(stamp).strftime("%H:%M") if stamp else ""
            ep = items[0] if len(items) == 1 else {}
            progress = ep.get("progress") or {}
            path = "" if ep.get("missing") or ep.get("offline") else ep.get("path", "")
            result.append(dict(base, day=day, season=pair[0], episode=pair[1], path=path,
                               clock=clock, timestamp=stamp or 0, localSeason=target[0], localEpisode=target[1],
                               aired=stamp <= now if stamp else bool(last and pair <= last), finished=bool(progress.get("finished")),
                               started=bool((progress.get("position") or 0) > 0)))
        upcoming = any(precise[pair] > now if pair in precise else day >= today and (not last or pair > last)
                       for pair, day in dates.items())
        if active and not upcoming and meta.get("status") not in status.ENDED:
            result.append(dict(base, day="", path="", episode=0, season=0))
    return sorted(result, key=lambda row: (row["day"] or "z", row.get("timestamp") or float("inf"), row["title"], row["season"], row["episode"]))
