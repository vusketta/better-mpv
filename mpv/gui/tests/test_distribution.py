"""Check release inputs and gating without requiring Git or real user files."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))
import build_release as release


class DistributionTests(unittest.TestCase):
    def test_version_is_read_without_executing_application_code(self):
        source = 'raise RuntimeError("no imports")\nAPP_VERSION = "2.3.4-rc.2"'
        version = release.app_version(source)
        self.assertEqual(release.archive_name(version, "a" * 40), "BetterMPV-v2.3.4-rc.2-aaaaaaaaaaaa-windows.zip")
        for invalid in ("", 'APP_VERSION = "../bad"', 'APP_VERSION = "1.0"'):
            with self.assertRaises(ValueError):
                release.app_version(invalid)

    def test_only_reviewed_assets_are_shipped(self):
        files = release.manifest()
        for name in ("setup.bat", "install.ps1", "tools/distribution.txt", "mpv/gui/main.py", "mpv/gui/qml/Main.qml",
                     "mpv/gui/qml/media/LICENSE", "mpv/gui/requirements.txt",
                     "mpv/gui/qml/media/tmdb-blue-short.svg",
                     "mpv/gui/progress_view.py", "mpv/gui/picture.py", "mpv/gui/qml/PicturePicker.qml",
                     "mpv/gui/qml/PicksPage.qml", "mpv/gui/qml/RatingDialog.qml",
                     "mpv/gui/picks.py", "mpv/gui/qml/PickCard.qml", "mpv/gui/qml/PickFilters.qml"):
            self.assertIn(name, files)
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            source = folder / "source.zip"
            with ZipFile(source, "w") as archive:
                archive.writestr("main.py", "pass")
                archive.writestr("mpv.local", "synthetic")
                archive.writestr(".env", "synthetic")
                archive.writestr("private.sqlite3", "synthetic")
            first = folder / "one.zip"
            second = folder / "two.zip"
            for target in (first, second):
                release.package(source, target, {"main.py": ""})
            self.assertEqual(first.read_bytes(), second.read_bytes())
            with ZipFile(first) as built:
                self.assertEqual(built.namelist(), ["main.py"])
            with self.assertRaises(ValueError):
                release.package(source, folder / "bad.zip", {"main.py": "0" * 64})

    def test_runtime_modules_are_in_release_manifest(self):
        files = release.manifest()
        gui = release.ROOT / "mpv/gui"
        for pattern in ("*.py", "qml/*.qml", "qml/*.js"):
            for path in gui.glob(pattern):
                self.assertIn(path.relative_to(release.ROOT).as_posix(), files)

    def test_manifest_rejects_windows_aliases_traversal_and_unreviewed_state(self):
        invalid = ("../main.py", "/main.py", "mpv//gui/main.py", "mpv/gui/../main.py",
                   "mpv/gui/name.py.", "mpv/gui/NUL.txt", "mpv/gui/AuX.py", "mpv/gui/COM1.py",
                   "mpv/gui/main.py:secret", "mpv/gui/with space.txt", "mpv/gui/.env",
                   "mpv/gui/TESTS/file.py", "mpv/gui/private.sqlite3", "mpv/gui/local.json",
                   "mpv/mpv.conf", "mpv/gui/a.py not-a-checksum", "mpv/gui/Main.py\nmpv/gui/main.py")
        with tempfile.TemporaryDirectory() as temp:
            manifest = Path(temp) / "manifest.txt"
            with patch.object(release, "MANIFEST", manifest):
                for name in invalid:
                    with self.subTest(path=name):
                        manifest.write_text(name + "\n", encoding="utf-8")
                        with self.assertRaises(ValueError):
                            release.manifest()

    def test_packaged_startup_uses_explicit_check_interpreter(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            archive = folder / "release.zip"
            python = folder / "shared env" / "Scripts" / "python.exe"
            with ZipFile(archive, "w") as built:
                built.writestr("mpv/gui/main.py", "pass")
            with patch.dict(os.environ, {"BETTER_MPV_CHECK_PYTHON": str(python),
                                         "PYTHONPATH": "outside", "TMDB_BEARER_TOKEN": "synthetic",
                                         "OMDB_API_KEY": "synthetic"}), \
                    patch.object(release.subprocess, "run") as run:
                release.verify_startup(archive)
            self.assertEqual(run.call_args.args[0][0], python.resolve())
            self.assertEqual(run.call_args.kwargs["cwd"].name, "gui")
            env = run.call_args.kwargs["env"]
            self.assertNotIn("PYTHONPATH", env)
            self.assertEqual(env["TMDB_BEARER_TOKEN"], "")
            self.assertEqual(env["OMDB_API_KEY"], "")

    def test_failed_checks_stop_packaging(self):
        failure = subprocess.CalledProcessError(1, ["check.bat", "--ci"])
        with patch.object(release, "git", return_value="abc123"), \
                patch.object(release, "require_clean"), \
                patch.object(release.subprocess, "run", side_effect=failure) as run, \
                patch.object(release, "package") as archive:
            with self.assertRaises(subprocess.CalledProcessError):
                release.build()
            self.assertIn("check.bat", run.call_args.args[0])
            self.assertTrue(run.call_args.kwargs["check"])
            archive.assert_not_called()
