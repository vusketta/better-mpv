"""Run directly on Windows with mpv.exe on PATH and a native Qt window."""
import ctypes
from ctypes import wintypes
import os
import shutil
import sys
import time
import unittest
from pathlib import Path

GUI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(GUI))
import main  # Initialize the PySide6 DLL search path.
from ui_fixture import WindowTests, QTest, Qt
from video_host import VideoHost
from player import PlayerManager

os.environ["QT_QPA_PLATFORM"] = "windows"


class Live(WindowTests):
    def test_native(self):
        exe = shutil.which("mpv.exe")
        self.assertTrue(exe)
        for path in (self.first, self.second):
            # Two synthetic video-only streams, 20 seconds each.
            with open(path, "wb") as stream:
                stream.write(b"YUV4MPEG2 W160 H90 F10:1 Ip A1:1 C420jpeg\n")
                for i in range(200):
                    stream.write(b"FRAME\n" + bytes([i + 16]) * 14400 + bytes([128]) * 7200)
        host = VideoHost(self.window)
        self.window.setProperty("miniController", host)
        args = ["--no-config", "--no-load-scripts", "--ao=null", "--hwdec=no",
                "--script=" + str(GUI / "night_next.lua"),
                "--script=" + str(GUI.parent / "scripts" / "censor_blur.lua")]
        manager = PlayerManager({"control_dir": str(self.root)}, exe, args)
        manager.video_handle = host.handle
        app = self.app
        # The generic UI fixture resumes at 60 s, beyond these 20 s clips.
        Path(app.settings["resume_state_file"]).write_text('{"entries": {}}', encoding="utf-8")
        app._reload_library(True)
        app.player_manager = manager
        app.enable_async_commands()
        app.navigate("player")
        self.window.requestActivate()

        def wait(predicate, label, timeout=12):
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                QTest.qWait(30)
                app._sync_player()
                app._observe_playback()
                if predicate():
                    print("PASS", label, flush=True)
                    return
            self.fail((label, (app.embeddedVideo, host.surface.isVisible(), app._plan, manager.state().get("night"), manager.state().get("path"), app.page), self.messages[:2]))

        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            try:
                work = pool.submit(manager.play, self.first)
                wait(work.done, "launch")
                work.result()
                wait(lambda: app.embeddedVideo and host.surface.isVisible() and app._plan, "embedded video")
                ipc = manager._ipc
                get = ipc.get_property
                self.assertTrue(get("video-codec"))
                def key(k):
                    QTest.keyClick(self.window, k)
                    QTest.qWait(80)

                # A nonzero SetWindowPos return did not guarantee the native
                # window entered the topmost band while an mpv child was active.
                def pinned():
                    return bool(ctypes.windll.user32.GetWindowLongW(
                        wintypes.HWND(int(self.window.winId())), -20) & 0x8)

                orig_pin, orig_geometry = pinned(), self.window.geometry()
                child = int(host.surface.winId())
                self.click(self.find("objectName", "video-mini"))
                wait(lambda: self.window.property("miniPlayer") and pinned() and
                     self.window.size() == host.miniPlayerGeometry().size(), "PiP topmost after relayout")
                self.assertEqual(int(host.surface.winId()), child)
                self.click(self.find("objectName", "mini-restore"))
                wait(lambda: not self.window.property("miniPlayer") and pinned() == orig_pin and
                     self.window.geometry() == orig_geometry, "PiP restored geometry and z-order")

                key(Qt.Key_F11)
                wait(lambda: self.window.visibility() == self.window.Visibility.FullScreen, "F11")
                wait(lambda: host.surface.size() == self.window.size(), "native fullscreen size")
                key(Qt.Key_Space)
                wait(lambda: get("pause"), "pause")
                key(Qt.Key_Right)
                wait(lambda: get("time-pos") > 3, "seek")
                QTest.keyPress(self.window, Qt.Key_H)
                wait(lambda: manager.state().get("vf_active"), "hold")
                QTest.keyRelease(self.window, Qt.Key_H)
                wait(lambda: not manager.state().get("vf_active"), "release")
                key(Qt.Key_Escape)
                wait(lambda: not self.window.property("cinema"), "exit fullscreen")
                key(Qt.Key_B)
                wait(lambda: manager.state().get("vf_active"), "B")
                key(Qt.Key_B)
                wait(lambda: not manager.state().get("vf_active"), "B off")

                self.window.showMaximized()
                QTest.qWait(250)
                key(Qt.Key_F)
                wait(lambda: self.window.property("cinema"), "F")
                key(Qt.Key_Escape)
                wait(lambda: self.window.visibility() == self.window.Visibility.Maximized, "restore maximized")
                key(Qt.Key_F11)
                self.click(self.find("objectName", "video-episodes"))
                wait(lambda: self.window.property("episodesOpen"), "episode picker")
                self.click(self.find("objectName", "cinema-episode-1"))
                wait(lambda: get("path") == self.second and not app.playerBusy and app.embeddedVideo,
                     "switch to season two")
                self.assertTrue(self.window.property("cinema"))
                QTest.keyClick(self.window, Qt.Key_E, Qt.ControlModifier)
                wait(lambda: self.window.property("episodesOpen"), "Ctrl+E")
                key(Qt.Key_Up)
                key(Qt.Key_Return)
                wait(lambda: get("path") == self.first and app._plan and app._plan["path"] == self.second,
                     "switch back to season one")
                self.assertTrue(self.window.property("cinema"))
                key(Qt.Key_Escape)
                wait(lambda: self.window.visibility() == self.window.Visibility.Maximized, "restore after switch")
                for action in (Qt.Key_Escape, Qt.Key_Return, None):
                    if action is None:
                        key(Qt.Key_F11)
                    if action != Qt.Key_Escape:
                        work = pool.submit(manager.play, self.first)
                        wait(work.done, "restart")
                        work.result()
                        wait(lambda: app._plan and app._plan["path"] == self.second, "plan")
                    QTest.qWait(350)
                    ipc.command(["seek", 19, "absolute+exact"])
                    ipc.command(["set_property", "pause", False])
                    wait(lambda: app.countdown.get("seconds"), "EOF countdown")
                    if action is None:
                        self.assertTrue(self.window.property("cinema"))
                    if action:
                        key(action)
                    wait(lambda: not app.countdown, "countdown finished")
                    if action == Qt.Key_Escape:
                        self.assertTrue(get("idle-active"))
                    else:
                        wait(lambda: get("path") == self.second and app.embeddedVideo, "next episode")
                        if action is None:
                            self.assertTrue(self.window.property("cinema"))
                            key(Qt.Key_Escape)
            finally:
                task = pool.submit(manager.shutdown, True)
                while not task.done():
                    QTest.qWait(20)
                task.result()


if __name__ == "__main__":
    unittest.main(defaultTest="Live.test_native")
