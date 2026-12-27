"""Exercise the control center and night_next.lua without a visible player."""
import logging
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from real_mpv import ControlBridge, QGuiApplication


class RealAutoplayTests(unittest.TestCase):
    def test_eof_skips_retained_middle_episode(self):
        exe = os.environ.get("BETTER_MPV_MPV_EXE") or shutil.which("mpv.exe")
        if not exe:
            self.skipTest("mpv.exe unavailable")
        qt = QGuiApplication.instance() or QGuiApplication(["autoplay"])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        folder = root / "Series" / "Тест"
        folder.mkdir(parents=True)
        first, middle, last = [folder / f"S01E0{i}.mkv" for i in range(1, 4)]
        # mpv probes the YUV4MPEG stream by content. No external encoder needed.
        video = b"YUV4MPEG2 W32 H32 F10:1 Ip A1:1 C420jpeg\n" + (b"FRAME\n" + bytes(1536)) * 50
        for path in (first, middle, last):
            path.write_bytes(video)

        app = ControlBridge(str(root), str(root), exe, [
            "--no-config", "--no-load-scripts", "--vo=null", "--ao=null", "--force-window=no",
            "--no-resume-playback", "--no-save-position-on-quit",
        ], logger=logging.getLogger("test.autoplay"))
        self.addCleanup(app.shutdown)
        app.settings["library_roots"] = [str(folder.parent)]
        app.tmdb._token = lambda: ""
        app.enable_async_commands()
        app.initialize()
        key = app.libraryCard(0)["id"]
        middle.unlink()
        app._reload_library(True)
        self.assertTrue(app._built_by_id[key]["episodes"][1]["missing"])
        def wait_for(condition):
            deadline = time.monotonic() + 16
            while not condition():
                qt.processEvents()
                self.assertLess(time.monotonic(), deadline, (app._player_raw["path"], app._plan))
                time.sleep(.025)

        try:
            app.playShow(key)
            wait_for(lambda: app._player_raw["path"] == str(first))
            wait_for(lambda: app.countdown)
            wait_for(lambda: app._player_raw["path"] == str(last) and app._player_raw["position"] > 0)
        finally:
            if app.player_manager.state()["connected"]:
                app.player_manager.quit()
