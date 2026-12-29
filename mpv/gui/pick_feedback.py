"""Durable, bounded recommendation feedback; no titles, paths or provider requests."""
import hashlib
import re
import time

SKIP_OPTION = "pickSkips"
SKIP_TTL = 30 * 86400
MAX_SKIPS = 1024
_PROVIDER = re.compile(r"https://www[.]themoviedb[.]org/(movie|tv)/([1-9][0-9]{0,15})")
_MANUAL_PICK = re.compile(r"manual:pick-(movie|tv)-([1-9][0-9]{0,15})")
_FINGERPRINT = re.compile(r"[0-9a-f]{24}")


def provider_key(value):
    m = _PROVIDER.fullmatch(value) if isinstance(value, str) else None
    return f"tmdb:{m[1]}:{m[2]}" if m else ""


def aliases(keys):
    """Preserve old stable IDs, including legacy URL and manual-pick preferences."""
    result = set()
    for key in keys:
        if not isinstance(key, str) or not 0 < len(key) <= 160:
            continue
        result.add(key)
        match = _MANUAL_PICK.fullmatch(key) if key.startswith("manual:pick-") else None
        canonical = (f"tmdb:{match[1]}:{match[2]}" if match else
                     provider_key(key) if key.startswith("https:") else "")
        if canonical:
            result.add(canonical)
    return result


def fingerprint(key):
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]


def clean_skips(raw):
    """Validate backup/state shape independently of wall-clock expiration."""
    if not isinstance(raw, dict):
        return {}
    values = {k: v for k, v in raw.items()
              if isinstance(k, str) and _FINGERPRINT.fullmatch(k)
              and type(v) in (int, float) and 0 < v < 10**12}
    return dict(sorted(values.items(), key=lambda pair: pair[1], reverse=True)[:MAX_SKIPS])


def valid_skips(raw, now=None):
    now = time.time() if now is None else now
    return {k: t for k, t in clean_skips(raw).items() if 0 <= now - t < SKIP_TTL}


def record_skips(raw, keys, now=None):
    now = time.time() if now is None else now
    saved = valid_skips(raw, now)
    saved.update((fingerprint(key), now) for key in keys)
    return clean_skips(saved)
