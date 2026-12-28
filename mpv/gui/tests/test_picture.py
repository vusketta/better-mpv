from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import picture
from player import IpcError, PlayerError, PlayerManager, SHADER_COMMAND_TIMEOUT, default_state


class PictureTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.paths = picture.preset_paths(str(self.root))
        self.manager = PlayerManager({"config_dir": str(self.root), "control_dir": str(self.root)})
        self.addCleanup(self.manager.shutdown)
        self.paths["soft"].parent.mkdir(parents=True)
        for key in ("soft", "sharp"):
            self.paths[key].write_text("// test shader")
        self.base = ["custom.glsl", str(self.root / "Anime4K_Restore_CNN_L.glsl")]
        self.properties = {"path": "clip.mkv", "current-vo": "gpu-next",
                           "glsl-shaders": self.base.copy(), "deband": False}
        self.ipc = Mock()
        self.ipc.get_property.side_effect = lambda key, timeout=3.0: self.properties.get(key)
        self.ipc.get_properties.side_effect = lambda keys, timeout=3.0: {key: self.properties.get(key) for key in keys}
        self.ipc.closed.is_set.return_value = False
        def apply(cmd, timeout=5.0):
            self.assertEqual(cmd[0], "set_property")
            self.properties[cmd[1].removeprefix("file-local-options/")] = cmd[2]
        self.ipc.command.side_effect = apply

    def test_shader_selection_preserves_unmanaged_chain_and_order(self):
        self.manager._dispatch(self.ipc, "picture_preset", {"preset": "soft"})
        self.assertEqual(self.properties["glsl-shaders"], self.base + [str(self.paths["soft"])])
        self.assertEqual(self.manager._query_state(self.ipc)["picturePreset"], "soft")
        self.manager._dispatch(self.ipc, "picture_preset", {"preset": "sharp"})
        self.assertEqual(self.properties["glsl-shaders"], self.base + [str(self.paths["sharp"])])
        self.manager._dispatch(self.ipc, "picture_preset", {"preset": "off"})
        self.assertEqual(self.properties["glsl-shaders"], self.base)
        for call in self.ipc.command.call_args_list:
            self.assertEqual(call.args[0][:2], ["set_property", "file-local-options/glsl-shaders"])

    def test_deband_is_independent_and_file_local(self):
        self.manager._dispatch(self.ipc, "picture_deband", {"enabled": True})
        self.assertTrue(self.manager._query_state(self.ipc)["pictureDeband"])
        self.assertEqual(self.properties["glsl-shaders"], self.base)
        self.ipc.command.assert_called_once_with(["set_property", "file-local-options/deband", True])
        self.manager._dispatch(self.ipc, "picture_deband", {"enabled": False})
        self.assertFalse(self.properties["deband"])

    def test_absent_invalid_and_unsupported_rejected(self):
        self.assertEqual(self.manager._query_state(self.ipc)["picturePresets"], ["soft", "sharp"])
        for name in ("upscale", "not-a-preset"):
            with self.assertRaises(PlayerError):
                self.manager._dispatch(self.ipc, "picture_preset", {"preset": name})
        self.properties["glsl-shaders"] = "not-a-list"
        with self.assertRaises(PlayerError):
            self.manager._dispatch(self.ipc, "picture_preset", {"preset": "soft"})
        self.properties["current-vo"] = "null"
        self.assertFalse(self.manager._query_state(self.ipc)["pictureSupported"])
        with self.assertRaises(PlayerError):
            self.manager._dispatch(self.ipc, "picture_deband", {"enabled": True})
        self.ipc.command.assert_not_called()

    def test_cross_file_commands_rejected(self):
        self.manager._state = dict(default_state(), path="clip.mkv")
        self.properties["path"] = "new.mkv"
        with patch.object(self.manager, "_require_ipc", return_value=self.ipc):
            for action, args in (("picture_deband", {"enabled": True}),
                                 ("picture_preset", {"preset": "soft"})):
                with self.assertRaises(PlayerError):
                    self.manager.command(action, args, expected_path="clip.mkv")
        self.ipc.command.assert_not_called()

    def test_slow_shader_worker_uses_one_bounded_timeout_and_confirms_chain(self):
        self.manager._ipc = self.ipc
        self.manager._store_state(dict(default_state(), path="clip.mkv"))
        now = [100.0]
        apply = self.ipc.command.side_effect

        def cold_compile(cmd, timeout=5.0):
            self.assertTrue(self.manager._shader_command.is_set())
            self.assertGreater(timeout, 16)
            apply(cmd, timeout=timeout)
            now[0] += 16  # measured cold D3D11 compile, without a real sleep

        self.ipc.command.side_effect = cold_compile
        with patch("player.time.monotonic", side_effect=lambda: now[0]), patch("player.time.sleep"):
            result = self.manager.command("picture_preset", {"preset": "soft"}, expected_path="clip.mkv")
        self.assertEqual(result["picturePreset"], "soft")
        self.assertEqual(self.manager.state()["picturePreset"], "soft")
        self.assertEqual(self.properties["glsl-shaders"], self.base + [str(self.paths["soft"])])
        self.assertFalse(self.manager._shader_command.is_set())
        self.assertEqual(self.ipc.get_properties.call_args.kwargs["timeout"], SHADER_COMMAND_TIMEOUT - 16)
        self.assertEqual(self.ipc.get_property.call_args.kwargs["timeout"], SHADER_COMMAND_TIMEOUT - 16)

        # Unrelated picture controls keep their normal IPC timeouts.
        self.ipc.command.side_effect = apply
        self.manager.command("picture_deband", {"enabled": True}, expected_path="clip.mkv")
        self.ipc.command.assert_called_with(["set_property", "file-local-options/deband", True])
        self.assertEqual(self.ipc.get_properties.call_args.kwargs["timeout"], 3.0)

    def test_shader_worker_errors_propagate_and_monitor_resumes(self):
        self.manager._ipc = self.ipc
        self.manager._store_state(dict(default_state(), path="clip.mkv"))
        self.ipc.command.side_effect = IpcError("shader rejected")
        with self.assertRaisesRegex(PlayerError, "shader rejected"):
            self.manager.command("picture_preset", {"preset": "soft"}, expected_path="clip.mkv")
        self.assertFalse(self.manager._shader_command.is_set())
        self.assertEqual(self.properties["glsl-shaders"], self.base)

        # An acknowledgement alone does not confirm the requested chain.
        self.ipc.command.side_effect = None
        with self.assertRaises(PlayerError):
            self.manager.command("picture_preset", {"preset": "soft"}, expected_path="clip.mkv")
        self.assertFalse(self.manager._shader_command.is_set())

    def test_shader_budget_expiry_is_not_reported_as_success(self):
        self.manager._ipc = self.ipc
        now = [0.0]
        def expire(cmd, timeout=5.0):
            now[0] += SHADER_COMMAND_TIMEOUT + 1
        self.ipc.command.side_effect = expire
        with patch("player.time.monotonic", side_effect=lambda: now[0]), self.assertRaises(PlayerError):
            self.manager.command("picture_preset", {"preset": "soft"}, expected_path="clip.mkv")
        self.assertFalse(self.manager._shader_command.is_set())
        self.ipc.get_properties.assert_not_called()
