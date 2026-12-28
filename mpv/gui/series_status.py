"""Release facts are independent of playback positions and retained files."""
from datetime import date
import re

from i18n import tr

ACTIVE = ("Returning Series", "In Production", "Planned", "Pilot")
ENDED = ("Ended", "Canceled")
SPECIAL = re.compile(r"(?:^|[\W_])(?:s00e\d+|ova|ona|oad|specials?)(?:[\W_]|$)", re.I)


def number(value):
    return value if type(value) is int and value > 0 else 0


def air_date(value):
    try:
        return date.fromisoformat(value).isoformat()
    except (ValueError, TypeError):
        return ""


def episode(meta, prefix):
    season = number(meta.get(prefix + "_season"))
    index = number(meta.get(prefix + "_episode"))
    return (season, index) if season and index else None


def ongoing(meta):
    if meta.get("status") in ENDED:
        return False
    return (meta.get("status") in ACTIVE or meta.get("in_production") is True
            or meta.get("ongoing") is True or episode(meta, "next") is not None)


def release_fields(details):
    fields = {"in_production": details.get("in_production") is True}
    for prefix in ("next", "last"):
        item = details.get(prefix + "_episode_to_air")
        if isinstance(item, dict):
            fields[prefix + "_season"] = number(item.get("season_number"))
            fields[prefix + "_episode"] = number(item.get("episode_number"))
            if episode(fields, prefix):
                fields[prefix + "_air_date"] = air_date(item.get("air_date"))
    fields["ongoing"] = ongoing(dict(fields, status=details.get("status")))
    return fields


def needs_upgrade(meta):
    return ("ongoing" not in meta and meta.get("status") not in ENDED
            and bool(meta.get("episodes") or meta.get("seasons") or meta.get("status") in ACTIVE))


def classify(show, meta, today=None):
    today = today or date.today().isoformat()
    active = ongoing(meta)
    total = number(meta.get("episodes"))
    regular, available, finished = set(), set(), set()
    unknown = False
    files = show.get("episodes") or []
    for ep in files:
        if SPECIAL.search(ep.get("filename") or ""):
            continue
        key = number(ep.get("season")), number(ep.get("episode"))
        if not all(key):
            unknown = True
            continue
        regular.add(key)
        if not ep.get("missing"):
            available.add(key)
        if (ep.get("progress") or {}).get("finished"):
            finished.add(key)

    # Unnumbered files and split/absolute numbering cannot prove a gap.
    comparable = bool(regular) and not unknown
    last = episode(meta, "last")
    last_date = air_date(meta.get("last_air_date"))
    next_date = air_date(meta.get("next_air_date")) if active and episode(meta, "next") else ""
    if next_date < today:
        next_date = ""
    latest = max(regular, default=(0, 0))
    new = bool(comparable and last and last_date and last_date <= today and last > latest
               and (last[0] == latest[0] or last == (latest[0] + 1, 1)))
    local_done = bool(files) and show.get("watched_count", 0) == len(files)
    if comparable:
        caught_up = bool(available) and available <= finished
        incomplete = total > len(regular) or bool(regular - available - finished)
        watched = regular <= finished
    else:
        caught_up = watched = local_done
        # A known total above even the raw file count is a safe lower bound.
        incomplete = total > len(files)
    completed = watched and not active and not new and not incomplete
    state = ("new" if new else "scheduled" if next_date else "ongoing" if active
             else "incomplete" if incomplete else "ended" if meta.get("status") in ENDED else "unknown")
    return dict(ongoing=active, completed=completed, caughtUp=caught_up, hasNewEpisodes=new,
                seriesTotal=total, nextAirDate=next_date, releaseState=state,
                regularWatched=len(finished), regularAvailable=len(available), comparable=comparable)


def describe(progress, status):
    if not progress:
        return
    count, total = status["regularWatched"], status["seriesTotal"]
    known = status["comparable"] and total > count
    fraction = f"{count}/{total}" if known else ""
    percent = min(99, round(100 * count / total)) if known else 0
    if progress["resumeKind"] == "next" and progress["barGreen"] and (known or status["ongoing"]):
        # Keep the actual next playback target, but show series progress.
        progress.update(percentBar=percent, remainingLabel=fraction, barGreen=False)
        return
    if progress["resumeKind"] != "restart" or not status["caughtUp"]:
        return
    state = status["releaseState"]
    short = ""
    if state == "ended" and status["completed"]:
        label = tr("Просмотрено")
    elif state == "new":
        label = tr("Есть новые серии")
    elif state == "scheduled":
        when = date.fromisoformat(status["nextAirDate"]).strftime("%d.%m.%Y")
        label = tr("Следующая серия · {}").format(when)
        short = tr("Серия · {}").format(when)
    elif state == "ongoing":
        label = tr("Ждём продолжения")
    elif state == "incomplete" and known:
        label = tr("Доступно {} из {} серий").format(status["regularAvailable"], total)
    else:
        label = tr("Все доступные серии просмотрены")
        short = tr("Просмотрено") if status["completed"] else tr("В процессе")
    done = status["completed"]
    if done:
        fraction, percent = "100%", 100
    progress.update(caption=label, statusLine=label, cardStatus=short or label, remainingLabel=fraction,
                    percentBar=percent, barGreen=done)
