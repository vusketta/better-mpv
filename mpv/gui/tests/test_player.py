import json
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from player import IpcError, MpvIpc, PipeBusyError, PlayerError, PlayerManager, default_state


class PlayerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.player = PlayerManager({"control_dir": tmp.name, "comfort": {"night_filter_label": "test"}})
        self.ipc = MpvIpc("isolated")
        self.ipc._file = Mock()
        self.addCleanup(self.ipc.close)
        self.addCleanup(self.player.shutdown)

    def test_fragmented_reverse_replies_and_unsolicited_events(self):
        def write(payload):
            requests = [json.loads(line) for line in bytes(payload).splitlines()]
            self.assertEqual(len(requests), 3)
            data = b'{"event":"tick"}\n{"request_id":[]}\ninvalid\n'
            for i, request in reversed(list(enumerate(requests))):
                reply = dict(request_id=request["request_id"], data=i, error="success" if i != 1 else "error")
                data += json.dumps(reply).encode() + b"\n"
            tail = b""
            for offset in range(0, len(data), 7):
                tail = self.ipc._consume(tail, data[offset:offset+7])
            self.assertFalse(tail)
            return len(payload)

        self.ipc._file.write.side_effect = write
        self.assertEqual(self.ipc.get_properties(("a", "b", "c")), {"a": 0, "b": None, "c": 2})
        self.assertFalse(self.ipc._pending)

    def test_timeout_removes_entire_batch(self):
        self.ipc._file.write.side_effect = len
        with self.assertRaises(IpcError):
            self.ipc.get_properties(("path", "duration"), timeout=0.01)
        self.assertFalse(self.ipc._pending)
        self.ipc._consume(b"", b'{"request_id":1,"data":"late"}\n')
        self.assertFalse(self.ipc.closed.is_set())

    def test_close_releases_pending_readers(self):
        def write(payload):
            self.ipc.close()
            return len(payload)
        self.ipc._file.write.side_effect = write
        with self.assertRaises(IpcError):
            self.ipc.get_properties(("path", "duration"))
        self.assertFalse(self.ipc._pending)

    def test_player_snapshot(self):
        values = {"path": "clip.mkv", "time-pos": 0.125, "volume": 0, "playlist-pos": 0,
                  "user-data/better_mpv/sleep_remaining": "nan", "vf": [{"label": "censor_blur"}],
                  "af": [{"label": "test"}], "track-list": [{"type": "video"}, {"type": "sub", "id": 2}]}
        self.ipc.get_properties = Mock(return_value=values)
        state = self.player._query_state(self.ipc)
        self.assertTrue(state["vf_active"] and state["af_night"])
        self.assertFalse(state["watch_time"])
        self.assertEqual(state["sleep_remaining"], 0)
        self.assertEqual(state["playlist_pos"], 0)
        self.assertEqual(state["volume"], 0)
        self.assertEqual(len(state["tracks"]), 1)

    def test_idle_monitor_refreshes_each_second_and_resumes_on_start_file(self):
        ticks = []
        polls = []

        def properties(names, timeout):
            polls.append(len(ticks))
            return {"path": "clip.mkv"} if len(ticks) >= 5 else {"idle-active": True}

        def wait(interval):
            self.assertEqual(interval, 0.25)
            ticks.append(interval)
            if len(ticks) == 5:
                self.ipc._consume(b"", b'{"event":"start-file"}\n')
            if len(ticks) == 8:
                self.player._closed.set()

        self.ipc.get_properties = properties
        with patch.object(self.player._closed, "wait", side_effect=wait):
            self.player._monitor_loop(self.ipc, self.player._generation)
        self.assertEqual(polls, [0, 4, 5, 6, 7])
        self.assertEqual(self.player.state()["path"], "clip.mkv")

    def test_stale_monitor_cannot_overwrite_command(self):
        def poll(ipc):
            self.player._store_state(dict(default_state(), position=45))
            self.player._closed.set()
            return dict(default_state(), position=12)
        self.player._query_state = poll
        self.player._monitor_loop(self.ipc, self.player._generation)
        self.assertEqual(self.player.state()["position"], 45)

    def test_shader_compile_pauses_monitor_and_ignores_in_flight_query_timeout(self):
        self.player._ipc = self.ipc
        self.player._store_state(dict(default_state(), connected=True, position=12))
        waited = 0

        def poll(ipc):
            if waited == 0:
                # The poll was already in flight when the shader worker began.
                self.player._shader_command.set()
                raise IpcError("query timeout")
            self.player._closed.set()
            return dict(default_state(), connected=True, position=45)

        def wait(interval):
            nonlocal waited
            waited += 1
            if waited == 10:
                self.assertTrue(self.player.state()["connected"])
                self.assertEqual(self.player.state()["position"], 12)
                self.player._shader_command.clear()

        with patch.object(self.player._closed, "wait", side_effect=wait), \
                patch.object(self.player, "_query_state", side_effect=poll) as query:
            self.player._monitor_loop(self.ipc, self.player._generation)
        self.assertEqual(query.call_count, 2)
        self.assertEqual(self.player.state()["position"], 45)
        self.assertFalse(self.ipc.closed.is_set())

    def test_monitor_still_disconnects_closed_ipc_during_shader_compile(self):
        self.player._ipc = self.ipc
        self.player._shader_command.set()
        self.ipc.close()
        with patch.object(self.player, "_query_state") as query:
            self.player._monitor_loop(self.ipc, self.player._generation)
        query.assert_not_called()
        self.assertIsNone(self.player._ipc)
        self.assertFalse(self.player.state()["connected"])

    def test_reconnect_failure_never_attaches_partial_player(self):
        self.player._write_player_json("isolated", 12)
        with patch("player.MpvIpc", return_value=self.ipc), patch.object(self.ipc, "connect"), \
                patch.object(self.player, "_query_state", side_effect=IpcError("gone")):
            self.assertFalse(self.player.try_reconnect())
        self.assertIsNone(self.player._ipc)
        self.assertTrue(self.ipc.closed.is_set())

    def test_shutdown_keeps_reconnect_info(self):
        self.player._write_player_json("isolated", 12)
        self.player._ipc = self.ipc
        self.player._pipe_path = "isolated"
        self.player.shutdown()
        self.assertEqual(self.player._read_player_json()["pid"], 12)
        self.ipc._file.write.assert_not_called()

    def test_quit_timeout_keeps_reconnected_player(self):
        self.player._ipc = self.ipc
        self.player._pipe_path = "isolated"
        self.player._write_player_json("isolated", 12)
        self.player._store_state(dict(default_state(), running=True, connected=True))
        self.ipc.command = Mock(side_effect=IpcError("timeout"))
        with patch.object(self.ipc.closed, "wait", return_value=False), self.assertRaises(PlayerError):
            self.player.quit()
        self.assertTrue(self.player.state()["connected"])
        self.assertEqual(self.player._read_player_json()["pid"], 12)
        self.assertFalse(self.player._expected_exit)

    def test_embedded_disconnect_keeps_owned_process_until_shutdown(self):
        self.player.video_handle = 42
        self.player._ipc = self.ipc
        process = self.player._process = Mock()
        process.poll.return_value = None
        with self.player._lock:
            self.player._disconnect_locked(self.ipc)
        self.assertIs(self.player._process, process)
        with patch.object(self.player, "_read_player_json") as saved:
            self.assertFalse(self.player.try_reconnect())
            saved.assert_not_called()
        self.player.shutdown()
        process.terminate.assert_called_once_with()
        process.wait.assert_called_once()
        self.assertIsNone(self.player._process)

    def test_standalone_disconnect_leaves_player_running(self):
        self.player._ipc = self.ipc
        process = self.player._process = Mock()
        process.poll.return_value = None
        with self.player._lock:
            self.player._disconnect_locked(self.ipc)
        self.player.shutdown()
        process.terminate.assert_not_called()

    def _disconnect_owned_standalone(self):
        self.player._ipc = self.ipc
        self.player._pipe_path = "private-pipe"
        self.player._mpv_pid = 321
        process = self.player._process = Mock(pid=321)
        process.poll.return_value = None
        self.player._write_player_json("private-pipe", 321)
        with self.player._lock:
            self.player._disconnect_locked(self.ipc)
        return process

    def test_lost_owned_pipe_reconnect_preserves_process_and_does_not_spawn(self):
        process = self._disconnect_owned_standalone()
        self.assertIs(self.player._process, process)
        self.assertEqual(self.player._read_player_json()["pipe"], "private-pipe")
        self.assertFalse(self.player.state()["connected"])
        replacement = MpvIpc("private-pipe")
        self.addCleanup(replacement.close)
        state = dict(default_state(), running=True, connected=True, pid=321)
        with patch("player.MpvIpc", return_value=replacement) as factory, \
                patch.object(replacement, "connect"), \
                patch.object(self.player, "_query_state", return_value=state), \
                patch.object(self.player, "_monitor_loop"), patch("player.subprocess.Popen") as popen:
            self.assertTrue(self.player.launch()["connected"])
            factory.assert_called_once_with("private-pipe", name="mpv-reconnect")
            popen.assert_not_called()
        self.assertIs(self.player._process, process)
        self.player.shutdown()
        process.terminate.assert_not_called()
        self.assertEqual(self.player._read_player_json()["pipe"], "private-pipe")

    def test_lost_owned_pipe_offline_does_not_delete_record_or_launch_duplicate(self):
        process = self._disconnect_owned_standalone()
        self.player.external_pipe = "unrelated-external"
        replacement = MpvIpc("private-pipe")
        self.addCleanup(replacement.close)
        with patch("player.MpvIpc", return_value=replacement) as factory, \
                patch.object(replacement, "connect", side_effect=IpcError("transient")), \
                patch("player.subprocess.Popen") as launch:
            self.assertFalse(self.player.try_reconnect())
            with self.assertRaises(PlayerError):
                self.player.launch()
            launch.assert_not_called()
            self.assertEqual([x.args[0] for x in factory.call_args_list], ["private-pipe", "private-pipe"])
        self.assertEqual(self.player._read_player_json()["pid"], 321)
        self.assertIs(self.player._process, process)
        self.player.quit()
        process.terminate.assert_called_once()
        process.wait.assert_called_once_with(timeout=2.0)
        self.assertIsNone(self.player._process)
        self.assertIsNone(self.player._read_player_json())

    def test_lost_owned_child_shutdown_leaves_address_without_terminating(self):
        process = self._disconnect_owned_standalone()
        self.player.shutdown()
        process.terminate.assert_not_called()
        self.assertEqual(self.player._read_player_json()["pipe"], "private-pipe")

    def test_owned_child_that_exited_allows_new_launch(self):
        process = self._disconnect_owned_standalone()
        process.poll.return_value = 0
        self.assertFalse(self.player.try_reconnect())
        self.assertIsNone(self.player._process)
        self.assertIsNone(self.player._read_player_json())

    def test_initial_handshake_failure_retains_owned_child_if_terminate_failed(self):
        process = Mock(pid=777)
        process.poll.return_value = None
        process.wait.side_effect = subprocess.TimeoutExpired("mpv", 2)
        with patch("player.resolve_mpv_exe", return_value="mpv"), \
                patch("player.subprocess.Popen", return_value=process), \
                patch("player.MpvIpc", return_value=self.ipc), \
                patch.object(self.ipc, "connect", side_effect=IpcError("handshake")):
            with self.assertRaises(PlayerError):
                self.player.launch()
        self.assertEqual(self.player._read_player_json()["pid"], 777)
        self.assertIs(self.player._process, process)

    def test_quit_waits_for_normal_exit_after_pipe_closes(self):
        self.player._ipc = self.ipc
        process = self.player._process = Mock()
        process.poll.return_value = None
        self.ipc.command = Mock(side_effect=lambda *a, **kw: self.ipc.close())
        self.player.quit()
        process.wait.assert_called_once_with(timeout=2.5)
        process.terminate.assert_not_called()
        self.assertFalse(self.player.state()["running"])

    def test_file_actions_recheck_live_path_before_dispatch(self):
        self.player._ipc = self.ipc
        self.player._store_state(dict(default_state(), path="one.mkv", running=True, idle=False))
        self.ipc.get_property = Mock(return_value="two.mkv")
        self.ipc.command = Mock()
        self.player._refresh_now = Mock()
        for action in ("seek", "audio", "next_episode", "skip_accept"):
            with self.subTest(action=action), self.assertRaises(PlayerError):
                self.player.command(action, {"id": 1})
        self.ipc.command.assert_not_called()
        self.player.command("volume", {"value": 55})
        self.ipc.command.assert_called_once_with(["set_property", "volume", 55])

    def test_initial_query_timeout_must_not_spawn_second_player(self):
        self.player._write_player_json("isolated", 12)
        with patch("player.MpvIpc", return_value=self.ipc), patch.object(self.ipc, "connect"), \
                patch.object(self.player, "_query_state", side_effect=IpcError("busy")), \
                patch("player.resolve_mpv_exe", return_value="mpv"), patch("player.subprocess.Popen") as launch:
            launch.return_value.pid = 13
            with self.assertRaises(PlayerError):
                self.player.launch()
            launch.assert_not_called()
        self.assertEqual(self.player._read_player_json()["pipe"], "isolated")

    def test_media_title_uses_file_local_option_and_checks_path(self):
        self.player._ipc = self.ipc
        self.player._store_state(dict(default_state(), path="one.mkv", running=True, idle=False))
        self.ipc.get_property = Mock(return_value="one.mkv")
        self.ipc.command = Mock()
        self.assertTrue(self.player.set_media_title("one.mkv", "Игра Престолов · S02E08 · Принц Винтерфелла"))
        self.ipc.command.assert_called_once_with(
            ["set_property", "file-local-options/force-media-title",
             "Игра Престолов · S02E08 · Принц Винтерфелла"], timeout=2.0)
        self.ipc.command.reset_mock()
        self.assertFalse(self.player.set_media_title("two.mkv", "Другое название"))
        self.ipc.command.assert_not_called()
        self.assertFalse(self.player.set_media_title("one.mkv", "   "))
        self.ipc.command.assert_not_called()

    def test_busy_pipe_is_not_treated_as_missing(self):
        self.player._write_player_json("isolated", 12)
        with patch("player.MpvIpc", return_value=self.ipc), \
                patch.object(self.ipc, "connect", side_effect=PipeBusyError("busy")), \
                patch("player.subprocess.Popen") as launch:
            with self.assertRaises(PipeBusyError):
                self.player.launch()
            launch.assert_not_called()
        self.assertEqual(self.player._read_player_json()["pipe"], "isolated")

    def test_close_while_player_lock_busy(self):
        started = threading.Event()
        release = threading.Event()

        def delayed():
            with self.player._lock:
                started.set()
                release.wait(2)

        self.player._ipc = self.ipc
        worker = threading.Thread(target=delayed)
        worker.start()
        try:
            self.assertTrue(started.wait(1))
            self.player.shutdown()
            self.assertTrue(worker.is_alive())
        finally:
            release.set()
            worker.join(timeout=3)
        self.assertTrue(self.ipc.closed.wait(1))
        self.ipc._file.write.assert_not_called()

    def test_play_without_known_duration(self):
        self.player._ipc = self.ipc
        state = dict(default_state(), path="clip.mkv", idle=False, running=True, duration=0)
        self.ipc.command = Mock()
        self.ipc.get_property = lambda key: {"file-format": "test", "seekable": False}.get(key)
        self.player._refresh_now = Mock(return_value=state)
        with patch("player.os.path.isfile", return_value=True):
            self.assertIs(self.player.play("clip.mkv", 45), state)
        self.assertEqual(self.ipc.command.call_count, 2)
        self.ipc.command.assert_called_with(["set_property", "pause", False], timeout=3.0)

    def test_unseekable_known_duration_and_paused_load(self):
        self.player._ipc = self.ipc
        self.ipc.command = Mock()
        self.ipc.get_property = Mock(return_value=False)
        self.player._refresh_now = Mock(return_value=dict(path="clip.mkv", idle=False, duration=100))
        with patch("player.os.path.isfile", return_value=True):
            self.player.play("clip.mkv", 45, autoplay=False)
        self.assertEqual(self.ipc.command.call_count, 2)
        self.ipc.command.assert_called_with(["set_property", "pause", True], timeout=3.0)

    def test_resume_cancelled_if_path_changed_during_seekability_check(self):
        self.player._ipc = self.ipc
        self.ipc.command = Mock()
        self.ipc.get_property = lambda key: {"seekable": True, "path": "other.mkv"}[key]
        self.player._refresh_now = Mock(return_value=dict(path="clip.mkv", idle=False, duration=100))
        with patch("player.os.path.isfile", return_value=True), self.assertRaises(PlayerError):
            self.player.play("clip.mkv", 45)
        self.ipc.command.assert_called_once_with(["loadfile", "clip.mkv", "replace"], timeout=8.0)

    def test_script_options_preserved(self):
        self.player.extra_args = ["--script-opts=a=1", "--script-opts", "b=2", "--quiet"]
        args = self.player._build_args("mpv", "isolated")
        self.assertIn("--script-opts=resume_last-autoload=no,a=1,b=2", args)
        self.assertIn("--quiet", args)

    def test_dispatch(self):
        self.ipc.command = Mock()
        for action, params, expected in [
            ("subtitle", {"id": "no"}, ["set_property", "sid", "no"]),
            ("audio", {"id": 2}, ["set_property", "aid", 2]),
            ("seek_by", {"delta": -10}, ["seek", "-10.000", "relative+exact"]),
            ("skip_accept", {}, ["script-message", "intro-skip-accept"]),
            ("skip_cancel", {}, ["script-message", "intro-skip-cancel"]),
            ("next_episode", {}, ["script-message", "next-episode"]),
            ("blur", {}, ["script-binding", "censor-blur-toggle"]),
            ("night", {}, ["script-binding", "comfort-night-mode"]),
            ("sleep", {}, ["script-binding", "comfort-sleep-timer"]),
        ]:
            self.player._dispatch(self.ipc, action, params)
            self.ipc.command.assert_called_with(expected)


if __name__ == "__main__":
    unittest.main()
