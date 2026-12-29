"""Offline regressions for the intro skip helper; no provider credentials are used."""
from contextlib import redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[2] / "intro_skip" / "intro_skip_helper.py"
SPEC = importlib.util.spec_from_file_location("intro_skip_helper_under_test", SCRIPT)
helper = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(helper)


class IntroHelperTests(unittest.TestCase):
    def test_normalize_rejects_nonfinite_timestamps(self):
        intervals = helper.normalize_intervals([
            {"kind": "opening", "start": float("nan"), "end": 10},
            {"kind": "opening", "start": 10, "end": float("inf")},
            {"kind": "recap", "start": -2, "end": 3},
            {"kind": "ending", "start": 15, "end": 40},
        ], 20)
        self.assertEqual(intervals, [
            {"kind": "recap", "start": 0.0, "end": 3.0},
            {"kind": "ending", "start": 15.0, "end": 20.5},
        ])
        json.dumps(intervals, allow_nan=False)

    def test_invalid_provider_item_does_not_discard_valid_intervals(self):
        data = {"intro": [
            {"start_ms": "bad", "end_ms": 4000},
            {"start_ms": 5000, "end_ms": 8000},
        ]}
        with patch.object(helper, "http_json", return_value=(200, data)):
            self.assertEqual(helper.fetch_theintrodb(1, 1, 1, 20)[0], [
                {"kind": "opening", "start": 5.0, "end": 8.0},
            ])

    def invoke(self, root, duration):
        output = io.StringIO()
        args = [
            str(SCRIPT), "--kind", "anime", "--title", "Example",
            "--show-dir", "Example", "--episode", "1",
            "--duration", str(duration), "--mappings", str(root / "mappings.json"),
            "--cache", str(root / "cache.json"),
        ]
        with patch("sys.argv", args), redirect_stdout(output):
            self.assertEqual(helper.main(), 0)
        return json.loads(output.getvalue())

    def test_aniskip_cache_is_keyed_by_requested_episode_duration(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "mappings.json").write_text(json.dumps({
                "shows": {"Example": {"source": "aniskip", "mal_id": 1}}
            }), encoding="utf-8")
            calls = []

            def fetch(mal_id, episode, duration):
                calls.append(duration)
                return [{"kind": "opening", "start": 1., "end": duration / 10}], False, "ok"

            with patch.object(helper, "fetch_aniskip", side_effect=fetch), \
                    patch.object(helper, "http_json", side_effect=AssertionError("network forbidden")):
                first = self.invoke(root, 100)
                second = self.invoke(root, 200)
                repeat = self.invoke(root, 100.1)
            self.assertTrue(first["ok"] and second["ok"] and repeat["ok"])
            self.assertEqual(first["intervals"][0]["end"], 10.)
            self.assertEqual(second["intervals"][0]["end"], 20.)
            self.assertEqual(repeat["intervals"], first["intervals"])
            self.assertTrue(repeat["from_cache"])
            self.assertEqual(calls, [100., 200.])

    def test_corrupted_episode_cache_recovers_without_network_mapping(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "mappings.json").write_text(json.dumps({
                "shows": {"Example": {"source": "aniskip", "mal_id": 1}}
            }), encoding="utf-8")
            (root / "cache.json").write_text('{"episodes": [], "mappings": null}', encoding="utf-8")
            with patch.object(helper, "fetch_aniskip", return_value=(
                    [{"kind": "opening", "start": 1., "end": 5.}], False, "ok")) as fetch, \
                    patch.object(helper, "http_json", side_effect=AssertionError("network forbidden")):
                result = self.invoke(root, 100)
                fetched = self.invoke(root, 100)
            self.assertTrue(result["ok"])
            self.assertTrue(fetched["from_cache"])
            fetch.assert_called_once_with(1, 1, 100.)

    def test_cache_write_is_optional_and_failed_replace_cleans_unique_temp(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            target = root / "cache.json"
            target.write_text('{"old":1}', encoding="utf-8")
            with patch.object(helper.os, "replace", side_effect=OSError("busy")):
                helper.save_json_file(str(target), {"new": 1})
            self.assertEqual(target.read_text(encoding="utf-8"), '{"old":1}')
            self.assertEqual([entry.name for entry in root.iterdir()], ["cache.json"])
            # Empty cache path must not write in the caller's working directory.
            with patch.object(helper.os, "makedirs", side_effect=AssertionError("cache disabled")):
                helper.save_json_file("", {"new": 1})


if __name__ == "__main__":
    unittest.main()
