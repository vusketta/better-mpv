"""Bounded verification of indicative age bands from public TMDB certificates.

Prefer an official RU certificate. Where absent, a supported foreign certificate
is mapped conservatively to a display band, preserving its actual region and
label. Unknown (successful lookup) differs from unavailable/unverified data.
Neither an adult flag nor genre, language or title can imply an age rating.
"""
from collections import OrderedDict
from contextlib import closing
import math
import sqlite3
import threading
import time
from typing import NamedTuple

from pick_cache import META_NAME

RATINGS = ("0+", "6+", "12+", "16+", "18+")
UNKNOWN = "unknown"
VERIFIED = RATINGS + (UNKNOWN,)
VERSION = 2


class AgeFact(NamedTuple):
    rating: str | None
    stamp: float
    region: str
    label: str


# Foreign classifications are *indicative* and are not legal Russian ratings.
# Round numerical restrictions upwards to the nearest supported age band;
# PG (parental guidance, no hard age) is placed in the conservative 12+ band.
# Sources: tvguidelines.org/ratings.html, filmratings.com/ratings-guide/,
# bbfc.co.uk/our-age-ratings, eirin.jp/english/009.html and German FSK ratings.
_NUMERIC = {"0": "0+", "6": "6+", "12": "12+", "16": "16+", "18": "18+"}
_GERMAN = {**_NUMERIC, **{v: v for v in RATINGS}}
_BRITISH = {"U": "0+", "PG": "12+", "12": "12+", "12A": "12+", "15": "16+", "18": "18+", "R18": "18+"}
_FOREIGN = {
    "movie": {
        "DE": _GERMAN, "GB": _BRITISH,
        "JP": {"G": "0+", "PG12": "12+", "R15+": "16+", "R18+": "18+"},
        "US": {"G": "0+", "PG": "12+", "PG-13": "16+", "R": "18+", "NC-17": "18+"},
    },
    "tv": {
        "DE": _GERMAN, "GB": _BRITISH,
        "US": {"TV-Y": "0+", "TV-G": "0+", "TV-Y7": "12+", "TV-Y7-FV": "12+",
               "TV-PG": "12+", "TV-14": "16+", "TV-MA": "18+"},
    },
}
_REGION_ORDER = ("DE", "GB", "US", "JP")


def _mapped(category, region, label):
    if not isinstance(region, str) or not isinstance(label, str):
        return None
    label = label.strip()
    if region == "RU":
        return normalize_ru(label)
    return _FOREIGN.get(category, {}).get(region, {}).get(label)


def _valid_fact(fact, category):
    if not isinstance(fact, AgeFact):
        return False
    if fact.rating in (UNKNOWN, None):
        return not fact.region and not fact.label
    return fact.rating in RATINGS and _mapped(category, fact.region, fact.label) == fact.rating

MEMORY_LIMIT = 256
DISK_LIMIT = 1024
KNOWN_TTL = 7 * 86400
UNKNOWN_TTL = 86400
FAILURE_TTL = 30
MAX_ACTIVE = 3
REQUEST_TIMEOUT = 3.0
LOOKUP_BUDGET = 3.5
TMDB_BASE = "https://api.themoviedb.org/3"


def normalize_ru(value):
    """Recognize only the five explicit Russian certificate labels."""
    if isinstance(value, str):
        result = value.strip()
        if result in RATINGS:
            return result
    return None


def _identity(category, number):
    return category in ("movie", "tv") and type(number) is int and 0 < number < 10**16


def response_fact(category, payload, now=None):
    """Return actual public certificate provenance, with RU preferred.

    If multiple releases/markets are present, choose the highest supported
    band within the RU market, otherwise the most restrictive supported
    foreign band. A malformed relevant response is unverified, not unknown.
    """
    if category not in ("movie", "tv") or not isinstance(payload, dict):
        return None
    results = payload.get("results")
    if not isinstance(results, list):
        return None
    found = []
    malformed = False
    ru_malformed = False
    stamp = time.time() if now is None else now
    for row in results:
        if not isinstance(row, dict):
            malformed = True
            continue
        region = row.get("iso_3166_1")
        if not isinstance(region, str) or len(region) != 2 or not region.isascii() or not region.isalpha() or not region.isupper():
            malformed = True
            continue
        if region != "RU" and region not in _FOREIGN[category]:
            continue
        if category == "movie":
            releases = row.get("release_dates")
            if not isinstance(releases, list) or any(
                    not isinstance(item, dict) or not isinstance(item.get("certification"), str) for item in releases):
                malformed = True
                ru_malformed |= region == "RU"
                continue
            values = [item["certification"] for item in releases]
        else:
            if not isinstance(row.get("rating"), str):
                malformed = True
                ru_malformed |= region == "RU"
                continue
            values = [row["rating"]]
        found.extend(AgeFact(rating, stamp, region, value.strip()) for value in values
                     if (rating := _mapped(category, region, value)))
    if ru_malformed:
        return None  # Do not replace an incomplete RU response by an estimate.
    if not found:
        return None if malformed else AgeFact(UNKNOWN, stamp, "", "")
    return max(found, key=lambda x: (x.region == "RU", RATINGS.index(x.rating),
                                     -_REGION_ORDER.index(x.region) if x.region != "RU" else 0,
                                     x.label))


def response_rating(category, payload):
    fact = response_fact(category, payload)
    return fact.rating if fact else None


def _fresh(record, now):
    if not isinstance(record, AgeFact):
        return False
    value, stamp = record.rating, record.stamp
    if (value is not None and value not in VERIFIED) or type(stamp) not in (int, float):
        return False
    ttl = FAILURE_TTL if value is None else UNKNOWN_TTL if value == UNKNOWN else KNOWN_TTL
    return 0 <= stamp < 1e11 and math.isfinite(stamp) and 0 <= now - stamp <= ttl


def metadata_fact(entry, category, number, now=None):
    """Fresh typed facts; v1 RU-known entries remain valid, RU-only misses do not."""
    if (not _identity(category, number) or not isinstance(entry, dict)
            or entry.get("media_type") != category or type(entry.get("tmdb_id")) is not int
            or entry["tmdb_id"] != number):
        return None
    value = entry.get("age_rating")
    region = entry.get("age_rating_region", "")
    label = entry.get("age_rating_label", "")
    if entry.get("age_rating_version") != VERSION:
        if region != "RU" or value not in RATINGS:
            return None  # The old 'unknown' was only a Russian-market miss.
        label = value
    fact = AgeFact(value, entry.get("age_rating_checked_at"), region, label)
    if value not in VERIFIED or not _valid_fact(fact, category):
        return None
    return fact if _fresh(fact, time.time() if now is None else now) else None


def metadata_record(entry, category, number, now=None):
    fact = metadata_fact(entry, category, number, now)
    return (fact.rating, fact.stamp) if fact else None


def fact_fields(fact):
    return {"age_rating": fact.rating, "age_rating_region": fact.region,
            "age_rating_label": fact.label, "age_rating_checked_at": int(fact.stamp),
            "age_rating_version": VERSION}


def details_fields(category, number, payload, now=None):
    """Capture certificate facts only from a successfully appended response."""
    if (not _identity(category, number) or not isinstance(payload, dict)
            or type(payload.get("id")) is not int or payload["id"] != number):
        return {}
    endpoint = "release_dates" if category == "movie" else "content_ratings"
    child = payload.get(endpoint)
    if isinstance(child, dict) and "id" in child and (type(child["id"]) is not int or child["id"] != number):
        return {}
    fact = response_fact(category, child, now)
    return fact_fields(fact) if fact is not None else {}


class AgeRatings:
    """Explicit-lookups-only, bounded age certificate cache.

    The provider's existing disposable page DB, disk lock and cache epoch
    fence all writes. In-memory age facts are locale-independent; stale or
    cancelled lookups cannot repopulate deleted cache data. No DB reads or
    network calls occur during construction or peek().
    """
    def __init__(self, service, fetch):
        self.service = service
        self.fetch = fetch
        self.lock = threading.Lock()
        self.memory = OrderedDict()
        self.inflight = {}
        self.slots = threading.BoundedSemaphore(MAX_ACTIVE)

    def clear(self):
        # Active calls retain their event/semaphore until they return; the
        # service epoch invalidates their results.
        with self.lock:
            self.memory.clear()

    def _memory(self, key, now):
        with self.lock:
            record = self.memory.get(key)
            if _fresh(record, now):
                self.memory.move_to_end(key)
                return record
            self.memory.pop(key, None)
        return None

    def _remember(self, key, record):
        with self.lock:
            self.memory[key] = record
            self.memory.move_to_end(key)
            while len(self.memory) > MEMORY_LIMIT:
                self.memory.popitem(last=False)

    def peek_fact(self, category, number, metadata=None):
        """Fast GUI-safe read: supplied bound metadata or in-memory facts."""
        if not _identity(category, number):
            return None
        now = time.time()
        epoch = self.service.cache_epoch
        record = self._memory((epoch, category, number), now)
        existing = metadata_fact(metadata, category, number, now)
        options = [item for item in (record, existing) if item and item[0] is not None]
        if self.service.cache_epoch != epoch or not options:
            return None
        return max(options, key=lambda item: item[1])

    def peek(self, category, number, metadata=None):
        fact = self.peek_fact(category, number, metadata)
        return fact.rating if fact else None

    def _metadata(self, category, number, now, epoch):
        # Only explicit requests scan local metadata by exact typed ID.
        with self.service._lock:
            if self.service.cache_epoch != epoch:
                return None
            matches = [record for entry in self.service._meta["shows"].values()
                       if (record := metadata_fact(entry, category, number, now))]
        return max(matches, key=lambda item: item[1]) if matches else None

    def _disk(self, category, number, now, epoch):
        service = self.service
        try:
            path = service.cache_dir / META_NAME
            with service._disk_lock:
                if service.cache_epoch != epoch or not path.is_file():
                    return None
                with closing(sqlite3.connect(path, timeout=.25)) as db:
                    try:
                        row = db.execute(
                            "SELECT rating, stamp, region, label FROM age_certificates_v2 WHERE category=? AND media_id=?",
                            (category, number)).fetchone()
                    except sqlite3.Error:
                        row = None
                    if row:
                        fact = AgeFact(*row)
                        return fact if _valid_fact(fact, category) and _fresh(fact, now) else None
                    # Upgrade only legacy positive RU facts; old misses MUST
                    # be checked again against the broader certificate set.
                    row = db.execute(
                        "SELECT rating, stamp FROM age_certificates WHERE category=? AND media_id=?",
                        (category, number)).fetchone()
                    if row and row[0] in RATINGS:
                        fact = AgeFact(*row, "RU", row[0])
                        if _fresh(fact, now):
                            return fact
        except (OSError, sqlite3.Error, ValueError, TypeError):
            pass
        return None

    def _write(self, category, number, record, epoch):
        service = self.service
        if record.rating not in VERIFIED or not _valid_fact(record, category):
            return
        try:
            with service._disk_lock:
                if service.cache_epoch != epoch:
                    return
                service.cache_dir.mkdir(parents=True, exist_ok=True)
                with closing(sqlite3.connect(service.cache_dir / META_NAME, timeout=.25)) as db, db:
                    db.execute("CREATE TABLE IF NOT EXISTS age_certificates_v2 ("
                               "category TEXT, media_id INTEGER, rating TEXT, stamp REAL, region TEXT, label TEXT, "
                               "PRIMARY KEY(category, media_id))")
                    db.execute("INSERT OR REPLACE INTO age_certificates_v2 VALUES (?, ?, ?, ?, ?, ?)",
                               (category, number, *record))
                    db.execute("DELETE FROM age_certificates_v2 WHERE stamp < ?", (time.time() - KNOWN_TTL,))
                    db.execute("DELETE FROM age_certificates_v2 WHERE rowid IN (SELECT rowid "
                               "FROM age_certificates_v2 ORDER BY stamp DESC LIMIT -1 OFFSET ?)",
                               (DISK_LIMIT,))
        except (OSError, sqlite3.Error, ValueError, TypeError):
            pass

    def _cached(self, category, number, epoch):
        now = time.time()
        key = (epoch, category, number)
        memory = self._memory(key, now)
        # Hydration may have supplied fresher metadata after a cached lookup.
        metadata = self._metadata(category, number, now, epoch)
        if memory and memory[0] in VERIFIED:
            if metadata and metadata[1] > memory[1]:
                self._remember(key, metadata)
                return metadata
            return memory
        # Prefer verified local metadata or a disk entry to an old failure.
        disk = self._disk(category, number, now, epoch)
        options = [record for record in (metadata, disk) if record is not None]
        if options:
            newest = max(options, key=lambda item: item[1])
            self._remember(key, newest)
            return newest
        return memory  # A short negative cache cools transient failures only.

    def cached_fact(self, category, number):
        """Worker-only verified cache probe, including local metadata/disk.

        Unlike lookup(), a missing or expired fact never requests TMDB.
        A transient failure remains None, distinct from verified UNKNOWN.
        """
        if not _identity(category, number):
            return None
        epoch = self.service.cache_epoch
        record = self._cached(category, number, epoch)
        return record if record is not None and record.rating is not None and self.service.cache_epoch == epoch else None

    def cached(self, category, number):
        fact = self.cached_fact(category, number)
        return fact.rating if fact else None

    def lookup(self, category, number, should_continue=lambda: True, *, deadline=None):
        fact = self.lookup_fact(category, number, should_continue, deadline=deadline)
        return fact.rating if fact else None

    def lookup_fact(self, category, number, should_continue=lambda: True, *, deadline=None):
        """Resolve an exact TMDB identity; call only for an active age filter.

        Up to three requests per service can be active, even across replaced
        recommendation batches. Repeated same-ID lookups join the in-flight
        event instead of adding requests. No failure is persisted.
        """
        if not _identity(category, number) or not should_continue():
            return None
        service = self.service
        epoch = service.cache_epoch
        key = (epoch, category, number)
        end = time.monotonic() + LOOKUP_BUDGET
        if deadline is not None:
            end = min(end, deadline)

        def current():
            return (should_continue() and time.monotonic() < end
                    and service.cache_epoch == epoch)

        cached = self._cached(category, number, epoch)
        if cached is not None:
            return cached if current() else None
        if not current() or not service._downloads or time.monotonic() >= end:
            return None
        try:
            token = service._token()
        except (OSError, ValueError):
            return None
        if not token:
            return None

        with self.lock:
            event = self.inflight.get(key)
            owner = event is None
            if owner:
                event = self.inflight[key] = threading.Event()
        if not owner:
            while current() and time.monotonic() < end:
                if event.wait(min(.05, max(0., end - time.monotonic()))):
                    cached = self._cached(category, number, epoch)
                    return cached if cached is not None and current() else None
            return None

        acquired = False
        try:
            while current() and time.monotonic() < end:
                if self.slots.acquire(timeout=min(.05, max(0., end - time.monotonic()))):
                    acquired = True
                    break
            if not acquired or not current() or not service._downloads:
                return None
            # Another writer might have published between cache check and claim.
            cached = self._cached(category, number, epoch)
            if cached is not None:
                return cached if current() else None
            remaining = end - time.monotonic()
            if remaining <= 0 or not current():
                return None
            endpoint = "release_dates" if category == "movie" else "content_ratings"
            try:
                payload = self.fetch(f"{TMDB_BASE}/{category}/{number}/{endpoint}",
                                     {"Authorization": "Bearer " + token},
                                     timeout=min(REQUEST_TIMEOUT, service.timeout, remaining))
                fact = (response_fact(category, payload)
                         if isinstance(payload, dict) and type(payload.get("id")) is int
                         and payload["id"] == number else None)
            except Exception:
                fact = None
            if not current() or not service._downloads:
                return None
            record = fact if fact is not None else AgeFact(None, time.time(), "", "")
            self._remember(key, record)
            if record.rating is not None:
                self._write(category, number, record, epoch)
            return record if current() else None
        finally:
            if acquired:
                self.slots.release()
            with self.lock:
                self.inflight.pop(key, None)
            event.set()
