"""Conservative one-to-one matching of moved library files."""
from collections import defaultdict
import hashlib
import os
import stat
import time

from media import normalize_key


def fingerprint(path, previous=None):
    """Read at most 192 KiB, and discard samples from a file changing under us."""
    try:
        before = os.stat(path)
        size = before.st_size
        if not size or not stat.S_ISREG(before.st_mode):
            return None
        stamp = size, before.st_mtime_ns
        if previous and previous[:2] == stamp:
            return previous[:3]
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
            return (*stamp, digest.hexdigest())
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


def _move(db, old, new, show_id):
    db.execute("""INSERT INTO progress SELECT ?,updated,position,duration,finished
                  FROM progress WHERE path=?
                  ON CONFLICT(path) DO UPDATE SET updated=excluded.updated, position=excluded.position,
                     duration=excluded.duration, finished=excluded.finished
                  WHERE progress.updated < excluded.updated""", (new, old))
    db.execute("DELETE FROM progress WHERE path=?", (old,))
    db.execute("UPDATE sessions SET path=?, series=? WHERE path=?", (new, show_id, old))
    db.execute("UPDATE OR IGNORE discovered SET path=? WHERE path=?", (new, old))
    db.execute("DELETE FROM fingerprints WHERE path=?", (old,))
    db.execute("DELETE FROM moved_paths WHERE path=?", (new,))
    db.execute("UPDATE moved_paths SET target=? WHERE target=?", (new, old))
    db.execute("INSERT OR REPLACE INTO moved_paths VALUES (?,?)", (old, new))


def identify(journal, raw):
    """Scan outside the write transaction. Never infer moves from scan errors."""
    with journal.db() as db:
        saved = {path: tuple(values) for path, *values in db.execute(
            "SELECT path,size,mtime,digest,kind,root FROM fingerprints")}
        aliases = dict(db.execute("SELECT path,target FROM moved_paths"))
        cutoffs = dict(db.execute("SELECT path,cutoff FROM reused_paths"))

    sources, targets = defaultdict(list), defaultdict(list)
    for path, (size, _, digest, kind, _) in saved.items():
        sources[kind, size, digest].append(path)
    live = {}
    updates = []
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
        if old in live or new in saved:
            continue
        if (not complete or signature[:2] in unreadable or (signature[0], None) in unreadable
                or not _absent(old, saved[old][4])):
            # A partial scan must not turn a pending move into a permanent duplicate.
            deferred.add(new)
            continue
        moves[old] = new

    returning = {new for old, new in moves.items() if aliases.get(new) == old}
    reused = (aliases.keys() & live.keys()) - returning - deferred
    if updates or reused:
        with journal.db() as db:
            for old, new in moves.items():
                _move(db, old, new, live[new]["id"])
            for path in reused:
                # Ignore stale mpv entries at the vacated path, not the incoming
                # video's own progress, which may have an older timestamp.
                db.execute("DELETE FROM moved_paths WHERE path=?", (path,))
                cutoffs[path] = time.time()
                db.execute("INSERT OR REPLACE INTO reused_paths VALUES (?,?)", (path, cutoffs[path]))
            db.executemany("INSERT OR REPLACE INTO fingerprints VALUES (?,?,?,?,?,?)",
                           (row for row in updates if row[0] not in deferred))
            aliases = dict(db.execute("SELECT path,target FROM moved_paths"))
    return aliases, saved.keys() | live.keys(), cutoffs
