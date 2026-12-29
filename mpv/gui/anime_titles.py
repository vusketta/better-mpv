"""Resolve anime search aliases without network, UI language, or title-based joins."""
import re
import unicodedata


def title(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 1024:
        return ""
    text = " ".join(value.replace("\x00", " ").split())
    if (text.upper() in ("N/A", "NONE", "NULL") or "://" in text or "\\" in text
            or text.startswith("/") or re.match(r"^[A-Za-z]:/", text)):
        return ""
    return text[:200]


def _scripts(name):
    return {unicodedata.name(ch, "").partition(" ")[0] for ch in name if ch.isalpha()}


def localized(value, lang):
    name = title(value)
    scripts = _scripts(name)
    # A provider may echo the Japanese native name even in an EN/RU field.
    # An explicitly localized international brand or numeric title is valid.
    if not scripts:
        return name if any(ch.isdigit() for ch in name) else ""
    allowed = {"LATIN", "CYRILLIC"} if lang == "ru" else {"LATIN"}
    return name if scripts <= allowed else ""


def translations(details, media_type, media_id):
    """TMDB's appended translations carry their own language and country codes."""
    key = "name" if media_type == "tv" else "title"
    payload = details.get("translations")
    same = isinstance(payload, dict) and ("id" not in payload or
                                          (type(payload["id"]) is int and payload["id"] == media_id))
    rows = payload.get("translations") if same else None
    aliases, rank = {}, {}
    complete = isinstance(rows, list)
    for row in rows if isinstance(rows, list) else ():
        if not isinstance(row, dict) or not isinstance(row.get("data"), dict) or not isinstance(row.get("iso_639_1"), str):
            complete = False
            continue
        lang = row.get("iso_639_1")
        if lang not in ("ru", "en"):
            continue
        name = localized(row["data"].get(key), lang)
        priority = 2 if row.get("iso_3166_1") == {"ru": "RU", "en": "US"}[lang] else 1
        if lang == "ru" and _script(name) == "ru":
            priority += 2
        if name and priority > rank.get(lang, 0):
            aliases[lang], rank[lang] = name, priority
    lang = details.get("original_language")
    original = localized(details.get("original_" + key), lang)
    if lang in ("ru", "en") and original:
        if lang == "ru" and _script(original) == "ru" and _script(aliases.get("ru", "")) == "en":
            aliases["ru"] = original
        else:
            aliases.setdefault(lang, original)
    return aliases, complete


def for_card(entry, other, media_type):
    """Use only the alternate locale for the exact same provider identity."""
    media_id = entry.get("tmdb_id")
    if type(media_id) is not int or media_id <= 0:
        return {}, []
    kind = entry.get("media_type", media_type)
    aliases, candidates = {}, []
    for item in (entry, other):
        if (not isinstance(item, dict) or type(item.get("tmdb_id")) is not int
                or item["tmdb_id"] != media_id or item.get("media_type", media_type) != kind):
            continue
        saved = item.get("search_titles")
        for lang in ("ru", "en"):
            name = localized(saved.get(lang), lang) if isinstance(saved, dict) else ""
            if name and (lang not in aliases or (lang == "ru" and _script(name) == "ru"
                                                    and _script(aliases[lang]) == "en")):
                aliases[lang] = name
        # Legacy titles are only script-based candidates: a RU cache entry can
        # hold an English fallback, and a display override isn't a translation.
        name = title(item.get("title"))
        if name and name not in candidates:
            candidates.append(name)
    return aliases, candidates


def _script(name):
    scripts = _scripts(name)
    if not scripts:
        return ""
    if scripts <= {"LATIN", "CYRILLIC"}:
        return "ru" if "CYRILLIC" in scripts else "en"
    return ""


def resolve(view, provider, bound=None):
    """Prefer confirmed translations, then an explicitly linked or local alias."""
    lang = "ru" if provider == "rutracker" else "en"
    aliases = view.get("searchTitles") or {}
    bound = bound if isinstance(bound, dict) else {}
    official = localized(aliases.get(lang), lang) or (localized(bound.get("english"), lang) if lang == "en" else "")
    if official:
        # Some RU responses echo an international name. Prefer a Cyrillic
        # provider title for this exact identity, or an explicit local label.
        if lang == "ru" and _script(official) == "en":
            for value in [*(view.get("searchAliases") or []), view.get("manualTitle"),
                          view.get("displayTitle"), view.get("folder")]:
                for part in re.split(r"\s+[|/]\s+", title(value)):
                    if _script(part) == "ru":
                        return part, ""
        return official, ""
    candidates = [*(view.get("searchAliases") or []), view.get("displayTitle"),
                  view.get("manualTitle"), view.get("folder"), view.get("originalTitle"),
                  aliases.get("en"), bound.get("english"), bound.get("romaji"), aliases.get("ru")]
    alternate = neutral = ""
    for candidate in candidates:
        name = title(candidate)
        # When a local label explicitly supplies multiple names, prefer the
        # requested script. Do not split real titles such as "Fate/stay night".
        for part in re.split(r"\s+[|/]\s+", name):
            script = _script(part)
            if script == lang:
                return part, ""
            if part.isdecimal() and not neutral:
                neutral = part
            elif script and not alternate:
                alternate = part
    if neutral:
        return neutral, ""
    return (alternate, "alternate") if alternate else ("", "empty")
