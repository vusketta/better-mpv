"""Local viewing sessions and library preferences, separate from mpv's files."""
from i18n import ENGLISH, tr
import spoilers
from collections import Counter
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta
import csv
import io
import json
import os
from pathlib import Path
import sqlite3
import time
import uuid

import backup
import backlog
import card_links
import relink
from journal_values import SESSION_ID, epoch_seconds, finite_number, parse_day
from media import normalize_key


def elapsed(seconds):
    hours, minutes = divmod(int(seconds) // 60, 60)
    if hours:
        return tr('{} ч {:02} мин').format(hours, minutes)
    return tr('{} мин').format(minutes) if minutes else tr('{} с').format(int(seconds))


def _history_duration(seconds):
    whole = int(seconds)
    if whole < 1:
        return tr("меньше секунды")
    rest = whole % 60
    if whole < 60 or not rest:
        return elapsed(whole)
    return f"{elapsed(whole)} {elapsed(rest)}"


def track_key(track):
    return [str(track.get(k) or "").strip().casefold() for k in ("lang", "title", "codec")] + [
        bool(track.get("forced")), bool(track.get("external"))]


def preference(raw, kind):
    selected = raw.get("aid" if kind == "audio" else "sid")
    if kind == "sub" and selected in ("no", False, None):
        return {"id": "no"}
    for t in raw.get("tracks", []):
        if t["type"] == kind and t["id"] == selected:
            return {"id": selected, "key": track_key(t)}


def match_track(tracks, kind, pref):
    if pref.get("id") == "no":
        return "no"
    key = pref["key"]
    candidates = [t for t in tracks if t["type"] == kind]
    exact = [t for t in candidates if track_key(t) == key]
    if exact:
        return next((t["id"] for t in exact if t["id"] == pref["id"]), exact[0]["id"])
    # Avoid silently switching dubs when more than one has the same language.
    for field in (1, 0):
        hits = [t for t in candidates if key[field] and track_key(t)[field] == key[field]
                and track_key(t)[3] == key[3]]
        if len(hits) == 1:
            return hits[0]["id"]


class Journal:
    def __init__(self, directory, ledger_path=None):
        self.path = Path(directory) / "viewing.sqlite3"
        self.ledger_path = (Path(ledger_path) if ledger_path is not None
                            else self.path.parent.parent / "watch_time.jsonl")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS discovered (path TEXT PRIMARY KEY, added REAL);
                CREATE TABLE IF NOT EXISTS fingerprints (
                    path TEXT PRIMARY KEY, size INTEGER, mtime INTEGER, digest TEXT, kind TEXT, root TEXT,
                    file_id TEXT);
                CREATE TABLE IF NOT EXISTS moved_paths (path TEXT PRIMARY KEY, target TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS reused_paths (path TEXT PRIMARY KEY, cutoff REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS replaced_progress (path TEXT PRIMARY KEY, cutoff REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS retained_movies (
                    id TEXT PRIMARY KEY, path TEXT NOT NULL, root TEXT NOT NULL, added REAL);
                CREATE TABLE IF NOT EXISTS cleared_movies (id TEXT PRIMARY KEY, cleared REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS options (name TEXT PRIMARY KEY, value TEXT);
                CREATE TABLE IF NOT EXISTS progress (path TEXT PRIMARY KEY, updated REAL,
                    position REAL, duration REAL, finished INT);
                CREATE TABLE IF NOT EXISTS sessions (id INTEGER PRIMARY KEY, path TEXT, series TEXT,
                    title TEXT, label TEXT, started REAL, seconds REAL, day TEXT, finished INT,
                    source_id TEXT, eof_confirmed INT NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS removed_sessions (source_id TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS backup_restore_state (
                    singleton INTEGER PRIMARY KEY CHECK(singleton=1), txid TEXT NOT NULL, cutoff REAL NOT NULL);
                CREATE INDEX IF NOT EXISTS calendar ON sessions(day);
                CREATE TABLE IF NOT EXISTS ledger_state (path TEXT PRIMARY KEY, offset INTEGER,
                    size INTEGER, mtime REAL, ino INTEGER, tail BLOB);
                CREATE TABLE IF NOT EXISTS manual_links (
                    entry TEXT PRIMARY KEY, target TEXT UNIQUE NOT NULL, method TEXT NOT NULL,
                    linked REAL NOT NULL, anchor TEXT NOT NULL, digest TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS rejected_links (
                    entry TEXT, target TEXT, PRIMARY KEY(entry, target));
                CREATE TABLE IF NOT EXISTS manual (id TEXT PRIMARY KEY, kind TEXT NOT NULL,
                    title TEXT NOT NULL, url TEXT NOT NULL DEFAULT '', added REAL NOT NULL,
                    watched INT NOT NULL DEFAULT 0, watched_at REAL NOT NULL DEFAULT 0);
            """)
            if "file_id" not in {row[1] for row in db.execute("PRAGMA table_info(fingerprints)")}:
                db.execute("ALTER TABLE fingerprints ADD COLUMN file_id TEXT")
            columns = {row[1] for row in db.execute("PRAGMA table_info(sessions)")}
            if "source_id" not in columns:
                db.execute("ALTER TABLE sessions ADD COLUMN source_id TEXT")
            if "eof_confirmed" not in columns:
                db.execute("ALTER TABLE sessions ADD COLUMN eof_confirmed INT NOT NULL DEFAULT 0")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS sessions_source ON sessions(source_id)")
            db.execute("CREATE INDEX IF NOT EXISTS completed_watch_series ON sessions(series) "
                       "WHERE eof_confirmed=1 AND finished=1")
            ledger_columns = {row[1] for row in db.execute("PRAGMA table_info(ledger_state)")}
            if "tail" not in ledger_columns:
                db.execute("ALTER TABLE ledger_state ADD COLUMN tail BLOB")
            self.options = {k: json.loads(v) for k, v in db.execute("SELECT * FROM options")}
        self.current = None
        self.last = None

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path, timeout=1)) as db, db:
            yield db

    def save(self, name, value):
        self.save_options({name: value})

    def save_options(self, values):
        with self.db() as db:
            db.executemany("INSERT OR REPLACE INTO options VALUES (?,?)",
                           [(name, json.dumps(value)) for name, value in values.items()])
        self.options.update(values)

    @contextmanager
    def retain_movie(self, show):
        """Commit the card before Storage removes the only video file."""
        episode = show["episodes"][0]
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO retained_movies VALUES (?,?,?,?)",
                       (show["id"], episode["path"], show["root"], show["added"]))
            p = episode.get("progress")
            if p:
                db.execute("""
                    INSERT INTO progress VALUES (?,?,?,?,?)
                    ON CONFLICT(path) DO UPDATE SET updated=excluded.updated,
                        position=excluded.position, duration=excluded.duration, finished=excluded.finished
                    WHERE progress.updated < excluded.updated
                """, (normalize_key(episode["path"]), p["updated"], p["position"], p["duration"], p["finished"]))
        try:
            yield
        except (OSError, ValueError, RuntimeError):
            with self.db() as db:
                db.execute("DELETE FROM retained_movies WHERE id=?", (show["id"],))
            raise

    def retained_movies(self):
        with self.db() as db:
            return db.execute("SELECT path, root, added FROM retained_movies").fetchall()

    def _remove_bookmarks(self, db, keys):
        members = self.options.get("watchlist", [])
        kept = [key for key in members if key not in keys]
        if kept != members:
            db.execute("INSERT OR REPLACE INTO options VALUES ('watchlist',?)", (json.dumps(kept),))
        values = backlog.priorities(self.options.get(backlog.OPTION))
        cleaned = {key: value for key, value in values.items() if key not in keys}
        if cleaned != values:
            db.execute("INSERT OR REPLACE INTO options VALUES (?,?)",
                       (backlog.OPTION, json.dumps(cleaned)))
        return kept, cleaned

    def remove_movies(self, keys, erase):
        groups = self.options.get("collections", {})
        remaining = {name: [key for key in members if key not in keys] for name, members in groups.items()}
        with self.db() as db:
            now = time.time()
            for key in keys:
                row = db.execute("DELETE FROM retained_movies WHERE id=? RETURNING path", (key,)).fetchone()
                if not row:
                    raise ValueError(tr("Обновите библиотеку и повторите попытку"))
                if erase:
                    path = normalize_key(row[0])
                    db.execute("DELETE FROM sessions WHERE series=? OR path=?", (key, path))
                    db.execute("INSERT OR REPLACE INTO progress VALUES (?,?,0,0,0)", (path, now))
                    db.execute("INSERT OR REPLACE INTO cleared_movies VALUES (?,?)", (key, now))
            if remaining != groups:
                db.execute("INSERT OR REPLACE INTO options VALUES ('collections',?)",
                           (json.dumps(remaining, ensure_ascii=False),))
            bookmarks, priorities = self._remove_bookmarks(db, keys)
        if "watchlist" in self.options:
            self.options["watchlist"] = bookmarks
        if backlog.OPTION in self.options:
            self.options[backlog.OPTION] = priorities
        if remaining != groups:
            self.options["collections"] = remaining

    @staticmethod
    def _manual_row(row):
        if not row:
            return None
        entry_id, kind, title, url, added, watched, watched_at = row
        return dict(id=str(entry_id), kind=str(kind), title=str(title), url=str(url or ""),
                    added=finite_number(added), watched=bool(watched), watched_at=finite_number(watched_at))

    def manual_entries(self):
        with self.db() as db:
            rows = db.execute("SELECT id, kind, title, url, added, watched, watched_at "
                              "FROM manual").fetchall()
        entries = [self._manual_row(row) for row in rows]
        entries.sort(key=lambda item: (-item["added"], item["title"].casefold(), item["id"]))
        return entries

    def manual_entry(self, entry_id):
        entry_id = str(entry_id or "")
        if not entry_id:
            return None
        with self.db() as db:
            row = db.execute("SELECT id, kind, title, url, added, watched, watched_at "
                             "FROM manual WHERE id = ?", (entry_id,)).fetchone()
        return self._manual_row(row)

    def ensure_catalog_entry(self, entry_id, kind, title, *, watched=False, bookmark=False):
        """Insert a provider-keyed entry once; never replace the user's URL or marks."""
        now = time.time()
        with self.db() as db:
            db.execute("INSERT OR IGNORE INTO manual(id, kind, title, url, added, watched, watched_at) "
                       "VALUES (?, ?, ?, '', ?, ?, ?)",
                       (entry_id, kind, title, now, int(bool(watched)), now if watched else 0.0))
            if bookmark:
                members = list(dict.fromkeys([*self.options.get("watchlist", []), entry_id]))
                db.execute("INSERT OR REPLACE INTO options VALUES ('watchlist',?)", (json.dumps(members),))
        if bookmark:
            self.options["watchlist"] = members
        return entry_id

    def add_manual(self, kind, title, url="", watched=False, bookmark=False):
        entry_id = "manual:" + uuid.uuid4().hex[:12]
        now = time.time()
        with self.db() as db:
            db.execute("INSERT INTO manual(id, kind, title, url, added, watched, watched_at) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (entry_id, kind, title, url, now, int(bool(watched)), now if watched else 0.0))
            if bookmark:
                members = list(self.options.get("watchlist", [])) + [entry_id]
                db.execute("INSERT OR REPLACE INTO options VALUES ('watchlist',?)", (json.dumps(members),))
        if bookmark:
            self.options["watchlist"] = members
        return entry_id

    def save_manual(self, entry_id, kind, title, url, watched):
        now = time.time()
        with self.db() as db:
            row = db.execute("SELECT added, watched, watched_at FROM manual WHERE id = ?",
                             (entry_id,)).fetchone()
            if row is None:
                db.execute("INSERT INTO manual(id, kind, title, url, added, watched, watched_at) "
                           "VALUES (?, ?, ?, ?, ?, ?, ?)",
                           (entry_id, kind, title, url, now, int(bool(watched)), now if watched else 0.0))
                return entry_id
            _, was_watched, watched_at = row
            if watched:
                watched_at = watched_at if was_watched and watched_at else now
            else:
                watched_at = 0.0
            db.execute("UPDATE manual SET kind = ?, title = ?, url = ?, watched = ?, watched_at = ? "
                       "WHERE id = ?", (kind, title, url, int(bool(watched)), watched_at, entry_id))
        return entry_id

    def set_manual_download_url(self, entry_id, url):
        """Edit only the existing manual URL; never touch its watch state or title."""
        links = card_links.saved_links(self.options)
        if url:
            links.pop(entry_id, None)
        else:
            links[entry_id] = ""
        with self.db() as db:
            if not db.execute("UPDATE manual SET url=? WHERE id=?", (url, entry_id)).rowcount:
                return False
            db.execute("INSERT OR REPLACE INTO options VALUES (?,?)",
                       (card_links.PREFERENCES, json.dumps(links)))
        self.options[card_links.PREFERENCES] = links
        return True

    def set_manual_watched(self, entry_id, watched):
        now = time.time()
        with self.db() as db:
            row = db.execute("SELECT watched, watched_at FROM manual WHERE id = ?",
                             (entry_id,)).fetchone()
            if row is None:
                return False
            was_watched, watched_at = row
            if watched:
                watched_at = watched_at if was_watched and watched_at else now
            else:
                watched_at = 0.0
            db.execute("UPDATE manual SET watched = ?, watched_at = ? WHERE id = ?",
                       (int(bool(watched)), watched_at, entry_id))
        return True

    def attach_manual(self, pairs, shows):
        members = list(self.options.get("watchlist", []))
        priorities = backlog.priorities(self.options.get(backlog.OPTION))
        old_members, old_priorities = members[:], priorities.copy()
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            for entry, (target, method) in pairs.items():
                source, show = shows[entry], shows[target]
                row = db.execute("SELECT kind,title FROM manual WHERE id=?", (entry,)).fetchone()
                if row != (show["kind"], source["folder"]):
                    raise ValueError("Stale manual entry")
                path = normalize_key(next(e["path"] for e in show["episodes"] if not e.get("missing")))
                sample = db.execute("SELECT digest FROM fingerprints WHERE path=?", (path,)).fetchone()
                db.execute("INSERT INTO manual_links VALUES (?,?,?,?,?,?)",
                           (entry, target, method, time.time(), path, sample[0] if sample else ""))
                db.execute("DELETE FROM rejected_links WHERE entry=? AND target=?", (entry, target))
                # Both bookmarks now identify one title; follow the stable manual ID.
                if target in members:
                    value = priorities.pop(target, backlog.DEFAULT)
                    if entry in members:
                        value = max(value, priorities.get(entry, backlog.DEFAULT), key=backlog.rank)
                    members = list(dict.fromkeys(entry if key == target else key for key in members))
                    if value != backlog.DEFAULT:
                        priorities[entry] = value
                    else:
                        priorities.pop(entry, None)
            if members != old_members:
                db.execute("INSERT OR REPLACE INTO options VALUES ('watchlist',?)", (json.dumps(members),))
            if priorities != old_priorities:
                db.execute("INSERT OR REPLACE INTO options VALUES (?,?)",
                           (backlog.OPTION, json.dumps(priorities)))
        if members != old_members:
            self.options["watchlist"] = members
        if priorities != old_priorities:
            self.options[backlog.OPTION] = priorities

    def detach_manual(self, entry):
        with self.db() as db:
            db.execute("INSERT OR IGNORE INTO rejected_links SELECT entry,target FROM manual_links WHERE entry=?",
                       (entry,))
            db.execute("DELETE FROM manual_links WHERE entry=?", (entry,))

    def linked_entries(self, entries, catalog, aliases, progress):
        """Project saved marks into this snapshot only. Never write artificial playback."""
        if not entries:
            return {}
        by_id = {e["id"]: e for e in entries}
        shows = {s["id"]: s for s in catalog}
        linked = {}
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            for entry, target in db.execute("SELECT entry,target FROM rejected_links"):
                if entry in by_id:
                    by_id[entry].setdefault("rejected", []).append(target)
            rows = db.execute("SELECT entry,target,anchor,digest FROM manual_links").fetchall()
            destinations = set(aliases.values())
            moved = {normalize_key(ep["path"]): s for s in catalog for ep in s["episodes"]
                     if not ep.get("missing") and normalize_key(ep["path"]) in destinations} if destinations and rows else {}
            occupied = {row[1] for row in rows}
            for entry, target, anchor, digest in rows:
                item = by_id.get(entry)
                if not item:
                    continue
                item["pending_link"] = target
                path = aliases.get(anchor, anchor)
                show = shows.get(target)
                if path != anchor and path in moved and (not show or show.get("missing") or item["kind"] == "movie"):
                    show = moved[path]
                if not show or show["kind"] != item["kind"]:
                    continue
                if show["id"] != target and (show["id"] in occupied or show["id"] in item.get("rejected", ())):
                    continue
                sample = db.execute("SELECT digest FROM fingerprints WHERE path=?", (path,)).fetchone()
                if digest and sample != (digest,):
                    continue
                if item["kind"] == "movie":
                    if path != normalize_key(show["episodes"][0]["path"]):
                        continue
                    if item["watched"] and not show.get("missing") and not show.get("offline"):
                        if not db.execute("SELECT 1 FROM progress WHERE path=?", (path,)).fetchone():
                            progress.setdefault(path, dict(position=0, duration=0, finished=True,
                                                           updated=item["watched_at"]))
                if show["id"] != target:
                    db.execute("UPDATE manual_links SET target=?,anchor=? WHERE entry=?", (show["id"], path, entry))
                    occupied.add(show["id"])
                linked[show["id"]] = item
        return linked

    def delete_manual(self, entry_id):
        entry_id = str(entry_id or "")
        if not entry_id:
            return False
        changed = False
        with self.db() as db:
            db.execute("DELETE FROM manual_links WHERE entry=?", (entry_id,))
            db.execute("DELETE FROM rejected_links WHERE entry=?", (entry_id,))
            cursor = db.execute("DELETE FROM manual WHERE id = ?", (entry_id,))
            if not cursor.rowcount:
                return False
            row = db.execute("SELECT value FROM options WHERE name = 'collections'").fetchone()
            if row:
                try:
                    collections = json.loads(row[0])
                except (TypeError, ValueError):
                    collections = {}
                if isinstance(collections, dict):
                    for name, members in list(collections.items()):
                        if isinstance(members, list) and entry_id in members:
                            collections[name] = [item for item in members if item != entry_id]
                            changed = True
                    if changed:
                        db.execute("INSERT OR REPLACE INTO options VALUES ('collections', ?)",
                                   (json.dumps(collections),))
            bookmarks, priorities = self._remove_bookmarks(db, {entry_id})
            ratings = dict(self.options.get("myRatings", {}))
            removed_rating = ratings.pop(entry_id, None) is not None
            if removed_rating:
                db.execute("INSERT OR REPLACE INTO options VALUES ('myRatings',?)", (json.dumps(ratings),))
            hidden = self.options.get("hiddenPicks", [])
            remaining_hidden = [key for key in hidden if key != entry_id]
            if remaining_hidden != hidden:
                db.execute("INSERT OR REPLACE INTO options VALUES ('hiddenPicks',?)",
                           (json.dumps(remaining_hidden),))
            downloads = card_links.saved_links(self.options)
            removed_download = entry_id in downloads
            if removed_download:
                del downloads[entry_id]
                db.execute("INSERT OR REPLACE INTO options VALUES (?,?)",
                           (card_links.PREFERENCES, json.dumps(downloads)))
        if removed_rating:
            self.options["myRatings"] = ratings
        if remaining_hidden != hidden:
            self.options["hiddenPicks"] = remaining_hidden
        if removed_download:
            self.options[card_links.PREFERENCES] = downloads
        if changed:
            self.options["collections"] = collections
        if "watchlist" in self.options:
            self.options["watchlist"] = bookmarks
        if backlog.OPTION in self.options:
            self.options[backlog.OPTION] = priorities
        return True

    def discover(self, shows):
        if not shows:
            return
        now = time.time()
        with self.db() as db:
            known = dict(db.execute("SELECT path, added FROM discovered"))
            new = {}
            for show in shows:
                if "added" in show:
                    continue
                latest = 0
                for item in show["episodes"]:
                    key = normalize_key(item["path"])
                    stamp = known.get(key)
                    if stamp is None:
                        stamp = now if known else min(item.get("created") or now, now)
                        new[key] = stamp
                    item["added"] = stamp
                    latest = max(latest, stamp)
                show["added"] = latest
            db.executemany("INSERT OR IGNORE INTO discovered VALUES (?,?)", new.items())

    def mark(self, episodes, watched):
        now = time.time()
        with self.db() as db:
            db.executemany("INSERT OR REPLACE INTO progress VALUES (?,?,0,0,?)",
                           [(normalize_key(e["path"]), now + i / 1000000, watched)
                            for i, e in enumerate(episodes)])

    def identify(self, raw, read_progress):
        return relink.identify(self, raw, read_progress)

    def merge(self, entries, index, aliases=None):
        with self.db() as db:
            pending = set(aliases.values()) & entries.keys() if aliases else set()
            for path, stamp, pos, dur, done in db.execute("""
                    SELECT p.* FROM progress p LEFT JOIN replaced_progress r USING(path)
                    WHERE r.cutoff IS NULL OR p.updated > r.cutoff"""):
                if path not in index or entries.get(path, {}).get("updated", 0) > stamp:
                    continue
                pending.discard(path)
                if not done and not pos:
                    entries.pop(path, None)
                else:
                    entries[path] = dict(position=pos, duration=dur, finished=bool(done), updated=stamp)
            # Keep the matched resume point even if mpv later prunes its JSON history.
            for path in pending:
                p = entries[path]
                db.execute("""INSERT INTO progress VALUES (?,?,?,?,?)
                              ON CONFLICT(path) DO UPDATE SET updated=excluded.updated,
                              position=excluded.position, duration=excluded.duration, finished=excluded.finished
                              WHERE progress.updated < excluded.updated""",
                           (path, p["updated"], p["position"], p["duration"], p["finished"]))

    def sample(self, raw, hit, title, now=None):
        """Credit wall time only for consecutive moving, unpaused samples."""
        now = time.monotonic() if now is None else now
        day = date.today().isoformat()
        active = hit and raw.get("connected") and not raw.get("idle")
        path = normalize_key(raw["path"]) if active else ""
        pos = raw.get("position", 0)
        changed = False
        if self.current and (self.current["path"] != path or self.current["day"] != day):
            changed = self.flush()
            self.current = self.last = None
        if not active:
            return changed
        if not self.current:
            self.current = dict(path=path, series=hit["show"]["id"], title=title,
                                label=hit["episode"]["label"], started=time.time(), seconds=0.,
                                day=day, finished=False, id=None, saved=0.)
        session = self.current
        if self.last and self.last[1] == pos and self.last[2] == raw.get("paused"):
            return changed
        if self.last and not self.last[2] and not raw.get("paused"):
            delta = now - self.last[0]
            if 0 < delta <= 2 and 0 < pos - self.last[1] <= 4 * delta + .3:
                session["seconds"] += delta
                session.update(position=pos, duration=raw.get("duration", 0), updated=time.time())
                session["finished"] = session["duration"] > 0 and pos >= session["duration"] - min(5, session["duration"] * .05)
        if session["seconds"] == 0:
            session["started"] = time.time()
        self.last = now, pos, raw.get("paused")
        if session["seconds"] - session["saved"] >= 10 or raw.get("paused"):
            changed = self.flush() or changed
        return changed

    def flush(self):
        s = self.current
        if not s or s["seconds"] < 1 or s["seconds"] == s["saved"]:
            return False
        with self.db() as db:
            flags = self.options.get("features", {})
            session_id = s["id"]
            if flags.get("record", True) and not s.get("removed"):
                row = db.execute("""INSERT OR REPLACE INTO sessions
                    (id, path, series, title, label, started, seconds, day, finished)
                    VALUES (:id,:path,:series,:title,:label,:started,:seconds,:day,:finished)""", s)
                session_id = row.lastrowid
            if flags.get("progress", True):
                db.execute("""INSERT INTO progress VALUES (:path,:updated,:position,:duration,:finished)
                    ON CONFLICT(path) DO UPDATE SET updated=excluded.updated, position=excluded.position,
                    duration=excluded.duration, finished=excluded.finished WHERE updated < excluded.updated""", s)
        s.update(id=session_id, saved=s["seconds"])
        return True

    def ingest_ledger(self, resolve, record=True, progress=True, limit_bytes=2_000_000):
        """Import new events from the mpv watch_time.lua JSONL ledger.

        Events contain cumulative seconds per local day for each playback session,
        so importing is idempotent (replayed lines never double-count).  The read
        offset is committed together with the imported rows.
        """
        path = Path(self.ledger_path)
        key = str(path)
        try:
            handle = open(path, "rb")
        except OSError:
            return False
        try:
            with handle:
                stat = os.fstat(handle.fileno())
                with self.db() as db:
                    row = db.execute("SELECT offset, ino, tail FROM ledger_state WHERE path=?", (key,)).fetchone()
                    offset = int(row[0] or 0) if row else 0
                    old_ino = int(row[1] or 0) if row else 0
                    tail = bytes(row[2] or b"") if row else b""
                    ino = int(getattr(stat, "st_ino", 0) or 0)
                    if offset < 0 or offset > stat.st_size or (old_ino and ino and old_ino != ino):
                        offset = 0
                    if offset > 0 and tail:
                        if offset < len(tail):
                            offset = 0
                        else:
                            handle.seek(offset - len(tail))
                            if handle.read(len(tail)) != tail:
                                offset = 0  # файл переписан/усечён — читаем заново
                    if offset >= stat.st_size:
                        return False
                    handle.seek(offset)
                    chunk = handle.read(max(1, int(limit_bytes)))
                    boundary = chunk.rfind(b"\n")
                    if boundary < 0:
                        return False
                    complete = chunk[:boundary + 1]
                    new_offset = offset + boundary + 1
                    events = []
                    for line in complete.splitlines():
                        if not line.strip():
                            continue
                        try:
                            event = json.loads(line.decode("utf-8-sig", "replace"))
                        except (ValueError, RecursionError):
                            continue
                        if isinstance(event, dict):
                            events.append(event)
                    changed = self._apply_ledger_events(db, events, resolve, record, progress)
                    db.execute(
                        "INSERT OR REPLACE INTO ledger_state (path, offset, size, mtime, ino, tail) "
                        "VALUES (?,?,?,?,?,?)",
                        (key, new_offset, int(stat.st_size), float(stat.st_mtime), ino, complete[-64:]),
                    )
                    return changed
        except OSError:
            return False

    def _apply_ledger_events(self, db, events, resolve, record, progress):
        changed = False
        now = time.time()
        restore = db.execute("SELECT cutoff FROM backup_restore_state WHERE singleton=1").fetchone()
        restore_cutoff = restore[0] if restore else None
        # A rotated mpv ledger can replay old sessions after a movie is restored.
        with self.db() as ledger_db:
            cleared = dict(ledger_db.execute("SELECT id, cleared FROM cleared_movies"))
        for event in events:
            session_id = str(event.get("id") or "").strip()
            raw_path = str(event.get("path") or "").strip()
            if not SESSION_ID.match(session_id) or not raw_path:
                continue
            days = event.get("days")
            if not isinstance(days, dict):
                continue
            clean_days = {}
            for day_text, value in list(days.items())[:32]:
                if parse_day(day_text) is None:
                    continue
                seconds = finite_number(value)
                if seconds <= 0:
                    continue
                clean_days[day_text] = min(seconds, 86400.0)
            if not clean_days or sum(clean_days.values()) < 1.0:
                continue
            path_key = normalize_key(raw_path)
            try:
                info = resolve(path_key, event) if callable(resolve) else None
            except Exception:  # noqa: BLE001
                info = None
            if not isinstance(info, dict):
                continue
            series = str(info.get("series") or "")
            title = str(info.get("title") or "")
            label = str(info.get("label") or "")
            at = epoch_seconds(event.get("at"), now)
            started = epoch_seconds(event.get("started"), at)
            if restore_cutoff is not None:
                # The player was stopped for replacement. Cumulative pre-restore
                # events (including late midnight segments) must not resurrect
                # progress or deleted sessions when the ledger rotates/replays.
                origin = epoch_seconds(event.get("started"), None)
                first = session_id.split("-", 1)[0]
                loaded = epoch_seconds(first, None) if first.isdecimal() else None
                if origin is None:
                    continue
                if loaded is not None:
                    origin = min(origin, loaded)
                if origin <= restore_cutoff:
                    continue
            if started <= cleared.get(series, 0):
                continue
            position = max(0.0, finite_number(event.get("position"), 0.0))
            duration = max(0.0, finite_number(event.get("duration"), 0.0))
            near_end = duration > 0 and position >= duration - min(5.0, duration * 0.05)
            eof_confirmed = event.get("eof_confirmed") is True
            finished = bool(event.get("finished")) or near_end or eof_confirmed
            if record:
                start_day = datetime.fromtimestamp(started).date().isoformat()
                for day_text, seconds in clean_days.items():
                    source_id = f"lua:{session_id}|{day_text}"
                    if db.execute("SELECT 1 FROM removed_sessions WHERE source_id=?", (source_id,)).fetchone():
                        continue
                    if day_text == start_day:
                        seg_started = started
                    else:
                        try:
                            seg_started = datetime.fromisoformat(day_text).timestamp()
                        except (ValueError, OSError, OverflowError):
                            seg_started = started
                    row = db.execute(
                        "SELECT seconds, finished, eof_confirmed FROM sessions WHERE source_id=?", (source_id,)
                    ).fetchone()
                    if row is None:
                        db.execute(
                            "INSERT INTO sessions (path, series, title, label, started, seconds, day, finished, source_id, eof_confirmed) "
                            "VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (path_key, series, title, label, seg_started, seconds, day_text,
                             int(finished), source_id, int(eof_confirmed)),
                        )
                        changed = True
                    else:
                        old_seconds = finite_number(row[0], 0.0)
                        old_finished = bool(row[1])
                        old_eof = bool(row[2])
                        if seconds > old_seconds + 1e-6 or (finished and not old_finished) or (eof_confirmed and not old_eof):
                            db.execute(
                                "UPDATE sessions SET seconds=?, finished=?, path=?, series=?, title=?, label=?, eof_confirmed=? "
                                "WHERE source_id=?",
                                (max(old_seconds, seconds), int(old_finished or finished),
                                 path_key, series, title, label, int(old_eof or eof_confirmed), source_id),
                            )
                            changed = True
                if finished:
                    prefix = f"lua:{session_id}|"
                    cur = db.execute(
                        "UPDATE sessions SET finished=1 WHERE finished=0 AND substr(source_id, 1, ?)=?",
                        (len(prefix), prefix),
                    )
                    if cur.rowcount > 0:
                        changed = True
            if progress:
                cur = db.execute(
                    """INSERT INTO progress VALUES (?,?,?,?,?)
                       ON CONFLICT(path) DO UPDATE SET updated=excluded.updated, position=excluded.position,
                       duration=excluded.duration, finished=excluded.finished
                       WHERE progress.updated < excluded.updated OR (
                           progress.updated = excluded.updated AND (
                               progress.position != excluded.position OR
                               progress.duration != excluded.duration OR
                               progress.finished != excluded.finished))""",
                    (path_key, at, position, duration, int(finished)),
                )
                if cur.rowcount > 0:
                    changed = True
        return changed

    def completed_watch_counts(self, series, paths):
        """Count recorded, explicit EOF sessions; deduplicate their midnight segments.

        Exclude old history on a reused path and require the current title ID.
        Missing/deleted history, manual marks and estimated completion do not
        contribute.  A resumed session that reaches EOF is a completion too.
        """
        wanted = {normalize_key(path) for path in paths if path}
        if not series or not wanted:
            return {}
        sessions = {}
        with self.db() as db:
            for path, source, started, cutoff in db.execute("""
                    SELECT s.path, s.source_id, s.started, r.cutoff FROM sessions s
                    LEFT JOIN reused_paths r ON r.path=s.path
                    WHERE s.series=? AND s.eof_confirmed=1 AND s.finished=1
                    """, (series,)):
                key = normalize_key(path)
                if key not in wanted or not isinstance(source, str) or not source.startswith("lua:"):
                    continue
                raw_id, _, day = source[4:].partition("|")
                if not SESSION_ID.fullmatch(raw_id) or not parse_day(day):
                    continue
                # Current Lua generates time-pid-counter IDs at file load.
                # A later daily segment alone cannot prove a session began after
                # replacement, even if its earlier history was erased.
                first = raw_id.split("-", 1)[0]
                loaded = epoch_seconds(first, None) if first.isdecimal() else None
                original = min(started, loaded) if loaded is not None else started
                group = sessions.setdefault(key, {})
                group[raw_id] = (min(group.get(raw_id, (original, cutoff))[0], original), cutoff)
        return {key: sum(cutoff is None or started > cutoff for started, cutoff in ids.values())
                for key, ids in sessions.items()}

    @staticmethod
    def _history_bounds(date_from, date_to):
        start = parse_day(date_from) if date_from else None
        end = parse_day(date_to) if date_to else None
        if start and end and start > end:
            start, end = end, start
        return start, end

    def remove_history(self, key, series, all_days):
        """Remove a file/day or its recorded title without changing resume points."""
        day, _, path = key.partition("|")
        if not path or not parse_day(day):
            return False
        with self.db() as db:
            db.create_function("file_key", 1, normalize_key)
            db.execute("BEGIN IMMEDIATE")
            # Verify the original identity even when a different card now owns this path.
            if not db.execute("""SELECT 1 FROM sessions WHERE day=? AND file_key(path)=?
                                 AND coalesce(series, '')=?""", (day, path, series)).fetchone():
                return False
            if all_days and series:
                where, args = "series=?", (series,)
            elif all_days:
                where, args = "file_key(path)=? AND coalesce(series, '')=''", (path,)
            else:
                where, args = "day=? AND file_key(path)=?", (day, path)
            # A cumulative Lua event can be imported again after ledger rotation.
            db.execute(f"""INSERT OR IGNORE INTO removed_sessions
                           SELECT source_id FROM sessions WHERE {where} AND source_id LIKE 'lua:%'""", args)
            active_id = self.current and self.current["id"]
            active_removed = active_id and db.execute(
                f"SELECT 1 FROM sessions WHERE id=? AND {where}", (active_id, *args)).fetchone()
            db.execute(f"DELETE FROM sessions WHERE {where}", args)
        if active_removed:
            # Keep saving progress, but never overwrite a newly reused SQLite row id.
            self.current.update(removed=True, id=None)
        return True

    def history(self, views, limit, date_from=None, date_to=None, kind="all", *, spoiler_reveals=None, resolve=None):
        """One card per file and recorded local day, newest activity first."""
        views = views or {}
        library = {}
        for view in views.values() if resolve is None else ():
            for season in view.get("seasons") or []:
                for ep in season.get("episodes") or []:
                    library[normalize_key(ep.get("path"))] = (view, ep)
        start_day, end_day = self._history_bounds(date_from, date_to)
        wanted_kind = kind if kind in ("series", "anime", "movie") else "all"
        groups = {}
        more = False
        last_day = None
        with self.db() as db:
            sessions = db.execute("""
                SELECT day, path, series, title, label, started, seconds, finished
                FROM sessions ORDER BY day DESC, started DESC, id DESC
            """)
            for day, path, series, title, label, started, seconds, finished in sessions:
                stamp = datetime.fromtimestamp(started)
                parsed_day = parse_day(day) or stamp.date()
                if start_day and parsed_day < start_day:
                    continue
                if end_day and parsed_day > end_day:
                    continue
                file_key = normalize_key(path)
                view, ep = resolve(file_key) if resolve else library.get(file_key, ({}, {}))
                if wanted_kind != "all" and view.get("kind") != wanted_kind:
                    continue
                if limit is not None and len(groups) >= limit and day != last_day:
                    more = True
                    break
                key = (day, file_key)
                if key not in groups:
                    if limit is not None and len(groups) >= limit:
                        more = True
                        continue
                    last_day = day
                    fallback = views.get(series, {})
                    selected_view, selected_ep = (view, ep) if view else (fallback, {})
                    movie = selected_view.get("kind") == "movie" or label in ("Фильм", ENGLISH["Фильм"])
                    if movie:
                        label = tr("Фильм")
                    else:
                        label = selected_ep.get("label") or label or ""
                    if (spoiler_reveals is not None and not movie and
                            spoilers.hidden(selected_ep, selected_view.get("kind"), True, spoiler_reveals)):
                        label = spoilers.safe_label(selected_ep)
                        episode_title = ""
                    else:
                        episode_title = str(selected_ep.get("episodeTitle") or "").strip()
                    if episode_title and episode_title != label:
                        label = f"{label} · {episode_title}" if label else episode_title
                    groups[key] = dict(
                        key=f"{day}|{file_key}", series=selected_view.get("id", series),
                        historySeries=series or "", movie=movie,
                        title=selected_view.get("displayTitle") or title, label=label,
                        day=parsed_day.strftime("%d.%m.%Y"), poster=selected_view.get("backdropUrl") or selected_view.get("posterUrl", ""),
                        available=bool(selected_view), seconds=0., finished=False, sessions=[],
                    )
                group = groups[key]
                group["seconds"] += finite_number(seconds)
                group["finished"] |= bool(finished)
                group["sessions"].append(dict(
                    clock=stamp.strftime("%H:%M:%S"),
                    duration=_history_duration(seconds), finished=bool(finished),
                ))
        rows = []
        for group in groups.values():
            group["sessions"].reverse()
            group["clock"] = group["sessions"][0]["clock"][:5]
            group["duration"] = _history_duration(group.pop("seconds"))
            rows.append(group)
        return dict(rows=rows, more=more)

    def stats_csv(self, views):
        groups = {}
        with self.db() as db:
            for series, title, started, seconds in db.execute(
                    "SELECT series,title,started,seconds FROM sessions ORDER BY started"):
                seconds = finite_number(seconds)
                if seconds <= 0:
                    continue
                day = datetime.fromtimestamp(started).strftime("%Y-%m-%d")
                view = (views or {}).get(series, {})
                key = (day, str(series or ""))
                entry = groups.get(key)
                if entry is None:
                    kinds = {"movie": tr('Фильм'), "anime": tr('Аниме'), "series": tr('Сериал')}
                    entry = groups[key] = {
                        "title": str(view.get("displayTitle") or title or tr('Без названия')),
                        "kind": kinds.get(view.get("kind"), tr('Другое')),
                        "seconds": 0.0,
                    }
                entry["seconds"] += seconds
        output = io.StringIO(newline="")
        writer = csv.writer(output, delimiter=";", lineterminator="\r\n")
        writer.writerow([tr('Дата'), tr('Название'), tr('Тип'), tr('Секунды'), tr('Время')])
        for (day, _), entry in sorted(groups.items(), key=lambda item: (item[0][0], item[1]["title"].casefold())):
            writer.writerow([day, entry["title"], entry["kind"], round(entry["seconds"], 1), elapsed(entry["seconds"])])
        return "\ufeff" + output.getvalue()

    def stats(self, views, today=None):
        today = today or date.today()
        days, titles = Counter(), Counter()
        names = {}
        completed = set()
        with self.db() as db:
            for day, series, title, path, seconds, done in db.execute(
                    "SELECT day,series,title,path,seconds,finished FROM sessions"):
                days[day] += seconds
                titles[series] += seconds
                names[series] = views.get(series, {}).get("displayTitle", title)
                if done:
                    completed.add(path)
        start = today - timedelta(days=7 * 51 + today.weekday())
        calendar = []
        for i in range(52 * 7):
            d = start + timedelta(days=i)
            seconds = days[d.isoformat()]
            calendar.append(dict(future=d > today, today=d == today, label=d.strftime("%d.%m.%Y"),
                                 time=elapsed(seconds), level=min(1., (seconds / 7200) ** .5), hour=seconds >= 3600))
        longest = max(titles.values(), default=0) or 1
        top = [dict(title=names[k], duration=elapsed(v), fraction=v / longest,
                    poster=views.get(k, {}).get("backdropUrl") or views.get(k, {}).get("posterUrl", ""))
               for k, v in titles.most_common(5)]
        month = today.strftime("%Y-%m")
        return dict(total=elapsed(sum(days.values())), days=len(days), completed=len(completed),
                    year=elapsed(sum(v for k, v in days.items() if k.startswith(str(today.year)))),
                    month=elapsed(sum(v for k, v in days.items() if k.startswith(month))),
                    calendar=calendar, top=top, start=start.strftime("%d.%m"), end=today.strftime("%d.%m"))

    def annual_years(self, today=None):
        """Selectable years from recorded local viewing dates, plus the current year."""
        years = {(today or date.today()).year}
        with self.db() as db:
            for (day,) in db.execute("SELECT DISTINCT day FROM sessions WHERE seconds > 0"):
                parsed = parse_day(day)
                if parsed:
                    years.add(parsed.year)
        return sorted(years, reverse=True)

    def annual_report(self, views, year):
        """Aggregate only persisted actual watch time, using each session's local day.

        Genres are based on available title metadata and overlap intentionally.
        No completion is inferred from progress, marks, or the library's files.
        """
        if type(year) is not int or not 1 <= year <= 9999:
            return {}
        views = views or {}
        days, titles, genres, months = Counter(), Counter(), Counter(), Counter()
        names, completed = {}, set()
        genre_seconds = 0.0
        with self.db() as db:
            sessions = db.execute(
                """SELECT day,series,title,path,seconds,finished FROM sessions
                   WHERE day BETWEEN ? AND ? ORDER BY day,started,id""",
                (f"{year:04d}-01-01", f"{year:04d}-12-31"),
            )
            for day, series, title, path, seconds, finished in sessions:
                parsed = parse_day(day)
                seconds = finite_number(seconds)
                if not parsed or seconds <= 0:
                    continue
                days[parsed] += seconds
                months[parsed.month] += seconds
                file_key = normalize_key(path)
                # The recorded title ID, not a recently scanned file at the same path,
                # is the authority for title and genre attribution.
                key = ("series", series) if series else ("file", file_key or title)
                view = views.get(series, {}) if series else {}
                names[key] = str(view.get("displayTitle") or title or tr("Без названия"))
                titles[key] += seconds
                if finished and file_key:
                    completed.add((key, file_key))
                metadata_genres = view.get("genres") if view.get("metaAvailable") else ()
                known = ({genre.strip() for genre in metadata_genres
                          if isinstance(genre, str) and genre.strip()}
                         if isinstance(metadata_genres, (list, tuple)) else set())
                if known:
                    genre_seconds += seconds
                    for genre in known:
                        genres[genre] += seconds
        total = sum(days.values())
        longest = run = 0
        previous = None
        for day in sorted(days):
            run = run + 1 if previous and (day - previous).days == 1 else 1
            longest = max(longest, run)
            previous = day
        busiest = max(sorted(days), key=days.get) if days else None

        def ranked(counts, title_for):
            peak = max(counts.values(), default=0)
            order = sorted(counts, key=lambda key: (-counts[key], title_for(key).casefold(),
                                                     str(key)))
            return [dict(title=title_for(key), seconds=counts[key],
                         duration=elapsed(counts[key]), fraction=counts[key] / peak)
                    for key in order[:5]]

        peak_month = max(months.values(), default=0)
        return dict(year=year, seconds=total, total=elapsed(total), days=len(days),
                    completed=len(completed), streak=longest,
                    busiest=busiest.isoformat() if busiest else "",
                    busiestTime=elapsed(days[busiest]) if busiest else "",
                    months=[dict(month=month, seconds=months[month], duration=elapsed(months[month]),
                                 fraction=months[month] / peak_month if peak_month else 0)
                            for month in range(1, 13)],
                    top=ranked(titles, names.__getitem__), genres=ranked(genres, str),
                    genreTime=elapsed(genre_seconds), genreSeconds=genre_seconds)

    def backup_data(self) -> dict:
        with self.db() as db:
            db.execute("BEGIN")
            return backup.snapshot(db)

    validate_backup = staticmethod(backup.validate_backup)

    def restore(self, payload, *, before_replace, transaction=None, before_commit=None):
        options, progress, sessions, manual = self.validate_backup(payload)
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            before_replace(backup.snapshot(db))
            db.execute("DELETE FROM options")
            db.execute("DELETE FROM progress")
            db.execute("DELETE FROM sessions")
            db.execute("DELETE FROM manual")
            db.execute("DELETE FROM manual_links")
            db.execute("DELETE FROM rejected_links")
            db.executemany("INSERT INTO manual_links VALUES (?,?,?,?,?,?)", payload.get("links", []))
            db.executemany("INSERT INTO rejected_links VALUES (?,?)", payload.get("rejected", []))
            db.executemany(
                "INSERT INTO options(name, value) VALUES (?, ?)",
                [(name, json.dumps(value, ensure_ascii=False)) for name, value in options.items()],
            )
            db.executemany(
                "INSERT INTO progress(path, updated, position, duration, finished) VALUES (?, ?, ?, ?, ?)",
                progress,
            )
            db.executemany(
                "INSERT INTO sessions(path, series, title, label, started, seconds, day, finished, source_id, eof_confirmed) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                sessions,
            )
            # An explicitly restored segment can receive later playback updates again.
            db.execute("DELETE FROM removed_sessions WHERE source_id IN (SELECT source_id FROM sessions)")
            db.executemany(
                "INSERT INTO manual(id, kind, title, url, added, watched, watched_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                manual,
            )
            if transaction is not None:
                txid, cutoff = transaction
                db.execute("INSERT OR REPLACE INTO backup_restore_state VALUES (1, ?, ?)", (txid, cutoff))
            if before_commit is not None:
                before_commit()
            rows = db.execute("SELECT name, value FROM options").fetchall()
        self.options = {str(name): json.loads(value) for name, value in rows}
        self.current = None
        self.last = None
        return {"options": len(options), "progress": len(progress), "sessions": len(sessions),
                "manual": len(manual)}
