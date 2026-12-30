"""Exercise the PowerShell runtime swap with a tiny synthetic interpreter.

No dependency installation, external process termination, real mpv profile,
existing Python runtime or network access is involved.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

from windows_release import stage_files


SYNTHETIC_PYTHON = r"""
using System;
using System.IO;
using System.Reflection;
using System.Text;
public class SyntheticPython {
    public static int Main(string[] args) {
        string directory = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
        if (Path.GetFileName(directory).Equals("Scripts", StringComparison.OrdinalIgnoreCase)) {
            // Pretend the disposable venv's pip/import checks succeed and
            // answer only the setup program's interpreter discovery queries.
            foreach (string arg in args) {
                if (arg.Contains("sys.base_prefix")) {
                    string prefix = Environment.GetEnvironmentVariable("SYNTHETIC_BASE_PREFIX") ?? "";
                    if (arg.Contains("base64.b64encode")) Console.WriteLine(Convert.ToBase64String(Encoding.UTF8.GetBytes(prefix)));
                    else Console.WriteLine(prefix);
                }
                if (arg.Contains("sys.version_info")) Console.WriteLine("3.13.14");
            }
            return 0;
        }
        if (Environment.GetEnvironmentVariable("SYNTHETIC_FAIL_RUNTIME") == "1") return 7;
        if (Array.IndexOf(args, "-I") < 0) return 8;
        string site = Path.Combine(directory, "Lib", "site-packages");
        if (!File.Exists(Path.Combine(site, "better-mpv-venv.pth"))) return 9;
        if (File.Exists(Path.Combine(site, "unrelated.py"))) return 10;
        return 0;
    }
}
"""


@unittest.skipUnless(os.name == "nt", "PowerShell runtime installer requires Windows")
class RuntimeInstallTests(unittest.TestCase):
    def assert_launcher_runtime(self, launcher, expected):
        # Windows runners may expose TEMP via an 8.3 alias while PowerShell
        # emits the canonical long path. Verify the absolute, exact existing
        # executable and reject ambiguous launcher definitions.
        paths = [Path(line.removeprefix("python_exe=")) for line in launcher.splitlines()
                 if line.startswith("python_exe=")]
        self.assertEqual(len(paths), 1)
        actual = paths[0]
        self.assertTrue(actual.is_absolute())
        self.assertTrue(actual.is_file())
        self.assertTrue(actual.samefile(expected))
        self.assertEqual(actual.resolve(strict=True), expected.resolve(strict=True))

    def test_launcher_runtime_checks_identity_and_rejects_ambiguous_targets(self):
        with tempfile.TemporaryDirectory(prefix="better-mpv-launcher-") as temp:
            root = Path(temp)
            runtime = root / "runtime"
            runtime.mkdir()
            expected = runtime / "pythonw.exe"
            expected.write_bytes(b"synthetic launcher")
            other = root / "pythonw.exe"
            other.write_bytes(expected.read_bytes())
            alias = runtime / ".." / runtime.name / expected.name
            self.assert_launcher_runtime(f"python_exe={alias}", expected)
            with self.assertRaises(AssertionError):
                self.assert_launcher_runtime(f"python_exe={other}", expected)
            with self.assertRaises(AssertionError):
                self.assert_launcher_runtime(f"python_exe={expected}\npython_exe={other}", expected)

    def test_validate_replacement_before_moving_the_previous_runtime(self):
        with tempfile.TemporaryDirectory(prefix="better-mpv-runtime-") as temp:
            root = Path(temp)
            source = root / "Source"
            source.mkdir()
            stage_files(source)
            target = root / "Profile"
            fake = root / "synthetic-python.exe"
            base = root / "Базовый Python"
            scripts = source / ".venv/Scripts"
            scripts.mkdir(parents=True)
            (base / "Lib/site-packages").mkdir(parents=True)
            (base / "Lib/sub/__pycache__").mkdir(parents=True)
            (base / "Lib/os.py").write_bytes(b"# synthetic standard library")
            (base / "Lib/sub/module.py").write_bytes(b"# synthetic nested module")
            (base / "Lib/sub/__pycache__/module.pyc").write_bytes(b"synthetic bytecode")
            (base / "Lib/site-packages/unrelated.py").write_bytes(b"# not a pinned dependency")
            (base / "python313.dll").write_bytes(b"synthetic version dll")

            env = dict(os.environ, SYNTHETIC_PYTHON_EXE=str(fake), SYNTHETIC_SOURCE=SYNTHETIC_PYTHON,
                       SYNTHETIC_BASE_PREFIX=str(base), SYNTHETIC_FAIL_RUNTIME="1")
            for key in ("TMDB_BEARER_TOKEN", "OMDB_API_KEY", "PYTHONHOME", "PYTHONPATH"):
                env.pop(key, None)
            subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                            "$ErrorActionPreference='Stop'; Add-Type -OutputType ConsoleApplication "
                            "-OutputAssembly $env:SYNTHETIC_PYTHON_EXE -TypeDefinition $env:SYNTHETIC_SOURCE"],
                           env=env, check=True, timeout=60, stdout=subprocess.DEVNULL)
            for folder in (scripts, base):
                for name in ("python.exe", "pythonw.exe"):
                    shutil.copyfile(fake, folder / name)

            runtime = source / "python-runtime"
            runtime.mkdir()
            previous = runtime / "previous.txt"
            previous.write_bytes(b"old working runtime")

            def install(*, fail, expected_error=None):
                env["SYNTHETIC_FAIL_RUNTIME"] = "1" if fail else "0"
                result = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                                         source / "install.ps1", "-ConfigDir", target, "-SkipShortcut"],
                                        env=env, cwd=source, capture_output=True, timeout=90)
                if fail or expected_error:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(expected_error or b"Portable Python failed to load Qt Quick or SQLite", result.stderr)
                else:
                    self.assertEqual(result.returncode, 0, (result.stdout, result.stderr))
                return result

            install(fail=True)
            # A failed candidate is preserved for diagnosis, but nothing at
            # the previous launch path or the destination profile was changed.
            self.assertEqual(previous.read_bytes(), b"old working runtime")
            self.assertFalse(target.exists())
            self.assertFalse(list(source.glob("python-runtime.old-*")))
            failed = list(source.glob("python-runtime.new-*"))
            self.assertEqual(len(failed), 1)
            self.assertFalse((failed[0] / "Lib/site-packages/unrelated.py").exists())
            self.assertFalse((failed[0] / "Lib/sub/__pycache__").exists())

            install(fail=False)
            installed = (target / "gui/installed-files.txt").read_text(encoding="utf-8").splitlines()
            self.assertIn("gui/main.py", installed)
            self.assertNotIn("intro_skip/.env", installed)
            old = list(source.glob("python-runtime.old-*"))
            self.assertEqual(len(old), 1)
            self.assertEqual((old[0] / "previous.txt").read_bytes(), b"old working runtime")
            self.assertEqual((runtime / ".runtime-layout").read_text(encoding="ascii").strip(), "2:3.13.14")
            self.assertEqual((runtime / ".runtime-source").read_text(encoding="utf-8-sig").strip(), str(base))
            self.assertEqual((runtime / "Lib/sub/module.py").read_bytes(), b"# synthetic nested module")
            self.assertFalse((runtime / "Lib/sub/__pycache__").exists())
            self.assertEqual([p.name for p in (runtime / "Lib/site-packages").iterdir()], ["better-mpv-venv.pth"])
            launcher = (target / "script-opts/open_gui.conf").read_text(encoding="utf-8-sig")
            self.assert_launcher_runtime(launcher, runtime / "pythonw.exe")
            self.assertTrue((target / "gui/main.py").exists())

            marker = runtime / "reused.txt"
            marker.write_bytes(b"keep current runtime")
            install(fail=False)
            self.assertEqual(marker.read_bytes(), b"keep current runtime")
            self.assertEqual(list(source.glob("python-runtime.old-*")), old)
            # Even when reuse validation reports an error, a failing replacement
            # cannot move or overwrite the existing runtime or the profile.
            before = {p.relative_to(target): p.read_bytes() for p in target.rglob("*") if p.is_file()}
            install(fail=True)
            self.assertEqual(marker.read_bytes(), b"keep current runtime")
            self.assertEqual(list(source.glob("python-runtime.old-*")), old)
            self.assertEqual({p.relative_to(target): p.read_bytes() for p in target.rglob("*") if p.is_file()}, before)
            # Discovery failure must be explicit, not replace the existing
            # portable launcher with a different executable.
            candidates = list(source.glob("python-runtime.new-*"))
            for missing_base in ("", str(root / "missing base")):
                env["SYNTHETIC_BASE_PREFIX"] = missing_base
                install(fail=False, expected_error=b"Existing portable runtime kept; profile not updated")
                self.assertEqual(marker.read_bytes(), b"keep current runtime")
                self.assertEqual(list(source.glob("python-runtime.old-*")), old)
                self.assertEqual(list(source.glob("python-runtime.new-*")), candidates)
                self.assertEqual({p.relative_to(target): p.read_bytes() for p in target.rglob("*") if p.is_file()}, before)

            # A genuinely new source directory without a portable runtime can
            # retain the old validated-venv fallback when discovery is unavailable.
            fresh = root / "Fresh Source"
            fresh.mkdir()
            stage_files(fresh)
            fresh_scripts = fresh / ".venv/Scripts"
            fresh_scripts.mkdir(parents=True)
            for name in ("python.exe", "pythonw.exe"):
                shutil.copyfile(fake, fresh_scripts / name)
            fresh_target = root / "Fresh Profile"
            result = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                                     fresh / "install.ps1", "-ConfigDir", fresh_target, "-SkipShortcut"],
                                    env=env, cwd=fresh, capture_output=True, timeout=90)
            self.assertEqual(result.returncode, 0, (result.stdout, result.stderr))
            self.assertIn(b"using the validated venv launcher", result.stdout)
            text = (fresh_target / "script-opts/open_gui.conf").read_text(encoding="utf-8-sig")
            self.assert_launcher_runtime(text, fresh_scripts / "pythonw.exe")
            self.assertFalse((fresh / "python-runtime").exists())
