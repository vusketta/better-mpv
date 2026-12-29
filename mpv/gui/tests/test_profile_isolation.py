"""Explicit profile state has its own single-instance lock and no default mpv IPC."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid

GUI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(GUI))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")
import main


class ProfileIsolationTests(unittest.TestCase):
    def test_default_and_alternate_profiles(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config, state = root / "config", root / "state"
            alternate = root / "other"
            for path in (config, state, alternate):
                path.mkdir()
            with patch.object(main, "default_config_dir", return_value=config), \
                 patch.object(main, "default_state_dir", return_value=state):
                normal = main.profile_launch_context(main.parse_args([]))
                self.assertNotEqual(normal[0], main.SERVER_NAME)
                self.assertEqual(normal[1:], (main.EXTERNAL_IPC_PIPE, True))
                self.assertEqual(main.profile_launch_context(main.parse_args([
                    "--config-dir", str(config), "--state-dir", str(root / "state" / ".." / "state")
                ])), normal)
                name, external, legacy_alias = main.profile_launch_context(main.parse_args([
                    "--config-dir", str(config), "--state-dir", str(alternate)
                ]))
                self.assertNotEqual(name, main.SERVER_NAME)
                self.assertIsNone(external)
                self.assertFalse(legacy_alias)
                again = main.profile_launch_context(main.parse_args([
                    "--config-dir", str(root / "another-config"),
                    "--state-dir", str(root / "state" / ".." / "other"),
                ]))
                self.assertEqual(again, (name, None, False))
                self.assertEqual(main.profile_launch_context(main.parse_args([
                    "--config-dir", str(root / "another-config"),
                ])), (normal[0], None, True))
                self.assertEqual(main.profile_launch_context(main.parse_args([
                    "--state-dir", str(alternate), "--external-pipe", "explicit-test-pipe",
                ])), (name, "explicit-test-pipe", False))
                with patch.object(main, "default_state_dir", return_value=alternate):
                    shifted = main.profile_launch_context(main.parse_args([
                        "--config-dir", str(config), "--state-dir", str(alternate),
                    ]))
                    self.assertEqual(shifted, (name, main.EXTERNAL_IPC_PIPE, True))

    @unittest.skipUnless(os.name == "nt", "Windows native single-instance integration")
    def test_two_explicit_states_open_independent_centers(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            name = "better-mpv-profile-test-" + uuid.uuid4().hex
            children = []
            env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software",
                       TMDB_BEARER_TOKEN="", OMDB_API_KEY="")
            try:
                for number in (1, 2):
                    children.append(subprocess.Popen(
                        [sys.executable, "-B", str(Path(__file__).resolve()), "--profile-child",
                         str(root), name, str(number)],
                        cwd=GUI, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    ))
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    if all((root / f"ready-{number}").is_file() for number in (1, 2)):
                        break
                    if any(child.poll() is not None for child in children):
                        self.fail("An alternate profile exited before opening its own center")
                    time.sleep(.05)
                else:
                    self.fail("Timed out waiting for two independent profile windows")
                self.assertTrue(all(child.poll() is None for child in children))
                (root / "close").touch()
                for child in children:
                    self.assertEqual(child.wait(timeout=15), 0)
            finally:
                for child in children:
                    if child.poll() is None:
                        child.kill()
                        child.wait()


    @unittest.skipUnless(os.name == "nt", "Windows native single-instance integration")
    def test_same_state_with_different_defaults_activates_existing_and_legacy_alias(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            name = "better-mpv-profile-alias-test-" + uuid.uuid4().hex
            children = []
            env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software",
                       TMDB_BEARER_TOKEN="", OMDB_API_KEY="")

            def launch(number, mode):
                child = subprocess.Popen(
                    [sys.executable, "-B", str(Path(__file__).resolve()), "--profile-child",
                     str(root), name, str(number), mode],
                    cwd=GUI, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                children.append(child)
                return child

            try:
                first = launch(1, "default")
                end = time.monotonic() + 30
                while not (root / "ready-1").is_file() and time.monotonic() < end:
                    if first.poll() is not None:
                        self.fail("Default profile exited before opening")
                    time.sleep(.05)
                self.assertTrue((root / "ready-1").is_file())
                # The old unscoped F9/desktop launcher can still activate it.
                self.assertTrue(main.activate_existing(name))
                second = launch(2, "same-state")
                self.assertEqual(second.wait(timeout=15), 0)
                self.assertFalse((root / "ready-2").exists())
                self.assertIsNone(first.poll())
                (root / "close").touch()
                self.assertEqual(first.wait(timeout=15), 0)
            finally:
                for child in children:
                    if child.poll() is None:
                        child.kill()
                        child.wait()


def _profile_child(root, name, number, mode="custom"):
    main.SERVER_NAME = name
    main.default_state_dir = lambda: root / ("profile-1" if mode == "default" else "default-state")
    main.default_config_dir = lambda: root / "default-config"
    original = main.ControlBridge.initialize
    state = root / ("profile-1" if mode == "same-state" else f"profile-{number}")

    def offline_initialize(bridge):
        assert bridge.player_manager.external_pipe is None
        bridge.player_manager.try_reconnect = lambda: False
        bridge.tmdb._token = lambda: ""
        bridge.tmdb._omdb_key = lambda: ""
        original(bridge)
        (root / f"ready-{number}").touch()

        def watch():
            if (root / "close").exists():
                main.QGuiApplication.quit()
            else:
                main.QTimer.singleShot(50, watch)

        main.QTimer.singleShot(50, watch)
        main.QTimer.singleShot(35000, main.QGuiApplication.quit)

    main.ControlBridge.initialize = offline_initialize
    return main.main(["--config-dir", str(state), "--state-dir", str(state)])


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--profile-child":
        sys.exit(_profile_child(Path(sys.argv[2]), sys.argv[3], sys.argv[4], *sys.argv[5:]))
    unittest.main()
