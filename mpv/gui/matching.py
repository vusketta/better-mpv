"""Match one saved title to one available release using local data only."""
from collections import Counter, defaultdict
import re

from tmdb import normalize_title


def release(show, meta):
    folder = normalize_title(show["folder"].replace("_", " "))
    if not show.get("manual"):
        folder = re.split(r"\b(?:2160p|1080p|720p|4k|bluray|blu ray|web dl|webrip)\b", folder)[0].strip()
        if show["kind"] != "movie":
            folder = re.sub(r" (?:s|season |сезон )\d{1,2}$", "", folder)
    year = re.fullmatch(r"(.+) ((?:18|19|20|21)\d\d)", folder)
    names = {normalize_title(meta.get(k)) for k in ("title", "original_title")}
    names.add(year[1] if year else folder)
    ref = str(meta.get("tmdb_id") or "")
    ref = ref if ref.isdecimal() and ref != "0" else ""
    return ref, str(meta.get("year") or (year[2] if year else "")), names - {""}


def matches(shows, cached):
    entries = [s for s in shows if s.get("manual") and not s.get("pending_link")]
    if not entries:
        return {}
    reserved = {s.get("pending_link") for s in shows}
    refs, titles = defaultdict(set), defaultdict(dict)
    for show in shows:
        if show.get("manual") or show.get("missing") or show.get("offline") or show.get("linked_id"):
            continue
        if show["id"] in reserved or not any(not e.get("missing") for e in show["episodes"]):
            continue
        ref, year, names = release(show, cached(show) or {})
        if ref:
            refs[show["kind"], ref].add(show["id"])
        if year:
            for name in names:
                titles[show["kind"], year, name][show["id"]] = ref

    candidates = {}
    for entry in entries:
        ref, year, names = release(entry, cached(entry) or {})
        keys = refs.get((entry["kind"], ref), set())
        method = "tmdb"
        if not keys and year:
            method = "title"
            keys = {key for name in names
                    for key, other in titles.get((entry["kind"], year, name), {}).items()
                    if not (other and ref)}
        if len(keys) == 1:
            key = next(iter(keys))
            if key not in entry.get("rejected", ()):
                candidates[entry["id"]] = key, method
    counts = Counter(key for key, _ in candidates.values())
    return {entry: pair for entry, pair in candidates.items() if counts[pair[0]] == 1}
