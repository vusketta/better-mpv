"""Exercise the real mpv key binding without loading a user profile."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


MPV = shutil.which("mpv.com") or shutil.which("mpv")
SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "finish_time.lua"


@unittest.skipUnless(MPV, "mpv unavailable")
class FinishTimeTest(unittest.TestCase):
    def test_finish_time(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "clip.y4m").write_bytes(
                b"YUV4MPEG2 W16 H16 F1:1 Ip A1:1 C420jpeg\n"
                + (b"FRAME\n" + bytes(384)) * 120
            )
            (root / "probe.lua").write_text("""
mp.register_event("playback-restart", function()
    mp.set_property_native("user-data/better_mpv/language", "en")
    mp.set_property_native("chapter-list", {{time=0,title="A"}, {time=42,title="B"}})
    mp.commandv("keypress", "Ctrl+t")
    mp.add_timeout(0.3, function() mp.command("quit") end)
end)
""", encoding="utf-8")
            result = subprocess.run(
                [MPV, "--no-config", "--load-scripts=no", "--vo=null", "--ao=null",
                 "--pause", "--speed=2", "--term-osd=force", "--no-input-terminal",
                 f"--script={SCRIPT}", "--script=probe.lua", "clip.y4m"],
                cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=10, encoding="utf-8", errors="replace", check=True,
            )
            self.assertIn("Remaining: 01:00", result.stdout)
            self.assertIn("Next chapter: 00:21", result.stdout)
            self.assertRegex(result.stdout, r"Finish: \d\d:\d\d")
