"""Метаданные и постеры TMDB для центра управления (только stdlib).

Токен читается из intro_skip/.env на сервере и никогда не попадает в API,
логи или ответы. Все сетевые ошибки превращаются в заглушку/старый кэш.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import shutil
import threading
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import islice
from pathlib import Path
from typing import Any

import series_status
import pick_cache
import anime_titles
import card_links
import age_ratings
from episode_metadata import clean_title as _clean_title, merge_ratings, omdb_rows
from i18n import tr
from config import parse_float, parse_int

TMDB_BASE = "https://api.themoviedb.org/3"
IMAGE_BASE = "https://image.tmdb.org/t/p"
OMDB_BASE = "https://www.omdbapi.com/"
JSON_LIMIT = 8 * 1024 * 1024
IMAGE_LIMIT = 12 * 1024 * 1024
CACHE_BATCH_SIZE = 25
CACHE_TTL = 30 * 24 * 3600
RETRY_AFTER_FAILURE = 5 * 60
CALENDAR_RETRY = 5 * 60
CALENDAR_VERSION = 2
MAX_CALENDAR_SEASONS = 4
RATING_RETRY_AFTER_FAILURE = 30 * 60
PROBE_TIMEOUT = 7.0
UA = "better-mpv-control/1.0 (personal mpv control center)"


# Genre filters use the same local key in RU/EN libraries. Unknown labels
# from other sources remain usable and are never discarded.
_GENRE_EN = dict(line.split(":", 1) for line in (
    "драма:drama", "комедия:comedy", "триллер:thriller", "мультфильм:animation",
    "документальный:documentary", "боевик:action", "приключения:adventure",
    "криминал:crime", "семейный:family", "фэнтези:fantasy", "история:history",
    "ужасы:horror", "музыка:music", "детектив:mystery", "мелодрама:romance",
    "фантастика:science fiction", "телевизионный фильм:tv movie", "военный:war",
    "вестерн:western", "боевик и приключения:action & adventure",
    "детский:kids", "новости:news", "реалити-шоу:reality", "нф и фэнтези:sci-fi & fantasy",
    "мыльная опера:soap", "ток-шоу:talk", "война и политика:war & politics",
))


def genre_key(genre):
    name = str(genre or "").strip().casefold()
    return _GENRE_EN.get(name, name)


# Stable genre IDs from TMDB's movie/TV genre lists. Keeping both labels here
# removes an entire network round trip before the first recommendation.
_PICK_GENRES = {number: (ru[:1].upper() + ru[1:], _GENRE_EN[ru].title())
                for number, ru in (
    (28, "боевик"), (12, "приключения"), (16, "мультфильм"), (35, "комедия"),
    (80, "криминал"), (99, "документальный"), (18, "драма"), (10751, "семейный"),
    (14, "фэнтези"), (36, "история"), (27, "ужасы"), (10402, "музыка"),
    (9648, "детектив"), (10749, "мелодрама"), (878, "фантастика"),
    (10770, "телевизионный фильм"), (53, "триллер"), (10752, "военный"),
    (37, "вестерн"), (10759, "боевик и приключения"), (10762, "детский"),
    (10763, "новости"), (10764, "реалити-шоу"), (10765, "нф и фэнтези"),
    (10766, "мыльная опера"), (10767, "ток-шоу"), (10768, "война и политика"))}
# TMDB publishes different genre IDs for films and TV. A genre filter
# presents only options that the selected provider lane understands.
_MOVIE_GENRE_IDS = frozenset((28, 12, 16, 35, 80, 99, 18, 10751, 14, 36, 27,
                              10402, 9648, 10749, 878, 10770, 53, 10752, 37))
_TV_GENRE_IDS = frozenset((10759, 16, 35, 80, 99, 18, 10751, 10762, 9648, 10763,
                           10764, 10765, 10766, 10767, 10768, 37))


PICK_AGES = frozenset(("0+", "6+", "12+", "16+", "18+", "unknown"))


def canonical_pick_age(value):
    return value if isinstance(value, str) and value in PICK_AGES else ""


def canonical_pick_genres(values):
    if not isinstance(values, (list, tuple, set, frozenset)):
        return ()
    return tuple(sorted({genre_key(g) for g in values
                         if isinstance(g, str) and 0 < len(g.strip()) <= 100})[:64])


def provider_genre_ids(category, genres):
    ids = _MOVIE_GENRE_IDS if category == "movie" else _TV_GENRE_IDS
    wanted = set(canonical_pick_genres(genres))
    return tuple(i for i, labels in _PICK_GENRES.items() if i in ids and genre_key(labels[0]) in wanted)


def provider_genre_keys(category, genres):
    return tuple(genre_key(_PICK_GENRES[i][0]) for i in provider_genre_ids(category, genres))


def pick_filter_genre_choices(kind, locale):
    ids = (_MOVIE_GENRE_IDS if kind == "movie" else _TV_GENRE_IDS if kind == "series"
           else _MOVIE_GENRE_IDS | _TV_GENRE_IDS)
    choices = [dict(key=genre_key(labels[0]), label=labels[locale == "en-US"])
               for i, labels in _PICK_GENRES.items() if i in ids]
    return sorted(choices, key=lambda row: row["label"].casefold())


_PICK_IMAGE_PATH = re.compile(r"/[A-Za-z0-9_-]{1,120}[.](?:jpg|jpeg|png|webp)")


class ProviderError(Exception):
    pass


class MissingPickToken(ProviderError):
    pass


def japanese_animation(genre_ids, row):
    """Classify Japanese animation from provider data, never by title.

    True/False are verified classifications; None means insufficient data.
    Movie lists usually expose original_language rather than origin_country;
    full movie details may instead supply production_countries.
    """
    if not isinstance(genre_ids, (list, tuple)):
        return None
    ids = {g for g in genre_ids if type(g) is int}
    if not ids:
        return None
    if 16 not in ids:
        return False
    countries = row.get("origin_country")
    countries = {c for c in countries if isinstance(c, str) and re.fullmatch(r"[A-Z]{2}", c)} \
        if isinstance(countries, list) else set()
    production = row.get("production_countries")
    if isinstance(production, list):
        countries.update(c["iso_3166_1"] for c in production if isinstance(c, dict)
                         and isinstance(c.get("iso_3166_1"), str)
                         and re.fullmatch(r"[A-Z]{2}", c["iso_3166_1"]))
    language = row.get("original_language")
    if "JP" in countries or language == "ja":
        return True
    if countries or (isinstance(language, str) and re.fullmatch(r"[a-z]{2}", language)
                     and language != "xx"):
        return False
    return None


def pick_overview(value: Any) -> str:
    """Bound and normalize an already available title synopsis for a card."""
    if not isinstance(value, str):
        return ""
    clean = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", value[:2000]).split())
    return clean if len(clean) <= 700 else clean[:699].rstrip() + "…"


def normalize_title(value: Any) -> str:
    text = str(value or "").lower().replace("ё", "е")
    text = re.sub(r"[^\w]+", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


def has_cyrillic(text: Any) -> bool:
    return any("\u0400" <= ch <= "\u04ff" for ch in str(text or ""))


def title_score(query: str, names: list[str]) -> float:
    q = normalize_title(query)
    if not q:
        return 0.0
    best = 0.0
    q_tokens = set(q.split())
    for raw in names:
        n = normalize_title(raw)
        if not n:
            continue
        if q == n:
            return 1.0
        if n.startswith(q) or q.startswith(n):
            score = 0.85 + 0.1 * min(len(q), len(n)) / max(len(q), len(n))
        else:
            ratio = difflib.SequenceMatcher(None, q, n).ratio()
            n_tokens = set(n.split())
            union = q_tokens | n_tokens
            jaccard = len(q_tokens & n_tokens) / len(q_tokens | n_tokens) if union else 0.0
            score = max(ratio, 0.6 * ratio + 0.4 * jaccard)
        if score > best:
            best = score
    return best


def read_env_value(path: str, name: str) -> str:
    """Читает значение KEY=VALUE из .env, не логируя содержимое файла."""
    if path and os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8-sig") as handle:
                for line in handle:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    key, value = line.split("=", 1)
                    if key.strip() == name:
                        return value.strip().strip('"').strip("'")
        except (OSError, UnicodeError):
            pass
    return ""


def read_token_file(path: str) -> str:
    """Читает TMDB_BEARER_TOKEN из .env, не логируя и не возвращая его наружу."""
    return read_env_value(path, "TMDB_BEARER_TOKEN") or (os.environ.get("TMDB_BEARER_TOKEN") or "").strip()


def read_omdb_key(path: str) -> str:
    """Читает OMDB_API_KEY из .env или переменной окружения (только для Python)."""
    return read_env_value(path, "OMDB_API_KEY") or (os.environ.get("OMDB_API_KEY") or "").strip()


def http_json(url: str, headers: dict[str, str] | None = None, timeout: float = 8.0) -> Any:
    req_headers = {"User-Agent": UA, "Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    request = urllib.request.Request(url, headers=req_headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read(JSON_LIMIT + 1)
            if len(body) > JSON_LIMIT:
                raise ProviderError("JSON response too large")
            return json.loads(body.decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        exc.close()
        raise ProviderError(f"HTTP {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ProviderError(f"network error: {type(exc).__name__}") from None
    except (ValueError, RecursionError):
        raise ProviderError("invalid JSON") from None


def _download_file(url: str, destination: Path, timeout: float = 12.0) -> bool:
    request = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "image/*"})
    tmp = destination.with_suffix(destination.suffix + ".tmp")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = response.read(IMAGE_LIMIT + 1)
        if not data or len(data) > IMAGE_LIMIT:
            return False
        destination.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp, "wb") as handle:
            handle.write(data)
        os.replace(tmp, destination)
        return True
    except Exception:  # noqa: BLE001
        try:
            tmp.unlink()
        except OSError:
            pass
        return False


@dataclass(frozen=True)
class PreparedOverride:
    key: str
    base: str
    epoch: int
    revision: int
    candidate: dict[str, Any]
    metadata: dict[str, Any]


class MetadataService:
    def __init__(self, settings: dict[str, Any], timeout: float = 8.0):
        self.settings = settings
        self.timeout = timeout
        self.language = "en" if settings.get("language") == "en" else "ru"
        self.control_dir = Path(settings["control_dir"])
        self.cache_dir = self.control_dir / "cache"
        self.image_dir = self.cache_dir / "images"
        self._downloads = settings.get("features", {}).get("online", True)
        self.meta_path = self.cache_dir / "metadata.json"
        self.overrides_path = self.control_dir / "metadata_overrides.json"
        self.mappings_file = settings.get("intro_mappings_file") or ""
        self.token_file = settings.get("intro_token_file") or ""
        self._lock = threading.RLock()
        self._disk_lock = threading.Lock()
        self._pending_writes = 0
        self._epoch = 0
        self._queued: dict[str, dict[str, Any]] = {}
        self._revisions: dict[str, int] = {}
        self._meta: dict[str, Any] = self._load_meta()
        self._overrides: dict[str, dict[str, Any]] = self._load_overrides()
        self._override_versions: dict[str, int] = {}
        self._worker: threading.Thread | None = None
        self._fetching: set[tuple[int, str, int]] = set()
        self._failed: dict[str, float] = {}
        self._rating_queue: OrderedDict[tuple[str, int], dict[str, Any]] = OrderedDict()
        self._rating_worker: threading.Thread | None = None
        self._rating_fetching: dict[tuple[str, int], dict[str, Any]] = {}
        self._rating_failed: dict[tuple[str, int], tuple[int, float]] = {}
        self._rating_pending: dict[str, dict[str, Any]] = {}
        # A provider bind/reset fences ordinary metadata and episode workers,
        # including a reset followed by a bind to the same numeric ID.
        self._binding_revisions: dict[str, int] = {}
        self.last_error: str | None = None
        self.generation = 0  # растёт после каждого успешного обновления метаданных
        # Lazy, typed public certificate lookups; construction never opens
        # the cache DB or contacts TMDB. A lambda preserves the existing
        # shared HTTP validation and test injection point.
        self.age_ratings = age_ratings.AgeRatings(
            self, lambda url, headers, timeout: http_json(url, headers, timeout=timeout))

    # ---------- кэш на диске ----------

    def _load_meta(self) -> dict[str, Any]:
        try:
            with open(self.meta_path, "r", encoding="utf-8-sig") as handle:
                raw = json.load(handle)
            if isinstance(raw, dict) and isinstance(raw.get("shows"), dict):
                ratings = raw.get("episode_ratings")
                return {
                    "version": 1,
                    "shows": raw["shows"],
                    "episode_ratings": ratings if isinstance(ratings, dict) else {},
                }
        except (OSError, ValueError, RecursionError):
            pass
        return {"version": 1, "shows": {}, "episode_ratings": {}}

    def flush_cache(self, *, queued: bool = False) -> None:
        with self._disk_lock:
            with self._lock:
                if not self._pending_writes or (queued and self._pending_writes < CACHE_BATCH_SIZE):
                    return
                snapshot = {"version": 1, "shows": self._meta["shows"].copy(),
                            "episode_ratings": self._meta["episode_ratings"].copy()}
                pending = self._pending_writes
            if self._save_meta(snapshot):
                with self._lock:
                    self._pending_writes -= pending

    def _save_meta(self, snapshot: dict[str, Any]) -> bool:
        tmp = self.meta_path.with_suffix(".json.tmp")
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(snapshot, handle, ensure_ascii=False, separators=(",", ":"))
            os.replace(tmp, self.meta_path)
            return True
        except OSError:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            return False

    def _load_overrides(self) -> dict[str, dict[str, Any]]:
        try:
            with open(self.overrides_path, "r", encoding="utf-8-sig") as handle:
                raw = json.load(handle)
            shows = raw.get("shows") if isinstance(raw, dict) else None
            if not isinstance(shows, dict):
                return {}
            result: dict[str, dict[str, Any]] = {}
            for key, value in shows.items():
                if not isinstance(key, str) or not key or not isinstance(value, dict):
                    continue
                tmdb_id = max(0, parse_int(value.get("tmdb_id"), 0))
                title = value.get("title")
                title = title.strip() if isinstance(title, str) else ""
                if tmdb_id > 0 or title:
                    result[key] = {"tmdb_id": tmdb_id, "title": title}
            return result
        except (OSError, ValueError, RecursionError):
            return {}

    def _save_overrides(self, *, strict=False) -> None:
        tmp = self.overrides_path.with_suffix(".json.tmp")
        try:
            self.control_dir.mkdir(parents=True, exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump({"version": 1, "shows": self._overrides}, handle,
                          ensure_ascii=False, separators=(",", ":"))
            os.replace(tmp, self.overrides_path)
        except OSError:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            if strict:
                raise

    def _write_override_locked(self, key, value):
        """Keep the live binding identical to the last durable override."""
        previous = self._overrides.get(key)
        if value is None:
            self._overrides.pop(key, None)
        else:
            self._overrides[key] = value
        try:
            self._save_overrides(strict=True)
        except OSError:
            if previous is None:
                self._overrides.pop(key, None)
            else:
                self._overrides[key] = previous
            raise

    def _token(self) -> str:
        return read_token_file(self.token_file)

    def set_language(self, code: str) -> None:
        with self._lock:
            if self.language != code:
                self.language = code
                self._invalidate_requests()

    @property
    def locale(self) -> str:
        return "en-US" if self.language == "en" else "ru-RU"

    @staticmethod
    def _base_key(show: dict[str, Any]) -> str:
        if show.get("manual") and card_links.pick_identity(show):
            return show["id"]
        if show.get("manual") and show.get("kind") == "series":
            match = re.fullmatch(r"https://www[.]themoviedb[.]org/tv/([1-9][0-9]{0,8})", show.get("manual_url") or "")
            if match:
                return "catalog-tv:" + match[1]
        key = normalize_title(show.get("folder") or show.get("title") or "")
        return "movie:" + key if key and show.get("kind") == "movie" else key

    def cache_key(self, show: dict[str, Any]) -> str:
        key = self._base_key(show)
        # Unprefixed keys preserve the original Russian cache.
        return "en:" + key if key and self.language == "en" else key

    @staticmethod
    def _other_language_key(key: str) -> str:
        return key[3:] if key.startswith("en:") else "en:" + key

    def _other_language_entry(self, key: str) -> dict[str, Any]:
        entry = self._meta["shows"].get(self._other_language_key(key))
        return entry if isinstance(entry, dict) else {}

    # ---------- привязки ----------

    def _mapping_for(self, show: dict[str, Any]) -> dict[str, Any] | None:
        if not self.mappings_file:
            return None
        try:
            with open(self.mappings_file, "r", encoding="utf-8-sig") as handle:
                raw = json.load(handle)
        except (OSError, ValueError, RecursionError):
            return None
        shows = raw.get("shows") if isinstance(raw, dict) else None
        if not isinstance(shows, dict):
            return None
        wanted = {
            normalize_title(show.get("folder")),
            normalize_title(show.get("title")),
            normalize_title(os.path.basename(str(show.get("show_dir") or "").rstrip("/\\"))),
        }
        wanted.discard("")
        for key, value in shows.items():
            if str(key).startswith("_") or not isinstance(value, dict):
                continue
            if normalize_title(key) in wanted:
                return value
        return None

    # ---------- проверка свежести ----------

    def _image_exists(self, filename: Any, images: set[str] | None = None) -> bool:
        if not isinstance(filename, str) or not filename or "\x00" in filename:
            return False
        name = os.path.basename(filename)
        return (images is not None and name in images) or (self.image_dir / name).is_file()

    def _entry_needs_refresh(self, key: str, entry: Any, now: float, images: set[str] | None = None) -> bool:
        if not isinstance(entry, dict):
            return True
        updated = parse_float(entry.get("updated"), 0.0)
        series = not key.removeprefix("en:").startswith("movie:")
        ongoing = series and series_status.ongoing(entry)
        if series and series_status.needs_upgrade(entry):
            return True
        if ongoing:
            age = now - updated
            # A failed season endpoint is not a successful 24-hour schedule.
            # Delay retries instead of hammering the provider on every scan.
            if entry.get("schedule_error"):
                if not 0 <= age < CALENDAR_RETRY:
                    return True
            elif entry.get("schedule_version") != CALENDAR_VERSION or "schedule" not in entry:
                return True
        ttl = 86400 if ongoing else CACHE_TTL
        if ongoing:
            today = datetime.fromtimestamp(now).date().isoformat()
            next_air = series_status.air_date(entry.get("next_air_date"))
            season_dates = entry.get("season_air_dates") or {}
            schedule = entry.get("schedule") or {}
            # Refresh promptly around expected broadcast dates even if TMDB
            # has not populated its next_episode_to_air pointer.
            airing_today = (any(series_status.air_date(day) == today for day in season_dates.values())
                            if isinstance(season_dates, dict) else False)
            if isinstance(schedule, dict):
                airing_today |= any(isinstance(episodes, dict) and any(
                    series_status.air_date(day) == today for day in episodes.values())
                    for episodes in schedule.values())
            if (next_air and next_air <= today) or airing_today:
                ttl = 3600
        if not 0 <= now - updated <= ttl or entry.get("image_retry"):
            return True
        if entry.get("poster_file") and not self._image_exists(entry.get("poster_file"), images):
            return True
        if entry.get("backdrop_file") and not self._image_exists(entry.get("backdrop_file"), images):
            return True
        return False

    def _needs_show_refresh(self, show, key, entry, now, images=None):
        if isinstance(entry, dict):
            with self._lock:
                pinned = self._pinned_id_locked(show)
            if pinned and not self._matches_pin(show, entry, pinned):
                return True
            if (show.get("kind") == "movie" and entry.get("tmdb_id")
                    and "japanese_animation" not in entry
                    and any(genre_key(g) == "animation" for g in (entry.get("genres") or ()))):
                # A legacy Animation card does not prove Japanese origin.
                # Upgrade it once through the existing bounded metadata worker.
                return True
            if show.get("kind") == "anime":
                # Upgrade a pre-localization entry once, even when its ordinary TTL
                # has not expired. An empty dict is a completed (negative) lookup.
                retry = parse_float(entry.get("search_titles_retry_at"), 0.0)
                if ((entry.get("tmdb_id") and not isinstance(entry.get("search_titles"), dict))
                        or (retry and now >= retry)):
                    return True
        return self._entry_needs_refresh(key, entry, now, images)

    def _recently_failed(self, key: str, now: float) -> bool:
        return now - self._failed.get(key, 0.0) < RETRY_AFTER_FAILURE

    @staticmethod
    def _tv_identity(entry: Any) -> int:
        # Legacy episode cache entries have no media_type, but do have a TV id.
        if not isinstance(entry, dict) or entry.get("media_type", "tv") != "tv":
            return 0
        return max(0, parse_int(entry.get("tmdb_id"), 0))

    def _rating_entry_locked(self, key: str, tmdb_id: int = 0) -> dict[str, Any] | None:
        ratings = self._meta.get("episode_ratings")
        entry = ratings.get(key) if isinstance(ratings, dict) else None
        identity = self._tv_identity(entry)
        return entry if identity and (not tmdb_id or identity == tmdb_id) else None

    def _rating_identity_locked(self, key: str, show: dict[str, Any] | None) -> int:
        if show is not None and show.get("kind") == "movie":
            return 0
        pinned = (self._pinned_id_locked(show) if show is not None else
                  max(0, parse_int((self._overrides.get(key.removeprefix("en:")) or {}).get("tmdb_id"), 0)))
        if pinned:
            return pinned
        other = self._other_language_key(key)
        for cache_key in (key, other):
            identity = self._tv_identity(self._meta["shows"].get(cache_key))
            if identity:
                return identity
        # A standalone, previously verified rating cache remains useful offline
        # when neither locale has a show metadata entry.
        return (self._tv_identity(self._rating_entry_locked(key))
                or self._tv_identity(self._rating_entry_locked(other)))

    def _binding_revision_locked(self, key: str) -> int:
        return self._binding_revisions.get(key.removeprefix("en:"), 0)

    def _invalidate_binding_locked(self, key: str, *, keep_pending=False, keep_id=0) -> bool:
        """Fence this show's provider jobs and invalidate its episode facts."""
        base = key.removeprefix("en:")
        self._binding_revisions[base] = self._binding_revision_locked(key) + 1
        keys = {base, self._other_language_key(base)}
        for cache_key in keys:
            # An old identity's failure must not block an explicit reset/refetch.
            self._failed.pop(cache_key, None)
        ratings = self._meta["episode_ratings"]
        changed = False
        for cache_key in keys:
            if cache_key in ratings and (not keep_id or self._tv_identity(ratings[cache_key]) != keep_id):
                ratings.pop(cache_key, None)
                changed = True
            if not keep_pending:
                self._rating_pending.pop(cache_key, None)
        for table in (self._rating_queue, self._rating_fetching, self._rating_failed):
            for token in list(table):
                if token[0] in keys:
                    table.pop(token, None)
        return changed

    def _rating_request_current_locked(self, key: str, meta: dict[str, Any], epoch: int) -> bool:
        if epoch != self._epoch or meta["revision"] != self._binding_revision_locked(key):
            return False
        identity = self._rating_identity_locked(key, meta.get("show"))
        return identity == meta["tmdb_id"] or (not identity and meta.get("mapping_only", False))

    def _rating_season_locked(self, key: str, season: int, tmdb_id: int) -> dict[str, Any] | None:
        if not tmdb_id:
            return None
        entry = self._rating_entry_locked(key, tmdb_id)
        seasons = entry.get("seasons") if isinstance(entry, dict) else None
        item = seasons.get(str(int(season))) if isinstance(seasons, dict) else None
        return item if isinstance(item, dict) else None

    def _omdb_key(self) -> str:
        return read_omdb_key(self.token_file)

    def _rating_season_for_show_locked(self, key, show, season):
        identity = self._rating_identity_locked(key, show)
        item = (self._rating_season_locked(key, season, identity)
                or self._rating_season_locked(self._other_language_key(key), season, identity))
        return item

    def _rating_needs_refresh_locked(self, key: str, season: int, now: float, local: list[int], tmdb_id: int) -> bool:
        # Refresh the requested locale, not the fallback locale's episode titles.
        item = self._rating_season_locked(key, season, tmdb_id)
        if item is None:
            return True
        checked = item.get("stills_for", item.get("local_episodes"))
        if local and (not isinstance(checked, list) or not set(local).issubset(n for n in checked if type(n) is int)):
            return True
        source = str(item.get("source") or "")
        if source == "tmdb":
            # Резервные оценки TMDB: старый кэш без названий обновим один раз,
            # затем пробуем OMDb снова после бэкоффа.
            if not item.get("titles_checked"):
                return True
            return now >= parse_float(item.get("retry_at"), 0.0)
        if source != "omdb":
            return True
        if not item.get("stills_checked"):
            # Старый кэш без миниатюр — обновим один раз.
            return True
        if not item.get("titles_checked"):
            # Старый кэш без названий серий — обновим один раз.
            return True
        updated = parse_float(item.get("updated"), 0.0)
        return not (0 <= now - updated <= CACHE_TTL)

    def needs_refresh(self, show: dict[str, Any], now: float | None = None, *, images: set[str] | None = None) -> bool:
        now = time.time() if now is None else now
        key = self.cache_key(show)
        with self._lock:
            entry = self._meta["shows"].get(key)
        return self._needs_show_refresh(show, key, entry, now, images)

    def calendar_work_state(self, show):
        """Current per-title metadata/schedule work, excluding episode ratings."""
        key = self.cache_key(show)
        with self._lock:
            entry = self._meta["shows"].get(key)
            entry = entry if isinstance(entry, dict) else {}
            loading = key in self._queued or (self._epoch, key, self._binding_revision_locked(key)) in self._fetching
            failed = bool(entry.get("schedule_error") or (key in self._failed and not entry.get("image_retry")))
        return dict(loading=bool(loading), failed=failed)

    def revisions(self) -> tuple[int, dict[str, int]]:
        with self._lock:
            return self._epoch, self._revisions.copy()

    @property
    def cache_epoch(self) -> int:
        with self._lock:
            return self._epoch

    def is_fetching(self) -> bool:
        with self._lock:
            worker = self._worker
            rating_worker = self._rating_worker
            return bool(
                (worker is not None and worker.is_alive())
                or (rating_worker is not None and rating_worker.is_alive())
                or self._fetching
                or self._rating_fetching
                or self._rating_queue
            )

    # ---------- публичное чтение ----------

    def _pinned_id_locked(self, show, override=None):
        if override is None:
            override = self._overrides.get(self._base_key(show)) or {}
        return max(0, parse_int(override.get("tmdb_id"), 0)) or card_links.pick_identity(show)

    @staticmethod
    def _matches_pin(show, entry, pinned):
        category = "movie" if show.get("kind") == "movie" else "tv"
        return (isinstance(entry, dict) and parse_int(entry.get("tmdb_id"), 0) == pinned
                and entry.get("media_type", category) == category)

    def _cache_entries_locked(self, show, key, override=None):
        # Both texts and artwork must follow the same typed provider identity.
        primary = self._meta["shows"].get(key)
        other = self._other_language_entry(key)
        pinned = self._pinned_id_locked(show, override)
        if pinned:
            primary, other = (item if self._matches_pin(show, item, pinned) else None
                              for item in (primary, other))
        return primary, other

    def cached(self, show: dict[str, Any]) -> dict[str, Any] | None:
        key = self.cache_key(show)
        base_key = self._base_key(show)
        with self._lock:
            override = self._overrides.get(base_key) or {}
            primary, other = self._cache_entries_locked(show, key, override)
            entry = primary or other or None
            custom_title = str(override.get("title") or "").strip()
            if not isinstance(entry, dict) or not entry:
                return {"title": custom_title} if custom_title else None
            data = dict(entry)
            # Classification is locale-independent but must follow the exact
            # same typed provider ID, never a similarly named cached title.
            if (show.get("kind") == "movie" and type(data.get("japanese_animation")) is not bool
                    and isinstance(other, dict) and type(other.get("japanese_animation")) is bool
                    and parse_int(data.get("tmdb_id"), 0) > 0
                    and parse_int(data.get("tmdb_id"), 0) == parse_int(other.get("tmdb_id"), 0)
                    and data.get("media_type") == other.get("media_type") == "movie"):
                data["japanese_animation"] = other["japanese_animation"]
            if show.get("kind") == "anime":
                data["search_titles"], data["search_aliases"] = anime_titles.for_card(entry, other, "tv")
        year = str(data.get("year") or "")
        if not year.isascii() or not year.isdecimal() or len(year) > 4:
            data["year"] = None
        for field in ("title", "original_title", "overview"):
            if not isinstance(data.get(field), str):
                data[field] = ""
        if custom_title:
            data["title"] = custom_title
        genres = data.get("genres")
        data["genres"] = [s for s in genres if isinstance(s, str) and s] if isinstance(genres, list) else []
        rating = parse_float(data.get("rating"), -1.0)
        data["rating"] = rating if 0 <= rating <= 10 else None
        for field in ("poster_file", "backdrop_file"):
            if not isinstance(data.get(field), str) or "\x00" in data[field]:
                data[field] = None
        return data

    def override_info(self, show: dict[str, Any]) -> dict[str, Any]:
        key = self._base_key(show)
        with self._lock:
            override = self._overrides.get(key) or {}
            primary, other = self._cache_entries_locked(show, self.cache_key(show), override)
            entry = primary or other
            tmdb_id = max(0, parse_int(override.get("tmdb_id"), 0))
            title = str(override.get("title") or "").strip()
            base_title = str(entry.get("title") or "") if isinstance(entry, dict) else ""
        return {"tmdbId": tmdb_id, "title": title, "baseTitle": base_title,
                "hasOverride": bool(tmdb_id > 0 or title)}

    def discover_picks(self, category, genres, excluded, anime=False, page=1, locale=None, *,
                       filter_genres=(), age_rating=""):
        return self._pick_page(category, genres, excluded, anime, page, locale, 0,
                               filter_genres=filter_genres, age_rating=age_rating)

    def related_picks(self, category, seed_id, *, anime, page, locale):
        if type(seed_id) is not int or not 0 < seed_id < 10**16:
            raise ValueError("Invalid recommendation seed")
        return self._pick_page(category, (), (), anime, page, locale, seed_id)

    def _pick_page(self, category, genres, excluded, anime, page, locale, seed_id, *,
                   filter_genres=(), age_rating=""):
        if category not in ("movie", "tv") or type(page) is not int or not 1 <= page <= 500:
            raise ValueError("Invalid discovery request")
        locale = locale or self.locale
        if locale not in ("ru-RU", "en-US"):
            raise ValueError("Invalid discovery locale")
        filters = canonical_pick_genres(filter_genres)
        age_rating = canonical_pick_age(age_rating)
        exact_movie_cert = category == "movie" and not seed_id and age_rating not in ("", "unknown")
        strict_ids = provider_genre_ids(category, filters)
        if filters and not strict_ids:
            return [], 0
        token = self._token()
        if not token:
            raise MissingPickToken("Токен TMDB не найден")
        names = {i: labels[locale == "en-US"] for i, labels in _PICK_GENRES.items()}
        params = dict(language=locale, page=page)
        if seed_id:
            path = f"{category}/{seed_id}/recommendations"
        else:
            path = f"discover/{category}"
            params.update({"include_adult": "false", "vote_count.gte": 50})
            if exact_movie_cert:
                # The exact RU certification query is provider-side evidence.
                # TV and unknown ratings require a separate typed lookup.
                params.update(certification_country="RU", region="RU", certification=age_rating)
            ids = [str(i) for i in (strict_ids if filters else provider_genre_ids(category, genres))]
            if anime:
                # The engine splits mixed anime OR selections into one cursor
                # per genre. TMDB documents comma as AND, pipe as OR but no
                # mixed-operator precedence; one explicit genre per cursor is
                # unambiguous. Standalone multi-genre callers still postfilter.
                params["with_genres"] = ("16," + ids[0] if filters and len(ids) == 1
                                          and ids[0] != "16" else "16")
                if category == "movie":
                    params["with_original_language"] = "ja"
                else:
                    params["with_origin_country"] = "JP"
            elif ids:
                params["with_genres"] = "|".join(ids)
        query = urllib.parse.urlencode(params)
        data = http_json(f"{TMDB_BASE}/{path}?{query}", {"Authorization": "Bearer " + token},
                         timeout=min(4., self.timeout))
        if not isinstance(data, dict) or not isinstance(data.get("results"), list):
            raise ProviderError("Invalid recommendation response")
        cards = []
        for row in data["results"][:20]:
            if not isinstance(row, dict) or row.get("adult") or row.get("media_type", category) != category:
                continue
            number = row.get("id")
            title = row.get("title") or row.get("name")
            if (type(number) is not int or not 0 < number < 10**16 or number in excluded
                    or not isinstance(title, str) or not title.strip()):
                continue
            tags = row.get("genre_ids") or []
            if not isinstance(tags, list):
                continue
            if filters and not any(g in strict_ids for g in tags if type(g) is int):
                continue
            classification = japanese_animation(tags, row)
            if category == "movie":
                # Keep western animation and Japanese live-action films;
                # unclassified animated titles are not safe film candidates.
                if classification is not anime:
                    continue
            elif (not anime and classification is True) or (
                    anime and (classification is False or (seed_id and classification is not True))):
                continue
            image = row.get("poster_path") or ""
            cards.append(dict(displayTitle=title[:250], genres=[names[g] for g in tags if type(g) is int and g in names],
                              overview=pick_overview(row.get("overview")), japaneseAnimation=classification,
                              **({"ageRating": age_rating, "ageRatingSource": "discover"} if exact_movie_cert else {}),
                              yearText=str(row.get("release_date") or row.get("first_air_date") or "")[:4],
                              rating=max(0., min(10., parse_float(row.get("vote_average"), 0.))),
                              votes=max(0, parse_int(row.get("vote_count"), 0)),
                              posterUrl=f"{IMAGE_BASE}/w342{image}" if isinstance(image, str) and _PICK_IMAGE_PATH.fullmatch(image) else "",
                              url=f"https://www.themoviedb.org/{category}/{number}"))
        next_page = page + 1 if page < min(500, parse_int(data.get("total_pages"), 1)) else 0
        return cards, next_page

    def _cached_pick_synopsis(self, category, number, locale):
        # Reuse an existing localized catalog snapshot only by the exact
        # typed TMDB identity. No title matching, paths or additional images.
        with self._lock:
            for key, entry in self._meta["shows"].items():
                if (("en-US" if key.startswith("en:") else "ru-RU") != locale
                        or not isinstance(entry, dict)
                        or parse_int(entry.get("tmdb_id"), 0) != number
                        or entry.get("media_type") != category):
                    continue
                synopsis = pick_overview(entry.get("overview"))
                if synopsis:
                    return synopsis
        return ""

    def pick_synopsis(self, category, number, locale, should_continue):
        """One targeted details lookup, plus other locale only when truly empty."""
        if (category not in ("movie", "tv") or type(number) is not int
                or not 0 < number < 10**16 or locale not in ("ru-RU", "en-US")):
            raise ValueError("Invalid recommendation identity")
        for language in (locale, "en-US" if locale == "ru-RU" else "ru-RU"):
            if not should_continue():
                return None
            synopsis = self._cached_pick_synopsis(category, number, language)
            if synopsis:
                return synopsis, language
            # The worker may already have looked up this requested locale,
            # but a fallback may be present from an earlier language session.
            if language != locale:
                saved = pick_cache.read_synopsis(self, f"tmdb:{category}:{number}", language)
                if saved and saved[0] and saved[1] == language:
                    return saved
            token = self._token()
            if not token:
                raise MissingPickToken("Missing recommendation token")
            # Deliberately do not use full metadata hydration or request
            # artwork/episode data. A failed request is not an empty synopsis.
            data = http_json(f"{TMDB_BASE}/{category}/{number}?language={language}",
                             {"Authorization": "Bearer " + token},
                             timeout=min(4., self.timeout))
            if (not isinstance(data, dict) or type(data.get("id")) is not int
                    or data["id"] != number or data.get("media_type", category) != category):
                raise ProviderError("Invalid recommendation details")
            if data.get("adult"):
                return "", locale
            synopsis = pick_overview(data.get("overview"))
            if synopsis:
                return synopsis, language
        return "", locale

    def search_titles(self, query: str, kind: str = "series", *, should_continue=None) -> list[dict[str, Any]]:
        query = str(query or "").strip()
        if not query:
            return []
        token = self._token()
        if not token:
            raise ProviderError(tr('Токен TMDB не найден'))
        category = "movie" if kind == "movie" else "tv"
        headers = {"Authorization": "Bearer " + token}
        results: list[dict[str, Any]] = []
        seen: set[int] = set()
        errors: list[str] = []
        languages = [self.locale, "ru-RU" if self.language == "en" else "en-US"]
        for language in languages:
            if should_continue is not None and not should_continue():
                return []
            params = urllib.parse.urlencode({"query": query, "language": language, "include_adult": "false"})
            try:
                data = http_json(f"{TMDB_BASE}/search/{category}?{params}", headers, timeout=self.timeout)
            except ProviderError as exc:
                errors.append(str(exc))
                continue
            if should_continue is not None and not should_continue():
                return []
            for item in data.get("results") or []:
                if not isinstance(item, dict):
                    continue
                tmdb_id = parse_int(item.get("id"), 0)
                if tmdb_id <= 0 or tmdb_id in seen:
                    continue
                title = str(item.get("name") or item.get("title") or "").strip()
                if not title:
                    continue
                original = str(item.get("original_name") or item.get("original_title") or "").strip()
                date = str(item.get("first_air_date") or item.get("release_date") or "")
                seen.add(tmdb_id)
                results.append({
                    "id": tmdb_id,
                    "title": title,
                    "originalTitle": original if original and original != title else "",
                    "year": date[:4] if len(date) >= 4 and date[:4].isdigit() else "",
                    "overview": str(item.get("overview") or "").strip(),
                })
                if len(results) >= 10:
                    return results
            if results:
                break
        if not results and errors:
            raise ProviderError(errors[-1] or tr('Не удалось выполнить поиск в TMDB'))
        return results

    def prepare_override(self, show, tmdb_id, title="", *, expected_epoch=None, should_continue=None):
        """Fetch a candidate without publishing an override or metadata."""
        tmdb_id = parse_int(tmdb_id, 0)
        if tmdb_id <= 0:
            raise ProviderError(tr('Выберите результат поиска TMDB'))
        title = str(title or "").strip()
        with self._lock:
            epoch = self._epoch
            if expected_epoch is not None and expected_epoch != epoch:
                raise ProviderError(tr('Не удалось применить привязку TMDB'))
            key = self.cache_key(show)
            base = self._base_key(show)
            revision = self._override_versions.get(base, 0)
        if not key:
            raise ProviderError(tr('Не удалось применить привязку TMDB'))
        if not self._token():
            raise ProviderError(tr('Токен TMDB не найден'))
        candidate = {"tmdb_id": tmdb_id, "title": title}
        try:
            # One details fetch, including translations for anime. Never set
            # a temporary pin visible to the catalogue or a competing worker.
            result = self._fetch_metadata(show, epoch, candidate, should_continue)
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError(tr('Не удалось загрузить метаданные из TMDB')) from exc
        if not self._matches_pin(show, result, tmdb_id):
            raise ProviderError(tr('Не удалось загрузить метаданные из TMDB'))
        return PreparedOverride(key, base, epoch, revision, candidate, result)

    def commit_override(self, prepared: PreparedOverride, *, authorize=None) -> dict[str, Any]:
        """Publish the complete candidate at a single fenced commit point."""
        key, base, epoch = prepared.key, prepared.base, prepared.epoch
        result, candidate = prepared.metadata, prepared.candidate
        try:
            with self._disk_lock, self._lock:
                if (epoch != self._epoch or self._override_versions.get(base, 0) != prepared.revision
                        or (authorize is not None and not authorize())):
                    raise ProviderError(tr('Не удалось применить привязку TMDB'))
                self._write_override_locked(base, candidate)
                self._override_versions[base] = prepared.revision + 1
                self._meta["shows"][key] = result
                self._invalidate_binding_locked(key, keep_pending=True, keep_id=candidate["tmdb_id"])
                self.generation += 1
                self._revisions[key] = self.generation
                self._pending_writes += 1
            self.flush_cache()
            self._activate_pending_ratings(key, result.get("tmdb_id"))
            return dict(result)
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError(tr('Не удалось применить привязку TMDB')) from exc

    def bind_override(self, show: dict[str, Any], tmdb_id: int, title: str = "") -> dict[str, Any]:
        """Synchronous API retained for direct callers; GUI uses the same transaction on a worker."""
        return self.commit_override(self.prepare_override(show, tmdb_id, title))

    def set_override_title(self, show: dict[str, Any], title: str) -> dict[str, Any]:
        key = self.cache_key(show)
        override_key = self._base_key(show)
        title = str(title or "").strip()
        with self._lock:
            current = self._overrides.get(override_key) or {}
            tmdb_id = max(0, parse_int(current.get("tmdb_id"), 0))
            candidate = {"tmdb_id": tmdb_id, "title": title} if tmdb_id > 0 or title else None
            self._write_override_locked(override_key, candidate)
            self._override_versions[override_key] = self._override_versions.get(override_key, 0) + 1
            self.generation += 1
            self._revisions[key] = self.generation
        return self.override_info(show)

    def clear_override(self, show: dict[str, Any]) -> bool:
        key = self.cache_key(show)
        changed = False
        removed = False
        with self._lock:
            base = self._base_key(show)
            removed = base in self._overrides
            # Persist the reset before altering cached facts, retry state or
            # generations. On failure everything remains exactly as it was.
            if removed:
                self._write_override_locked(base, None)
            # Even a reset with no existing pin invalidates in-flight candidates.
            self._override_versions[base] = self._override_versions.get(base, 0) + 1
            changed = removed
            for cache_key in (key, self._other_language_key(key)):
                if cache_key in self._meta["shows"]:
                    self._meta["shows"].pop(cache_key, None)
                    changed = True
            changed = self._invalidate_binding_locked(key) or changed
            if not changed:
                return False
            self.generation += 1
            self._revisions[key] = self.generation
            self._pending_writes += 1
        self.flush_cache()
        return removed

    def _art_file(self, show: dict[str, Any], field: str) -> Path | None:
        # Read only the filename. A full cached() copy also normalizes titles,
        # dates, genres and ratings already prepared by the view model.
        key = self.cache_key(show)
        with self._lock:
            primary, other = self._cache_entries_locked(show, key)
            entry = primary or other
            filename = entry.get(field) if isinstance(entry, dict) else None
        if not isinstance(filename, str) or not filename or "\x00" in filename:
            return None
        path = self.image_dir / os.path.basename(filename)
        return path if path.is_file() else None

    def poster_file(self, show: dict[str, Any]) -> Path | None:
        return self._art_file(show, "poster_file")

    def backdrop_file(self, show: dict[str, Any]) -> Path | None:
        return self._art_file(show, "backdrop_file")

    def allow_downloads(self, enabled):
        with self._lock:
            if self._downloads == enabled:
                return
            self._downloads = enabled
            if not enabled:
                self._invalidate_requests()

    def prefetch(self, shows: list[dict[str, Any]], *, expected_epoch: int | None = None, force=False) -> bool:
        # Один проход без токена вместо чтения файла для каждой папки.
        if not self._downloads or not shows or not self._token():
            return False
        now = time.time()
        with self._lock:
            epoch = self._epoch
            if expected_epoch is not None and expected_epoch != epoch:
                return False
            pending = {key: show for show in shows if (key := self.cache_key(show))
                       and (epoch, key, self._binding_revision_locked(key)) not in self._fetching
                       and (force or not self._recently_failed(key, now))}
            entries = self._meta["shows"].copy()
        # Bound the scan even when the directory contains many episode stills.
        images = None
        cached = sum(key in entries for key in pending)
        if not force and cached >= 64:
            images = {path.name for path in self._image_files(limit=8 * cached)}
        needed = {key: show for key, show in pending.items()
                  if force or self._needs_show_refresh(show, key, entries.get(key), now, images)}
        with self._lock:
            if epoch != self._epoch:
                return False
            if not self._downloads:
                return False
            self._queued.update({k: dict(v, force_calendar=True) for k, v in needed.items()} if force else needed)
            if self._worker is not None:
                return True
            if not self._queued:
                return False
            self._worker = threading.Thread(target=self._prefetch_worker, daemon=True, name="tmdb-prefetch")
            self._worker.start()
            return True

    def _prefetch_worker(self) -> None:
        while True:
            with self._lock:
                if not self._queued:
                    self._worker = None
                    return
                key = next(iter(self._queued))
                show = self._queued.pop(key)
                epoch = self._epoch
            try:
                if show.get("force_calendar"):
                    self.ensure_show(show, force=True, epoch=epoch)
                else:
                    self.ensure_show(show, epoch=epoch)
            except Exception as exc:
                self.last_error = type(exc).__name__
            self.flush_cache(queued=bool(self._queued))

    # ---------- оценки эпизодов (OMDb / IMDb, резервно TMDB) ----------

    @staticmethod
    def _season_list(seasons: Any) -> list[int]:
        if isinstance(seasons, (int, float, str)):
            seasons = [seasons]
        result: list[int] = []
        for value in seasons or []:
            if isinstance(value, bool):
                continue
            try:
                season = int(value)
            except (TypeError, ValueError):
                continue
            if season < 0 or season in result:
                continue
            result.append(season)
        return result

    def _tmdb_id_for(self, key: str, show: dict[str, Any] | None = None) -> int:
        with self._lock:
            tmdb_id = self._rating_identity_locked(key, show)
            if tmdb_id:
                return tmdb_id
        if show is not None:
            mapping = self._mapping_for(show) or {}
            tmdb_id = parse_int(mapping.get("tmdb_id"), 0)
            if tmdb_id > 0:
                return tmdb_id
        return 0

    def episode_rating(self, show: dict[str, Any], season: Any, episode: Any) -> dict[str, Any] | None:
        """Оценка эпизода из кэша TMDB: {"rating": 8.4, "votes": 1200} или None."""
        if not isinstance(show, dict):
            return None
        key = self.cache_key(show)
        if not key:
            return None
        if isinstance(season, bool) or isinstance(episode, bool):
            return None
        season_number = parse_int(season, -1)
        episode_number = parse_int(episode, 0)
        if season_number < 0 or episode_number <= 0:
            return None
        with self._lock:
            item = self._rating_season_for_show_locked(key, show, season_number)
            episodes = item.get("episodes") if isinstance(item, dict) else None
            raw = episodes.get(str(episode_number)) if isinstance(episodes, dict) else None
            if not isinstance(raw, dict):
                return None
            rating = parse_float(raw.get("rating"), -1.0)
            votes = max(0, parse_int(raw.get("votes"), 0))
            source = str(raw.get("source") or "TMDB")
        if not (0 < rating <= 10):
            return None
        return {"rating": round(rating, 1), "votes": votes, "source": source}

    def episode_season_snapshot(self, show: dict[str, Any], season: int) -> dict[str, Any]:
        """Cached episode facts, without I/O, titles or still images."""
        key = self.cache_key(show)
        with self._lock:
            item = self._rating_season_for_show_locked(key, show, season)
            if not isinstance(item, dict):
                identity = self._rating_identity_locked(key, show)
                pending = any(meta and meta["tmdb_id"] == identity
                              and self._rating_request_current_locked(key, meta, self._epoch)
                              for meta in (self._rating_fetching.get((key, season)),
                                           self._rating_queue.get((key, season))))
                return {"episodes": {}, "pending": pending}
            raw_episodes = item.get("episodes") or {}
            if not isinstance(raw_episodes, dict):
                raw_episodes = {}
            episodes = {}
            for number, raw in raw_episodes.items():
                if not isinstance(raw, dict):
                    continue
                value = parse_float(raw.get("rating"), -1.0)
                data = {}
                if 0 < value <= 10:
                    data = {"rating": round(value, 1), "votes": max(0, parse_int(raw.get("votes"), 0)),
                            "source": str(raw.get("source") or "TMDB")}
                episodes[str(number)] = data
            roster = item.get("roster")
            result = {"episodes": episodes, "pending": False}
            if isinstance(roster, dict):
                result["roster"] = {str(number): series_status.air_date(day) for number, day in roster.items()}
            return result

    def episode_title(self, show: dict[str, Any], season: Any, episode: Any) -> str:
        """Название эпизода из кэша TMDB/OMDb (без сетевых запросов)."""
        if not isinstance(show, dict):
            return ""
        key = self.cache_key(show)
        if not key:
            return ""
        if isinstance(season, bool) or isinstance(episode, bool):
            return ""
        season_number = parse_int(season, -1)
        episode_number = parse_int(episode, 0)
        if season_number < 0 or episode_number <= 0:
            return ""
        with self._lock:
            item = self._rating_season_for_show_locked(key, show, season_number)
            episodes = item.get("episodes") if isinstance(item, dict) else None
            raw = episodes.get(str(episode_number)) if isinstance(episodes, dict) else None
            title = raw.get("title") if isinstance(raw, dict) else ""
        return _clean_title(title)

    def still_file(self, show: dict[str, Any], season: Any, episode: Any) -> Path | None:
        """Файл миниатюры (кадра) эпизода из кэша TMDB, если он уже скачан."""
        if not isinstance(show, dict):
            return None
        key = self.cache_key(show)
        if not key:
            return None
        if isinstance(season, bool) or isinstance(episode, bool):
            return None
        season_number = parse_int(season, -1)
        episode_number = parse_int(episode, 0)
        if season_number < 0 or episode_number <= 0:
            return None
        with self._lock:
            item = self._rating_season_for_show_locked(key, show, season_number)
            episodes = item.get("episodes") if isinstance(item, dict) else None
            raw = episodes.get(str(episode_number)) if isinstance(episodes, dict) else None
            filename = os.path.basename(str(raw.get("still") or "")) if isinstance(raw, dict) else ""
        if not filename or "\x00" in filename:
            return None
        path = self.image_dir / filename
        return path if path.is_file() else None

    @staticmethod
    def _local_episode_map(show: dict[str, Any]) -> dict[int, list[int]]:
        result: dict[int, list[int]] = {}
        for ep in show.get("episodes") or []:
            if not isinstance(ep, dict):
                continue
            try:
                season = int(ep.get("season") or 0)
                episode = int(ep.get("episode") or 0)
            except (TypeError, ValueError):
                continue
            if season < 0 or episode <= 0:
                continue
            numbers = result.setdefault(season, [])
            if episode not in numbers:
                numbers.append(episode)
        return result

    @staticmethod
    def _valid_imdb_id(value: Any) -> str:
        text = str(value or "").strip()
        if len(text) > 2 and text[:2] == "tt" and text[2:].isdigit():
            return text
        return ""

    def _show_title_for_ratings(self, key: str, show: dict[str, Any] | None, tmdb_id: int) -> str:
        with self._lock:
            for cache_key in (key, self._other_language_key(key)):
                entry = self._meta["shows"].get(cache_key)
                if tmdb_id and self._tv_identity(entry) == tmdb_id:
                    title = str(entry.get("original_title") or entry.get("title") or "").strip()
                    if title:
                        return title
            # An old filename/display title is not proof of the newly pinned
            # series' IMDb identity. Use TMDB external_ids until details arrive.
            if show is not None and not self._pinned_id_locked(show):
                return str(show.get("title") or show.get("folder") or "").strip()
        return ""

    def request_episode_ratings(
        self, show: dict[str, Any], seasons: Any, *, priority: bool = False, force: bool = False,
    ) -> bool:
        """Поставить сезоны в фоновую очередь оценок (OMDb/IMDb, резервно TMDB)."""
        if not isinstance(show, dict) or show.get("kind") == "movie":
            return False
        if not self._downloads:
            return False
        seasons_list = self._season_list(seasons)
        if not seasons_list or (not self._omdb_key() and not self._token()):
            return False
        local_map = self._local_episode_map(show)
        now = time.time()
        with self._lock:
            key = self.cache_key(show)
            if not self._downloads or not key:
                return False
            tmdb_id = self._tmdb_id_for(key, show)
            title = self._show_title_for_ratings(key, show, tmdb_id)
            if tmdb_id <= 0:
                pending = self._rating_pending.get(key)
                if not isinstance(pending, dict):
                    pending = {"seasons": set(), "episodes": {}, "show": show}
                    self._rating_pending[key] = pending
                pending.setdefault("seasons", set()).update(seasons_list)
                episodes = pending.setdefault("episodes", {})
                for season in seasons_list:
                    if local_map.get(season):
                        episodes[season] = list(local_map[season])
                return False
            return self._queue_ratings_locked(
                key, tmdb_id, seasons_list, now=now, priority=priority, force=force,
                local_map=local_map, title=title, show=show,
            )

    def _queue_ratings_locked(
        self, key: str, tmdb_id: int, seasons: list[int], *, now: float,
        priority: bool = False, force: bool = False,
        local_map: dict[int, list[int]] | None = None,
        title: str = "", show: dict[str, Any] | None = None,
    ) -> bool:
        queued = False
        local_map = local_map or {}
        revision = self._binding_revision_locked(key)
        mapping_only = not self._rating_identity_locked(key, show)
        for raw_season in seasons:
            season = int(raw_season)
            local = list(local_map.get(season) or [])
            if not force:
                if not self._rating_needs_refresh_locked(key, season, now, local, tmdb_id):
                    continue
                failed_id, failed_at = self._rating_failed.get((key, season), (0, 0.0))
                if failed_id == tmdb_id and now - failed_at < RATING_RETRY_AFTER_FAILURE:
                    continue
            token_key = (key, season)
            active = self._rating_fetching.get(token_key)
            if (active and active["revision"] == revision and active["tmdb_id"] == tmdb_id
                    and set(local).issubset(active["local_episodes"])):
                continue
            pending = self._rating_queue.get(token_key)
            if not local and pending and pending["tmdb_id"] == tmdb_id and pending["revision"] == revision:
                # A roster-only request must not discard queued local stills.
                local = pending["local_episodes"]
            self._rating_queue[token_key] = {
                "tmdb_id": int(tmdb_id),
                "local_episodes": local,
                "title": title,
                "revision": revision,
                "show": show,
                "mapping_only": mapping_only,
            }
            if priority:
                self._rating_queue.move_to_end(token_key, last=False)
            queued = True
        if queued and (self._rating_worker is None or not self._rating_worker.is_alive()):
            self._rating_worker = threading.Thread(
                target=self._rating_worker_main, name="tmdb-ratings", daemon=True,
            )
            self._rating_worker.start()
        return queued

    def _activate_pending_ratings(self, key: str, tmdb_id: Any) -> None:
        resolved = parse_int(tmdb_id, 0)
        if resolved <= 0:
            return
        with self._lock:
            pending = self._rating_pending.get(key)
            if not isinstance(pending, dict):
                return
            show = pending.get("show")
            if self._rating_identity_locked(key, show) != resolved:
                return
            self._rating_pending.pop(key, None)
            seasons = sorted(pending.get("seasons") or [])
            if not seasons:
                return
            local_map = pending.get("episodes") or {}
            title = self._show_title_for_ratings(key, show, resolved)
            self._queue_ratings_locked(
                key, resolved, seasons, now=time.time(), local_map=local_map, title=title, show=show,
            )

    def _rating_worker_main(self) -> None:
        while True:
            with self._lock:
                if not self._rating_queue:
                    self._rating_worker = None
                    return
                (key, season), meta = self._rating_queue.popitem(last=False)
                epoch = self._epoch
                if not self._rating_request_current_locked(key, meta, epoch):
                    continue
                self._rating_fetching[key, season] = meta
            result = None
            try:
                result = self._fetch_combined_episode_ratings(key, season, meta, epoch)
            except Exception as exc:  # noqa: BLE001
                self.last_error = type(exc).__name__
                result = None
            self._store_episode_ratings(key, season, meta, result, epoch)
            self.flush_cache(queued=bool(self._rating_queue))

    def _resolve_imdb_id(self, key: str, tmdb_id: int, title: str, token_tmdb: str, omdb_key: str) -> str:
        with self._lock:
            cached = ""
            for cache_key in (key, self._other_language_key(key)):
                entry = self._rating_entry_locked(cache_key, tmdb_id)
                cached = self._valid_imdb_id(entry.get("imdb_id")) if entry else ""
                if cached:
                    break
        if cached:
            return cached
        if tmdb_id > 0 and token_tmdb:
            try:
                data = http_json(
                    f"{TMDB_BASE}/tv/{int(tmdb_id)}/external_ids",
                    {"Authorization": "Bearer " + token_tmdb}, timeout=self.timeout,
                )
            except ProviderError:
                data = None
            if isinstance(data, dict) and ("id" not in data or parse_int(data.get("id"), 0) == tmdb_id):
                imdb = self._valid_imdb_id(data.get("imdb_id"))
                if imdb:
                    return imdb
        if omdb_key and title:
            params = urllib.parse.urlencode({"apikey": omdb_key, "t": title, "type": "series"})
            try:
                data = http_json(OMDB_BASE + "?" + params, timeout=self.timeout)
            except ProviderError:
                data = None
            if isinstance(data, dict) and str(data.get("Response")).lower() == "true":
                imdb = self._valid_imdb_id(data.get("imdbID"))
                if imdb:
                    return imdb
        return ""

    def _fetch_omdb_ratings(self, imdb_id: str, season: int, omdb_key: str) -> dict[str, Any] | None:
        params = urllib.parse.urlencode({"apikey": omdb_key, "i": imdb_id, "Season": str(int(season))})
        try:
            data = http_json(OMDB_BASE + "?" + params, timeout=self.timeout)
        except ProviderError as exc:
            self.last_error = str(exc)
            return None
        if not isinstance(data, dict):
            self.last_error = "bad_omdb_payload"
            return None
        if str(data.get("Response")).lower() != "true":
            self.last_error = "omdb: " + str(data.get("Error") or "error")[:80]
            return None
        listed = data.get("Episodes")
        if not isinstance(listed, list):
            self.last_error = "bad_omdb_payload"
            return None
        return omdb_rows(listed)

    def _fetch_episode_ratings(self, tmdb_id: int, season: int, epoch: int) -> dict[str, Any] | None:
        """Данные сезона TMDB: названия серий, резервные оценки и still_path."""
        token = self._token()
        if not token:
            self.last_error = "no_token"
            return None
        params = urllib.parse.urlencode({"language": self.locale})
        url = f"{TMDB_BASE}/tv/{int(tmdb_id)}/season/{int(season)}?{params}"
        try:
            data = http_json(url, {"Authorization": "Bearer " + token}, timeout=self.timeout)
        except ProviderError as exc:
            if str(exc) == "HTTP 404":
                # Сезона нет в TMDB (например, другая нумерация) — не долбим API.
                return {"updated": int(time.time()), "episodes": {}}
            self.last_error = str(exc)
            return None
        if epoch != self._epoch:
            return None
        if not isinstance(data, dict) or not isinstance(data.get("episodes"), list):
            self.last_error = "bad_episode_payload"
            return None

        def item_title(item: dict[str, Any]) -> str:
            for field in ("name", "original_name"):
                title = _clean_title(item.get(field))
                if title:
                    return title
            return ""

        raw_episodes = [item for item in data["episodes"] if isinstance(item, dict)]
        titles: dict[int, str] = {}
        for item in raw_episodes:
            number = parse_int(item.get("episode_number"), 0)
            if number > 0:
                titles[number] = item_title(item)
        missing = {
            number for item in raw_episodes
            for number in (parse_int(item.get("episode_number"), 0),)
            if number > 0 and "name" in item and not _clean_title(item.get("name"))
            and not titles.get(number)
        }
        if missing and self.language == "ru":
            # В русской локализации имя может быть пустым — берём английское.
            en_params = urllib.parse.urlencode({"language": "en-US"})
            try:
                en_data = http_json(
                    f"{TMDB_BASE}/tv/{int(tmdb_id)}/season/{int(season)}?{en_params}",
                    {"Authorization": "Bearer " + token}, timeout=self.timeout,
                )
            except ProviderError:
                en_data = None
            if epoch != self._epoch:
                return None
            if isinstance(en_data, dict) and isinstance(en_data.get("episodes"), list):
                for item in en_data["episodes"]:
                    if not isinstance(item, dict):
                        continue
                    number = parse_int(item.get("episode_number"), 0)
                    if number in missing and not titles.get(number):
                        titles[number] = item_title(item)

        episodes: dict[str, dict[str, Any]] = {}
        for item in raw_episodes:
            number = parse_int(item.get("episode_number"), 0)
            if number <= 0:
                continue
            entry: dict[str, Any] = {"still_path": str(item.get("still_path") or "")}
            title = titles.get(number) or ""
            if title:
                entry["title"] = title
            rating = parse_float(item.get("vote_average"), -1.0)
            votes = max(0, parse_int(item.get("vote_count"), 0))
            if 0 < rating <= 10 and votes > 0:
                entry["rating"] = round(rating, 1)
                entry["votes"] = votes
            episodes[str(number)] = entry
        return {"updated": int(time.time()), "episodes": episodes,
                "roster": {str(parse_int(item.get("episode_number"), 0)): series_status.air_date(item.get("air_date"))
                           for item in raw_episodes if parse_int(item.get("episode_number"), 0) > 0}}

    def _collect_stills(
        self, tmdb_id: int, season: int, episodes: dict[str, Any], epoch: int,
        only: list[int] | None = None,
    ) -> dict[str, str]:
        """Скачать недостающие кадры эпизодов (w300) в кэш изображений."""
        if tmdb_id <= 0 or not episodes:
            return {}
        wanted = {int(x) for x in (only or []) if int(x) > 0}
        jobs: list[tuple[str, str, str]] = []
        for raw_number, item in episodes.items():
            if not isinstance(item, dict):
                continue
            still_path = str(item.get("still_path") or "")
            if not still_path.startswith("/"):
                continue
            number = parse_int(raw_number, 0)
            if number <= 0 or (wanted and number not in wanted):
                continue
            filename = f"still_{int(tmdb_id)}_{int(season)}_{number}.jpg"
            jobs.append((str(number), still_path, filename))
        if not jobs:
            return {}
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass

        def fetch(job: tuple[str, str, str]) -> tuple[str, str] | None:
            number, still_path, filename = job
            target = self.image_dir / filename
            if not target.is_file():
                if not self._download_image(f"{IMAGE_BASE}/w300{still_path}", filename, epoch):
                    return None
            return number, filename

        result: dict[str, str] = {}
        with ThreadPoolExecutor(max_workers=min(8, len(jobs))) as pool:
            for outcome in pool.map(fetch, jobs):
                if outcome:
                    result[outcome[0]] = outcome[1]
        return result

    def _fetch_combined_episode_ratings(
        self, key: str, season: int, meta: dict[str, Any], epoch: int,
    ) -> dict[str, Any] | None:
        def current():
            with self._lock:
                return self._rating_request_current_locked(key, meta, epoch)

        if not current():
            return None
        token_tmdb = self._token()
        omdb_key = self._omdb_key()
        tmdb_id = parse_int(meta.get("tmdb_id"), 0)
        title = str(meta.get("title") or "")
        local_episodes = [int(x) for x in (meta.get("local_episodes") or []) if int(x) > 0]
        imdb_id = ""
        omdb_result = None
        if omdb_key:
            imdb_id = self._resolve_imdb_id(key, tmdb_id, title, token_tmdb, omdb_key)
            if imdb_id and current():
                omdb_result = self._fetch_omdb_ratings(imdb_id, season, omdb_key)
        if not current():
            return None
        tmdb_data = None
        if tmdb_id > 0 and token_tmdb:
            result = self._fetch_episode_ratings(tmdb_id, season, epoch)
            if not current():
                return None
            if isinstance(result, dict):
                tmdb_data = result
        stills = (self._collect_stills(tmdb_id, season, tmdb_data.get("episodes") or {}, epoch, local_episodes)
                  if tmdb_data is not None and local_episodes else {})
        if not current():
            return None
        if omdb_result is not None or tmdb_data is not None:
            return merge_ratings(omdb_result, tmdb_data, imdb_id=imdb_id, stills=stills,
                                 local_episodes=local_episodes, tmdb_expected=bool(token_tmdb and tmdb_id > 0),
                                 updated=int(time.time()))
        if not omdb_key and not token_tmdb:
            self.last_error = "no_token"
        return None

    def _store_episode_ratings(
        self, key: str, season: int, meta: dict[str, Any], result: dict[str, Any] | None, epoch: int,
    ) -> bool:
        with self._disk_lock:
            with self._lock:
                if self._rating_fetching.get((key, season)) is meta:
                    self._rating_fetching.pop((key, season), None)
                if not self._rating_request_current_locked(key, meta, epoch):
                    return False
                if result is None:
                    self._rating_failed[(key, season)] = (meta["tmdb_id"], time.time())
                    if not self.last_error:
                        self.last_error = "ratings_failed"
                    return False
                ratings = self._meta.setdefault("episode_ratings", {})
                if not isinstance(ratings, dict):
                    ratings = {}
                    self._meta["episode_ratings"] = ratings
                tmdb_id = int(meta["tmdb_id"])
                show_ratings = ratings.get(key)
                if self._tv_identity(show_ratings) != tmdb_id:
                    # Do not keep seasons, IMDb ids or a previous roster from
                    # another show's data when the provider identity changes.
                    show_ratings = {}
                    ratings[key] = show_ratings
                seasons = show_ratings.get("seasons")
                if not isinstance(seasons, dict):
                    seasons = {}
                    show_ratings["seasons"] = seasons
                show_ratings["tmdb_id"] = tmdb_id
                show_ratings["media_type"] = "tv"
                imdb_id = self._valid_imdb_id(result.get("imdb_id"))
                if imdb_id:
                    show_ratings["imdb_id"] = imdb_id
                source = str(result.get("source") or "omdb")
                season_entry: dict[str, Any] = {
                    "updated": int(result.get("updated") or time.time()),
                    "source": source,
                    "stills_checked": bool(result.get("stills_checked")),
                    "stills_for": list(meta.get("local_episodes") or []),
                    "titles_checked": bool(result.get("titles_checked")),
                    "episodes": result.get("episodes") or {},
                }
                if isinstance(result.get("roster"), dict):
                    season_entry["roster"] = result["roster"]
                elif isinstance(seasons.get(str(int(season))), dict):
                    previous = seasons.get(str(int(season))) or {}
                    if isinstance(previous.get("roster"), dict):
                        season_entry["roster"] = previous["roster"]
                if source == "tmdb":
                    season_entry["retry_at"] = int(time.time() + RATING_RETRY_AFTER_FAILURE)
                seasons[str(int(season))] = season_entry
                self._rating_failed.pop((key, season), None)
                self.generation += 1
                self._revisions[key] = self.generation
                self._pending_writes += 1
            return True

    # ---------- загрузка метаданных ----------

    def _search_show(self, folder: str, token: str, category="tv") -> int | None:
        year = ""
        if category == "movie":
            title = folder.replace(".", " ").replace("_", " ")
            match = re.search(r"(?<!\d)(?:19|20)\d{2}(?!\d)", title)
            if match and title[:match.start()].strip(" (["):
                year = match.group()
                title = title[:match.start()].strip(" ([")
            folder = re.split(r"\b(?:2160p|1080p|720p|4k|bluray|web-dl)\b", title, flags=re.I)[0].strip(" -[(") or folder
        attempts = [self.locale, "ru-RU" if self.language == "en" else "en-US"]
        for language in attempts:
            params = urllib.parse.urlencode({"query": folder, "language": language, "include_adult": "false"})
            if year:
                params += "&primary_release_year=" + year
            try:
                data = http_json(f"{TMDB_BASE}/search/{category}?{params}",
                                 {"Authorization": "Bearer " + token}, timeout=self.timeout)
            except ProviderError:
                continue
            results = data.get("results") if isinstance(data, dict) else None
            best: tuple[float, int] | None = None
            for item in results or []:
                if not isinstance(item, dict):
                    continue
                tmdb_id = parse_int(item.get("id"), 0)
                if tmdb_id <= 0:
                    continue
                names = [str(item.get("name") or item.get("title") or ""), str(item.get("original_name") or item.get("original_title") or "")]
                score = title_score(folder, names)
                if best is None or score > best[0]:
                    best = (score, tmdb_id)
            if best and best[0] >= 0.55:
                return best[1]
        return None

    def _fetch_details(self, tmdb_id: int, token: str, category="tv", *, translations=False) -> dict[str, Any] | None:
        headers = {"Authorization": "Bearer " + token}
        # Certs can be captured from the existing title-details HTTP call,
        # without an additional release_dates/content_ratings request for
        # every scanned library item.
        expansions = ["translations"] if translations else []
        expansions.append("release_dates" if category == "movie" else "content_ratings")
        extra = "&append_to_response=" + ",".join(expansions)
        for language in (["en-US"] if self.language == "en" else ["ru-RU", "en-US"]):
            url = f"{TMDB_BASE}/{category}/{tmdb_id}?language={language}"
            try:
                data = http_json(url + extra, headers, timeout=self.timeout)
            except ProviderError as exc:
                if not extra or str(exc) not in ("JSON response too large", "HTTP 400", "HTTP 422"):
                    continue
                # Preserve ordinary metadata if just the expansion is rejected
                # or too large. Do not retry the expansion again in this call.
                extra = ""
                try:
                    data = http_json(url, headers, timeout=self.timeout)
                except ProviderError:
                    continue
            if isinstance(data, dict) and type(data.get("id")) is int and data["id"] == tmdb_id:
                return data
        return None

    def _download_image(self, url: str, filename: str, epoch: int) -> bool:
        # Загрузка в отдельную папку. Очистка кэша не ждёт сеть и отменяет
        # публикацию старого результата, в том числе самого файла картинки.
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.cache_dir) as tmp:
            image = Path(tmp) / filename
            if not _download_file(url, image):
                return False
            with self._disk_lock:
                if epoch != self._epoch:
                    return False
                self.image_dir.mkdir(parents=True, exist_ok=True)
                os.replace(image, self.image_dir / filename)
                return True

    def _fetch_metadata(self, show: dict[str, Any], epoch: int, explicit_override=None,
                        should_continue=None) -> dict[str, Any] | None:
        base = self._base_key(show)
        with self._lock:
            revision = self._binding_revision_locked(base)

        def current():
            with self._lock:
                valid = (epoch == self._epoch and
                         (explicit_override is not None or revision == self._binding_revision_locked(base)))
            return valid and (should_continue is None or should_continue())
        if not current():
            return None
        token = self._token()
        if not token:
            self.last_error = "no_token"
            return None

        movie = show.get("kind") == "movie"
        category = "movie" if movie else "tv"
        with self._lock:
            manual = dict(explicit_override if explicit_override is not None else
                          self._overrides.get(base) or {})
        tmdb_id = max(0, parse_int(manual.get("tmdb_id"), 0))
        if not tmdb_id:
            tmdb_id = card_links.pick_identity(show)
        if not tmdb_id and base.startswith("catalog-tv:"):
            tmdb_id = parse_int(base.split(":")[-1], 0)
        if tmdb_id > 0:
            source = "manual"
        else:
            mapping = {} if movie else self._mapping_for(show) or {}
            tmdb_id = parse_int(mapping.get("tmdb_id"), 0)
            source = "mapping" if tmdb_id > 0 else "search"
        if tmdb_id <= 0:
            with self._lock:
                key = self.cache_key(show)
                existing = self._meta["shows"].get(key)
                if (movie or not isinstance(existing, dict) or not existing.get("tmdb_id")
                        or not (show.get("kind") == "anime" or series_status.ongoing(existing)
                                or series_status.needs_upgrade(existing))):
                    existing = self._other_language_entry(key)
                tmdb_id = parse_int(existing.get("tmdb_id"), 0)

        if tmdb_id <= 0:
            tmdb_id = self._search_show(show.get("folder") or "", token, category) or 0
        if not current():
            return None
        if tmdb_id <= 0:
            self.last_error = "no_match"
            return None

        if not current():
            return None
        anime = show.get("kind") == "anime"
        details = (self._fetch_details(tmdb_id, token, category, translations=True) if anime else
                   self._fetch_details(tmdb_id, token, category))
        if not current():
            return None
        if details is None:
            self.last_error = "details_failed"
            return None

        self.image_dir.mkdir(parents=True, exist_ok=True)
        media_id = f"movie_{tmdb_id}" if movie else str(tmdb_id)
        if self.language == "en":
            media_id = "en_" + media_id
        poster_file = f"poster_{media_id}.jpg"
        backdrop_file = f"backdrop_{media_id}.jpg"
        poster_path = str(details.get("poster_path") or "")
        backdrop_path = str(details.get("backdrop_path") or "")
        poster_ok = (self.image_dir / poster_file).is_file()
        if not poster_ok and poster_path:
            poster_ok = self._download_image(f"{IMAGE_BASE}/w500{poster_path}", poster_file, epoch)
        if not current():
            return None
        backdrop_ok = (self.image_dir / backdrop_file).is_file()
        if not backdrop_ok and backdrop_path:
            backdrop_ok = self._download_image(f"{IMAGE_BASE}/w1280{backdrop_path}", backdrop_file, epoch)
        if not current():
            return None

        if movie:
            details = dict(details, name=details.get("title"), original_name=details.get("original_title"),
                           first_air_date=details.get("release_date"))
        first_air = str(details.get("first_air_date") or "")
        year = parse_int(first_air[:4], 0) if len(first_air) >= 4 else 0
        genres = []
        for genre in details.get("genres") or []:
            if isinstance(genre, dict) and genre.get("name"):
                genres.append(str(genre["name"]))

        genre_ids = [genre.get("id") for genre in (details.get("genres") or [])
                     if isinstance(genre, dict)]
        result = {
            "tmdb_id": tmdb_id,
            "media_type": category,
            "japanese_animation": japanese_animation(genre_ids, details),
            **age_ratings.details_fields(category, tmdb_id, details),
            "title": str(details.get("name") or details.get("original_name") or show.get("folder") or ""),
            "original_title": str(details.get("original_name") or ""),
            "overview": str(details.get("overview") or ""),
            "year": year or None,
            "genres": genres[:4],
            "rating": round(parse_float(details.get("vote_average"), 0.0), 1) or None,
            "seasons": parse_int(details.get("number_of_seasons"), 0) or None,
            "season_numbers": sorted({int(item["season_number"]) for item in (details.get("seasons") or [])
                                      if isinstance(item, dict) and type(item.get("season_number")) is int
                                      and item["season_number"] >= 0}),
            "episodes": parse_int(details.get("number_of_episodes"), 0) or None,
            **({} if movie else series_status.release_fields(details)),
            "status": str(details.get("status") or ""),
            "image_retry": bool((poster_path and not poster_ok) or (backdrop_path and not backdrop_ok)),
            "poster_file": poster_file if poster_ok else None,
            "backdrop_file": backdrop_file if backdrop_ok else None,
            "updated": int(time.time()),
            "source": source,
        }
        old = self.cached(show) or {}
        if old.get("tmdb_id") != tmdb_id:
            old = {}
        if "age_rating" not in result:
            previous_age = age_ratings.metadata_record(old, category, tmdb_id)
            if previous_age:
                result.update(age_rating=previous_age[0], age_rating_region="RU",
                              age_rating_checked_at=previous_age[1])
        if not movie:
            if anime:
                aliases, complete = anime_titles.translations(details, category, tmdb_id)
                # A partial response should not erase a verified title. Retry
                # at most daily in the existing worker, not on every click.
                result["search_titles"] = aliases if complete else {**(old.get("search_titles") or {}), **aliases}
                if not complete:
                    result["search_titles_retry_at"] = int(time.time()) + 86400
            if series_status.ongoing(result) or series_status.ongoing(old):
                result["season_air_dates"] = {
                    str(item["season_number"]): day
                    for item in (details.get("seasons") or [])
                    if isinstance(item, dict) and series_status.number(item.get("season_number"))
                    and (day := series_status.air_date(item.get("air_date")))
                }
                result["schedule_version"] = CALENDAR_VERSION
                result["schedule"] = self._schedule(result, old, token, epoch, current)
        return result if current() else None

    def _schedule(self, meta, old, token, epoch, should_continue=None):
        # A new season can be announced before next_episode_to_air is set.
        # Always include recent/announced season summaries around the current run.
        last = series_status.number(meta.get("last_season"))
        nxt = series_status.number(meta.get("next_season"))
        declared = [n for n in (meta.get("season_numbers") or []) if series_status.number(n)]
        today = datetime.now().date()
        horizon = (today - timedelta(days=8)).isoformat()
        announced = []
        for key, day in (meta.get("season_air_dates") or {}).items():
            if (isinstance(key, str) and key.isascii() and key.isdecimal() and len(key) <= 5
                    and int(key) > 0 and series_status.air_date(day) >= horizon):
                announced.append((day, int(key)))
        seasons = list(dict.fromkeys(n for n in (last, nxt) if n))
        for _, season in sorted(announced):
            if season not in seasons:
                seasons.append(season)
        latest = max(declared, default=series_status.number(meta.get("seasons")))
        if latest and (not seasons or latest > max(seasons)):
            seasons.insert(min(2, len(seasons)), latest)
        seasons = sorted(seasons[:MAX_CALENDAR_SEASONS])
        previous = old.get("schedule") if isinstance(old.get("schedule"), dict) else {}
        def old_episodes(season):
            entries = previous.get(str(season))
            return dict(entries) if isinstance(entries, dict) else {}
        if not seasons:
            return dict(previous)
        # Keep recently aired history when moving to the next season; do not
        # keep old unverified future dates for seasons no longer declared.
        schedule = {}
        oldest = (today - timedelta(days=90)).isoformat()
        for key, episodes in previous.items():
            if (isinstance(key, str) and key.isascii() and key.isdecimal() and len(key) <= 5
                    and int(key) > 0 and int(key) not in seasons and int(key) < last
                    and isinstance(episodes, dict)):
                retained = {n: day for n, day in episodes.items()
                            if oldest <= series_status.air_date(day) < today.isoformat()}
                if retained:
                    schedule[key] = retained
        for season in seasons:
            if (epoch != self._epoch or not self._downloads
                    or (should_continue is not None and not should_continue())):
                return dict(previous)
            url = f"{TMDB_BASE}/tv/{meta['tmdb_id']}/season/{season}"
            try:
                data = http_json(url, {"Authorization": "Bearer " + token}, timeout=self.timeout)
            except ProviderError:
                data = None
            episodes = data.get("episodes") if isinstance(data, dict) else None
            if (not isinstance(episodes, list) or
                    (isinstance(data, dict) and "season_number" in data and (
                        type(data["season_number"]) is not int or data["season_number"] != season))):
                meta["schedule_error"] = True
                schedule[str(season)] = old_episodes(season)
                continue
            # A valid null air_date is the provider retracting/not announcing a
            # date; malformed entries instead mean the response was partial.
            known, partial = {}, False
            for ep in episodes:
                if not isinstance(ep, dict) or not series_status.number(ep.get("episode_number")) or "air_date" not in ep:
                    partial = True
                    continue
                number = str(ep["episode_number"])
                day = series_status.air_date(ep.get("air_date"))
                if ep["air_date"] not in (None, "") and not day:
                    partial = True
                    continue
                known[number] = day
            values = old_episodes(season) if partial else {}
            if partial:
                meta["schedule_error"] = True
            for key, day in known.items():
                if day:
                    values[key] = day
                else:
                    values.pop(key, None)
            schedule[str(season)] = values
        return schedule

    def ensure_show(self, show: dict[str, Any], force: bool = False, *, epoch: int | None = None) -> dict[str, Any] | None:
        key = self.cache_key(show)
        if not key:
            return None
        now = time.time()
        with self._lock:
            if epoch is not None and epoch != self._epoch:
                return None
            epoch = self._epoch
            existing = self._meta["shows"].get(key)
            before = self._pinned_id_locked(show)
            revision = self._binding_revision_locked(key)
            job = epoch, key, revision
            existing_copy = (dict(existing) if isinstance(existing, dict)
                             and (not before or self._matches_pin(show, existing, before)) else None)
            if not force and isinstance(existing, dict) and not self._needs_show_refresh(show, key, existing, now):
                return existing_copy
            if job in self._fetching:
                return existing_copy
            self._fetching.add(job)

        try:
            result = self._fetch_metadata(show, epoch)
        except Exception as exc:  # noqa: BLE001
            with self._lock:
                if epoch == self._epoch and revision == self._binding_revision_locked(key):
                    self.last_error = type(exc).__name__
            result = None

        with self._disk_lock:
            with self._lock:
                self._fetching.discard(job)
                if self._epoch != epoch or revision != self._binding_revision_locked(key):
                    return None
                pin = self._pinned_id_locked(show)
                if before != pin:
                    # An obsolete response (including a failure) must not alter
                    # the newly bound title or its retry backoff.
                    return None
                if result is None:
                    self._failed[key] = time.time()
                    return existing_copy
                if pin and not self._matches_pin(show, result, pin):
                    return None
                self._meta["shows"][key] = result
                if result.get("image_retry"):
                    self._failed[key] = time.time()
                else:
                    self._failed.pop(key, None)
                self.last_error = None
                self.generation += 1
                self._revisions[key] = self.generation
                self._pending_writes += 1
        if threading.current_thread() is not self._worker:
            self.flush_cache()
        self._activate_pending_ratings(key, result.get("tmdb_id"))
        return dict(result)

    # ---------- очистка и статистика ----------

    def _invalidate_requests(self) -> None:
        self._epoch += 1
        self.generation += 1
        self._queued.clear()
        self._revisions.clear()
        self._failed.clear()
        self._rating_queue.clear()
        self._rating_fetching.clear()
        self._rating_failed.clear()
        self._rating_pending.clear()
        self._binding_revisions.clear()

    def clear_cache(self) -> None:
        with self._disk_lock:
            self.meta_path.unlink(missing_ok=True)
            (self.cache_dir / pick_cache.META_NAME).unlink(missing_ok=True)
            with self._lock:
                self._invalidate_requests()
                self._pending_writes = 0
                self._meta = {"version": 1, "shows": {}, "episode_ratings": {}}
                self.age_ratings.clear()
            try:
                shutil.rmtree(self.image_dir)
            except FileNotFoundError:
                pass

    def _image_files(self, limit: int | None = None):
        try:
            with os.scandir(self.image_dir) as paths:
                for path in islice(paths, limit):
                    try:
                        if path.is_file():
                            yield path
                    except OSError:
                        continue
        except OSError:
            return

    def cache_info(self, *, images: set[str] | None = None) -> dict[str, Any]:
        with self._lock:
            count = len(self._meta["shows"])
        files = 0
        size = 0
        for path in self._image_files():
            try:
                size += path.stat().st_size
            except OSError:
                continue
            files += 1
            if images is not None:
                images.add(path.name)
        return {"metadata_entries": count, "image_files": files, "image_bytes": size}


# ---------------------------------------------------------------------------
# Проверка доступности API
# ---------------------------------------------------------------------------

def _probe_http(url: str, headers: dict[str, str] | None = None, accept_json: bool = True) -> dict[str, Any]:
    started = time.monotonic()
    request_headers = {"User-Agent": UA, "Accept": "application/json" if accept_json else "*/*"}
    if headers:
        request_headers.update(headers)
    request = urllib.request.Request(url, headers=request_headers)
    try:
        with urllib.request.urlopen(request, timeout=PROBE_TIMEOUT) as response:
            response.read(4096)
            code = response.status
        latency = int((time.monotonic() - started) * 1000)
        ok = 200 <= code < 300
        return {
            "ok": ok,
            "label": "Доступен" if ok else "Ошибка API",
            "status": "ok" if ok else f"http_{code}",
            "http_status": code,
            "latency_ms": latency,
            "detail": f"HTTP {code}",
        }
    except urllib.error.HTTPError as exc:
        latency = int((time.monotonic() - started) * 1000)
        code = int(exc.code)
        if code in (401, 403):
            label, status = "Ошибка авторизации", "unauthorized"
        else:
            label, status = "Ошибка API", f"http_{code}"
        return {
            "ok": False, "label": label, "status": status,
            "http_status": code, "latency_ms": latency, "detail": f"HTTP {code}",
        }
    except (TimeoutError, OSError, urllib.error.URLError) as exc:
        latency = int((time.monotonic() - started) * 1000)
        reason = getattr(exc, "reason", exc)
        is_timeout = isinstance(reason, TimeoutError) or "timed out" in str(reason).lower()
        return {
            "ok": False,
            "label": "Таймаут" if is_timeout else "Нет соединения",
            "status": "timeout" if is_timeout else "network",
            "http_status": None,
            "latency_ms": latency,
            "detail": "Сервер не ответил вовремя" if is_timeout else "Сетевая ошибка",
        }


def probe_providers(service: MetadataService | None) -> dict[str, Any]:
    """Проверяет TMDB, TheIntroDB и AniSkip. Возвращает только статусы, без секретов."""

    def probe_tmdb() -> dict[str, Any]:
        token = service._token() if service is not None else read_token_file("")
        if not token:
            return {
                "ok": False, "label": "Нет токена", "status": "no_token",
                "http_status": None, "latency_ms": 0,
                "detail": "Файл intro_skip/.env не содержит TMDB_BEARER_TOKEN",
            }
        params = urllib.parse.urlencode({"language": service.locale if service is not None else "ru-RU"})
        result = _probe_http(f"{TMDB_BASE}/configuration?{params}", {"Authorization": "Bearer " + token})
        if result["status"] == "http_404":
            # Другой безопасный эндпоинт, если /configuration недоступен.
            result = _probe_http(f"{TMDB_BASE}/tv/1399?{params}", {"Authorization": "Bearer " + token})
        return result

    def probe_theintrodb() -> dict[str, Any]:
        params = urllib.parse.urlencode({
            "tmdb_id": 1399, "season": 2, "episode": 6, "duration_ms": 3239456,
        })
        return _probe_http(f"https://api.theintrodb.org/v4/media?{params}")

    def probe_aniskip() -> dict[str, Any]:
        params = urllib.parse.urlencode([
            ("types[]", "op"), ("types[]", "ed"), ("types[]", "recap"), ("episodeLength", 1447),
        ])
        return _probe_http(f"https://api.aniskip.com/v2/skip-times/16498/5?{params}")

    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = {
            "tmdb": pool.submit(probe_tmdb),
            "theintrodb": pool.submit(probe_theintrodb),
            "aniskip": pool.submit(probe_aniskip),
        }
        providers: dict[str, Any] = {}
        for name, future in futures.items():
            try:
                providers[name] = future.result(timeout=PROBE_TIMEOUT + 3)
            except Exception as exc:  # noqa: BLE001
                providers[name] = {
                    "ok": False, "label": "Нет соединения", "status": "network",
                    "http_status": None, "latency_ms": 0, "detail": type(exc).__name__,
                }
    return {"checked_at": int(time.time()), "providers": providers}
