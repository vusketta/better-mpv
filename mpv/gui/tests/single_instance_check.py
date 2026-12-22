"""Offscreen stress checks for the single-instance control center.

Covers:
1. Several simultaneous launches (F9 pressed many times) -> exactly one center,
   all other processes exit with code 0 without creating a window.
2. Repeated launches while the center is open, then closing it -> no hidden
   waiting process pops up a second center afterwards.
3. Force-killed center (TerminateProcess) -> the next launch immediately
   becomes primary again (the instance guard is released by the OS).
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

GUI_DIR = Path(__file__).resolve().parents[1]


def child(folder, name, number, lifetime_ms):
    os.environ.update(QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    if "WINDIR" in os.environ:
        os.environ.setdefault("QT_QPA_FONTDIR", str(Path(os.environ["WINDIR"]) / "Fonts"))
    sys.path.insert(0, str(GUI_DIR))
    import main

    main.SERVER_NAME = name
    original = main.ControlBridge.initialize

    def initialize(bridge):
        bridge.settings["library_roots"] = []
        bridge.player_manager.try_reconnect = lambda: False
        bridge.tmdb._token = lambda: ""
        (Path(folder) / f"started-{number}").touch()
        # Widen the startup race: the primary owns the guard and listens,
        # but has not entered app.exec() yet.
        time.sleep(0.6)
        original(bridge)
        if lifetime_ms > 0:
            main.QTimer.singleShot(lifetime_ms, main.QGuiApplication.quit)

    main.ControlBridge.initialize = initialize
    return main.main(["--config-dir", str(folder), "--state-dir", str(folder)])


def spawn(folder, name, number, lifetime_ms):
    return subprocess.Popen(
        [sys.executable, "-B", str(Path(__file__).resolve()), str(folder), name, str(number), str(lifetime_ms)],
        cwd=str(GUI_DIR),
    )


def wait_for(pred, timeout, what):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return
        time.sleep(0.02)
    raise AssertionError("timeout waiting for " + what)


def read_log(folder):
    path = Path(folder) / "control_center" / "native.log"
    return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""


def scenario_simultaneous(root):
    folder = root / "simultaneous"
    folder.mkdir()
    name = "better-mpv-single-sim-" + uuid.uuid4().hex[:8]
    procs = [spawn(folder, name, i, 1800) for i in range(1, 5)]
    try:
        for p in procs:
            assert p.wait(15) == 0, f"launch exited with {p.returncode}"
        time.sleep(0.5)
        started = [i for i in range(1, 5) if (folder / f"started-{i}").exists()]
        log = read_log(folder)
        assert len(started) == 1, f"expected one primary, started={started}"
        assert log.count("native control center starting") == 1, log
        assert log.count("QML window created:") == 1, log
        print(f"PASS simultaneous: 4 launches -> 1 center (started-{started[0]})", flush=True)
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
                p.wait()


def scenario_open_then_close(root):
    folder = root / "open-close"
    folder.mkdir()
    name = "better-mpv-single-close-" + uuid.uuid4().hex[:8]
    first = spawn(folder, name, 1, 2500)
    extras = []
    try:
        wait_for(lambda: (folder / "started-1").exists() or first.poll() is not None, 10, "primary startup")
        assert (folder / "started-1").exists() and first.poll() is None
        extras = [spawn(folder, name, i, 0) for i in range(2, 5)]
        for p in extras:
            assert p.wait(10) == 0, f"secondary exited with {p.returncode}"
        for i in range(2, 5):
            assert not (folder / f"started-{i}").exists(), f"extra primary started-{i}"
        assert first.poll() is None, "primary exited too early"
        assert first.wait(12) == 0, f"primary exited with {first.returncode}"
        time.sleep(1.0)
        for p in extras:
            assert p.poll() is not None, "secondary is still alive after primary closed"
        for i in range(2, 5):
            assert not (folder / f"started-{i}").exists()
        log = read_log(folder)
        assert log.count("native control center starting") == 1, log
        assert log.count("QML window created:") == 1, log
        print("PASS open-then-close: 3 extra launches exit, closing primary spawns no new center", flush=True)
    finally:
        for p in [first, *extras]:
            if p.poll() is None:
                p.kill()
                p.wait()


def scenario_forced_kill(root):
    folder = root / "forced-kill"
    folder.mkdir()
    name = "better-mpv-single-kill-" + uuid.uuid4().hex[:8]
    first = spawn(folder, name, 1, 0)
    second = None
    try:
        wait_for(lambda: "QML window created:" in read_log(folder) or first.poll() is not None, 12, "primary window")
        assert first.poll() is None, "primary exited unexpectedly"
        first.kill()  # TerminateProcess: no cleanup handlers run
        first.wait(5)
        second = spawn(folder, name, 2, 500)
        assert second.wait(12) == 0, f"relaunch after kill exited with {second.returncode}"
        log = read_log(folder)
        assert log.count("native control center starting") == 2, log
        assert log.count("QML window created:") == 2, log
        assert (folder / "started-2").exists()
        print("PASS forced-kill: guard released by OS, next launch becomes primary immediately", flush=True)
    finally:
        for p in (first, second):
            if p is not None and p.poll() is None:
                p.kill()
                p.wait()


def run():
    root = Path(tempfile.mkdtemp(prefix="bmpv-single-"))
    try:
        scenario_simultaneous(root)
        scenario_open_then_close(root)
        scenario_forced_kill(root)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("PASS single-instance checks", flush=True)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        raise SystemExit(child(Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]), int(sys.argv[4])))
    run()
