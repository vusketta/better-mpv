"""Small, disposable local caches for public TMDB recommendation metadata/art."""
from collections import OrderedDict, defaultdict, deque
from contextlib import closing
import json
import hashlib
import http.client
import re
import sqlite3
import threading
import time
import os
import tempfile
import urllib.error
import urllib.request

# Only public CDN art is admitted; URLs from manual cards or query parameters
# must never become arbitrary downloads, file names or cache entries.
ART = re.compile(r"https://image[.]tmdb[.]org/t/p/w342/([a-zA-Z0-9_-]{1,120}[.](?:jpg|jpeg|png|webp))")
ART_FILES = 240
ART_BYTES = 48 * 1024 * 1024
MAX_SPECULATIVE_ART = 6  # One full next shelf, still one worker.
META_NAME = "pick-pages-v1.sqlite"
FRESH = 6 * 3600
STALE = 7 * 86400
SYNOPSIS_ID = re.compile(r"tmdb:(movie|tv):([1-9][0-9]{0,15})")
SYNOPSIS_URL = re.compile(r"https://www[.]themoviedb[.]org/(movie|tv)/([1-9][0-9]{0,15})")
SYNOPSIS_LIMIT = 256
SYNOPSIS_ERROR_TTL = 60


def _synopsis_rows(db, locale):
    try:
        rows = db.execute("SELECT identity, stamp, source_locale, text FROM synopses WHERE locale=? "
                          "ORDER BY stamp DESC LIMIT ?", (locale, SYNOPSIS_LIMIT)).fetchall()
    except sqlite3.Error:
        return {}
    now = time.time()
    return {identity: (text, source) for identity, stamp, source, text in rows
            if (isinstance(identity, str) and SYNOPSIS_ID.fullmatch(identity)
                and isinstance(text, str) and len(text) <= 700
                and source in ("ru-RU", "en-US")
                and isinstance(stamp, (int, float))
                and 0 <= now - stamp <= (STALE if text else FRESH))}


def _enrich_cached_rows(db, key, cards):
    # Old page versions remain valid: an absent overview is not a cache miss
    # for the other metadata. Overlay any already resolved public synopsis.
    try:
        locale = json.loads(key)[1]
    except (ValueError, TypeError, IndexError, KeyError):
        return
    if locale not in ("ru-RU", "en-US") or all(row.get("overview") for row in cards):
        return
    synopses = _synopsis_rows(db, locale)
    for row in cards:
        url = row.get("url")
        match = SYNOPSIS_URL.fullmatch(url) if isinstance(url, str) else None
        if not row.get("overview") and match:
            resolved = synopses.get(f"tmdb:{match[1]}:{match[2]}")
            if resolved:
                row["overview"], row["overviewLocale"] = resolved


def read_synopsis(service, identity, locale):
    try:
        with service._disk_lock:
            path = service.cache_dir / META_NAME
            if not path.is_file():
                return None
            with closing(sqlite3.connect(path)) as db:
                return _synopsis_rows(db, locale).get(identity)
    except (OSError, sqlite3.Error, ValueError, TypeError):
        return None


def write_synopsis(service, identity, locale, text, source, epoch):
    try:
        with service._disk_lock:
            if service.cache_epoch != epoch:
                return
            service.cache_dir.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(service.cache_dir / META_NAME)) as db, db:
                db.execute("CREATE TABLE IF NOT EXISTS synopses (identity TEXT, locale TEXT, stamp REAL, "
                           "source_locale TEXT, text TEXT, PRIMARY KEY(identity, locale))")
                db.execute("INSERT OR REPLACE INTO synopses VALUES (?,?,?,?,?)",
                           (identity, locale, time.time(), source, text))
                if text and source != locale:
                    db.execute("INSERT OR REPLACE INTO synopses VALUES (?,?,?,?,?)",
                               (identity, source, time.time(), source, text))
                db.execute("DELETE FROM synopses WHERE rowid IN (SELECT rowid FROM synopses "
                           "ORDER BY stamp DESC LIMIT -1 OFFSET ?)", (SYNOPSIS_LIMIT,))
    except (OSError, sqlite3.Error, ValueError, TypeError):
        pass


class OverviewQueue:
    """One lazy hover worker, one newest pending card, no shelf-wide requests."""
    def __init__(self, service, publish):
        self.service = service
        self.publish = publish
        self.lock = threading.RLock()
        self.latest = None
        self.pending = None
        self.running = False
        self.closed = False
        self.memory = OrderedDict()

    def request(self, number, identity, locale):
        if not SYNOPSIS_ID.fullmatch(identity) or locale not in ("ru-RU", "en-US"):
            return False
        with self.lock:
            if self.closed:
                return False
            self.latest = self.pending = (number, self.service.cache_epoch, identity, locale)
            if not self.running:
                self.running = True
                threading.Thread(target=self._run, name="pick-overview", daemon=True).start()
        return True

    def cancel(self, *, clear=False):
        with self.lock:
            self.latest = self.pending = None
            if clear:
                self.memory.clear()

    def close(self):
        with self.lock:
            self.closed = True
            self.cancel(clear=True)

    def wanted(self, job):
        with self.lock:
            return (not self.closed and self.latest is not None
                    and self.latest[1:] == job[1:] and self.service.cache_epoch == job[1])

    def _lookup(self, job):
        _, epoch, identity, locale = job
        key = job[1:]
        with self.lock:
            saved = self.memory.get(key)
            if saved and saved[0] > time.monotonic():
                self.memory.move_to_end(key)
                return saved[1]
        stored = read_synopsis(self.service, identity, locale)
        if stored is not None:
            result = (*stored, "ready")
        elif not self.wanted(job):
            return None
        else:
            match = SYNOPSIS_ID.fullmatch(identity)
            try:
                synopsis = self.service.pick_synopsis(match[1], int(match[2]), locale,
                                                      lambda: self.wanted(job))
            except Exception:
                # The UI never exposes provider errors, payloads or credentials.
                result = ("", locale, "error")
            else:
                if synopsis is None:
                    return None
                text, source = synopsis
                if not self.closed:
                    write_synopsis(self.service, identity, locale, text, source, epoch)
                result = (text, source, "ready")
        with self.lock:
            if not self.closed and self.service.cache_epoch == epoch:
                ttl = SYNOPSIS_ERROR_TTL if result[2] == "error" else (STALE if result[0] else FRESH)
                self.memory[key] = (time.monotonic() + ttl, result)
                self.memory.move_to_end(key)
                while len(self.memory) > SYNOPSIS_LIMIT:
                    self.memory.popitem(last=False)
        return result

    def _run(self):
        while True:
            with self.lock:
                if self.closed or self.pending is None:
                    self.running = False
                    return
                job, self.pending = self.pending, None
            try:
                result = self._lookup(job)
            except Exception:
                result = ("", job[3], "error")
            with self.lock:
                if result is None or not self.wanted(job):
                    continue
                # A quick re-hover of the same identity joins the running job.
                number, epoch, identity, _ = self.latest
                self.pending = None
            try:
                self.publish(number, epoch, identity, *result)
            except RuntimeError:
                pass



def read_page(service, key):
    if not hasattr(service, "cache_dir"):
        return None
    path = service.cache_dir / META_NAME
    try:
        with service._disk_lock:
            if not path.is_file():
                return None
            with closing(sqlite3.connect(path)) as db:
                row = db.execute("SELECT stamp, data FROM pages WHERE key = ?", (key,)).fetchone()
                if row and 0 <= time.time() - row[0] <= STALE and len(row[1]) <= 128000:
                    cards, nxt = json.loads(row[1])
                    if isinstance(cards, list) and all(isinstance(r, dict) for r in cards) and type(nxt) is int:
                        _enrich_cached_rows(db, key, cards)
                        return time.time() - row[0] < FRESH, cards, nxt
    except (OSError, sqlite3.Error, ValueError, TypeError):
        pass
    return None


def write_page(service, key, cards, nxt, epoch):
    if not hasattr(service, "cache_dir"):
        return
    try:
        data = json.dumps([cards, nxt], ensure_ascii=False, separators=(",", ":"))
        if len(data) > 128000:
            return
        with service._disk_lock:
            if service.cache_epoch != epoch:
                return
            service.cache_dir.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(service.cache_dir / META_NAME)) as db, db:
                db.execute("CREATE TABLE IF NOT EXISTS pages (key TEXT PRIMARY KEY, stamp REAL, data TEXT)")
                db.execute("INSERT OR REPLACE INTO pages VALUES(?,?,?)", (key, time.time(), data))
                db.execute("DELETE FROM pages WHERE key IN (SELECT key FROM pages ORDER BY stamp DESC LIMIT -1 OFFSET 40)")
    except (OSError, sqlite3.Error, ValueError, TypeError):
        pass


class Impressions:
    """Soft, bounded 48h rotation across launches; no paths, titles, ratings or provider sync."""
    def __init__(self, service):
        self.service = service
        self.lock = threading.Lock()
        self.carry = {}
        self.recent = {}
        self.pending = {}
        self.writing = False

    @staticmethod
    def fingerprint(key):
        return hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]

    def snapshot(self, group):
        with self.lock:
            if group in self.carry:
                return self.carry[group]
        keys = []
        service = self.service
        path = service.cache_dir / META_NAME
        try:
            with service._disk_lock:
                if path.is_file():
                    with closing(sqlite3.connect(path)) as db:
                        row = db.execute("SELECT data FROM impressions WHERE scope=?", (str(group),)).fetchone()
                        if row:
                            now = time.time()
                            keys = [(k, t) for k, t in json.loads(row[0])[-64:]
                                    if isinstance(k, str) and 0 <= now - t < 48 * 3600]
        except (OSError, sqlite3.Error, TypeError, ValueError):
            pass
        with self.lock:
            self.recent.setdefault(group, deque(keys, maxlen=64))
            return self.carry.setdefault(group, frozenset(k for k, _ in keys))

    def record(self, group, keys, *, reset=False):
        with self.lock:
            if reset:
                self.carry[group] = frozenset()
                self.recent[group] = deque(maxlen=64)
            history = self.recent.setdefault(group, deque(maxlen=64))
            now = time.time()
            history.extend((self.fingerprint(k), now) for k in keys)
            self.pending[group] = (self.service.cache_epoch, list(history))
            if not self.writing:
                self.writing = True
                threading.Thread(target=self._run, name="pick-impressions", daemon=True).start()

    def _run(self):
        while True:
            with self.lock:
                if not self.pending:
                    self.writing = False
                    return
                group, (epoch, history) = self.pending.popitem()
            service = self.service
            try:
                with service._disk_lock:
                    if service.cache_epoch != epoch:
                        continue
                    service.cache_dir.mkdir(parents=True, exist_ok=True)
                    with closing(sqlite3.connect(service.cache_dir / META_NAME)) as db, db:
                        db.execute("CREATE TABLE IF NOT EXISTS impressions (scope TEXT PRIMARY KEY, data TEXT)")
                        db.execute("INSERT OR REPLACE INTO impressions VALUES (?,?)",
                                   (str(group), json.dumps(history)))
            except (OSError, sqlite3.Error):
                pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


_transport = threading.local()
_ART_LIMIT = 2 * 1024 * 1024
_CDN = "image.tmdb.org"


def _close_connection():
    connection = getattr(_transport, "connection", None)
    if connection is not None:
        connection.close()
        _transport.connection = None


def read_art_bytes(source):
    """Reuse TLS on the single approved CDN. Configured proxies keep stdlib proxy handling."""
    if not ART.fullmatch(source):
        return b""
    headers = {"Accept": "image/*", "User-Agent": "BetterMPV/1.0"}
    if not hasattr(_transport, "proxy"):
        proxies = urllib.request.getproxies()
        _transport.proxy = bool(proxies.get('https') or proxies.get('all'))
    if _transport.proxy:
        req = urllib.request.Request(source, headers=headers)
        try:
            with urllib.request.build_opener(_NoRedirect).open(req, timeout=4) as response:
                return response.read(_ART_LIMIT + 1)
        except urllib.error.HTTPError as error:
            error.close()
            return b""
    # http.client performs the normal hostname/certificate verification. It
    # never follows redirects. Only retry a dropped *reused* keep-alive once.
    reused = getattr(_transport, "connection", None) is not None
    for attempt in range(2 if reused else 1):
        try:
            connection = getattr(_transport, "connection", None)
            if connection is None:
                connection = _transport.connection = http.client.HTTPSConnection(_CDN, timeout=4)
            connection.request("GET", source[len("https://" + _CDN):], headers=headers)
            with connection.getresponse() as response:
                if response.status != 200:
                    _close_connection()
                    return b""
                data = response.read(_ART_LIMIT + 1)
                if len(data) > _ART_LIMIT:
                    _close_connection()
                return data
        except (OSError, http.client.HTTPException) as exc:
            _close_connection()
            # Retrying a real CDN timeout may double a stalled job's latency.
            # Only recover a dropped, previously reusable connection.
            if (attempt or not reused or not isinstance(exc, (
                    BrokenPipeError, ConnectionResetError, ConnectionAbortedError,
                    http.client.RemoteDisconnected, http.client.CannotSendRequest,
                    http.client.NotConnected))):
                return b""
    return b""


def download_art(service, source, filename, epoch):
    """Fixed CDN/path only, no redirects; validate the decoded thumbnail before publishing."""
    match = ART.fullmatch(source)
    if not match or filename != "pick-w342-" + match[1] or epoch != service.cache_epoch:
        return False
    try:
        data = read_art_bytes(source)
    except (OSError, ValueError, http.client.HTTPException):
        return False
    if not 0 < len(data) <= _ART_LIMIT or epoch != service.cache_epoch:
        return False
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QImageReader
    buf = QBuffer()
    buf.setData(QByteArray(data))
    buf.open(QIODevice.ReadOnly)
    reader = QImageReader(buf)
    size = reader.size()
    if (bytes(reader.format()).lower() not in (b"png", b"jpg", b"jpeg", b"webp")
            or not 0 < size.width() <= 684 or not 0 < size.height() <= 2048 or reader.read().isNull()):
        return False
    with service._disk_lock:
        if epoch != service.cache_epoch:
            return False
        service.image_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=service.image_dir, suffix=".part", delete=False) as tmp:
            tmpname = tmp.name
            try:
                tmp.write(data)
                tmp.close()
                os.replace(tmpname, service.image_dir / filename)
            finally:
                try:
                    os.unlink(tmpname)
                except FileNotFoundError:
                    pass
    return True


class PosterQueue:
    """Replace queued stale work, coalesce duplicate URLs, cap workers and disk use."""
    def __init__(self, service, publish):
        self.service = service
        self.publish = publish
        self.lock = threading.RLock()
        self.pending = OrderedDict()
        self.active = set()
        self.primary_jobs = set()
        self.scheduled = set()
        self.finished = set()
        self.listeners = defaultdict(set)
        self.primary = []
        self.spec = []
        self.workers = 0
        self.generation = 0
        self.closed = False

    def resolve(self, cards):
        # Called by the catalog worker, not the UI.
        for card in cards:
            source = card.get("poster", "")
            match = ART.fullmatch(source) if isinstance(source, str) else None
            if not match:
                # A warm card can already contain a local path or an empty
                # unresolved poster. Recheck its captured public source.
                source = card.get("posterSource", "")
                match = ART.fullmatch(source) if isinstance(source, str) else None
            if not match:
                card['poster'] = ''
                continue
            card["posterSource"] = source
            path = self.service.image_dir / ("pick-w342-" + match[1])
            try:
                card["poster"] = path.as_uri() if path.is_file() else ""
            except (OSError, ValueError):
                card["poster"] = ""

    def schedule(self, cards, *, speculative=False, generation=None):
        epoch = self.service.cache_epoch
        with self.lock:
            if self.closed or (generation is not None and generation != self.generation):
                return
            if speculative:
                self.spec = list(cards[:MAX_SPECULATIVE_ART])
            else:
                self.primary = list(cards[:16])
            self._schedule_locked(epoch)

    def _schedule_locked(self, epoch):
        queue = OrderedDict()
        listeners = defaultdict(set)
        primary_jobs = set()
        for index, card in enumerate(self.primary + (self.spec if self.primary else [])):
            if not isinstance(card, dict) or card.get("poster"):
                continue
            source = card.get("posterSource", "")
            if not isinstance(source, str) or not ART.fullmatch(source):
                continue
            job = epoch, source
            queue[job] = None
            if index < len(self.primary):
                primary_jobs.add(job)
                # Speculation is disk-only. Do not send invisible art to QML;
                # a promoted in-flight URL acquires the normal UI listener.
                listeners[job].add(str(card.get("identity", "")))
        with self.lock:
            if self.closed:
                return
            self.primary_jobs = primary_jobs
            self.scheduled = set(queue)
            # A progress update or speculative schedule must not re-download
            # a failed thumbnail repeatedly during the same UI request.
            self.finished.intersection_update(queue)
            self.pending = OrderedDict((j, None) for j in queue
                                       if j not in self.active and j not in self.finished)
            self.listeners = listeners
            for _ in range(min(len(self.pending), 3 - self.workers)):
                self.workers += 1
                threading.Thread(target=self._run, name="pick-art", daemon=True).start()

    def cancel(self, generation=None):
        with self.lock:
            if generation is not None:
                self.generation = generation
            self.pending.clear()
            self.primary_jobs.clear()
            self.scheduled.clear()
            self.finished.clear()
            self.primary.clear()
            self.spec.clear()
            self.listeners.clear()

    def close(self):
        with self.lock:
            self.closed = True
            self.cancel()

    def _run(self):
        while True:
            with self.lock:
                # Speculation is never allowed to occupy all CDN workers.
                # Reserve two slots so a newly requested shelf can render art
                # even if a predictive thumbnail is slow or unreachable.
                job = next((j for j in self.pending if j in self.primary_jobs), None)
                if job is None and not (self.active - self.primary_jobs):
                    job = next(iter(self.pending), None)
                if job is None or self.closed:
                    self.workers -= 1
                    _close_connection()
                    return
                del self.pending[job]
                epoch, source = job
                self.active.add(job)
            try:
                filename = "pick-w342-" + ART.fullmatch(source)[1]
                path = self.service.image_dir / filename
                cached = path.is_file()
                ok = epoch == self.service.cache_epoch and (cached or download_art(self.service, source, filename, epoch))
                if ok and not cached:
                    self._trim()
            except Exception:
                # A corrupt image, truncated HTTP response or decoder failure
                # is isolated to its own job; never strand one of three workers.
                ok = False
            finally:
                with self.lock:
                    self.active.discard((epoch, source))
                    targets = self.listeners.pop((epoch, source), ()) if not self.closed else ()
                    if not self.closed and (epoch, source) in self.scheduled:
                        self.finished.add((epoch, source))
            if ok and self.service.cache_epoch == epoch:
                for key in targets:
                    try:
                        self.publish(epoch, key, source, path.as_uri())
                    except Exception:
                        pass

    def _trim(self):
        # Verify the bound after actual downloads only, never on disk hits.
        with self.service._disk_lock:
            files = sorted(((p.stat(), p) for p in self.service.image_dir.glob("pick-w342-*")
                            if p.is_file()), key=lambda pair: pair[0].st_mtime, reverse=True)
            size = 0
            for i, (info, path) in enumerate(files):
                size += info.st_size
                if i >= ART_FILES or size > ART_BYTES:
                    path.unlink(missing_ok=True)
