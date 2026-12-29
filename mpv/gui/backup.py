"""BetterMPV v1 snapshots, validation and atomic local backup files. No Qt dependency."""
from contextlib import closing
from datetime import datetime
import hashlib
import json
import os
import sqlite3
import uuid
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
import time

from journal_values import SESSION_ID, epoch_seconds, finite_number, parse_day
from media import normalize_key
from picture import preferences as picture_preferences
import card_links
import pick_feedback as feedback
import backlog
import backup_progress as bp
from release_calendar import valid_link

MAX_RECORDS = 50000
BACKUP_LIMIT = 25 * 1024 * 1024
_BACKUP_OPTIONS = {"theme", "features", "sub_style", "rewind", "autoplay", "collections", "player_volume", "watchlist",
                   card_links.PREFERENCES, card_links.SOURCE_OPTION, backlog.OPTION, backlog.ORDER,
                   "myRatings", "favoriteGenres", "hiddenPicks", "release_tracking", "anime_links", feedback.SKIP_OPTION}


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
        elif name == feedback.SKIP_OPTION:
            result[name] = feedback.clean_skips(value)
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
        if not path or "\x00" in path or len(path) > 4096 or path in seen_paths:
            raise ValueError("Повреждённый путь прогресса")
        digest = item.get("file_digest")
        if digest is not None and (not isinstance(digest, str) or not bp.DIGEST.fullmatch(digest)):
            raise ValueError("Повреждённая запись прогресса")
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

class BackupConflictError(ValueError):
    def __init__(self, count):
        super().__init__(f"{count} progress records do not match current file identities")
        self.count = count


class BackupRecoveryError(ValueError):
    """An interrupted restore needs safe recovery before the library is opened."""
    def __init__(self, message, *, committed=False):
        super().__init__(message)
        self.committed = committed


class BackupBusyError(ValueError):
    """The resume files cannot be safely replaced while mpv or a scan is active."""


class BackupStore:
    """Validated interchange snapshot and recoverable local SQL/Lua replacement."""

    def __init__(self, journal, settings=None, guard=None, executable=None, sync_journal=None):
        self.journal = journal
        self.settings = settings
        self.guard = guard
        self.sync_journal = sync_journal
        self.process_check = lambda: bp.mpv_running(executable or "")
        self.limit = BACKUP_LIMIT
        self._pending = None
        self.pending_path = self.journal.path.parent / "backup-restore-pending.json"
        # This runs before the first library scan or Lua progress read.
        self._recover_if_needed()

    def _primary(self):
        value = (self.settings or {}).get("resume_state_file")
        return Path(value).absolute() if value else None

    def _legacy(self):
        value = (self.settings or {}).get("resume_legacy_state_file")
        return Path(value).absolute() if value else None

    def _resume_guard(self):
        target = self._primary()
        return Path(str(target) + ".bettermpv-restore-pending") if target is not None else None

    def _protected_paths(self):
        settings = self.settings or {}
        return [self.journal.path, self.journal.ledger_path, self.pending_path,
                self._primary(), self._legacy(), self._resume_guard(), settings.get("resume_history_file")]

    def _validate_resume_paths(self):
        primary, legacy, guard = self._primary(), self._legacy(), self._resume_guard()
        for path in (primary, legacy, guard):
            if path is not None and path.is_symlink():
                raise ValueError("Resume file must not be a symbolic link")
        for path in (primary, guard):
            if path is not None and any(bp.same_file(path, other) for other in (
                    legacy, self.journal.path, self.journal.ledger_path, self.pending_path,
                    primary if path == guard else guard, (self.settings or {}).get("resume_history_file"))):
                raise ValueError("Resume file overlaps another profile file")
        return primary, legacy

    def _read_sources(self):
        primary, legacy = self._validate_resume_paths()
        return bp.read_regular(primary), bp.read_regular(legacy)

    def _snapshot(self, sources):
        with self.journal.db() as db:
            db.execute("BEGIN")
            original = snapshot(db)
            result = dict(original)
            if self._primary() is not None:
                result["progress"] = bp.effective_progress(db, *sources, self.settings)
            return original, result

    def _assert_quiet(self):
        if self.guard is not None and not self.guard():
            raise BackupBusyError("Player or library scan is active")
        if self.process_check():
            raise BackupBusyError("Close every mpv window before restoring")

    def _write(self, target, payload):
        validate_backup(payload)
        data = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")
        if len(data) > self.limit:
            raise ValueError("Backup exceeds import limit")
        write_atomic(target, data)

    def export(self, path):
        if not path:
            raise ValueError("Missing destination")
        target = Path(path)
        recovery_root = (self.journal.path.parent / "backups").resolve()
        target_real = target.resolve()
        recovery_destination = any(parent.parent == recovery_root
                                   and re.fullmatch(r"restore-[a-f0-9]{32}", parent.name)
                                   for parent in (target_real, *target_real.parents))
        if (target.is_symlink() or recovery_destination
                or any(bp.same_file(target, other) for other in self._protected_paths())):
            raise ValueError("Backup destination overlaps a profile or recovery file")
        self._recover_if_needed()
        if self.sync_journal is not None:
            self.sync_journal()
        sources = self._read_sources()
        _, payload = self._snapshot(sources)
        if sources != self._read_sources():
            raise ValueError("Resume files changed during export; retry")
        self._write(path, payload)

    def save_before_restore(self, payload):
        folder = self.journal.path.parent / "backups"
        self._write(folder / f"before-restore-{time.time_ns()}.json", payload)

    def _read(self, path):
        data = bp.read_regular(Path(path), limit=self.limit)
        if data is None:
            raise ValueError("Backup is missing")
        return data

    def preview(self, path):
        self._pending = None
        self._recover_if_needed()
        data = self._read(path)
        payload = json.loads(data.decode("utf-8-sig"))
        options, progress, sessions, manual = validate_backup(payload)
        if self._primary() is not None:
            self._prepare_progress(payload, progress)
        self._pending = (path, hashlib.sha256(data).digest())
        return len(options.get("collections", {})), len(progress), len(sessions), len(manual)

    @staticmethod
    def _hash(data):
        return hashlib.sha256(data).hexdigest() if data is not None else None

    def _recovery_folder(self, txid):
        if not isinstance(txid, str) or not re.fullmatch(r"[a-f0-9]{32}", txid):
            raise ValueError("Invalid pending backup transaction")
        root = self.journal.path.parent / "backups"
        folder = root / ("restore-" + txid)
        # A previous pending manifest cannot point at an arbitrary directory.
        if folder.is_symlink() or root.is_symlink():
            raise ValueError("Unsafe recovery directory")
        return folder

    def _stage(self, txid, sources, new_state):
        folder = self._recovery_folder(txid)
        folder.mkdir(parents=True, exist_ok=False)
        primary, legacy = sources
        # The full SQLite copy includes all local state, not only the portable
        # backup's selected tables. No journal mutations precede this step.
        with self.journal.db() as db:
            with closing(sqlite3.connect(folder / "viewing-before.sqlite3")) as dest:
                db.backup(dest)
                if dest.execute("PRAGMA quick_check").fetchone() != ("ok",):
                    raise ValueError("Invalid journal safety copy")
        if primary is not None:
            write_atomic(folder / "resume-before.bin", primary)
        if legacy is not None:
            write_atomic(folder / "legacy-before.bin", legacy)
        write_atomic(folder / "resume-after.bin", new_state)
        ledger_fact, ledger_hash = bp.copy_stable_ledger(self.journal.ledger_path,
                                                        folder / "watch-time-before.jsonl")
        marker = dict(version=1, txid=txid, primary=str(self._primary()),
                      before=self._hash(primary), after=self._hash(new_state),
                      legacy=self._hash(legacy), ledger=ledger_hash)
        write_atomic(self.pending_path, json.dumps(marker, ensure_ascii=False).encode("utf-8"))
        # The Lua script knows the exact state filename even for a custom
        # profile. Publish this short-lived sibling only after durable recovery.
        guard = self._resume_guard()
        if bp.read_regular(guard, limit=128) is not None:
            raise ValueError("Another resume restore is pending")
        write_atomic(guard, txid.encode("ascii"))
        return ledger_fact

    def _replace_resume(self, target, desired):
        if desired is None:
            # Only the configured primary file is removed, and only when its
            # exact known post-restore hash proved it was newly created.
            target.unlink()
        else:
            write_atomic(target, desired)

    def _committed(self, txid):
        with self.journal.db() as db:
            row = db.execute("SELECT txid FROM backup_restore_state WHERE singleton=1").fetchone()
        return bool(row and row[0] == txid)

    def _recover_if_needed(self):
        guard = self._resume_guard()
        if (self.pending_path.exists() or self.pending_path.is_symlink()
                or (guard is not None and (guard.exists() or guard.is_symlink()))):
            try:
                self.recover_pending()
            except (OSError, sqlite3.Error, ValueError, TypeError, RecursionError) as exc:
                raise BackupRecoveryError("Interrupted restore; recovery files retained") from exc

    def recover_pending(self):
        """Reconcile a crash between atomic file replace and SQLite COMMIT."""
        data = bp.read_regular(self.pending_path, limit=65536)
        guard = self._resume_guard()
        guard_data = bp.read_regular(guard, limit=128)
        if data is None:
            if guard_data is not None:
                raise ValueError("Unrecognized resume restore marker; safety copies retained")
            return
        marker = json.loads(data.decode("utf-8"))
        if not isinstance(marker, dict) or marker.get("version") != 1:
            raise ValueError("Invalid pending backup transaction")
        target, _ = self._validate_resume_paths()
        if target is None or marker.get("primary") != str(target):
            raise ValueError("Pending restore belongs to another resume file")
        txid = marker.get("txid")
        folder = self._recovery_folder(txid)
        if guard_data is not None and guard_data != txid.encode("ascii"):
            raise ValueError("Resume restore marker belongs to another transaction")
        # Only an explicit null AND an absent safety file authorize rollback by deletion.
        before = bp.read_regular(folder / "resume-before.bin")
        after = bp.read_regular(folder / "resume-after.bin")
        if ("before" not in marker or self._hash(before) != marker["before"]
                or after is None or self._hash(after) != marker.get("after")):
            raise ValueError("Invalid pending restore safety files")
        desired, other = (after, before) if self._committed(txid) else (before, after)
        current = bp.read_regular(target)
        if current != desired:
            # An unrelated edit/new playback after a crash is not ours to erase.
            if current != other:
                raise ValueError("Resume file changed during interrupted restore; safety copies retained")
            if self.process_check():
                raise BackupBusyError("Close every mpv window to recover interrupted restore")
            self._replace_resume(target, desired)
            if bp.read_regular(target) != desired:
                raise ValueError("Could not verify recovered resume file")
        # Leave the durable manifest until the Lua-side guard is gone. A
        # failed cleanup must not strand a marker without recovery data.
        if guard_data is not None:
            guard.unlink()
        self.pending_path.unlink()

    def _prepare_progress(self, payload, progress):
        rows = [dict(path=p, updated=t, position=pos, duration=dur, finished=bool(done),
                     file_digest=item.get("file_digest"))
                for item, (p, t, pos, dur, done) in zip(payload["progress"], progress)]
        with self.journal.db() as db:
            rows, skipped = bp.prepare_import(db, rows)
            skipped += bp.stale_library_paths(db, rows, self.settings)
        if skipped:
            raise BackupConflictError(skipped)
        return rows

    def restore(self, path):
        pending = self._pending
        data = self._read(path)
        if pending and pending != (path, hashlib.sha256(data).digest()):
            raise ValueError("Backup changed after preview")
        payload = json.loads(data.decode("utf-8-sig"))
        del data
        _, progress, _, _ = validate_backup(payload)
        if self._primary() is None:
            # Existing standalone Journal/BackupStore callers without mpv settings.
            counts = self.journal.restore(payload, before_replace=self.save_before_restore)
            self._pending = None
            return counts

        self._assert_quiet()
        self._recover_if_needed()
        rows = self._prepare_progress(payload, progress)
        if self.sync_journal is not None:
            self.sync_journal()
        sources = self._read_sources()
        original, safety = self._snapshot(sources)
        payload = dict(payload, progress=rows)
        validate_backup(payload)
        new_state = bp.lua_snapshot(rows)
        if len(new_state) > bp.RESUME_LIMIT:
            raise ValueError("Restored resume file exceeds size limit")
        txid = uuid.uuid4().hex
        cutoff = time.time()
        ledger_fact = None

        def before_replace(current):
            # Reject an intervening database change before touching either store.
            if {k: v for k, v in current.items() if k != "created_at"} != {
                    k: v for k, v in original.items() if k != "created_at"}:
                raise ValueError("Journal changed during restore; retry")
            self.save_before_restore(safety)

        def before_commit():
            self._assert_quiet()
            if self._read_sources() != sources or bp.file_fact(self.journal.ledger_path) != ledger_fact:
                raise ValueError("Playback files changed during restore; retry")
            with self.journal.db() as db:
                stale = bp.stale_library_paths(db, rows, self.settings)
            if stale:
                raise BackupConflictError(stale)
            if bp.read_regular(self._resume_guard(), limit=128) != txid.encode("ascii"):
                raise ValueError("Resume restore guard disappeared")
            target, _ = self._validate_resume_paths()
            # Do one last quiet check after validating media and writing the
            # safety copies (a user might have started a standalone player).
            self._assert_quiet()
            self._replace_resume(target, new_state)
            if bp.read_regular(target) != new_state:
                raise ValueError("Could not verify restored resume file")
            self._assert_quiet()

        try:
            ledger_fact = self._stage(txid, sources, new_state)
            counts = self.journal.restore(payload, before_replace=before_replace,
                                          transaction=(txid, cutoff), before_commit=before_commit)
        except Exception as exc:
            # The marker decides whether file replacement must be reversed.
            # If it cannot be reconciled, the running center must stop rather
            # than merging an uncertain SQL/Lua state.
            committed = False
            try:
                committed = self._committed(txid)
                self.recover_pending()
            except Exception as recovery:
                raise BackupRecoveryError("Restore requires recovery; safety copies retained",
                                          committed=committed) from recovery
            if committed:
                raise BackupRecoveryError("Restore committed; restart required", committed=True) from exc
            raise
        try:
            self.recover_pending()
        except Exception as exc:
            raise BackupRecoveryError("Restore committed; recovery cleanup requires restart",
                                      committed=True) from exc
        counts["skipped_progress"] = 0
        self._pending = None
        return counts
