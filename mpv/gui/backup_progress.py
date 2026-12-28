"""Strict, bounded snapshots of mpv's local resume files for backup/restore."""
from __future__ import annotations

import csv
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess

from journal_values import finite_number, epoch_seconds
from media import end_threshold, normalize_key

RESUME_LIMIT = 25 * 1024 * 1024
LEDGER_LIMIT = 128 * 1024 * 1024
DIGEST = re.compile(r"[0-9a-f]{64}")


def same_file(a, b):
    if not a or not b:
        return False
    a, b = Path(a), Path(b)
    if a.resolve() == b.resolve():
        return True
    try:
        return a.samefile(b)
    except OSError:
        return False


def read_regular(path, *, limit=RESUME_LIMIT):
    """Distinguish missing from unreadable; never follow a resume-file symlink."""
    if path is None:
        return None
    path = Path(path)
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
        raise ValueError("Resume or recovery path is not a regular file")
    with path.open("rb") as handle:
        opened = os.fstat(handle.fileno())
        if not os.path.samestat(info, opened) or not stat.S_ISREG(opened.st_mode):
            raise ValueError("Resume or recovery file changed while opening")
        raw = handle.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Resume or recovery file exceeds size limit")
    return raw


def file_fact(path):
    if path is None:
        return None
    try:
        info = Path(path).lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
        raise ValueError("Profile file is not a regular file")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def copy_stable_ledger(path, target):
    """Preserve the exact ledger/offset pair for full rollback, bounded on disk."""
    before = file_fact(path)
    if before is None:
        return None, None
    if before[2] > LEDGER_LIMIT:
        raise ValueError("Watch-time ledger exceeds recovery limit")
    digest = hashlib.sha256()
    copied = 0
    with Path(path).open("rb") as source, Path(target).open("xb") as dest:
        first = os.fstat(source.fileno())
        if (first.st_dev, first.st_ino, first.st_size, first.st_mtime_ns) != before:
            raise ValueError("Watch-time ledger changed")
        while chunk := source.read(1024 * 1024):
            copied += len(chunk)
            if copied > LEDGER_LIMIT:
                raise ValueError("Watch-time ledger exceeds recovery limit")
            dest.write(chunk)
            digest.update(chunk)
        dest.flush()
        os.fsync(dest.fileno())
        last = os.fstat(source.fileno())
        if (last.st_dev, last.st_ino, last.st_size, last.st_mtime_ns) != before:
            raise ValueError("Watch-time ledger changed")
    if copied != before[2] or file_fact(path) != before:
        raise ValueError("Watch-time ledger changed")
    verified = hashlib.sha256()
    with Path(target).open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            verified.update(chunk)
    if verified.digest() != digest.digest():
        raise ValueError("Could not verify journal recovery ledger")
    return before, digest.hexdigest()


def _document(raw):
    if raw is None:
        return None
    doc = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(doc, dict):
        raise ValueError("Invalid resume file")
    return doc


def _entry(raw, threshold):
    if not isinstance(raw, dict) or not isinstance(raw.get("path"), str) or not raw["path"].strip():
        raise ValueError("Invalid resume record")
    path = raw["path"]
    if len(path) > 4096 or "\x00" in path:
        raise ValueError("Invalid resume path")
    pos = max(0.0, finite_number(raw.get("position")))
    dur = max(0.0, finite_number(raw.get("duration")))
    updated = finite_number(raw.get("updated"))
    finished = raw.get("finished") is True or (dur > 0 and pos >= dur - threshold)
    return dict(path=path, position=pos, duration=dur, updated=updated, finished=finished)


def resume_entries(primary, legacy, settings):
    """Match load_progress_entries (v1 single, v2 table, empty Lua array, legacy flag)."""
    doc = _document(primary)
    threshold = end_threshold(settings)
    rows = []
    if doc is not None:
        entries = doc.get("entries")
        if entries == []:
            entries = {}
        if isinstance(entries, dict):
            rows = [_entry(row, threshold) for row in entries.values()]
        elif "path" in doc:
            rows = [_entry(doc, threshold)]
        else:
            raise ValueError("Invalid resume record table")
    if doc is None or doc.get("legacy_migrated") is not True:
        old = _document(legacy)
        if old is not None:
            row = _entry(old, threshold)
            if normalize_key(row["path"]) not in {normalize_key(r["path"]) for r in rows}:
                rows.append(row)
    return rows


def path_facts(db):
    return (
        dict(db.execute("SELECT path,target FROM moved_paths")),
        dict(db.execute("SELECT path,cutoff FROM reused_paths")),
        dict(db.execute("SELECT path,cutoff FROM replaced_progress")),
        dict(db.execute("SELECT path,digest FROM fingerprints")),
    )


def _with_digest(row, key, digests):
    digest = digests.get(key)
    if isinstance(digest, str) and DIGEST.fullmatch(digest):
        row["file_digest"] = digest
    return row


def effective_progress(db, primary, legacy, settings):
    """SQL wins ties; preserve unavailable records and manual unwatch tombstones."""
    aliases, reused, replaced, digests = path_facts(db)
    merged, rank = {}, {}
    for row in resume_entries(primary, legacy, settings):
        source = normalize_key(row["path"])
        if source in reused and row["updated"] <= reused[source]:
            continue
        key = aliases.get(source, source)
        if key in replaced and row["updated"] <= replaced[key]:
            continue
        # Exact source wins a tie with an old renamed path.
        priority = (row["updated"], int(key == source))
        if key not in rank or priority > rank[key]:
            merged[key] = dict(row, path=key)
            rank[key] = priority
    for path, stamp, pos, dur, done in db.execute(
            "SELECT path, updated, position, duration, finished FROM progress"):
        key = normalize_key(path)
        stamp = finite_number(stamp)
        if key in replaced and stamp <= replaced[key]:
            continue
        priority = (stamp, 2)
        if key not in rank or priority >= rank[key]:
            merged[key] = dict(path=key, updated=stamp, position=max(0.0, finite_number(pos)),
                               duration=max(0.0, finite_number(dur)), finished=bool(done))
            rank[key] = priority
    rows = []
    for key, row in sorted(merged.items()):
        # Pre-v1 Lua data sometimes has no timestamp; it is still a valid resume point.
        stamp = row["updated"]
        if stamp < 946684800:
            row["updated"] = 946684800
        elif epoch_seconds(stamp, None) is None:
            raise ValueError("Invalid resume timestamp")
        rows.append(_with_digest(row, key, digests))
    return rows


def prepare_import(db, rows):
    """Honor the destination's known path generations instead of guessing."""
    aliases, reused, replaced, digests = path_facts(db)
    merged, rank = {}, {}
    skipped = 0
    for item in rows:
        key = normalize_key(item["path"])
        stamp = item["updated"]
        digest = item.get("file_digest")
        # A v1 snapshot without identity cannot apply a stale row to a reused
        # path. A recorded matching fingerprint allows an older moved DB row.
        if key in reused and stamp <= reused[key] and (
                key in aliases or not isinstance(digest, str)
                or not DIGEST.fullmatch(digest) or digests.get(key) != digest):
            skipped += 1
            continue
        target = aliases.get(key, key)
        if target in replaced and stamp <= replaced[target]:
            skipped += 1
            continue
        if isinstance(digest, str) and DIGEST.fullmatch(digest) and target in digests and digests[target] != digest:
            skipped += 1
            continue
        priority = (stamp, int(target == key))
        if target not in rank or priority > rank[target]:
            merged[target] = dict(item, path=target)
            rank[target] = priority
    return list(merged.values()), skipped


def stale_library_paths(db, rows, settings):
    """Validate only previously fingerprinted paths inside the configured library.

    Do not open a path taken solely from imported backup data. The scanner's
    bounded fingerprint contract reuses a digest only for a matching file ID,
    size and timestamp. An unavailable file remains a portable resume entry.
    """
    from relink import fingerprint
    records = {path: (size, mtime, digest, file_id, root)
               for path, size, mtime, digest, file_id, root in db.execute(
                   "SELECT path,size,mtime,digest,file_id,root FROM fingerprints")}
    roots = {normalize_key(root) for root in settings.get("library_roots") or []}
    changed = checked = 0
    for row in rows:
        key = normalize_key(row["path"])
        prior = records.get(key)
        if prior is None or normalize_key(prior[4]) not in roots:
            continue
        path, root = Path(key), Path(prior[4])
        if not path.is_relative_to(root):
            changed += 1
            continue
        try:
            path.stat()
        except FileNotFoundError:
            continue
        except OSError:
            changed += 1
            continue
        # Never trust a preserved timestamp during a destructive replacement.
        # Sample only these known files, with a fixed maximum total read budget
        # (4096 * 192 KiB), so a huge library cannot stall indefinitely.
        checked += 1
        if checked > 4096:
            raise ValueError("Too many available indexed files to verify safely")
        sample = fingerprint(str(path))
        if sample != prior[:4]:
            changed += 1
    return changed


def lua_snapshot(rows):
    # A reset tombstone belongs in SQLite, not in mpv's continue menu.
    entries = {}
    for row in rows:
        if not row["finished"] and not row["position"]:
            continue
        key = normalize_key(row["path"])
        entries[key] = {field: row[field] for field in ("path", "updated", "position", "duration", "finished")}
    return json.dumps(dict(version=2, legacy_migrated=True, authoritative_restore=True, entries=entries),
                      ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


def mpv_running(executable=""):
    """Fail closed if we cannot establish that script-bearing mpv is stopped.

    Never open/kill a process. Include configurable executable basename; an
    unrelated mpv is also treated as busy, since it may share the profile.
    """
    names = {"mpv.exe", "mpv.com", "mpvnet.exe", "mpv"}
    if executable:
        names.add(Path(executable).name.casefold())
    if os.name == "nt":
        root = os.environ.get("SystemRoot")
        if not root:
            return True
        try:
            result = subprocess.run(
                [str(Path(root) / "System32" / "tasklist.exe"), "/fo", "csv", "/nh"],
                check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            # Executable names/PIDs are ASCII for mpv; also support a configured
            # Unicode basename via the Windows output code page.
            from ctypes import windll
            codepage = windll.kernel32.GetOEMCP()
            rows = list(csv.reader(result.stdout.decode(f"cp{codepage}", "replace").splitlines()))
            valid = [row for row in rows if len(row) >= 2 and row[1].isdigit()]
            return not valid or any(row[0].casefold() in names for row in valid)
        except (OSError, ValueError, LookupError, AttributeError, csv.Error, subprocess.SubprocessError):
            return True
    try:
        # The app targets Windows; on systems with procfs use the same
        # conservative name-only probe. Unknown operating systems fail closed.
        found = False
        for proc in Path("/proc").iterdir():
            if not proc.name.isdecimal():
                continue
            try:
                name = (proc / "comm").read_text(encoding="utf-8").strip().casefold()
            except FileNotFoundError:
                continue
            found = True
            if name in names:
                return True
        return not found
    except (OSError, UnicodeError):
        return True
