"""Opt-in AniList lookups. Keep UTC timestamps, never the PC's current UTC offset."""
from datetime import date
import http.client
import json
import sqlite3
import threading
import time
import urllib.error
import urllib.request

import anime_titles

from PySide6.QtCore import QObject, QTimer, Signal

SEARCH = """query($name:String,$id:Int) {
  Page(perPage: 8) { media(type:ANIME,search:$name,id:$id) {
    id title { romaji english native } startDate { year } format episodes
  } }
}"""
SCHEDULE = """query($id:Int!,$page:Int!,$since:Int!,$until:Int!,$recent:Boolean!) {
  Media(type:ANIME,id:$id) {
    id title { english romaji } status startDate { year month day } nextAiringEpisode { episode airingAt }
    airingSchedule(notYetAired:true,page:$page,perPage:25) {
      pageInfo { hasNextPage }
      nodes { episode airingAt }
    }
  }
  recent: Page(page:1,perPage:50) @include(if:$recent) {
    airingSchedules(mediaId:$id,airingAt_greater:$since,airingAt_lesser:$until,sort:TIME) {
      mediaId episode airingAt
    }
  }
}"""


_request_lock = threading.Lock()
_next_slot = 0
# The largest request is eight franchise seeds. Two MiB is generous for
# its strictly selected fields and bounds unexpected provider responses.
JSON_LIMIT = 2 * 1024 * 1024
MAX_SCHEDULE_PAGES = 8
MAX_RETRIES = 2
RETRY_DELAY = 60


class RateLimited(ValueError):
    def __init__(self, retry_after):
        super().__init__("AniList rate limit")
        self.retry_after = max(1.0, float(retry_after))


class ScheduleTimes(dict):
    """Ordinary episode mapping with a marker for interrupted pagination."""
    partial = False
    retry_after = 0.0
    media_status = ""
    rate_limited = False


def request(query, variables):
    global _next_slot
    # Schedule, title lookup and personal franchise requests share the same server limit.
    with _request_lock:
        wait = _next_slot - time.monotonic()
        if wait > 2.3:
            raise RateLimited(wait)
        if wait > 0:
            time.sleep(wait)
        _next_slot = time.monotonic() + 2.2
    try:
        return _request(query, variables)
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            delay = exc.headers.get("Retry-After", "")
            seconds = max(1, int(delay)) if delay.isdecimal() and len(delay) <= 5 else 60
            with _request_lock:
                _next_slot = max(_next_slot, time.monotonic() + seconds)
            raise RateLimited(seconds) from None
        raise


def _request(query, variables):
    body = json.dumps(dict(query=query, variables=variables)).encode()
    req = urllib.request.Request("https://graphql.anilist.co", body,
                                 {"Content-Type": "application/json", "User-Agent": "BetterMPV"})
    with urllib.request.urlopen(req, timeout=10) as response:
        body = response.read(JSON_LIMIT + 1)
    if len(body) > JSON_LIMIT:
        raise ValueError("AniList response too large")
    try:
        payload = json.loads(body)
    except (ValueError, RecursionError):
        raise ValueError("Invalid AniList response") from None
    if not isinstance(payload, dict) or payload.get("errors") or not isinstance(payload.get("data"), dict):
        raise ValueError("AniList query failed")
    return payload["data"]


def search(text):
    variables = {"id": int(text)} if text.isascii() and text.isdecimal() else {"name": text}
    items = request(SEARCH, variables)["Page"]["media"]
    results = []
    for item in items:
        title = item["title"]
        label = title.get("romaji") or title.get("english") or title.get("native") or ""
        parts = (label, item["startDate"].get("year"), item.get("format"), "#" + str(item["id"]))
        results.append(dict(media=item["id"], label=" · ".join(str(v) for v in parts if v)))
    return results


def premiere_day(item):
    if item.get("status") != "NOT_YET_RELEASED":
        return ""
    try:
        start = item["startDate"]
        if not all(type(start[k]) is int for k in ("year", "month", "day")):
            return ""
        return date(start["year"], start["month"], start["day"]).isoformat()
    except (KeyError, TypeError, ValueError):
        return ""


def schedule(media, *, include_announcement=False, include_titles=False):
    """Fetch exact-ID upcoming pages and best-effort recent airings."""
    result = ScheduleTimes()
    first = None
    now = int(time.time())
    until, since = now + 1, now - 8 * 86400

    def add(items, *, recent=False):
        for item in items:
            ep = item.get("episode") if isinstance(item, dict) else None
            stamp = item.get("airingAt") if isinstance(item, dict) else None
            if type(ep) is not int or not 0 < ep <= 99999 or type(stamp) is not int or not 0 < stamp < 4102444800:
                # A broken upcoming row cannot confirm that a cached episode was withdrawn.
                if not recent:
                    result.partial = True
                    result.retry_after = RETRY_DELAY
                continue
            if recent and (type(item.get("mediaId")) is not int or item["mediaId"] != media
                           or not since < stamp < until):
                continue
            result[str(ep)] = stamp

    for page in range(1, MAX_SCHEDULE_PAGES + 1):
        try:
            payload = request(SCHEDULE, {"id": media, "page": page, "since": since,
                                         "until": until, "recent": page == 1})
            data = payload["Media"]
            if not isinstance(data, dict) or type(data.get("id")) is not int or data["id"] != media:
                raise ValueError("Unexpected AniList media")
            connection = data["airingSchedule"]
            items = connection["nodes"]
            if not isinstance(items, list):
                raise ValueError("Invalid AniList episode page")
            # An interrupted later page is not permission to discard earlier
            # confirmed dates or replace a cache with an apparently empty answer.
            if first is None:
                first = data
                result.media_status = data.get("status") or ""
                recent = payload.get("recent") or {}
                add(recent.get("airingSchedules") or [], recent=True)
            add(items)
            if isinstance(data.get("nextAiringEpisode"), dict):
                add([data["nextAiringEpisode"]])
            page_info = connection.get("pageInfo")
            more = page_info.get("hasNextPage") if isinstance(page_info, dict) else None
            if type(more) is not bool:
                raise ValueError("Invalid AniList pagination")
            if not more:
                break
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError,
                RecursionError, OverflowError) as exc:
            if first is None:
                raise
            result.partial = True
            result.rate_limited = isinstance(exc, RateLimited)
            result.retry_after = exc.retry_after if result.rate_limited else RETRY_DELAY
            break
    else:
        # The bounded 200 upcoming episodes were fetched, but the provider
        # reports more. Keep those dates and report that the result is partial.
        result.partial = True
        result.retry_after = 21600
    if include_titles:
        names = first.get("title") or {}
        return result, premiere_day(first), {k: v for k in ("english", "romaji")
                                            if isinstance(names, dict) and (v := anime_titles.title(names.get(k)))}
    if include_announcement:
        return result, premiere_day(first)
    return result


class Client(QObject):
    done = Signal(object)
    results = Signal(int, "QVariantList", bool)
    changed = Signal()
    statusChanged = Signal()

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.pending = {}
        self.failed = set()
        self.busy = False
        self.current_media = 0
        self.active_generation = -1
        self.retry_at = {}
        self.attempts = {}
        self.next_request = 0
        self.generation = self.serial = 0
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.pump)
        self.done.connect(self.finish)

    @property
    def working(self):
        if not self.app.features["online"]:
            return False
        if self.busy and self.current_media and self.active_generation == self.generation:
            return True
        now = time.monotonic()
        # A long provider backoff is a retry state, not an endlessly spinning
        # refresh button. Work queued for the normal pacing interval is loading.
        return (self.next_request <= now + 3
                and any(media and self.retry_at.get(media, 0) <= now + 3 for media in self.pending))

    @property
    def cache(self):
        return self.app.journal.options.get("anilist_cache", {})

    def invalidate(self):
        self.generation += 1
        self.pending.clear()
        self.failed.clear()
        self.retry_at.clear()
        self.attempts.clear()
        self.timer.stop()
        self.statusChanged.emit()

    def find(self, text):
        self.serial += 1
        self.pending[0] = (self.serial, text)
        self.pump()
        return self.serial

    def refresh(self, ids, force=False):
        if not self.app.features["online"]:
            return
        now, mono = time.time(), time.monotonic()
        ids = set(ids)
        for media in sorted(ids):
            entry = self.cache.get(str(media), {})
            last = entry.get("updated", 0)
            if (not force and self.retry_at.get(media, 0) > mono) or media in self.pending or (
                    self.busy and media == self.current_media and self.active_generation == self.generation):
                continue
            if force or media in self.failed or entry.get("partial") or "titles" not in entry or not 0 <= now - last < 21600:
                self.attempts[media] = 0
                self.retry_at.pop(media, None)
                self.pending[media] = None
        self.statusChanged.emit()
        self.pump()

    def pump(self):
        if self.busy or not self.pending or self.app._closing or not self.app.features["online"]:
            return
        ids = self.app.animeIds()
        for media in list(self.pending):
            if media and media not in ids:
                del self.pending[media]
                self.failed.discard(media)
                self.retry_at.pop(media, None)
                self.attempts.pop(media, None)
        if not self.pending:
            self.statusChanged.emit()
            return
        now = time.monotonic()
        if self.next_request > now:
            self.timer.start(min(2**31 - 1, int((self.next_request - now) * 1000) + 1))
            self.statusChanged.emit()
            return
        ready = [media for media in self.pending if self.retry_at.get(media, 0) <= now]
        if not ready:
            earliest = min(self.retry_at[media] for media in self.pending)
            self.timer.start(max(1, min(2**31 - 1, int((earliest - now) * 1000) + 1)))
            self.statusChanged.emit()
            return
        media = 0 if 0 in ready else ready[0]
        job = self.pending.pop(media)
        generation = self.generation
        self.busy = True
        self.current_media = media
        self.active_generation = generation
        self.next_request = time.monotonic() + 2.2
        self.statusChanged.emit()

        def worker():
            value, retry = None, 0
            try:
                value = schedule(media, include_titles=True) if media else search(job[1])
            except RateLimited as exc:
                retry = exc.retry_after
            except urllib.error.HTTPError as exc:
                if exc.code == 429:
                    delay = exc.headers.get("Retry-After", "")
                    retry = int(delay) if delay.isdecimal() and len(delay) <= 5 else 60
            except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError,
                    RecursionError, OverflowError):
                pass
            try:
                self.done.emit((generation, media, job, value, retry))
            except RuntimeError:
                pass  # Qt was already torn down.

        threading.Thread(target=worker, daemon=True, name="anilist").start()

    def _retry(self, media, delay):
        self.failed.add(media)
        count = self.attempts.get(media, 0) + 1
        self.attempts[media] = count
        self.retry_at[media] = time.monotonic() + max(delay, RETRY_DELAY * count)
        if count <= MAX_RETRIES:
            # Give other due IDs a turn before the retry.
            self.pending.setdefault(media, None)

    def finish(self, result):
        self.busy = False
        self.current_media = 0
        generation, media, job, value, retry = result
        if retry:
            self.next_request = max(self.next_request, time.monotonic() + retry)
        if generation == self.generation and not self.app._closing and self.app.features["online"]:
            if not media:
                self.results.emit(job[0], value or [], value is None)
            elif media in self.app.animeIds():
                if value is None:
                    self._retry(media, retry)
                else:
                    now = int(time.time())
                    key = str(media)
                    ids = self.app.animeIds()
                    cache = {k: v for k, v in self.cache.items()
                             if isinstance(k, str) and k.isascii() and k.isdecimal() and len(k) <= 10 and int(k) in ids}
                    previous = cache.get(key, {})
                    times, premiere, *aliases = value if isinstance(value, tuple) else (value, "")
                    partial = bool(getattr(times, "partial", False))
                    old = {n: t for n, t in previous.get("times", {}).items()
                           if type(t) is int and (now - 8 * 86400 < t <= now or partial and t > now)}
                    names = {k: v for source in (previous.get("titles") or {}, aliases[0] if aliases else {})
                             if isinstance(source, dict) for k in ("english", "romaji")
                             if (v := anime_titles.title(source.get(k)))}
                    cache[key] = dict(updated=now, times={**old, **times}, titles=names)
                    if premiere:
                        cache[key]["premiere"] = premiere
                    if status := getattr(times, "media_status", ""):
                        cache[key]["status"] = status
                    if partial:
                        cache[key]["partial"] = True
                    try:
                        self.app.journal.save("anilist_cache", cache)
                        if partial:
                            delay = getattr(times, "retry_after", 0)
                            if getattr(times, "rate_limited", False):
                                self.next_request = max(self.next_request, time.monotonic() + delay)
                            self._retry(media, delay)
                        else:
                            self.failed.discard(media)
                            self.retry_at.pop(media, None)
                            self.attempts.pop(media, None)
                    except sqlite3.Error:
                        self._retry(media, 0)
                self.changed.emit()
        self.statusChanged.emit()
        self.pump()
