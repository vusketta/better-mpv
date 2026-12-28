"""Stable bookmark priority preferences, independent of Qt and playback."""
PRIORITIES = ("low", "normal", "high")
DEFAULT = "normal"
SORTS = ("title", "priority")
OPTION = "watchlist_priorities"
ORDER = "watchlist_sort"


def priorities(raw):
    if not isinstance(raw, dict):
        return {}
    return {key: value for key, value in raw.items()
            if isinstance(key, str) and 0 < len(key) <= 200 and value in PRIORITIES}


def rank(value):
    return PRIORITIES.index(value) if value in PRIORITIES else 1


def resolved(members, raw, aliases):
    saved = priorities(raw)
    result = {}
    for key in members:
        target = aliases.get(key, key)
        value = saved.get(key, DEFAULT)
        if target not in result or rank(value) > rank(result[target]):
            result[target] = value
    return result
