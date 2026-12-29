"""Headless native-mpv regression tests for the shipped comfort and intro scripts."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
import wave

from player import MpvIpc


MPV_ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(os.name == "nt", "Windows named-pipe test")
class LuaScriptTests(unittest.TestCase):
    def setUp(self):
        exe = os.environ.get("BETTER_MPV_MPV_EXE") or shutil.which("mpv.exe")
        if not exe or not Path(exe).is_file():
            self.skipTest("mpv.exe unavailable")
        self.exe = str(exe)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.pipe = r"\\.\pipe\better-mpv-lua-test-" + uuid.uuid4().hex

    def start(self, script, options, path=None, pause=False):
        self.log = self.root / "mpv.log"
        args = [
            self.exe, "--no-config", "--no-load-scripts", "--idle=yes",
            "--no-resume-playback", "--no-save-position-on-quit", "--vo=null",
            "--ao=null", "--force-window=no", "--hwdec=no", "--no-osc",
            "--input-ipc-server=" + self.pipe, "--log-file=" + str(self.log),
            "--script=" + str(MPV_ROOT / "scripts" / (script + ".lua")),
            "--pause=" + ("yes" if pause else "no"),
        ]
        for key, value in options.items():
            args.append("--script-opt=" + script + "-" + key + "=" + str(value))
        if path:
            args.append(str(path))
        self.process = subprocess.Popen(
            args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        self.addCleanup(self.stop)
        self.ipc = MpvIpc(self.pipe)
        self.ipc.connect(timeout=5)
        if path:
            self.wait(lambda: self.get("duration") and self.get("path") == str(path),
                      "synthetic file loaded")

    def stop(self):
        try:
            if self.process.poll() is None:
                if hasattr(self, "ipc"):
                    try:
                        self.ipc.command(["quit"], timeout=1)
                    except Exception:
                        pass  # mpv may close the pipe before acknowledging quit.
                try:
                    self.process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.process.terminate()
                    try:
                        self.process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        self.process.kill()
                        self.process.wait(timeout=5)
        finally:
            if hasattr(self, "ipc"):
                self.ipc.close()

    def get(self, name):
        return self.ipc.get_property(name)

    def wait(self, predicate, label, timeout=5):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(.025)
        self.fail(label)

    def key(self, key):
        self.ipc.command(["keypress", key])

    def set_position(self, value):
        self.ipc.command(["seek", value, "absolute+exact"])
        self.wait(lambda: abs((self.get("time-pos") or 0) - value) < .3, "seek confirmed")

    def video(self):
        folder = self.root / "Sample Show"
        folder.mkdir(exist_ok=True)
        path = folder / "S01E01.y4m"
        path.write_bytes(b"YUV4MPEG2 W32 H32 F10:1 Ip A1:1 C420jpeg\n" +
                         (b"FRAME\n" + bytes([32]) * 1024 + bytes([128]) * 512) * 200)
        return path

    def sleep_active(self):
        return self.get("user-data/better_mpv/sleep_active")

    def sleep_remaining(self):
        return self.get("user-data/better_mpv/sleep_remaining") or 0

    def test_sleep_timer_advances_selected_preset_after_wait(self):
        self.start("comfort", {"sleep_presets": "0.2;0.4", "sleep_fade_seconds": 0})
        self.wait(lambda: self.sleep_active() is False, "sleep timer initialized")
        self.key("F7")
        self.wait(lambda: self.sleep_active() and self.sleep_remaining() >= 11, "first preset")
        # Cycle the selected preset, not the current rounded time remaining.
        # Old behavior rearmed the first preset after waiting >5 seconds.
        self.wait(lambda: 0 < self.sleep_remaining() <= 6, "first preset counted down", timeout=9)
        self.key("F7")
        self.wait(lambda: self.sleep_remaining() >= 23, "second preset", timeout=2)
        self.key("F7")
        self.wait(lambda: self.sleep_active() is False and self.sleep_remaining() == 0,
                  "cycle cancels after last preset")

    def test_sleep_timer_pauses_and_restores_volume(self):
        path = self.root / "silent.wav"
        with wave.open(str(path), "wb") as stream:
            stream.setnchannels(1)
            stream.setsampwidth(2)
            stream.setframerate(8000)
            stream.writeframes(bytes(8000 * 2 * 8))
        self.start("comfort", {"sleep_presets": "0.04", "sleep_fade_seconds": 1}, path)
        self.wait(lambda: self.sleep_active() is False, "sleep timer initialized")
        self.ipc.command(["set_property", "volume", 73])
        self.key("F7")
        self.wait(lambda: self.sleep_active() is True, "timer active")
        self.wait(lambda: 0 < (self.get("volume") or 73) < 70, "volume fading")
        self.wait(lambda: self.get("pause") is True and self.sleep_active() is False,
                  "timer paused playback")
        self.assertAlmostEqual(self.get("volume"), 73, delta=.25)

    def test_sleep_pause_is_not_undone_by_window_restore(self):
        self.start("comfort", {"sleep_presets": "0.04", "sleep_fade_seconds": 0,
                               "pause_on_minimize": "yes"}, self.video())
        self.wait(lambda: self.sleep_active() is False, "sleep timer initialized")
        self.ipc.command(["set_property", "window-minimized", True])
        self.wait(lambda: self.get("pause") is True, "minimize pauses playback")
        self.ipc.command(["set_property", "window-minimized", False])
        self.wait(lambda: self.get("pause") is False, "ordinary restore resumes playback")
        self.ipc.command(["set_property", "window-minimized", True])
        self.wait(lambda: self.get("pause") is True, "minimize pauses playback again")
        self.key("F7")
        self.wait(lambda: self.sleep_active() is True, "timer active")
        self.wait(lambda: self.sleep_active() is False, "timer expired while minimized")
        self.ipc.command(["set_property", "window-minimized", False])
        self.wait(lambda: self.get("window-minimized") is False, "window restored")
        time.sleep(.25)
        self.assertTrue(self.get("pause"), "sleep pause must survive window restore")

    def blur_active(self):
        return any(item.get("label") == "censor_blur" and item.get("enabled") is not False
                   for item in self.get("vf") or [])

    def test_blur_toggle_recovers_after_external_filter_removed(self):
        self.start("censor_blur", {"cover_before_blur": "no", "fallback_hold_ms": 400},
                   self.video(), pause=True)
        self.wait(lambda: any("censor-blur-toggle" in binding.get("cmd", "")
                              for binding in self.get("input-bindings") or []),
                  "blur key binding installed")
        self.key("b")
        self.wait(self.blur_active, "blur enabled")
        self.ipc.command(["vf", "remove", "@censor_blur"])
        self.wait(lambda: not self.blur_active(), "external filter removal")
        self.key("b")
        self.wait(self.blur_active, "one press re-enables externally removed blur")
        filters = self.get("vf")
        for item in filters:
            if item.get("label") == "censor_blur":
                item["enabled"] = False
        self.ipc.command(["set_property", "vf", filters])
        self.wait(lambda: not self.blur_active(), "external filter disable")
        self.key("b")
        self.wait(self.blur_active, "one press re-enables externally disabled blur")
        self.key("b")
        self.wait(lambda: not self.blur_active(), "toggle disables blur")
        self.key("h")
        self.wait(self.blur_active, "hold fallback enables blur")
        self.wait(lambda: not self.blur_active(), "hold fallback automatically releases")

    def intro_active(self):
        return self.get("user-data/better_mpv/intro_skip_active")

    def intro_player(self, mode="auto"):
        # A local deterministic helper: it cannot contact any provider or read
        # credentials. The native Lua script still launches and parses it.
        helper = self.root / "fake_helper.py"
        helper.write_text(
            'print(\'{"ok":true,"intervals":[{"kind":"opening","start":3,"end":10}]}\')\n',
            encoding="utf-8",
        )
        self.start("intro_skip", {
            "python_exe": sys.executable, "helper_path": helper,
            "mappings_file": self.root / "empty-mappings.json",
            "token_file": self.root / "no-token", "cache_file": self.root / "empty-cache.json",
            "mode": mode, "countdown_ms": 2000, "show_osd": "no",
        }, self.video(), pause=True)
        self.wait(lambda: self.intro_active() is False, "intro script initialized")
        self.set_position(4)
        self.ipc.command(["set_property", "pause", False])
        self.wait(lambda: self.intro_active() is True, "opening prompt activated")

    def test_intro_manual_accept_still_seeks_current_opening(self):
        self.intro_player(mode="prompt")
        self.wait(lambda: any("intro-skip-accept" in binding.get("cmd", "")
                              for binding in self.get("input-bindings") or []),
                  "forced accept binding installed")
        self.key("ENTER")
        self.wait(lambda: self.get("time-pos") >= 9.9 and self.intro_active() is False,
                  "accepted opening skipped")

    def test_intro_auto_skip_countdown_suspends_while_paused(self):
        self.intro_player()
        self.ipc.command(["set_property", "pause", True])
        self.wait(lambda: self.get("pause") is True, "paused in opening")
        time.sleep(2.2)
        self.assertTrue(self.intro_active())
        self.assertLess(self.get("time-pos"), 9.5)
        self.ipc.command(["set_property", "pause", False])
        self.wait(lambda: self.get("time-pos") >= 9.9 and self.intro_active() is False,
                  "auto skip resumed and completed")

    def test_intro_backward_seek_cancels_pending_auto_skip(self):
        self.intro_player()
        self.set_position(.5)
        self.wait(lambda: self.intro_active() is False, "opening prompt canceled outside opening",
                  timeout=1)
        # Hold the playback short of the introduction long enough that the
        # original two-second countdown would have fired.
        self.ipc.command(["set_property", "speed", .25])
        time.sleep(2.2)
        self.assertLess(self.get("time-pos"), 3)
        self.assertFalse(self.intro_active())

    def test_intro_stop_clears_prompt_and_forced_keys(self):
        self.intro_player(mode="prompt")
        self.wait(lambda: any("intro-skip-accept" in binding.get("cmd", "")
                              for binding in self.get("input-bindings") or []),
                  "forced accept binding installed")
        self.ipc.command(["stop"])
        self.wait(lambda: self.get("idle-active"), "mpv stopped")
        self.wait(lambda: self.intro_active() is False, "opening prompt cleared on stop")
        self.assertFalse(any("intro-skip-accept" in binding.get("cmd", "")
                             for binding in self.get("input-bindings")))


if __name__ == "__main__":
    unittest.main()
