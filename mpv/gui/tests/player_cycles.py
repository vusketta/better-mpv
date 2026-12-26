"""Windows: exercise synthetic playback without touching another mpv session."""
import argparse
import ctypes
from ctypes import wintypes
import sys
import time

import memory_probe as probe
from ui_fixture import WindowTests
from player import PlayerManager


def handles():
    value = wintypes.DWORD()
    if not kernel.GetProcessHandleCount(wintypes.HANDLE(-1), ctypes.byref(value)):
        raise ctypes.WinError()
    return value.value


def cycle(case, count, disconnect):
    manager = PlayerManager({"control_dir": str(case.root)}, probe.shutil.which("mpv.exe"),
                            ["--no-config", "--no-load-scripts", "--ao=null", "--vo=null", "--hwdec=no"])
    # Use the Qt test window as the owned video surface. No reconnect to external mpv.
    manager.video_handle = int(case.window.winId())
    case.app.player_manager = manager
    print("cycle,gui_mib,handles,live,player_mib", flush=True)
    for i in range(count + 1):
        process = None
        player_memory = ""
        try:
            if i:
                manager.play(case.first)
                process = manager._process
                case.app.navigate("player")
                pump(case, 0.5)
                player_memory = probe.sample(wintypes.HANDLE(int(process._handle)))
                if disconnect:
                    manager._ipc.close()
                    pump(case, 0.6)
                manager.quit()
                case.app.navigate("library")
            pump(case, 1)
            live = int(process is not None and process.poll() is None)
            print(f"{i},{probe.sample(wintypes.HANDLE(-1))},{handles()},{live},{player_memory}", flush=True)
            if live:
                raise RuntimeError("Owned player survived quit")
        finally:
            if process is not None and process.poll() is None:
                process.terminate()
                process.wait(timeout=5)
    pump(case, 10)
    print(f"settled,{probe.sample(wintypes.HANDLE(-1))},{handles()},0,", flush=True)


def pump(case, seconds):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        case.app._sync_player()
        case.qt.processEvents()
        case.qt.sendPostedEvents(None, probe.QEvent.DeferredDelete)
        time.sleep(0.02)


if __name__ == "__main__":
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    probe.psapi = ctypes.WinDLL("psapi", use_last_error=True)
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--disconnect", action="store_true")
    args = parser.parse_args()
    WindowTests.setUpClass()
    case = WindowTests()
    try:
        case.setUp()
        try:
            probe.write_video(case.first, 10)
            cycle(case, args.count, args.disconnect)
        finally:
            case.tearDown()
    finally:
        case.doCleanups()
