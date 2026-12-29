"""Personal TMDB and AniList calendar. Only exact, unique local matches can be played."""
from datetime import datetime
import time
import re

import card_links
import series_status as status


FIELDS = ("media", "first", "season", "episode", "localSeason", "localEpisode")


def valid_link(link):
    return (isinstance(link, dict) and set(link) == set(FIELDS)
            and all(type(link[k]) is int and 0 < link[k] <= (2147483647 if k == "media" else 99999)
                    for k in FIELDS))


def link_for(show, links):
    if show.get("kind") == "anime" and links:
        link = links.get(show.get("id")) or links.get(show.get("linked_id"))
        return link if valid_link(link) else None
    return None


def local_pair(pair, link):
    if link and pair[0] == link["season"] and pair[1] >= link["episode"]:
        return link["localSeason"], link["localEpisode"] + pair[1] - link["episode"]
    return pair


def anilist_identity(show, links):
    """Only explicit bindings or canonical IDs set by a provider-backed add."""
    link = link_for(show, links)
    if link:
        return link["media"]
    if show.get("kind") == "anime":
        key = str(show.get("linked_id") or show.get("id") or "")
        match = re.fullmatch(r"manual:anilist-([1-9][0-9]{0,9})", key)
        if match and int(match[1]) < 2**31:
            return int(match[1])
    return 0


def tracking_keys(show, meta, links=None):
    """Use provider namespaces and both manual/scanned aliases."""
    ident = status.number(meta.get("tmdb_id")) or card_links.pick_identity(show)
    if ident:
        category = "movie" if show.get("kind") == "movie" else "tv"
        yield f"{category}:{ident}"
    media = anilist_identity(show, links)
    if media:
        yield f"anilist:{media}"
    for key in (show.get("linked_id"), show.get("id")):
        if key:
            yield key


def preference(show, meta, preferences, links=None):
    values = [preferences[key] for key in tracking_keys(show, meta, links) if key in preferences]
    # No automatic revival through a new provider/alias after an explicit opt-out.
    return False if False in values else True if True in values else None


def interest_options(options=None):
    """Snapshot the watchlist index once for a multi-title calendar pass."""
    options = dict(options or {})
    options["watchlist"] = frozenset(options.get("watchlist") or ())
    return options


def interest_reason(show, meta, options, *, view=None):
    """An actual user action is required, not the mere presence of a folder."""
    selected = preference(show, meta, options.get("release_tracking") or {},
                          options.get("anime_links"))
    if selected is False:
        return ""
    if selected is True:
        return "follow"
    aliases = {show.get("id"), show.get("linked_id")} - {None, ""}
    if aliases.intersection(options.get("watchlist") or ()):
        return "watchlist"
    if show.get("manual") or show.get("linked_id"):
        return "saved"
    if (show.get("manual_watched") or (show.get("watched_count") or 0) > 0
            or (show.get("started_count") or 0) > 0 or any(
                (ep.get("progress") or {}).get("finished")
                or ((ep.get("progress") or {}).get("position") or 0) > 0
                for ep in (show.get("episodes") or ()))
            or ((view or {}).get("watchedCount") or 0) > 0):
        return "watched"
    ratings = options.get("myRatings") or {}
    if any(type(ratings.get(key)) is int and ratings[key] >= 6 for key in aliases):
        return "rating"
    return ""


def rows(shows, views, cached, preferences=None, *, links=None, cache=None, failed=(), now=None,
         local_time=datetime.fromtimestamp, options=None, detail=False):
    # The per-title details can always preview its schedule without following it.
    options = dict(options or {}) if detail else interest_options(options)
    if preferences is not None:
        options["release_tracking"] = preferences
    if links is not None:
        options["anime_links"] = links
    links = options.get("anime_links")
    now = time.time() if now is None else now
    today = local_time(now).date().isoformat()
    result = []
    for key, show in shows.items():
        if key not in views or show.get("kind") not in ("series", "anime"):
            continue
        meta = cached(show) or {}
        show = dict(show, id=show.get("id") or key)
        if not detail and not interest_reason(show, meta, options, view=views[key]):
            continue
        link = link_for(show, links)
        entry = (cache or {}).get(str(link["media"]), {}) if link else {}
        entry = entry if isinstance(entry, dict) else {}
        active = status.ongoing(meta) or bool(link and entry.get("status") not in ("FINISHED", "CANCELLED"))
        if not active and not meta.get("schedule") and not link:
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
        premiere_pair = None
        if link:
            # A date-only provider announcement is not an aired timestamp.
            if link["first"] == 1 and (premiere := status.air_date(entry.get("premiere"))):
                premiere_pair = link["season"], link["episode"]
                dates[premiere_pair] = premiere
            times = entry.get("times")
            for number, stamp in (times.items() if isinstance(times, dict) else ()):
                if (not isinstance(number, str) or not number.isascii() or not number.isdecimal()
                        or len(number) > 5 or type(stamp) is not int or not 0 < stamp < 4102444800):
                    continue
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
                    stale=bool(meta.get("schedule_error") or entry.get("partial") or
                               (link and link["media"] in failed)))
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
            # A date-only AniList NOT_YET_RELEASED announcement is not an
            # aired fact; an independently numbered TMDB last episode cannot
            # override the provider's premiere status.
            announcement = not stamp and pair == premiere_pair
            result.append(dict(base, day=day, season=pair[0], episode=pair[1], path=path,
                               animePremiere=announcement,
                               clock=clock, timestamp=stamp or 0, localSeason=target[0], localEpisode=target[1],
                               aired=stamp <= now if stamp else bool(not announcement and last and pair <= last and day <= today),
                               finished=bool(progress.get("finished")),
                               started=bool((progress.get("position") or 0) > 0)))
        # TMDB's series details may know a season premiere before it lists
        # any episode dates. Represent the real date without inventing E1.
        season_announced = False
        season_dates = meta.get("season_air_dates")
        for raw, value in (season_dates.items() if isinstance(season_dates, dict) else ()):
            if (not isinstance(raw, str) or not raw.isascii() or not raw.isdecimal()
                    or len(raw) > 5 or not int(raw)):
                continue
            season, day = int(raw), status.air_date(value)
            if (not active or day < today or (last and season <= last[0]) or (season, 1) in dates
                    or any(pair[0] == season and when == day for pair, when in dates.items())):
                continue
            result.append(dict(base, day=day, season=season, episode=0, localSeason=season,
                               localEpisode=0, path="", clock="", timestamp=0, aired=False, started=False,
                               finished=False, seasonPremiere=True))
            season_announced = True
        upcoming = season_announced or any(precise[pair] > now if pair in precise else
                       day >= today and (pair == premiere_pair or not last or pair > last)
                       for pair, day in dates.items())
        if active and not upcoming and meta.get("status") not in status.ENDED:
            result.append(dict(base, day="", path="", episode=0, season=0))
    return sorted(result, key=lambda row: (row["day"] or "z", row.get("timestamp") or float("inf"), row["title"], row["season"], row["episode"]))
