"""Pure URL validation and stable title keys for local download preferences."""
import re
import anime_titles
from urllib.parse import urlsplit, urlencode

DEFAULT_SOURCE = "piratebay"
SOURCES = ("piratebay", "rutracker")
PREFERENCES = "download_links"
SOURCE_OPTION = "download_source"
KEY = re.compile(r"(?:manual:[A-Za-z0-9_-]{1,48}|show:[0-9a-f]{12}|tmdb:(?:movie|tv):[1-9][0-9]{0,15})")


def pick_key(kind, url):
    """Use a provider identity, not a title or a download URL, for TMDB picks."""
    match = re.fullmatch(r"https://www[.]themoviedb[.]org/(movie|tv)/([1-9][0-9]{0,15})", str(url or ""))
    if kind not in ("movie", "series", "anime") or not match or (kind == "movie") != (match[1] == "movie"):
        return ""
    return f"manual:pick-{match[1]}-{match[2]}"


def pick_identity(show):
    key = str(show.get("linked_id") or show.get("linkedId") or show.get("id") or "")
    match = re.fullmatch(r"manual:pick-(movie|tv)-([1-9][0-9]{0,15})", key)
    if not match or (show.get("kind") == "movie") != (match[1] == "movie"):
        return 0
    return int(match[2])


def web_url(raw, *, allow_bare=False):
    """Only explicit web URLs, never shell commands, credentials or other schemes."""
    text = str(raw or "").strip()
    if not text:
        return ""
    if len(text) > 2048 or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in text) or chr(92) in text:
        return None
    if allow_bare and "://" not in text:
        text = "https://" + text
    if len(text) > 2048:
        return None
    try:
        parts = urlsplit(text)
        if (parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None
                or parts.password is not None or not parts.netloc):
            return None
        if any(ch in parts.netloc for ch in "%<>"):
            return None
        if parts.port is not None and not 1 <= parts.port <= 65535:
            return None
    except (ValueError, UnicodeError):
        return None
    return text


def source(value):
    return value if value in SOURCES else DEFAULT_SOURCE


def saved_links(options):
    value = options.get(PREFERENCES)
    return dict(value) if isinstance(value, dict) else {}


def manual_key(view):
    key = str(view.get("linkedId") or (view.get("id") if view.get("manual") else "") or "")
    return key if KEY.fullmatch(key) and key.startswith("manual:") else ""


def tmdb_type(view):
    # Use the actual provider media type when present. Legacy metadata requests
    # were /movie for movie folders and /tv for series/anime folders.
    value = view.get("tmdbType")
    return value if value in ("movie", "tv") else ("movie" if view.get("kind") == "movie" else "tv")


def tmdb_id(view):
    value = view.get("tmdbId")
    return value if type(value) is int and 0 < value < 10**16 else pick_identity(view)


def scanned_keys(view):
    keys = []
    value = tmdb_id(view)
    if value:
        keys.append(f"tmdb:{tmdb_type(view)}:{value}")
    local = "show:" + str(view.get("id") or "")
    if KEY.fullmatch(local):
        keys.append(local)
    return keys


def custom_url(view, options):
    manual = manual_key(view)
    url = web_url(view.get("manualUrl")) if manual else ""
    if url:
        return url
    saved = saved_links(options)
    # A cleared linked entry falls back to search without erasing any previous
    # scanned-title link; that link remains available when unlinked.
    if manual and manual in saved:
        return web_url(saved[manual]) or ""
    if not view.get("manual"):
        for key in scanned_keys(view):
            if key in saved:
                return web_url(saved[key]) or ""
    return ""


def tmdb_url(view, clean_query):
    value = tmdb_id(view)
    if value:
        return f"https://www.themoviedb.org/{tmdb_type(view)}/{value}"
    title = clean_query(view.get("displayTitle") or view.get("originalTitle") or view.get("folder"))
    return "https://www.themoviedb.org/search?" + urlencode({"query": title}) if title else ""


def search_query(view, provider, *, card=False, bound=None):
    if view.get("kind") == "anime":
        title, fallback = anime_titles.resolve(view, provider, bound)
    else:
        first = view.get("originalTitle") if card and provider == "piratebay" else view.get("displayTitle")
        title, fallback = str(first or view.get("displayTitle") or view.get("originalTitle") or view.get("folder") or ""), ""
    year = str(view.get("yearText") or "")
    # For movies a verified year is useful for distinguishing remakes; avoid
    # imposing a premiere year on searches for later TV/anime seasons.
    if card and title and tmdb_type(view) == "movie" and re.fullmatch(r"[0-9]{4}", year) and not re.search(r"(?<![0-9])" + year + r"(?![0-9])", title):
        title += " " + year
    return title.strip(), fallback


def search_title(view, provider):
    return search_query(view, provider, card=True)[0]
