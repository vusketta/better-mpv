"""Opt-in AniList lookups. Keep UTC timestamps, never the PC's current UTC offset."""
import http.client
import json
import sqlite3
import threading
import time
import urllib.error
import urllib.request

from PySide6.QtCore import QObject, QTimer, Signal

SEARCH = """query($name:String,$id:Int) {
  Page(perPage: 8) { media(type:ANIME,search:$name,id:$id) {
    id title { romaji english native } startDate { year } format episodes
  } }
}"""
SCHEDULE = """query($id:Int!) {
  Media(type:ANIME,id:$id) {
    id airingSchedule(notYetAired:true,perPage:50) { nodes { episode airingAt } }
  }
}"""


_request_lock = threading.Lock()
_next_slot = 0


def request(query, variables):
    global _next_slot
    # Public browsing shares the same server limit as personal schedule refreshes.
    with _request_lock:
        wait = _next_slot - time.monotonic()
        if wait > 2.3:
            raise ValueError("AniList rate limit")
        if wait > 0:
            time.sleep(wait)
        _next_slot = time.monotonic() + 2.2
    try:
        return _request(query, variables)
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            delay = exc.headers.get("Retry-After", "")
            with _request_lock:
                _next_slot = time.monotonic() + (int(delay) if delay.isdecimal() and len(delay) <= 5 else 60)
        raise


def _request(query, variables):
    body = json.dumps(dict(query=query, variables=variables)).encode()
    req = urllib.request.Request("https://graphql.anilist.co", body,
                                 {"Content-Type": "application/json", "User-Agent": "BetterMPV"})
    with urllib.request.urlopen(req, timeout=10) as response:
        payload = json.load(response)
    if payload.get("errors"):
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


def schedule(media):
    data = request(SCHEDULE, {"id": media})["Media"]
    if data["id"] != media:
        raise ValueError("Unexpected AniList media")
    result = {}
    for item in data["airingSchedule"]["nodes"]:
        ep, stamp = item["episode"], item["airingAt"]
        if type(ep) is int and 0 < ep <= 99999 and type(stamp) is int and 0 < stamp < 4102444800:
            result[str(ep)] = stamp
    return result


class Client(QObject):
    done = Signal(object)
    results = Signal(int, "QVariantList", bool)
    changed = Signal()

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.pending = {}
        self.failed = set()
        self.busy = False
        self.next_request = 0
        self.generation = self.serial = 0
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.pump)
        self.done.connect(self.finish)

    @property
    def cache(self):
        return self.app.journal.options.get("anilist_cache", {})

    def invalidate(self):
        self.generation += 1
        self.pending.clear()
        self.failed.clear()
        self.timer.stop()

    def find(self, text):
        self.serial += 1
        self.pending[0] = (self.serial, text)
        self.pump()
        return self.serial

    def refresh(self, ids, force=False):
        if not self.app.features["online"]:
            return
        now = time.time()
        for media in ids:
            last = self.cache.get(str(media), {}).get("updated", 0)
            if force or not 0 <= now - last < 21600:
                self.pending[media] = None
        self.pump()

    def pump(self):
        if self.busy or not self.pending or self.app._closing or not self.app.features["online"]:
            return
        wait = self.next_request - time.monotonic()
        if wait > 0:
            self.timer.start(int(wait * 1000) + 1)
            return
        if 0 not in self.pending:
            ids = self.app.animeIds()
            for media in list(self.pending):
                if media not in ids:
                    del self.pending[media]
            if not self.pending:
                return
        media = 0 if 0 in self.pending else next(iter(self.pending))
        job = self.pending.pop(media)
        generation = self.generation
        self.busy = True
        self.next_request = time.monotonic() + 2.2

        def worker():
            value, retry = None, 0
            try:
                value = schedule(media) if media else search(job[1])
            except urllib.error.HTTPError as exc:
                if exc.code == 429:
                    delay = exc.headers.get("Retry-After", "")
                    retry = int(delay) if delay.isdecimal() and len(delay) <= 5 else 60
            except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError):
                pass
            try:
                self.done.emit((generation, media, job, value, retry))
            except RuntimeError:
                pass  # Qt was already torn down.

        threading.Thread(target=worker, daemon=True, name="anilist").start()

    def finish(self, result):
        self.busy = False
        generation, media, job, value, retry = result
        if retry:
            self.next_request = time.monotonic() + retry
        if generation == self.generation and not self.app._closing and self.app.features["online"]:
            if not media:
                self.results.emit(job[0], value or [], value is None)
            elif media in self.app.animeIds():
                if value is None:
                    self.failed.add(media)
                else:
                    now = int(time.time())
                    key = str(media)
                    ids = self.app.animeIds()
                    cache = {k: v for k, v in self.cache.items() if int(k) in ids}
                    # AniList guarantees future dates only. Retain the last week locally.
                    past = {n: t for n, t in cache.get(key, {}).get("times", {}).items()
                            if now - 8 * 86400 < t <= now}
                    cache[key] = dict(updated=now, times={**past, **value})
                    try:
                        self.app.journal.save("anilist_cache", cache)
                        self.failed.discard(media)
                    except sqlite3.Error:
                        self.failed.add(media)
                self.changed.emit()
        self.pump()
