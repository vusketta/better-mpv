"""Opt-in Windows sampling with a synthetic library, offscreen Qt and headless mpv."""
import argparse
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import shutil
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.update(QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
import main  # Configure Qt DLL paths.
from PySide6.QtCore import QEvent
from ui_fixture import WindowTests
from player import PlayerManager


class Counters(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
        (field, ctypes.c_size_t) for field in (
            "peak", "working", "peak_paged", "paged", "peak_nonpaged", "nonpaged",
            "pagefile", "peak_pagefile", "private_bytes")]


def sample(handle):
    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    if not psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
        raise ctypes.WinError()
    return round(counters.private_bytes / 1048576, 2)


def write_video(path, seconds):
    with open(path, "wb") as stream:
        stream.write(b"YUV4MPEG2 W160 H90 F10:1 Ip A1:1 C420jpeg\n")
        for i in range(seconds * 10 + 20):
            stream.write(b"FRAME\n" + bytes([i % 200 + 16]) * 14400 + bytes([128]) * 7200)


def measure(case, seconds, interval):
    exe = shutil.which("mpv.exe")
    if not exe:
        raise RuntimeError("mpv.exe required")
    write_video(case.first, seconds)
    manager = PlayerManager({"control_dir": str(case.root)}, exe,
                            ["--no-config", "--no-load-scripts", "--ao=null", "--vo=null",
                             "--hwdec=no"])
    manager.try_reconnect = lambda **kwargs: False
    app = case.app
    app.player_manager = manager
    process = None
    start = time.monotonic()
    print("seconds,phase,gui_private_mib,mpv_private_mib", flush=True)
    try:
        for phase in ("library", "playback", "idle"):
            if phase == "playback":
                manager.play(case.first)
                process = manager._process
                app.navigate("player")
            if phase == "idle":
                manager.quit()
                app.navigate("library")
            until = time.monotonic() + seconds
            index = 0
            while time.monotonic() < until:
                if phase == "library":
                    app.navigate(("library", "series", "history", "stats")[index % 4])
                app._sync_player()
                player = ""
                if phase == "playback":
                    if not process or process.poll() is not None or manager._process is not process:
                        raise RuntimeError("mpv exited")
                    player = sample(wintypes.HANDLE(int(process._handle)))
                print(f"{time.monotonic()-start:.2f},{phase},{sample(wintypes.HANDLE(-1))},{player}", flush=True)
                index += 1
                # Give the Python IPC reader time to run while Qt continues rendering.
                deadline = min(until, time.monotonic() + interval)
                while time.monotonic() < deadline:
                    case.qt.processEvents()
                    case.qt.sendPostedEvents(None, QEvent.DeferredDelete)
                    time.sleep(0.01)
    finally:
        try:
            manager.quit()
        finally:
            # The monitor may have dropped the IPC reference before cleanup.
            if process is not None and process.poll() is None:
                process.terminate()
                process.wait(timeout=5)


if __name__ == "__main__":
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=int, default=600, help="seconds per phase")
    parser.add_argument("--interval", type=int, default=5)
    options = parser.parse_args()
    if options.seconds < 1 or options.interval < 1:
        parser.error("positive durations required")
    WindowTests.setUpClass()
    case = WindowTests()
    try:
        case.setUp()
        try:
            measure(case, options.seconds, options.interval)
        finally:
            case.tearDown()
    finally:
        case.doCleanups()
