"""Golden JSON persistence and service failure/retry behavior (temporary data only)."""
import codecs
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import tmdb
import tmdb_store


class MetadataStoreTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.service = tmdb.MetadataService({"control_dir": self.root})
        self.meta = self.service.meta_path
        self.overrides = self.service.overrides_path

    def write_json(self, path, payload, *, bom=False):
        path.parent.mkdir(parents=True, exist_ok=True)
        content = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        path.write_bytes((codecs.BOM_UTF8 if bom else b"") + content)

    def test_absent_bad_shapes_and_invalid_utf8_keep_original_defaults(self):
        default = {"version": 1, "shows": {}, "episode_ratings": {}}
        self.assertEqual(self.service._load_meta(), default)
        self.assertEqual(self.service._load_overrides(), {})
        self.assertFalse(self.meta.exists())
        self.assertFalse(self.overrides.exists())
        self.assertFalse(self.meta.parent.exists())
        for data in (b"{}", b"null", b"[]", b'{"shows":[]}', b"{broken", b"\xff",
                     b"[" * 10000 + b"]" * 10000):
            with self.subTest(prefix=data[:12]):
                self.meta.parent.mkdir(parents=True, exist_ok=True)
                self.meta.write_bytes(data)
                self.overrides.write_bytes(data)
                self.assertEqual(self.service._load_meta(), default)
                self.assertEqual(self.service._load_overrides(), {})
                self.assertEqual(self.meta.read_bytes(), data)
                self.assertEqual(self.overrides.read_bytes(), data)

    def test_bom_legacy_meta_envelope_version_normalization_and_episode_fields(self):
        facts = {"movie:example": {"title": "\u0401\u0436", "tmdb_id": 41},
                 "opaque": ["legacy", 3]}
        episodes = {"series": {"1": {"episodes": {"2": {"rating": 8.2}}}}}
        self.write_json(self.meta, {"version": 99, "shows": facts,
                                    "episode_ratings": episodes, "extra": 7}, bom=True)
        expected = {"version": 1, "shows": facts, "episode_ratings": episodes}
        self.assertEqual(self.service._load_meta(), expected)
        self.assertEqual(tmdb.MetadataService({"control_dir": self.root})._meta, expected)
        for ratings in (None, [], "bad"):
            self.write_json(self.meta, {"shows": facts, "episode_ratings": ratings}, bom=True)
            self.assertEqual(self.service._load_meta(),
                             {"version": 1, "shows": facts, "episode_ratings": {}})
        self.write_json(self.meta, {"shows": facts}, bom=True)
        self.assertEqual(self.service._load_meta(),
                         {"version": 1, "shows": facts, "episode_ratings": {}})

    def test_legacy_override_entries_keep_only_original_validated_fields(self):
        self.write_json(self.overrides, {"version": 77, "shows": {
            "movie:one": {"tmdb_id": "42", "title": " \u0401\u0436 ", "extra": 1},
            "only-title": {"tmdb_id": "bad", "title": " label "},
            "only-id": {"tmdb_id": 8, "title": 12},
            "": {"tmdb_id": 1}, "empty": {"tmdb_id": -4, "title": " "},
            "malformed": 8, "negative-with-label": {"tmdb_id": -19, "title": "Title"},
        }}, bom=True)
        expected = {
            "movie:one": {"tmdb_id": 42, "title": "\u0401\u0436"},
            "only-title": {"tmdb_id": 0, "title": "label"},
            "only-id": {"tmdb_id": 8, "title": ""},
            "negative-with-label": {"tmdb_id": 0, "title": "Title"},
        }
        self.assertEqual(self.service._load_overrides(), expected)
        self.assertEqual(tmdb.MetadataService({"control_dir": self.root})._overrides, expected)

    def test_byte_exact_utf8_writes_and_original_patch_points(self):
        snapshot = {"version": 1, "shows": {"movie:example": {
            "title": "\u0401\u0436", "tmdb_id": 41}}, "episode_ratings": {}}
        self.service._overrides = {"movie:example": {"tmdb_id": 41, "title": "\u0401\u0436"}}
        with patch("tmdb.os.replace", wraps=tmdb.os.replace) as replace:
            self.assertTrue(self.service._save_meta(snapshot))
            self.assertIsNone(self.service._save_overrides(strict=True))
        self.assertEqual([call.args for call in replace.call_args_list], [
            (self.meta.with_suffix(".json.tmp"), self.meta),
            (self.overrides.with_suffix(".json.tmp"), self.overrides)])
        self.assertEqual(self.meta.read_bytes(),
                         '{"version":1,"shows":{"movie:example":{"title":"\u0401\u0436","tmdb_id":41}},"episode_ratings":{}}'.encode("utf-8"))
        self.assertEqual(self.overrides.read_bytes(),
                         '{"version":1,"shows":{"movie:example":{"tmdb_id":41,"title":"\u0401\u0436"}}}'.encode("utf-8"))
        self.assertFalse(self.meta.with_suffix(".json.tmp").exists())
        self.assertFalse(self.overrides.with_suffix(".json.tmp").exists())
        self.assertEqual(tmdb_store.load_meta(self.meta), snapshot)
        self.assertEqual(tmdb_store.load_overrides(self.overrides), self.service._overrides)

    def test_failed_replace_and_dump_keep_durable_files_clean_temp_and_recover(self):
        old = {"version": 1, "shows": {"old": {"title": "Old"}}, "episode_ratings": {}}
        new = {"version": 1, "shows": {"new": {"title": "New"}}, "episode_ratings": {}}
        self.assertTrue(self.service._save_meta(old))
        self.service._overrides = {"entry": {"tmdb_id": 1, "title": "Old"}}
        self.service._save_overrides(strict=True)
        old_meta, old_overrides = self.meta.read_bytes(), self.overrides.read_bytes()
        self.service._overrides["entry"] = {"tmdb_id": 2, "title": "New"}
        error = OSError("synthetic disk failure")
        for point in ("tmdb.os.replace", "tmdb.json.dump"):
            with self.subTest(point=point), patch(point, side_effect=error):
                self.assertFalse(self.service._save_meta(new))
                self.assertIsNone(self.service._save_overrides())
                with self.assertRaises(OSError) as raised:
                    self.service._save_overrides(strict=True)
                self.assertIs(raised.exception, error)
                self.assertEqual(self.meta.read_bytes(), old_meta)
                self.assertEqual(self.overrides.read_bytes(), old_overrides)
                self.assertFalse(self.meta.with_suffix(".json.tmp").exists())
                self.assertFalse(self.overrides.with_suffix(".json.tmp").exists())
        self.assertTrue(self.service._save_meta(new))
        self.service._save_overrides(strict=True)
        self.assertEqual(self.service._load_meta(), new)
        self.assertEqual(self.service._load_overrides(), self.service._overrides)

    def test_service_pending_flush_and_strict_rollback_remain_above_file_layer(self):
        svc = self.service
        svc._meta["shows"]["fixture"] = {"title": "Synthetic"}
        svc._pending_writes = 1
        with patch.object(svc, "_save_meta", wraps=svc._save_meta) as save:
            svc.flush_cache(queued=True)
            save.assert_not_called()
        with patch("tmdb.os.replace", side_effect=OSError("busy")):
            svc.flush_cache()
        self.assertEqual(svc._pending_writes, 1)
        self.assertFalse(self.meta.exists())
        svc.flush_cache()
        self.assertEqual(svc._pending_writes, 0)
        self.assertEqual(svc._load_meta(), svc._meta)

        original = {"tmdb_id": 1, "title": "Original"}
        with svc._lock:
            svc._write_override_locked("fixture", original)
            saved = self.overrides.read_bytes()
            for replacement in (None, {"tmdb_id": 2, "title": "Replacement"}):
                with self.subTest(replacement=replacement), patch("tmdb.os.replace", side_effect=OSError("busy")):
                    with self.assertRaises(OSError):
                        svc._write_override_locked("fixture", replacement)
                    self.assertIs(svc._overrides["fixture"], original)
                    self.assertEqual(self.overrides.read_bytes(), saved)
            with patch("tmdb.os.replace", side_effect=OSError("busy")):
                with self.assertRaises(OSError):
                    svc._write_override_locked("new", {"tmdb_id": 7, "title": ""})
                self.assertNotIn("new", svc._overrides)
        self.assertEqual(svc._load_overrides(), {"fixture": original})
