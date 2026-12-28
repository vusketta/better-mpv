"""BetterMPV v1 snapshots, validation and atomic local backup files. No Qt dependency."""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
import time

from journal_values import SESSION_ID, epoch_seconds, finite_number, parse_day
from media import normalize_key
from picture import preferences as picture_preferences
import card_links
import backlog
from release_calendar import valid_link

MAX_RECORDS = 50000
BACKUP_LIMIT = 25 * 1024 * 1024
_BACKUP_OPTIONS = {"theme", "features", "sub_style", "rewind", "autoplay", "collections", "player_volume", "watchlist",
                   card_links.PREFERENCES, card_links.SOURCE_OPTION, backlog.OPTION, backlog.ORDER,
                   "myRatings", "favoriteGenres", "hiddenPicks", "release_tracking", "anime_links"}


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
        elif name in ("features", "release_tracking"):
            if isinstance(value, dict):
                result[name] = {str(k): v for k, v in value.items()
                                if isinstance(k, str) and len(k) <= 80 and isinstance(v, bool)}
        elif name == "anime_links":
            if isinstance(value, dict) and all(isinstance(k, str) and 0 < len(k) <= 100 and valid_link(v)
                                                for k, v in value.items()):
                result[name] = value
        elif name == "sub_style":
            clean = _backup_json(value, 4096)
            if isinstance(clean, dict):
                result[name] = clean
        elif name == "rewind":
            if isinstance(value, int) and not isinstance(value, bool) and value in (0, 5, 7, 10, 15):
                result[name] = value
        elif name == "player_volume":
            if type(value) in (int, float) and 0 <= value <= 200:
                result[name] = value
        elif name == "autoplay":
            if isinstance(value, bool):
                result[name] = value
        elif name == "watchlist":
            if isinstance(value, list):
                result[name] = list(dict.fromkeys(item for item in value if isinstance(item, str) and item))
        elif name == backlog.OPTION:
            if isinstance(value, dict) and len(value) <= MAX_RECORDS:
                result[name] = backlog.priorities(value)
        elif name == backlog.ORDER:
            if value in backlog.SORTS:
                result[name] = value
        elif name == card_links.SOURCE_OPTION:
            if value in card_links.SOURCES:
                result[name] = value
        elif name == card_links.PREFERENCES:
            if isinstance(value, dict) and len(value) <= MAX_RECORDS:
                result[name] = {key: url for key, url in value.items()
                                if isinstance(key, str) and card_links.KEY.fullmatch(key)
                                and isinstance(url, str) and card_links.web_url(url) == url}
        elif name == "myRatings" and isinstance(value, dict) and len(value) <= MAX_RECORDS:
            result[name] = {k: v for k, v in value.items()
                            if isinstance(k, str) and 0 < len(k) <= 64 and type(v) is int and 1 <= v <= 10}
        elif name in ("favoriteGenres", "hiddenPicks") and isinstance(value, list) and len(value) <= MAX_RECORDS:
            result[name] = list(dict.fromkeys(g for g in value if isinstance(g, str) and 0 < len(g) <= 160))
        elif name == "collections":
            if isinstance(value, dict):
                clean = {}
                for title, members in value.items():
                    if not isinstance(title, str) or not title.strip() or len(title) > 60:
                        continue
                    if not isinstance(members, list):
                        continue
                    # JSON preserves order. Keep the first occurrence of every valid ID.
                    clean[title.strip()] = list(dict.fromkeys(
                        member for member in members if isinstance(member, str) and member
                    ))
                result[name] = clean
        elif name.startswith("picture/") and len(name) <= 160:
            if isinstance(value, dict):
                result[name] = picture_preferences(value)
        elif name.startswith("tracks/") and len(name) <= 160:
            clean = _backup_json(value, 32768)
            if isinstance(clean, dict):
                result[name] = clean
    return result


def snapshot(db):
    """Read all four sections inside the current SQLite transaction."""
    options = {str(name): json.loads(value)
               for name, value in db.execute("SELECT name, value FROM options ORDER BY name")}
    progress = [
        {"path": str(path), "updated": finite_number(updated), "position": max(0.0, finite_number(position)),
         "duration": max(0.0, finite_number(duration)), "finished": bool(finished)}
        for path, updated, position, duration, finished in db.execute(
            "SELECT path, updated, position, duration, finished FROM progress ORDER BY path")
    ]
    sessions = []
    for path, series, title, label, started, seconds, day, finished, source_id, eof_confirmed in db.execute(
            "SELECT path, series, title, label, started, seconds, day, finished, source_id, eof_confirmed "
            "FROM sessions ORDER BY started, id"):
        parsed = parse_day(day)
        sessions.append({
            "path": str(path or ""), "series": str(series or ""), "title": str(title or ""),
            "label": str(label or ""), "started": finite_number(started), "seconds": max(0.0, finite_number(seconds)),
            "day": parsed.isoformat() if parsed else str(day or ""),
            "finished": bool(finished), "source_id": str(source_id) if source_id else None,
            "eof_confirmed": bool(eof_confirmed),
        })
    manual = []
    for entry_id, kind, title, url, added, watched, watched_at in db.execute(
            "SELECT id, kind, title, url, added, watched, watched_at FROM manual ORDER BY added, id"):
        manual.append({
            "id": str(entry_id), "kind": str(kind), "title": str(title), "url": str(url or ""),
            "added": finite_number(added), "watched": bool(watched), "watched_at": finite_number(watched_at),
        })
    options = {name: value for name, value in options.items()
               if name in _BACKUP_OPTIONS or name.startswith(("tracks/", "picture/"))}
    return {"format": "better-mpv-backup", "version": 1, "created_at": int(time.time()),
            "options": options, "progress": progress, "sessions": sessions, "manual": manual,
            "links": [list(row) for row in db.execute("SELECT * FROM manual_links ORDER BY entry")],
            "rejected": [list(row) for row in db.execute("SELECT * FROM rejected_links ORDER BY entry,target")]}

def validate_backup(payload):
    """Validate a v1 file and prepare rows before taking the SQLite write lock."""
    if not isinstance(payload, dict) or payload.get("format") != "better-mpv-backup":
        raise ValueError("Это не резервная копия BetterMPV")
    if type(payload.get("version")) is not int or payload["version"] != 1:
        raise ValueError("Неподдерживаемая версия резервной копии")
    options_raw = payload.get("options")
    progress_raw = payload.get("progress")
    sessions_raw = payload.get("sessions")
    manual_raw = payload.get("manual")
    if (not isinstance(options_raw, dict) or not isinstance(progress_raw, list)
            or not isinstance(sessions_raw, list) or not isinstance(manual_raw, list)):
        raise ValueError("Повреждённая резервная копия")
    if len(progress_raw) > MAX_RECORDS or len(sessions_raw) > MAX_RECORDS or len(manual_raw) > MAX_RECORDS:
        raise ValueError("Слишком большой объём данных")
    options = _backup_options(options_raw)
    for key, value in options_raw.items():
        if (key in _BACKUP_OPTIONS or key.startswith(("tracks/", "picture/"))) and options.get(key) != value:
            raise ValueError("Повреждённые настройки резервной копии")
    progress = []
    seen_paths = set()
    for item in progress_raw:
        if not isinstance(item, dict):
            raise ValueError("Повреждённая запись прогресса")
        if not isinstance(item.get("path"), str) or not item["path"].strip():
            raise ValueError("Повреждённый путь прогресса")
        path = normalize_key(item["path"])
        if not path or len(path) > 4096 or path in seen_paths:
            raise ValueError("Повреждённый путь прогресса")
        updated = epoch_seconds(item.get("updated"), None)
        if updated is None:
            raise ValueError("Повреждённое время прогресса")
        position = finite_number(item.get("position"), -1.0)
        duration = finite_number(item.get("duration"), -1.0)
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
        started = epoch_seconds(item.get("started"), None)
        if started is None or not isinstance(path, str) or not path.strip():
            raise ValueError("Повреждённая запись истории")
        seconds = finite_number(item.get("seconds"), -1.0)
        if seconds <= 0:
            raise ValueError("Повреждённая длительность истории")
        parsed = parse_day(item.get("day"))
        day = (parsed or datetime.fromtimestamp(started)).strftime("%Y-%m-%d")
        finished = item.get("finished")
        if not isinstance(finished, bool):
            raise ValueError("Повреждённая отметка истории")
        eof_confirmed = item.get("eof_confirmed", False)
        if not isinstance(eof_confirmed, bool) or (eof_confirmed and not finished):
            raise ValueError("Invalid EOF confirmation")
        source_id = item.get("source_id")
        # Lua sources identify a daily segment, not just the raw session id.
        if isinstance(source_id, str) and source_id.startswith("lua:"):
            session_id, _, segment_day = source_id[4:].partition("|")
            if segment_day != day or not SESSION_ID.fullmatch(session_id):
                source_id = None
        elif not isinstance(source_id, str) or not SESSION_ID.fullmatch(source_id):
            source_id = None
        if source_id in seen_sources:
            source_id = None
        if source_id:
            seen_sources.add(source_id)
        sessions.append((
            path[:4096], str(series or "")[:200], str(title or "")[:300], str(label or "")[:200],
            started, seconds, day, int(finished), source_id,
            int(eof_confirmed and bool(source_id and source_id.startswith("lua:"))),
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
        added = epoch_seconds(item.get("added"), None)
        if added is None:
            raise ValueError("Повреждённое время записи")
        watched_at = epoch_seconds(item.get("watched_at"), 0.0)
        watched = item.get("watched")
        if not isinstance(watched, bool):
            raise ValueError("Повреждённая отметка записи")
        seen_manual.add(entry_id)
        manual.append((entry_id, kind, title.strip(), url.strip(), added, int(watched), watched_at))
    owners, targets, pairs = set(), set(), set()
    for name, length in (("links", 6), ("rejected", 2)):
        rows = payload.get(name, [])
        if not isinstance(rows, list) or len(rows) > MAX_RECORDS:
            raise ValueError("Invalid manual links")
        for row in rows:
            if (not isinstance(row, list) or len(row) != length or not isinstance(row[0], str)
                    or row[0] not in seen_manual or not isinstance(row[1], str)
                    or not re.fullmatch("[0-9a-f]{12}", row[1]) or tuple(row[:2]) in pairs):
                raise ValueError("Invalid manual link")
            pairs.add(tuple(row[:2]))
            if name == "links":
                entry, target, method, stamp, anchor, digest = row
                if (entry in owners or target in targets or method not in ("manual", "tmdb", "title")
                        or type(stamp) not in (int, float) or not epoch_seconds(stamp, None)
                        or not isinstance(anchor, str) or not 0 < len(anchor) <= 32768
                        or not isinstance(digest, str) or not re.fullmatch("(?:[0-9a-f]{64})?", digest)):
                    raise ValueError("Invalid manual link data")
                owners.add(entry)
                targets.add(target)
    return options, progress, sessions, manual


def write_atomic(target, data: bytes) -> None:
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with NamedTemporaryFile(dir=target.parent, delete=False) as handle:
            temp = Path(handle.name)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, target)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)

class BackupStore:
    """Keep only a fingerprint between preview and confirmation."""

    def __init__(self, journal):
        self.journal = journal
        self.limit = BACKUP_LIMIT
        self._pending = None

    def _write(self, target, payload):
        validate_backup(payload)
        data = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")
        if len(data) > self.limit:
            raise ValueError("Backup exceeds import limit")
        write_atomic(target, data)

    def export(self, path):
        if not path:
            raise ValueError("Missing destination")
        self._write(path, self.journal.backup_data())

    def save_before_restore(self, payload):
        folder = self.journal.path.parent / "backups"
        self._write(folder / f"before-restore-{time.time_ns()}.json", payload)

    def _read(self, path):
        with open(path, "rb") as handle:
            data = handle.read(self.limit + 1)
        if len(data) > self.limit:
            raise ValueError("Backup exceeds import limit")
        return data

    def preview(self, path):
        self._pending = None
        data = self._read(path)
        payload = json.loads(data.decode("utf-8-sig"))
        options, progress, sessions, manual = validate_backup(payload)
        self._pending = (path, hashlib.sha256(data).digest())
        return len(options.get("collections", {})), len(progress), len(sessions), len(manual)

    def restore(self, path):
        pending = self._pending
        data = self._read(path)
        if pending and pending != (path, hashlib.sha256(data).digest()):
            raise ValueError("Backup changed after preview")
        payload = json.loads(data.decode("utf-8-sig"))
        del data  # Release the import buffer before allocating the safety snapshot.
        counts = self.journal.restore(payload, before_replace=self.save_before_restore)
        self._pending = None
        return counts
