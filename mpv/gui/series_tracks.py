"""Per-series track identity and fallback policy. No paths or mpv IDs as identity."""
from __future__ import annotations

import re
import unicodedata

# Matroska files mix ISO 639-1, 639-2/T and bibliographic tags.
_LANGUAGES = {
    "rus": "ru", "eng": "en", "jpn": "ja", "ukr": "uk",
    "fra": "fr", "fre": "fr", "deu": "de", "ger": "de",
    "zho": "zh", "chi": "zh", "kor": "ko", "spa": "es",
    "ita": "it", "por": "pt", "pol": "pl", "tur": "tr",
    "ara": "ar", "heb": "he", "hin": "hi", "ces": "cs",
    "cze": "cs", "nld": "nl", "dut": "nl", "ron": "ro",
    "rum": "ro", "swe": "sv", "nor": "no", "fin": "fi",
    "dan": "da", "hun": "hu", "ell": "el", "gre": "el",
    "vie": "vi", "tha": "th", "ind": "id",
}
_FLAGS = ("forced", "external", "hearing-impaired", "visual-impaired", "commentary")


def text(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split()) if isinstance(value, str) else ""


def language(value):
    code = text(value).replace("_", "-").split("-")[0]
    return _LANGUAGES.get(code, code) if code not in ("und", "unknown", "mis", "zxx") else ""


def identity(track):
    return [language(track.get("lang")), text(track.get("title")), text(track.get("codec")),
            *[bool(track.get(flag)) for flag in _FLAGS]]


def _positive_id(value):
    return type(value) is int and value > 0


def track_for(tracks, kind, value):
    if not _positive_id(value) or not isinstance(tracks, list):
        return None
    return next((t for t in tracks if isinstance(t, dict) and t.get("type") == kind and
                 t.get("id") == value), None)


def preference_for(tracks, kind, value):
    if kind == "sub" and value == "no":
        return {"id": "no"}
    track = track_for(tracks, kind, value)
    if track is not None:
        return {"id": value, "key": identity(track)}
    return None


def selected(raw, kind):
    value = raw.get("aid" if kind == "audio" else "sid")
    if kind == "sub" and (value == "no" or value is False):
        value = "no"
    return preference_for(raw.get("tracks"), kind, value)


def clean(saved):
    """Read v1's five-field keys without changing any stored journal row."""
    if not isinstance(saved, dict):
        return {}
    result = {}
    for kind in ("audio", "sub"):
        pref = saved.get(kind)
        if not isinstance(pref, dict):
            continue
        if kind == "sub" and pref.get("id") == "no":
            result[kind] = {"id": "no"}
            continue
        key = pref.get("key")
        if (not _positive_id(pref.get("id")) or not isinstance(key, list) or len(key) not in (5, 8)
                or not all(isinstance(v, str) and len(v) <= 4096 for v in key[:3])
                or not all(type(v) is bool for v in key[3:])):
            continue
        result[kind] = {"id": pref["id"], "key": [language(key[0]), text(key[1]), text(key[2]), *key[3:]]}
    if type(saved.get("visibility")) is bool:
        result["visibility"] = saved["visibility"]
    return result


def _candidates(tracks, kind):
    return [t for t in tracks if isinstance(t, dict) and t.get("type") == kind and
            _positive_id(t.get("id"))] if isinstance(tracks, list) else []


def resolve(tracks, kind, pref):
    """A missing or ambiguous identity is not evidence that a different track is wanted."""
    pref = clean({kind: pref}).get(kind)
    if not pref:
        return None
    if pref["id"] == "no":
        return "no"
    old = pref["key"]
    matches = []
    for track in _candidates(tracks, kind):
        key = identity(track)
        # Match meaningful language/title plus role; codecs may change from episode to episode.
        if old[3:] != key[3:len(old)] or (old[0] and key[0] and old[0] != key[0]):
            continue
        if old[1]:
            if old[1] != key[1]:
                continue
        elif not old[0] or old[0] != key[0]:
            continue
        matches.append((track, key))
    if len(matches) == 1:
        return matches[0][0]["id"]
    # A unique codec may distinguish otherwise equal metadata. Never use a previous ID.
    exact_codec = [track for track, key in matches if old[2] and key[2] == old[2]]
    return exact_codec[0]["id"] if len(exact_codec) == 1 else None


def _is_russian(track):
    lang = language(track.get("lang"))
    if lang:
        return lang == "ru"
    return bool(re.search(r"\b(?:russian|rus|русск(?:ий|ая|ое)|рус)\b", text(track.get("title"))))


def fallback_audio(tracks, aid):
    russian = [t for t in _candidates(tracks, "audio") if _is_russian(t)]
    if not russian:
        return "auto"  # Respect mpv's configured language/default selection.
    return min(russian, key=lambda t: (bool(t.get("commentary")), bool(t.get("visual-impaired")),
                                      t["id"] != aid, not bool(t.get("default")), t["id"]))["id"]


def choices(tracks, saved, aid):
    """Only fields with a previous preference are returned."""
    options = clean(saved)
    result = {}
    if "audio" in options:
        track_id = resolve(tracks, "audio", options["audio"])
        result["audio"] = track_id if track_id is not None else fallback_audio(tracks, aid)
    if "sub" in options:
        track_id = resolve(tracks, "sub", options["sub"])
        result["sub"] = track_id if track_id is not None else "no"
    if "visibility" in options:
        result["visibility"] = options["visibility"]
    elif "sub" in result and result["sub"] != "no":
        result["visibility"] = True
    return result


def catalog(raw):
    tracks = raw.get("tracks")
    return tuple(sorted((t["type"], t["id"], tuple(identity(t))) for kind in ("audio", "sub")
                        for t in _candidates(tracks, kind)))


def current(raw):
    result = {kind: selected(raw, kind) for kind in ("audio", "sub")}
    result["visibility"] = raw.get("sub_visibility")
    return result


def changed(before, after):
    """Compare actual selections, not flags/metadata refreshed by demuxers."""
    changes = {}
    for kind in ("audio", "sub"):
        old, new = before.get(kind), after.get(kind)
        if old and new and old["id"] != new["id"]:
            changes[kind] = new
    if type(after.get("visibility")) is bool and before.get("visibility") != after["visibility"]:
        changes["visibility"] = after["visibility"]
    return changes
