"""Conservative one-to-one matching of moved library files."""
from collections import defaultdict
import hashlib
import os
import stat
import time

from journal_values import SESSION_ID, epoch_seconds, finite_number, parse_day
from media import normalize_key


def fingerprint(path, previous=None):
    """Read at most 192 KiB, and discard samples from a file changing under us."""
    try:
        before = os.stat(path)
        size = before.st_size
        if not size or not stat.S_ISREG(before.st_mode):
            return None
        stamp = size, before.st_mtime_ns
        # A replacement copied with preserved timestamps may have the same size.
        file_id = f"{before.st_dev}:{before.st_ino}" if before.st_ino else None
        if previous and file_id and previous[:2] == stamp and previous[3] == file_id:
            return previous[:4]
        digest = hashlib.sha256()
        chunk = 65536
        with open(path, "rb") as stream:
            for offset in sorted({0, max(0, (size - chunk) // 2), max(0, size - chunk)}):
                stream.seek(offset)
                data = stream.read(chunk)
                if len(data) != min(size, chunk):
                    return None
                digest.update(data)
        after = os.stat(path)
        if os.path.samestat(before, after) and stamp == (after.st_size, after.st_mtime_ns):
            return (*stamp, digest.hexdigest(), file_id)
    except OSError:
        pass
    return None


def _absent(path, root):
    try:
        os.stat(path)
    except FileNotFoundError:
        return os.path.isdir(root)
    except OSError:
        pass
    return False


def _move_sessions(db, old, new, show_id):
    """Transfer the current file's history, not earlier occupants of its path."""
    reused = db.execute("SELECT cutoff FROM reused_paths WHERE path=?", (old,)).fetchone()
    if reused is None:
        db.execute("UPDATE sessions SET path=?, series=? WHERE path=?", (new, show_id, old))
        return
    cutoff = reused[0]
    origins, members = {}, []
    for row_id, source, started in db.execute(
            "SELECT id, source_id, started FROM sessions WHERE path=?", (old,)):
        # Lua viewing time is split into local-day rows. Keep the whole session
        # on one side of the cutoff (even after its first day has been removed).
        identity = row_id
        origin = finite_number(started)
        if isinstance(source, str) and source.startswith("lua:"):
            raw_id, _, day = source[4:].partition("|")
            if SESSION_ID.fullmatch(raw_id) and parse_day(day):
                identity = raw_id
                first = raw_id.split("-", 1)[0]
                loaded = epoch_seconds(first, None) if first.isdecimal() else None
                if loaded is not None:
                    origin = min(origin, loaded)
        origins[identity] = min(origins.get(identity, origin), origin)
        members.append((row_id, identity))
    db.executemany("UPDATE sessions SET path=?, series=? WHERE id=?",
                   ((new, show_id, row_id) for row_id, identity in members
                    if origins[identity] > cutoff))


def _move(db, old, new, show_id):
    db.execute("""INSERT INTO progress SELECT ?,updated,position,duration,finished
                  FROM progress WHERE path=? AND updated > coalesce(
                      (SELECT cutoff FROM replaced_progress WHERE path=progress.path), -1)
                  ON CONFLICT(path) DO UPDATE SET updated=excluded.updated, position=excluded.position,
                     duration=excluded.duration, finished=excluded.finished
                  WHERE progress.updated < excluded.updated""", (new, old))
    db.execute("DELETE FROM progress WHERE path=?", (old,))
    db.execute("DELETE FROM replaced_progress WHERE path IN (?,?)", (old, new))
    _move_sessions(db, old, new, show_id)
    db.execute("UPDATE OR IGNORE discovered SET path=? WHERE path=?", (new, old))
    # Move the link even when another movie immediately occupies the original path.
    db.execute("""UPDATE OR IGNORE manual_links SET target=?, anchor=?
                  WHERE anchor=? AND digest=(SELECT digest FROM fingerprints WHERE path=? AND kind='movie')
                  AND NOT EXISTS (SELECT 1 FROM rejected_links r
                                  WHERE r.entry=manual_links.entry AND r.target=?)""",
               (show_id, new, old, old, show_id))
    db.execute("DELETE FROM fingerprints WHERE path=?", (old,))
    db.execute("DELETE FROM moved_paths WHERE path=?", (new,))
    db.execute("UPDATE moved_paths SET target=? WHERE target=?", (new, old))
    db.execute("INSERT OR REPLACE INTO moved_paths VALUES (?,?)", (old, new))


def identify(journal, raw, read_progress):
    """Scan outside the write transaction. Never infer moves from scan errors."""
    with journal.db() as db:
        saved = {path: tuple(values) for path, *values in db.execute(
            "SELECT path,size,mtime,digest,file_id,kind,root FROM fingerprints")}
        aliases = dict(db.execute("SELECT path,target FROM moved_paths"))
        cutoffs = dict(db.execute("SELECT path,cutoff FROM reused_paths"))

    sources, targets = defaultdict(list), defaultdict(list)
    for path, (size, _, digest, _, kind, _) in saved.items():
        sources[kind, size, digest].append(path)
    live = {}
    updates = []
    replaced = set()
    unreadable = set()
    complete = all(root["exists"] for root in raw["roots"])
    for show in raw["shows"]:
        if show.get("missing"):
            continue
        for ep in show["episodes"]:
            path = normalize_key(ep["path"])
            live[path] = show
            sample = fingerprint(ep["path"], saved.get(path))
            if not sample:
                unreadable.add((show["kind"], ep.get("bytes")))
                continue
            record = (*sample, show["kind"], show["root"])
            prior = saved.get(path)
            if prior and (prior[0], prior[2]) != (sample[0], sample[2]):
                replaced.add(path)
            if saved.get(path) != record:
                updates.append((path, *record))
            targets[show["kind"], sample[0], sample[2]].append(path)

    moves = {}
    deferred = set()
    for signature, destinations in targets.items():
        prior = sources.get(signature, ())
        if len(prior) != 1 or len(destinations) != 1:
            continue
        old, new = prior[0], destinations[0]
        if (old in live and old not in replaced) or new in saved:
            continue
        if (not complete or signature[:2] in unreadable or (signature[0], None) in unreadable
                or (old not in replaced and not _absent(old, saved[old][5]))):
            # A partial scan must not turn a pending move into a permanent duplicate.
            deferred.add(new)
            continue
        moves[old] = new

    returning = {new for old, new in moves.items() if aliases.get(new) == old}
    reused = (aliases.keys() & live.keys()) - returning - deferred
    # A previous move must not keep routing mpv entries into a replacement.
    retired = {path for path, target in aliases.items() if target in replaced and target not in moves}
    reused.update(replaced | retired)
    # A newly occupied source cannot remain an alias. Save its old resume
    # position at the unique destination before detaching the source.
    occupied = moves.keys() & replaced
    progress = read_progress() if occupied else ()
    if updates or reused:
        with journal.db() as db:
            for old, new in moves.items():
                _move(db, old, new, live[new]["id"])
            for entry in progress:
                old = normalize_key(entry["path"])
                if old not in occupied or entry["updated"] <= cutoffs.get(old, -1):
                    continue
                db.execute("""INSERT INTO progress VALUES (?,?,?,?,?)
                              ON CONFLICT(path) DO UPDATE SET updated=excluded.updated,
                              position=excluded.position, duration=excluded.duration, finished=excluded.finished
                              WHERE progress.updated < excluded.updated""",
                           (moves[old], entry["updated"], entry["position"], entry["duration"],
                            bool(entry["finished"])))
            for path in reused:
                # Ignore stale mpv entries at the vacated path, not the incoming
                # video's own progress, which may have an older timestamp.
                db.execute("DELETE FROM moved_paths WHERE path=?", (path,))
                cutoffs[path] = time.time()
                db.execute("INSERT OR REPLACE INTO reused_paths VALUES (?,?)", (path, cutoffs[path]))
                # Only an in-place replacement leaves an obsolete SQLite row.
                # A confirmed move already transferred the original row.
                if path in replaced and path not in moves:
                    db.execute("INSERT OR REPLACE INTO replaced_progress VALUES (?,?)", (path, cutoffs[path]))
            db.executemany("""INSERT OR REPLACE INTO fingerprints
                              (path,size,mtime,digest,file_id,kind,root) VALUES (?,?,?,?,?,?,?)""",
                           (row for row in updates if row[0] not in deferred))
            aliases = dict(db.execute("SELECT path,target FROM moved_paths"))
    return aliases, saved.keys() | live.keys(), cutoffs
