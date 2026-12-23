"""Local viewing sessions and library preferences, separate from mpv's files."""
from i18n import ENGLISH, tr
from collections import Counter
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta
import csv
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import time
import uuid

from media import normalize_key

_SESSION_ID = re.compile(r"^[A-Za-z0-9_.-]{1,96}$")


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


def _finite(value, default=0.0):
    try:
        if value is None or isinstance(value, bool):
            return default
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return number if number == number and abs(number) != float("inf") else default


def _parse_day(value):
    if not isinstance(value, str) or len(value) != 10:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _epoch(value, default):
    number = _finite(value, 0.0)
    if number < 946684800 or number > 4102444800:  # разумные даты 2000–2100
        return default
    return number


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
                CREATE TABLE IF NOT EXISTS retained_movies (
                    id TEXT PRIMARY KEY, path TEXT NOT NULL, root TEXT NOT NULL, added REAL);
                CREATE TABLE IF NOT EXISTS cleared_movies (id TEXT PRIMARY KEY, cleared REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS options (name TEXT PRIMARY KEY, value TEXT);
                CREATE TABLE IF NOT EXISTS progress (path TEXT PRIMARY KEY, updated REAL,
                    position REAL, duration REAL, finished INT);
                CREATE TABLE IF NOT EXISTS sessions (id INTEGER PRIMARY KEY, path TEXT, series TEXT,
                    title TEXT, label TEXT, started REAL, seconds REAL, day TEXT, finished INT,
                    source_id TEXT);
                CREATE INDEX IF NOT EXISTS calendar ON sessions(day);
                CREATE TABLE IF NOT EXISTS ledger_state (path TEXT PRIMARY KEY, offset INTEGER,
                    size INTEGER, mtime REAL, ino INTEGER, tail BLOB);
                CREATE TABLE IF NOT EXISTS manual (id TEXT PRIMARY KEY, kind TEXT NOT NULL,
                    title TEXT NOT NULL, url TEXT NOT NULL DEFAULT '', added REAL NOT NULL,
                    watched INT NOT NULL DEFAULT 0, watched_at REAL NOT NULL DEFAULT 0);
            """)
            columns = {row[1] for row in db.execute("PRAGMA table_info(sessions)")}
            if "source_id" not in columns:
                db.execute("ALTER TABLE sessions ADD COLUMN source_id TEXT")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS sessions_source ON sessions(source_id)")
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
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO options VALUES (?,?)", (name, json.dumps(value)))
        self.options[name] = value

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
        if remaining != groups:
            self.options["collections"] = remaining

    @staticmethod
    def _manual_row(row):
        if not row:
            return None
        entry_id, kind, title, url, added, watched, watched_at = row
        return dict(id=str(entry_id), kind=str(kind), title=str(title), url=str(url or ""),
                    added=_finite(added), watched=bool(watched), watched_at=_finite(watched_at))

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

    def add_manual(self, kind, title, url="", watched=False):
        entry_id = "manual:" + uuid.uuid4().hex[:12]
        now = time.time()
        with self.db() as db:
            db.execute("INSERT INTO manual(id, kind, title, url, added, watched, watched_at) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (entry_id, kind, title, url, now, int(bool(watched)), now if watched else 0.0))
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

    def delete_manual(self, entry_id):
        entry_id = str(entry_id or "")
        if not entry_id:
            return False
        with self.db() as db:
            cursor = db.execute("DELETE FROM manual WHERE id = ?", (entry_id,))
            if not cursor.rowcount:
                return False
            row = db.execute("SELECT value FROM options WHERE name = 'collections'").fetchone()
            if row:
                try:
                    collections = json.loads(row[0])
                except (TypeError, ValueError):
                    collections = {}
                changed = False
                if isinstance(collections, dict):
                    for name, members in list(collections.items()):
                        if isinstance(members, list) and entry_id in members:
                            collections[name] = [item for item in members if item != entry_id]
                            changed = True
                    if changed:
                        db.execute("INSERT OR REPLACE INTO options VALUES ('collections', ?)",
                                   (json.dumps(collections),))
                        self.options["collections"] = collections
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

    def merge(self, entries, index):
        with self.db() as db:
            for path, stamp, pos, dur, done in db.execute("SELECT * FROM progress"):
                if path not in index or entries.get(path, {}).get("updated", 0) > stamp:
                    continue
                if not done and not pos:
                    entries.pop(path, None)
                else:
                    entries[path] = dict(position=pos, duration=dur, finished=bool(done), updated=stamp)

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
            if flags.get("record", True):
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
        # A rotated mpv ledger can replay old sessions after a movie is restored.
        with self.db() as ledger_db:
            cleared = dict(ledger_db.execute("SELECT id, cleared FROM cleared_movies"))
        for event in events:
            session_id = str(event.get("id") or "").strip()
            raw_path = str(event.get("path") or "").strip()
            if not _SESSION_ID.match(session_id) or not raw_path:
                continue
            days = event.get("days")
            if not isinstance(days, dict):
                continue
            clean_days = {}
            for day_text, value in list(days.items())[:32]:
                if _parse_day(day_text) is None:
                    continue
                seconds = _finite(value)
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
            at = _epoch(event.get("at"), now)
            started = _epoch(event.get("started"), at)
            if started <= cleared.get(series, 0):
                continue
            position = max(0.0, _finite(event.get("position"), 0.0))
            duration = max(0.0, _finite(event.get("duration"), 0.0))
            near_end = duration > 0 and position >= duration - min(5.0, duration * 0.05)
            finished = bool(event.get("finished")) or near_end
            if record:
                start_day = datetime.fromtimestamp(started).date().isoformat()
                for day_text, seconds in clean_days.items():
                    source_id = f"lua:{session_id}|{day_text}"
                    if day_text == start_day:
                        seg_started = started
                    else:
                        try:
                            seg_started = datetime.fromisoformat(day_text).timestamp()
                        except (ValueError, OSError, OverflowError):
                            seg_started = started
                    row = db.execute(
                        "SELECT seconds, finished FROM sessions WHERE source_id=?", (source_id,)
                    ).fetchone()
                    if row is None:
                        db.execute(
                            "INSERT INTO sessions (path, series, title, label, started, seconds, day, finished, source_id) "
                            "VALUES (?,?,?,?,?,?,?,?,?)",
                            (path_key, series, title, label, seg_started, seconds, day_text,
                             int(finished), source_id),
                        )
                        changed = True
                    else:
                        old_seconds = _finite(row[0], 0.0)
                        old_finished = bool(row[1])
                        if seconds > old_seconds + 1e-6 or (finished and not old_finished):
                            db.execute(
                                "UPDATE sessions SET seconds=?, finished=?, path=?, series=?, title=?, label=? "
                                "WHERE source_id=?",
                                (max(old_seconds, seconds), int(old_finished or finished),
                                 path_key, series, title, label, source_id),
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

    @staticmethod
    def _history_bounds(date_from, date_to):
        start = _parse_day(date_from) if date_from else None
        end = _parse_day(date_to) if date_to else None
        if start and end and start > end:
            start, end = end, start
        return start, end

    def history(self, views, limit, date_from=None, date_to=None, kind="all"):
        """One card per file and recorded local day, newest activity first."""
        views = views or {}
        library = {}
        for view in views.values():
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
                parsed_day = _parse_day(day) or stamp.date()
                if start_day and parsed_day < start_day:
                    continue
                if end_day and parsed_day > end_day:
                    continue
                view, ep = library.get(normalize_key(path), ({}, {}))
                if wanted_kind != "all" and view.get("kind") != wanted_kind:
                    continue
                if limit is not None and len(groups) >= limit and day != last_day:
                    more = True
                    break
                file_key = normalize_key(path)
                key = (day, file_key)
                if key not in groups:
                    if limit is not None and len(groups) >= limit:
                        more = True
                        continue
                    last_day = day
                    fallback = views.get(series, {})
                    selected_view, selected_ep = (view, ep) if view else (fallback, {})
                    if selected_view.get("kind") == "movie" or label in ("Фильм", ENGLISH["Фильм"]):
                        label = tr("Фильм")
                    else:
                        label = selected_ep.get("label") or label or ""
                    episode_title = str(selected_ep.get("episodeTitle") or "").strip()
                    if episode_title and episode_title != label:
                        label = f"{label} · {episode_title}" if label else episode_title
                    groups[key] = dict(
                        key=f"{day}|{file_key}", series=selected_view.get("id", series),
                        title=selected_view.get("displayTitle") or title, label=label,
                        day=parsed_day.strftime("%d.%m.%Y"), poster=selected_view.get("posterUrl", ""),
                        available=bool(selected_view), seconds=0., finished=False, sessions=[],
                    )
                group = groups[key]
                group["seconds"] += _finite(seconds)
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
                seconds = _finite(seconds)
                if seconds <= 0:
                    continue
                day = datetime.fromtimestamp(started).strftime("%Y-%m-%d")
                view = (views or {}).get(series, {})
                key = (day, str(series or ""))
                entry = groups.get(key)
                if entry is None:
                    kinds = {"movie": "Фильм", "anime": "Аниме", "series": "Сериал"}
                    entry = groups[key] = {
                        "title": str(view.get("displayTitle") or title or "Без названия"),
                        "kind": kinds.get(view.get("kind"), "Другое"),
                        "seconds": 0.0,
                    }
                entry["seconds"] += seconds
        output = io.StringIO(newline="")
        writer = csv.writer(output, delimiter=";", lineterminator="\r\n")
        writer.writerow(["Дата", "Название", "Тип", "Секунды", "Время"])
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
        start = today - timedelta(days=7 * 25 + today.weekday())
        calendar = []
        for i in range(26 * 7):
            d = start + timedelta(days=i)
            seconds = days[d.isoformat()]
            calendar.append(dict(future=d > today, today=d == today, label=d.strftime("%d.%m.%Y"),
                                 time=elapsed(seconds), level=min(1., (seconds / 7200) ** .5), hour=seconds >= 3600))
        top = [dict(title=names[k], duration=elapsed(v), fraction=v / max(titles.values()))
               for k, v in titles.most_common(5)]
        month = today.strftime("%Y-%m")
        return dict(total=elapsed(sum(days.values())), days=len(days), completed=len(completed),
                    year=elapsed(sum(v for k, v in days.items() if k.startswith(str(today.year)))),
                    month=elapsed(sum(v for k, v in days.items() if k.startswith(month))),
                    calendar=calendar, top=top, start=start.strftime("%d.%m"), end=today.strftime("%d.%m"))

    def backup_data(self) -> dict:
        with self.db() as db:
            options = {str(name): json.loads(value)
                       for name, value in db.execute("SELECT name, value FROM options ORDER BY name")}
            progress = [
                {"path": str(path), "updated": _finite(updated), "position": max(0.0, _finite(position)),
                 "duration": max(0.0, _finite(duration)), "finished": bool(finished)}
                for path, updated, position, duration, finished in db.execute(
                    "SELECT path, updated, position, duration, finished FROM progress ORDER BY path")
            ]
            sessions = []
            for path, series, title, label, started, seconds, day, finished, source_id in db.execute(
                    "SELECT path, series, title, label, started, seconds, day, finished, source_id "
                    "FROM sessions ORDER BY started, id"):
                parsed = _parse_day(day)
                sessions.append({
                    "path": str(path or ""), "series": str(series or ""), "title": str(title or ""),
                    "label": str(label or ""), "started": _finite(started), "seconds": max(0.0, _finite(seconds)),
                    "day": parsed.isoformat() if parsed else str(day or ""),
                    "finished": bool(finished), "source_id": str(source_id) if source_id else None,
                })
            manual = []
            for entry_id, kind, title, url, added, watched, watched_at in db.execute(
                    "SELECT id, kind, title, url, added, watched, watched_at FROM manual ORDER BY added, id"):
                manual.append({
                    "id": str(entry_id), "kind": str(kind), "title": str(title), "url": str(url or ""),
                    "added": _finite(added), "watched": bool(watched), "watched_at": _finite(watched_at),
                })
        options = {name: value for name, value in options.items()
                   if name in _BACKUP_OPTIONS or name.startswith("tracks/")}
        return {"format": "better-mpv-backup", "version": 1, "created_at": int(time.time()),
                "options": options, "progress": progress, "sessions": sessions, "manual": manual}

    def restore(self, payload) -> dict:
        if not isinstance(payload, dict) or payload.get("format") != "better-mpv-backup":
            raise ValueError("Это не резервная копия BetterMPV")
        if payload.get("version") != 1:
            raise ValueError("Неподдерживаемая версия резервной копии")
        options_raw = payload.get("options", {})
        progress_raw = payload.get("progress", [])
        sessions_raw = payload.get("sessions", [])
        manual_raw = payload.get("manual", [])
        if (not isinstance(options_raw, dict) or not isinstance(progress_raw, list)
                or not isinstance(sessions_raw, list) or not isinstance(manual_raw, list)):
            raise ValueError("Повреждённая резервная копия")
        if len(progress_raw) > 50000 or len(sessions_raw) > 50000 or len(manual_raw) > 50000:
            raise ValueError("Слишком большой объём данных")
        options = _backup_options(options_raw)
        progress = []
        seen_paths = set()
        for item in progress_raw:
            if not isinstance(item, dict):
                raise ValueError("Повреждённая запись прогресса")
            path = normalize_key(str(item.get("path") or ""))
            if not path or len(path) > 4096 or path in seen_paths:
                raise ValueError("Повреждённый путь прогресса")
            updated = _epoch(item.get("updated"), None)
            if updated is None:
                raise ValueError("Повреждённое время прогресса")
            position = _finite(item.get("position"), -1.0)
            duration = _finite(item.get("duration"), -1.0)
            if position < 0 or duration < 0:
                raise ValueError("Повреждённая позиция прогресса")
            if duration > 0:
                position = min(position, duration)
            finished = item.get("finished")
            if not isinstance(finished, bool):
                raise ValueError("Повреждённая отметка прогресса")
            seen_paths.add(path)
            progress.append((path, updated, position, duration, int(finished)))
        sessions = []
        seen_sources = set()
        for item in sessions_raw:
            if not isinstance(item, dict):
                raise ValueError("Повреждённая запись истории")
            path = item.get("path")
            series = item.get("series")
            title = item.get("title")
            label = item.get("label")
            started = _epoch(item.get("started"), None)
            if started is None or not isinstance(path, str) or not path.strip():
                raise ValueError("Повреждённая запись истории")
            seconds = _finite(item.get("seconds"), -1.0)
            if seconds <= 0:
                raise ValueError("Повреждённая длительность истории")
            parsed = _parse_day(item.get("day"))
            day = (parsed or datetime.fromtimestamp(started)).strftime("%Y-%m-%d")
            finished = item.get("finished")
            if not isinstance(finished, bool):
                raise ValueError("Повреждённая отметка истории")
            source_id = item.get("source_id")
            source_id = str(source_id) if isinstance(source_id, str) and _SESSION_ID.match(source_id) else None
            if source_id in seen_sources:
                source_id = None
            if source_id:
                seen_sources.add(source_id)
            sessions.append((
                path[:4096], str(series or "")[:200], str(title or "")[:300], str(label or "")[:200],
                started, seconds, day, int(finished), source_id,
            ))
        manual = []
        seen_manual = set()
        for item in manual_raw:
            if not isinstance(item, dict):
                raise ValueError("Повреждённая запись библиотеки")
            entry_id = item.get("id")
            if (not isinstance(entry_id, str) or len(entry_id) > 64 or entry_id in seen_manual
                    or not re.match(r"^manual:[A-Za-z0-9_-]{1,48}$", entry_id)):
                raise ValueError("Повреждённая запись библиотеки")
            kind = item.get("kind")
            if kind not in ("series", "anime", "movie"):
                raise ValueError("Повреждённый тип записи")
            title = item.get("title")
            if not isinstance(title, str) or not title.strip() or len(title) > 300:
                raise ValueError("Повреждённое название записи")
            url = item.get("url", "")
            if not isinstance(url, str) or len(url) > 2048:
                raise ValueError("Повреждённая ссылка записи")
            added = _epoch(item.get("added"), None)
            if added is None:
                raise ValueError("Повреждённое время записи")
            watched_at = _epoch(item.get("watched_at"), 0.0)
            watched = item.get("watched")
            if not isinstance(watched, bool):
                raise ValueError("Повреждённая отметка записи")
            seen_manual.add(entry_id)
            manual.append((entry_id, kind, title.strip(), url.strip(), added, int(watched), watched_at))
        with self.db() as db:
            db.execute("DELETE FROM options")
            db.execute("DELETE FROM progress")
            db.execute("DELETE FROM sessions")
            db.execute("DELETE FROM manual")
            db.executemany(
                "INSERT INTO options(name, value) VALUES (?, ?)",
                [(name, json.dumps(value, ensure_ascii=False)) for name, value in options.items()],
            )
            db.executemany(
                "INSERT INTO progress(path, updated, position, duration, finished) VALUES (?, ?, ?, ?, ?)",
                progress,
            )
            db.executemany(
                "INSERT INTO sessions(path, series, title, label, started, seconds, day, finished, source_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                sessions,
            )
            db.executemany(
                "INSERT INTO manual(id, kind, title, url, added, watched, watched_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                manual,
            )
            rows = db.execute("SELECT name, value FROM options").fetchall()
        self.options = {str(name): json.loads(value) for name, value in rows}
        self.current = None
        self.last = None
        return {"options": len(options), "progress": len(progress), "sessions": len(sessions),
                "manual": len(manual)}


_BACKUP_OPTIONS = {"theme", "features", "sub_style", "rewind", "autoplay", "collections"}


def _backup_json(value, limit: int = 32768):
    try:
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError):
        return None
    if len(encoded) > limit:
        return None
    return json.loads(encoded)


def _backup_options(raw: dict) -> dict:
    result = {}
    for name, value in raw.items():
        if not isinstance(name, str) or len(name) > 200:
            continue
        if name == "theme":
            if isinstance(value, str) and value.strip():
                result[name] = value.strip()[:64]
        elif name == "features":
            if isinstance(value, dict):
                result[name] = {str(k): v for k, v in value.items()
                                if isinstance(k, str) and len(k) <= 80 and isinstance(v, bool)}
        elif name == "sub_style":
            clean = _backup_json(value, 4096)
            if isinstance(clean, dict):
                result[name] = clean
        elif name == "rewind":
            if isinstance(value, int) and not isinstance(value, bool) and value in (0, 5, 7, 10, 15):
                result[name] = value
        elif name == "autoplay":
            if isinstance(value, bool):
                result[name] = value
        elif name == "collections":
            if isinstance(value, dict):
                clean = {}
                for title, members in value.items():
                    if not isinstance(title, str) or not title.strip() or len(title) > 60:
                        continue
                    if not isinstance(members, list):
                        continue
                    items = []
                    for member in members:
                        if isinstance(member, str) and member and member not in items:
                            items.append(member)
                    clean[title.strip()] = items
                result[name] = clean
        elif name.startswith("tracks/") and len(name) <= 160:
            clean = _backup_json(value, 32768)
            if isinstance(clean, dict):
                result[name] = clean
    return result

