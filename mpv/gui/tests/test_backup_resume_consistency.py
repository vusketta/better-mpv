"""Offline restore regressions: only disposable SQL, Lua, ledger and media files."""
import hashlib
import json
import logging
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from backup import BackupBusyError, BackupConflictError, BackupRecoveryError, BackupStore
import backup_progress as bp
from bridge import ControlBridge
from journal import Journal
from media import MediaLibrary, normalize_key


class ResumeBackupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        folder = self.root / "Media" / "Synthetic"
        folder.mkdir(parents=True)
        self.p = folder / "S01E01.mkv"
        self.q = folder / "S01E02.mkv"
        self.p.write_bytes(b"synthetic A")
        self.q.write_bytes(b"synthetic B")
        self.a, self.b = map(normalize_key, (self.p, self.q))
        self.primary = self.root / "watch_progress.json"
        self.legacy = self.root / "last_watched.json"
        self.settings = dict(control_dir=str(self.root / "state"), library_roots=[str(folder.parent)],
                             resume_state_file=str(self.primary), resume_legacy_state_file=str(self.legacy))
        self.journal = Journal(self.settings["control_dir"], self.root / "watch_time.jsonl")
        self.store = BackupStore(self.journal, self.settings)
        self.store.process_check = lambda: False
        self.target = self.root / "copy.json"
        self.now = time.time() - 300

    def item(self, path, position, updated=None, **extra):
        return dict(path=str(path), updated=self.now if updated is None else updated,
                    position=position, duration=100, finished=False, **extra)

    def state(self, *rows, migrated=True):
        self.primary.write_text(json.dumps(dict(version=2, legacy_migrated=migrated,
                                                entries={str(i): r for i, r in enumerate(rows)})), encoding="utf-8")

    def record(self, path, position, updated=None, finished=False):
        with self.journal.db() as db:
            db.execute("INSERT OR REPLACE INTO progress VALUES (?,?,?,?,?)",
                       (normalize_key(path), self.now if updated is None else updated, position, 0 if not position else 100,
                        int(finished)))

    def snapshot_progress(self):
        return {r["path"]: r for r in json.loads(self.target.read_bytes())["progress"]}

    def library(self):
        lib = MediaLibrary(self.settings)
        lib.journal = self.journal
        lib.build(True)
        return lib

    def event(self, ident, path, started, position):
        from datetime import date
        return dict(v=1, id=ident, path=str(path), started=started, at=started+10,
                    position=position, duration=100, finished=False, days={date.today().isoformat(): 15})

    def test_export_merges_legacy_lua_sql_cutoffs_and_aliases(self):
        old = normalize_key(self.root / "missing.mkv")
        absent = normalize_key(self.root / "offline.mkv")
        stale = normalize_key(self.root / "replaced.mkv")
        self.state(self.item(old, 31), self.item(self.q, 45),
                   self.item(stale, 92), migrated=False)
        self.legacy.write_text(json.dumps(self.item(absent, 19)), encoding="utf-8")
        self.record(self.q, 0, self.now, finished=False)
        self.record(stale, 80)
        with self.journal.db() as db:
            db.execute("INSERT INTO moved_paths VALUES (?,?)", (old, self.a))
            db.execute("INSERT INTO reused_paths VALUES (?,?)", (stale, self.now+1))
            db.execute("INSERT INTO replaced_progress VALUES (?,?)", (stale, self.now+1))
        self.store.export(self.target)
        result = self.snapshot_progress()
        self.assertEqual(set(result), {self.a, self.b, absent})
        self.assertEqual(result[self.a]["position"], 31)
        self.assertEqual(result[self.b]["position"], 0)  # manual reset wins equal timestamp
        self.assertEqual(result[absent]["position"], 19)
        self.state(self.item(old, 31), migrated=True)
        self.store.export(self.target)
        self.assertNotIn(absent, self.snapshot_progress())

    def test_restore_replaces_lua_and_db_and_blocks_old_ledger_replay(self):
        self.state(self.item(self.p, 31))
        legacy = json.dumps(self.item(self.q, 44)).encode("utf-8")
        self.legacy.write_bytes(legacy)
        self.store.export(self.target)
        self.assertEqual(self.snapshot_progress()[self.a]["position"], 31)
        self.state(self.item(self.p, 90, self.now+20), self.item(self.q, 77, self.now+20))
        self.record(self.p, 90, self.now+20)
        self.record(self.q, 77, self.now+20)
        resolve = lambda key, event: dict(series="synthetic", title="Synthetic", label="E1")
        old = self.event("old-play", self.q, self.now+30, 77)
        self.journal.ledger_path.write_text(json.dumps(old)+"\n", encoding="utf-8")
        self.assertTrue(self.journal.ingest_ledger(resolve))
        self.store.preview(self.target)
        self.store.restore(self.target)
        self.assertEqual(self.legacy.read_bytes(), legacy)
        result = json.loads(self.primary.read_bytes())
        self.assertTrue(result["legacy_migrated"])
        self.assertTrue(result["authoritative_restore"])
        self.assertEqual(set(result["entries"]), {self.a})
        self.assertEqual(self.library().resume_position_for(str(self.p)), 31)
        self.assertEqual(self.library().resume_position_for(str(self.q)), 0)
        self.assertFalse(self.journal.backup_data()["sessions"])
        # Rotation can replay previously imported events; none may restore old progress.
        self.journal.ledger_path.write_text(json.dumps(old)+"\n"+json.dumps(old)+"\n", encoding="utf-8")
        self.assertFalse(self.journal.ingest_ledger(resolve))
        self.assertEqual(self.library().resume_position_for(str(self.q)), 0)
        fresh_at = time.time()+5
        fresh = self.event("fresh-play", self.q, fresh_at, 14)
        with self.journal.ledger_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(fresh)+"\n")
        self.assertTrue(self.journal.ingest_ledger(resolve))
        self.assertEqual(self.library().resume_position_for(str(self.q)), 14)
        self.assertEqual(len(self.journal.backup_data()["sessions"]), 1)

    def test_legacy_only_and_v1_backup_round_trip(self):
        self.legacy.write_text(json.dumps(self.item(self.p, 18)), encoding="utf-8")
        self.store.export(self.target)
        self.assertEqual(self.snapshot_progress()[self.a]["position"], 18)
        # Portable v1 before file digests and authoritative Lua flag.
        payload = json.loads(self.target.read_bytes())
        for row in payload["progress"]:
            row.pop("file_digest", None)
        self.target.write_text(json.dumps(payload), encoding="utf-8")
        self.state(self.item(self.p, 62, self.now+20), migrated=False)
        self.store.restore(self.target)
        self.assertEqual(self.library().resume_position_for(str(self.p)), 18)
        self.assertEqual(json.loads(self.legacy.read_bytes())["position"], 18)

    def test_failure_after_file_swap_rolls_back_sql_and_exact_lua(self):
        self.state(self.item(self.p, 20))
        self.store.export(self.target)
        self.state(self.item(self.p, 62, self.now+10))
        self.record(self.p, 62, self.now+10)
        before_file = self.primary.read_bytes()
        before = self.journal.backup_data()["progress"]
        legacy = json.dumps(self.item(self.q, 15)).encode()
        self.legacy.write_bytes(legacy)
        original = self.journal.restore

        def fail_after_swap(payload, **kwargs):
            commit = kwargs.pop("before_commit")
            def fail():
                commit()
                raise OSError("simulated failure before SQL commit")
            return original(payload, before_commit=fail, **kwargs)

        with patch.object(self.journal, "restore", side_effect=fail_after_swap):
            with self.assertRaises(OSError):
                self.store.restore(self.target)
        self.assertEqual(self.primary.read_bytes(), before_file)
        self.assertEqual(self.legacy.read_bytes(), legacy)
        self.assertEqual(self.journal.backup_data()["progress"], before)
        self.assertFalse(self.store.pending_path.exists())
        folder, = (self.journal.path.parent / "backups").glob("restore-*")
        self.assertEqual((folder / "resume-before.bin").read_bytes(), before_file)
        self.assertEqual((folder / "legacy-before.bin").read_bytes(), legacy)
        import sqlite3
        with sqlite3.connect(folder / "viewing-before.sqlite3") as db:
            position, = db.execute("SELECT position FROM progress WHERE path=?", (self.a,)).fetchone()
            self.assertEqual(position, 62)
        db.close()

    def test_interrupted_restore_recovers_only_exact_known_state(self):
        self.state(self.item(self.p, 31))
        old = self.primary.read_bytes()
        new = bp.lua_snapshot([self.item(self.p, 82)])
        txid = "f"*32
        self.store._stage(txid, (old, None), new)
        self.primary.write_bytes(new)
        with patch("backup_progress.mpv_running", return_value=True):
            with self.assertRaises(BackupRecoveryError):
                BackupStore(self.journal, self.settings)
        self.assertEqual(self.primary.read_bytes(), new)
        self.assertTrue(self.store.pending_path.exists())
        with patch("backup_progress.mpv_running", return_value=False):
            recovered = BackupStore(self.journal, self.settings)
        self.assertEqual(self.primary.read_bytes(), old)
        self.assertFalse(recovered.pending_path.exists())

    def test_interrupted_restore_does_not_overwrite_unrelated_new_edit(self):
        self.state(self.item(self.p, 31))
        old = self.primary.read_bytes()
        new = bp.lua_snapshot([self.item(self.p, 82)])
        self.store._stage("e"*32, (old, None), new)
        self.state(self.item(self.p, 56, self.now+50))
        unrelated = self.primary.read_bytes()
        with patch("backup_progress.mpv_running", return_value=False):
            with self.assertRaises(BackupRecoveryError):
                BackupStore(self.journal, self.settings)
        self.assertEqual(self.primary.read_bytes(), unrelated)
        self.assertTrue(self.store.pending_path.exists())

    def test_damaged_marker_cannot_turn_rollback_into_deletion(self):
        self.state(self.item(self.p, 31))
        old = self.primary.read_bytes()
        new = bp.lua_snapshot([self.item(self.p, 82)])
        txid = "a"*32
        self.store._stage(txid, (old, None), new)
        self.primary.write_bytes(new)
        pending = self.store.pending_path
        marker = json.loads(pending.read_bytes())
        for damage in ("missing", "null"):
            with self.subTest(damage=damage):
                damaged = dict(marker, before=None)
                if damage == "missing":
                    del damaged["before"]
                pending.write_text(json.dumps(damaged), encoding="utf-8")
                with patch("backup_progress.mpv_running", return_value=False):
                    with self.assertRaises(BackupRecoveryError):
                        BackupStore(self.journal, self.settings)
                self.assertEqual(self.primary.read_bytes(), new)
                self.assertTrue(pending.exists())
                self.assertEqual(self.store._resume_guard().read_bytes(), txid.encode("ascii"))
        pending.write_text(json.dumps(marker), encoding="utf-8")
        self.store.recover_pending()
        self.assertEqual(self.primary.read_bytes(), old)

    def test_damaged_progress_rejected_before_preview_or_restore(self):
        self.state(self.item(self.p, 31))
        self.store.export(self.target)
        original = self.target.read_bytes()
        self.state(self.item(self.q, 58))
        before = self.primary.read_bytes()
        for damage in ({"path": self.a + "\x00.mkv"}, {"file_digest": "truncated"}):
            payload = json.loads(original)
            payload["progress"][0].update(damage)
            self.target.write_text(json.dumps(payload), encoding="utf-8")
            for action in (self.store.preview, self.store.restore):
                with self.subTest(field=next(iter(damage)), action=action.__name__):
                    with self.assertRaises(ValueError):
                        action(self.target)
                    self.assertEqual(self.primary.read_bytes(), before)
                    self.assertFalse((self.journal.path.parent / "backups").exists())

    def test_missing_primary_crash_rollback_removes_only_new_state(self):
        self.legacy.write_text(json.dumps(self.item(self.q, 19)), encoding="utf-8")
        before_legacy = self.legacy.read_bytes()
        new = bp.lua_snapshot([self.item(self.p, 82)])
        self.store._stage("d"*32, (None, before_legacy), new)
        self.primary.write_bytes(new)
        pending = self.store.pending_path
        valid = pending.read_bytes()
        damaged = json.loads(valid)
        del damaged["before"]
        pending.write_text(json.dumps(damaged), encoding="utf-8")
        with self.assertRaises(ValueError):
            self.store.recover_pending()
        self.assertEqual(self.primary.read_bytes(), new)
        pending.write_bytes(valid)
        self.store.recover_pending()
        self.assertFalse(self.primary.exists())
        self.assertEqual(self.legacy.read_bytes(), before_legacy)

    def test_committed_crash_finishes_new_state(self):
        self.state(self.item(self.p, 31))
        old = self.primary.read_bytes()
        new = bp.lua_snapshot([self.item(self.p, 82)])
        txid = "c"*32
        self.store._stage(txid, (old, None), new)
        with self.journal.db() as db:
            db.execute("INSERT INTO backup_restore_state VALUES (1,?,?)", (txid,time.time()))
        self.store.recover_pending()
        self.assertEqual(self.primary.read_bytes(), new)
        self.assertFalse(self.store.pending_path.exists())

    def test_active_player_and_conflicting_reused_path_fail_before_mutation(self):
        self.state(self.item(self.p, 31))
        self.store.export(self.target)
        before = self.primary.read_bytes()
        self.store.process_check = lambda: True
        with self.assertRaises(BackupBusyError):
            self.store.restore(self.target)
        self.assertEqual(self.primary.read_bytes(), before)
        self.assertFalse((self.journal.path.parent / "backups").exists())
        self.store.process_check = lambda: False
        with self.journal.db() as db:
            db.execute("INSERT INTO reused_paths VALUES (?,?)", (self.a, self.now+1))
        with self.assertRaises(BackupConflictError):
            self.store.preview(self.target)
        with self.assertRaises(BackupConflictError):
            self.store.restore(self.target)
        self.assertEqual(self.primary.read_bytes(), before)
        self.assertFalse((self.journal.path.parent / "backups").exists())

    def test_stale_fingerprint_rejected_even_with_preserved_mtime_and_size(self):
        import os
        self.library()  # fingerprint this known indexed video
        self.state(self.item(self.p, 31))
        self.store.export(self.target)
        before = self.primary.read_bytes()
        stamp = self.p.stat()
        self.p.write_bytes(b"synthetic Z")  # same size, same file identity, different bytes
        os.utime(self.p, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        self.assertEqual(self.p.stat().st_size, stamp.st_size)
        self.assertEqual(self.p.stat().st_mtime_ns, stamp.st_mtime_ns)
        with self.assertRaises(BackupConflictError):
            self.store.preview(self.target)
        with self.assertRaises(BackupConflictError):
            self.store.restore(self.target)
        self.assertEqual(self.primary.read_bytes(), before)
        self.assertFalse((self.journal.path.parent / "backups").exists())

    def test_marker_cleanup_failure_reports_committed_restore(self):
        self.state(self.item(self.p, 31))
        self.store.export(self.target)
        self.state(self.item(self.p, 90, self.now+20))
        unlink = Path.unlink
        def fail_pending(path, *args, **kwargs):
            if path == self.store.pending_path:
                raise PermissionError("locked marker")
            return unlink(path, *args, **kwargs)
        with patch.object(Path, "unlink", fail_pending):
            with self.assertRaises(BackupRecoveryError) as error:
                self.store.restore(self.target)
        self.assertTrue(error.exception.committed)
        self.assertEqual(self.library().resume_position_for(str(self.p)), 31)
        self.assertEqual(json.loads(self.primary.read_bytes())["entries"][self.a]["position"], 31)
        self.assertTrue(self.store.pending_path.exists())
        with patch("backup_progress.mpv_running", return_value=False):
            recovered = BackupStore(self.journal, self.settings)
        self.assertFalse(recovered.pending_path.exists())
        self.assertFalse(recovered._resume_guard().exists())

    def test_pending_lua_guard_and_orphan_fail_closed(self):
        self.state(self.item(self.p, 31))
        new = bp.lua_snapshot([self.item(self.p, 82)])
        txid = "a"*32
        self.store._stage(txid, (self.primary.read_bytes(), None), new)
        self.assertEqual(self.store._resume_guard().read_bytes(), txid.encode("ascii"))
        self.store.recover_pending()
        self.assertFalse(self.store._resume_guard().exists())
        self.store._resume_guard().write_bytes(b"unrecognized")
        with self.assertRaises(BackupRecoveryError):
            BackupStore(self.journal, self.settings)
        self.assertEqual(self.store._resume_guard().read_bytes(), b"unrecognized")

    def test_protected_export_destinations(self):
        self.state(self.item(self.p, 31))
        before = self.primary.read_bytes()
        for target in (self.primary, self.legacy, self.journal.path, self.journal.ledger_path, self.store.pending_path):
            with self.subTest(target=target.name),self.assertRaises(ValueError):
                self.store.export(target)
        self.assertEqual(self.primary.read_bytes(), before)


class ResumeBackupBridgeTests(unittest.TestCase):
    def test_export_waits_for_catalog_then_preserves_unread_event_and_current_session(self):
        from datetime import date
        from player import default_state
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "Media" / "Synthetic"
            folder.mkdir(parents=True)
            video = folder / "S01E01.mkv"
            video.write_bytes(b"synthetic")
            with patch("player.PlayerManager.try_reconnect", return_value=False):
                app = ControlBridge(tmp,tmp,logger=logging.getLogger("test-backup-export"))
                try:
                    app.backups.process_check = lambda: False
                    app.tmdb.prefetch = lambda shows: False
                    app.settings["library_roots"] = [str(folder.parent)]
                    before = time.time()-40
                    event = dict(v=1,id="unread",path=str(video),started=before,at=before+10,
                                 position=10,duration=100,finished=False,
                                 days={date.today().isoformat():10})
                    app.journal.ledger_path.write_text(json.dumps(event)+"\n",encoding="utf-8")
                    target = root / "backup.json"
                    self.assertFalse(app.exportBackup(str(target)))
                    with app.journal.db() as db:
                        self.assertFalse(db.execute("SELECT * FROM ledger_state").fetchall())
                    app._reload_library(True,True)
                    hit = app._episode_index[normalize_key(video)]
                    raw = dict(default_state(), path=str(video), connected=True, idle=False, paused=False,
                               position=0, duration=100)
                    for i in range(4):
                        app.journal.sample(dict(raw,position=i),hit,"Synthetic",now=i)
                    self.assertTrue(app.exportBackup(str(target)))
                    initial = json.loads(target.read_bytes())["sessions"]
                    self.assertEqual(len(initial),2)
                    fallback = next(row for row in initial if row["source_id"] is None)
                    self.assertEqual(fallback["seconds"],3)
                    # Export flushes the existing session; later viewing extends
                    # that same row instead of creating a second history entry.
                    for i in range(4,7):
                        app.journal.sample(dict(raw,position=i),hit,"Synthetic",now=i)
                    app.journal.flush()
                    fallback_rows = [row for row in app.journal.backup_data()["sessions"] if row["source_id"] is None]
                    self.assertEqual(len(fallback_rows),1)
                    self.assertEqual(fallback_rows[0]["seconds"],6)
                finally:
                    app.shutdown()

    def test_actual_bridge_slots_restore_visible_progress_and_guard_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "Media" / "Synthetic"
            folder.mkdir(parents=True)
            video = folder / "S01E01.mkv"
            video.write_bytes(b"synthetic")
            with patch("player.PlayerManager.try_reconnect", return_value=False):
                app = ControlBridge(tmp,tmp, logger=logging.getLogger("test-backup-resume"))
                try:
                    app.backups.process_check = lambda: False
                    app.tmdb.prefetch = lambda shows: False
                    app.settings["library_roots"] = [str(folder.parent)]
                    path = Path(app.settings["resume_state_file"])
                    start = time.time()-120
                    path.write_text(json.dumps(dict(entries={"a":dict(path=str(video),position=31,duration=100,updated=start)})),encoding="utf-8")
                    app._reload_library(True,True)
                    self.assertEqual(app._resume_target(str(video))[0],31)
                    backup = root / "copy.json"
                    self.assertTrue(app.exportBackup(str(backup)))
                    damaged = root / "damaged.json"
                    payload = json.loads(backup.read_bytes())
                    payload["progress"][0]["file_digest"] = "truncated"
                    damaged.write_text(json.dumps(payload), encoding="utf-8")
                    self.assertFalse(app.previewBackup(str(damaged)))
                    with self.assertLogs("test-backup-resume", level="ERROR"):
                        self.assertFalse(app.importBackup(str(damaged)))
                    self.assertEqual(app._resume_target(str(video))[0], 31)
                    # An event from final playback has not yet been consumed by
                    # the GUI timer. The safety copy must retain it before restore.
                    import datetime
                    day = datetime.date.today().isoformat()
                    event = dict(v=1, id="final-unread", path=str(video), started=start+40,
                                 at=start+45, position=91.0, duration=100.0,
                                 finished=False, days={day:5})
                    ledger_raw = (json.dumps(event)+"\n").encode()
                    app.journal.ledger_path.write_bytes(ledger_raw)
                    path.write_text(json.dumps(dict(entries={"a":dict(path=str(video),position=91,duration=100,updated=start+60)})),encoding="utf-8")
                    app._reload_library(True)
                    self.assertEqual(app._resume_target(str(video))[0],91)
                    self.assertTrue(app.previewBackup(str(backup)))
                    app._scan_active = True
                    self.assertFalse(app.importBackup(str(backup)))
                    app._scan_active = False
                    app._player_raw["connected"] = True
                    self.assertFalse(app.importBackup(str(backup)))
                    app._player_raw["connected"] = False
                    self.assertTrue(app.importBackup(str(backup)))
                    self.assertEqual(app._resume_target(str(video))[0],31)
                    # Normal restore does not keep post-backup history, but the
                    # automatically saved portable and full safety copies do.
                    self.assertFalse(app.journal.backup_data()["sessions"])
                    backup_dir = app.journal.path.parent / "backups"
                    safety, = backup_dir.glob("before-restore-*.json")
                    self.assertEqual(len(json.loads(safety.read_bytes())["sessions"]), 1)
                    folder, = backup_dir.glob("restore-*")
                    self.assertEqual((folder / "watch-time-before.jsonl").read_bytes(), ledger_raw)
                    with app.journal.ledger_path.open("ab") as handle:
                        handle.write(ledger_raw)
                    self.assertFalse(app.journal.ingest_ledger(app._resolve_watch_time))
                    self.assertFalse(app.journal.backup_data()["sessions"])
                    # If cleanup fails after a committed transaction, the bridge
                    # stops normal operations and explicitly requests restart.
                    blocked = []
                    app.backupRecoveryRequired.connect(blocked.append)
                    with patch.object(app.backups, "restore", side_effect=BackupRecoveryError("pending", committed=True)):
                        self.assertFalse(app.importBackup(str(backup)))
                    self.assertEqual(blocked, [True])
                    self.assertTrue(app._closing)
                finally:
                    app._closing = False  # allow fixture shutdown only
                    app.shutdown()
