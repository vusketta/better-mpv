"""Offline release regressions with no access to the desktop or real mpv profile."""
from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch

from config import load_settings
from tmdb import MetadataService, ProviderError


class InstallTests(unittest.TestCase):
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
