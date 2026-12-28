"""Check release inputs and gating without requiring Git or real user files."""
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
        for name in ("setup.bat", "install.ps1", "mpv/gui/main.py", "mpv/gui/qml/Main.qml",
                     "mpv/gui/qml/media/LICENSE", "mpv/gui/requirements.txt",
                     "mpv/gui/qml/media/tmdb-blue-short.svg",
                     "mpv/gui/progress_view.py", "mpv/gui/picture.py", "mpv/gui/qml/PicturePicker.qml",
                     "mpv/gui/qml/PicksPage.qml", "mpv/gui/qml/RatingDialog.qml",
                     "mpv/gui/picks.py", "mpv/gui/qml/PickCard.qml"):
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
