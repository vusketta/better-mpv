"""Offline release regressions with no access to the desktop or real mpv profile."""
from pathlib import Path
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from config import load_settings
from tmdb import MetadataService, ProviderError


class InstallTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("mpv.exe"), "mpv.exe is required for Lua migration")
    def test_resume_script_migrates_only_matching_show_and_season(self):
        script = Path(__file__).resolve().parents[2] / "scripts/resume_last.lua"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            library = root / "Series"
            for name in ("Beta/S01E01.mkv", "Alpha/S02/01.mkv", "Gamma/S01/01.mkv"):
                video = library / name
                video.parent.mkdir(parents=True, exist_ok=True)
                video.touch()
            paths = ["Alpha/S01E01.mkv", "Alpha/Season 1/01.mkv", "Gamma/Season 1/01.mkv"]
            original = [str(root / "old" / name) for name in paths]
            state = root / "resume.json"
            state.write_text(json.dumps({"legacy_migrated": True, "entries": {
                str(i): dict(path=path, position=25, duration=100, updated=5)
                for i, path in enumerate(original)
            }}), encoding="utf-8")
            stop = root / "stop.lua"
            stop.write_text('require("mp").add_timeout(0.5, function() mp.command("quit") end)', encoding="utf-8")
            subprocess.run([shutil.which("mpv.exe"), "--no-config", "--no-load-scripts",
                            "--idle=yes", "--vo=null", "--ao=null", "--no-terminal",
                            "--script-opts=resume_last-autoload=no,resume_last-state_file=resume.json,"
                            "resume_last-history_file=history.jsonl,resume_last-library_roots=Series",
                            f"--script={script}", f"--script={stop}"], cwd=root, check=True, timeout=15)
            entries = json.loads(state.read_text(encoding="utf-8"))["entries"]
            self.assertCountEqual([root / row["path"] for row in entries.values()],
                                  [Path(original[0]), Path(original[1]), library / "Gamma/S01/01.mkv"])

    def test_clean_profile_has_no_machine_specific_roots(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp)
            self.assertEqual(load_settings(profile, profile)["library_roots"], [])
            shipped = Path(__file__).resolve().parents[2]
            self.assertEqual(load_settings(shipped, profile)["library_roots"], [])
            script = (shipped / "scripts/resume_last.lua").read_text(encoding="utf-8")
            self.assertRegex(script, r'(?m)^\s*library_roots\s*=\s*"",')

    def test_no_keys_missing_file_and_empty_file(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
            "TMDB_BEARER_TOKEN": "", "OMDB_API_KEY": ""
        }):
            root = Path(tmp)
            settings = load_settings(root, root)
            token_file = Path(settings["intro_token_file"])
            self.assertTrue(token_file.is_relative_to(root.resolve()))
            meta = MetadataService(settings)
            for phase in ("missing", "blank"):
                with self.subTest(phase=phase):
                    if phase == "blank":
                        token_file.parent.mkdir(parents=True, exist_ok=True)
                        token_file.write_text("TMDB_BEARER_TOKEN=\nOMDB_API_KEY=\n", encoding="ascii")
                    self.assertFalse(meta._token())
                    self.assertFalse(meta._omdb_key())
                    self.assertFalse(meta.prefetch([{"folder": "Synthetic"}]))
                    with self.assertRaises(ProviderError):
                        meta.search_titles("Synthetic")
                    self.assertFalse(meta.is_fetching())

    @unittest.skipUnless(os.name == "nt", "PowerShell installer requires Windows")
    def test_offline_install_and_upgrade(self):
        from windows_release import exercise
        with tempfile.TemporaryDirectory(prefix="better-mpv-setup-") as directory:
            exercise(Path(directory), full=False)
