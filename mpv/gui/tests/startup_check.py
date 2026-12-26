"""Two overlapping offline launches with a dedicated QLocalServer name."""
from contextlib import ExitStack
import os
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path


STARTUP_TIMEOUT = 30


def child(folder, name, number):
    def stage(message):
        print(f"child {number}: {message}", file=sys.stderr, flush=True)

    stage("importing Qt and main")
    os.environ.update(QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    if "WINDIR" in os.environ:
        os.environ.setdefault("QT_QPA_FONTDIR", str(Path(os.environ["WINDIR"]) / "Fonts"))
    sys.path.insert(0, str(Path.cwd()))
    import main
    stage("creating application")
    main.SERVER_NAME = name

    class ObservedServer(main.QLocalServer):
        def nextPendingConnection(self):
            peer = super().nextPendingConnection()
            if peer is not None:
                stage("activation received")
                main.QTimer.singleShot(0, main.QGuiApplication.quit)
            return peer

    main.QLocalServer = ObservedServer
    original = main.ControlBridge.initialize

    def initialize(bridge):
        bridge.settings["library_roots"] = []
        bridge.player_manager.try_reconnect = lambda: False
        bridge.tmdb._token = lambda: ""
        # Read the screen after Qt starts, including the offscreen platform's DPI.
        screen = main.QGuiApplication.primaryScreen().availableGeometry()
        width = max(1020, min(1400, screen.width() - 24))
        height = min(900, screen.height() - 48)
        (folder / f"started-{number}").write_text(f"{width}x{height}", encoding="ascii")
        if number != "1":
            raise RuntimeError("The second launch created another bridge")
        stage("waiting for the second launch")
        # listen() has succeeded. Keep the primary inside initialize until
        # the real secondary process has finished its activation attempt.
        if sys.stdin.buffer.read(1) != b"1":
            raise RuntimeError("Parent closed the startup gate")
        stage("initializing bridge")
        original(bridge)
        # A missing IPC notification must fail cleanly even if the secondary
        # exits with code zero. Only ObservedServer acknowledges delivery.
        main.QTimer.singleShot(5000, main.QGuiApplication.quit)
        stage("entering event loop")

    main.ControlBridge.initialize = initialize
    return main.main(["--config-dir", str(folder), "--state-dir", str(folder)])


def stop_child(process):
    if process.poll() is None:
        process.kill()
    process.wait(timeout=5)
    if process.stdin:
        process.stdin.close()


def run():
    name = "better-mpv-start-test-" + uuid.uuid4().hex
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
        folder = Path(tmp)
        started = time.monotonic()

        def launch(i):
            trace = stack.enter_context((folder / f"child-{i}.log").open("wb"))
            process = subprocess.Popen([sys.executable, "-B", __file__, tmp, name, str(i)],
                                       stdin=subprocess.PIPE if i == 1 else subprocess.DEVNULL,
                                       stderr=trace)
            stack.callback(stop_child, process)
            return process

        def failure(reason):
            traces = [p.read_text("utf-8", errors="replace")[-600:]
                      for p in sorted(folder.glob("child-*.log"))]
            return AssertionError(f"{reason} after {time.monotonic() - started:.2f}s\n" + "\n".join(traces))

        def wait_exit(process, label):
            try:
                code = process.wait(timeout=STARTUP_TIMEOUT)
            except subprocess.TimeoutExpired:
                raise failure(f"Timeout waiting for {label}") from None
            if code:
                raise failure(f"{label} exited with code {code}")

        first = launch(1)
        marker = folder / "started-1"
        while not marker.exists():
            if first.poll() is not None:
                raise failure(f"Primary exited before initialization, code {first.returncode}")
            if time.monotonic() - started >= STARTUP_TIMEOUT:
                raise failure("Primary timed out before initialization")
            time.sleep(0.01)
        ready = time.monotonic()
        second = launch(2)
        wait_exit(second, "secondary")
        if (folder / "started-2").exists():
            raise failure("Second launch created a second bridge")
        try:
            first.stdin.write(b"1")
            first.stdin.close()
        except OSError as exc:
            raise failure("Primary exited before the activation handoff") from exc
        wait_exit(first, "primary")
        if "activation received" not in (folder / "child-1.log").read_text("utf-8", errors="replace"):
            raise failure("Primary did not handle activation")
        log = (Path(tmp) / "control_center" / "native.log").read_text("utf-8")
        expected = (Path(tmp) / "started-1").read_text(encoding="ascii")
        if f"QML window created: {expected}" not in log:
            raise failure(f"Expected QML window geometry {expected}")
        print("PASS two overlapping starts, one control center "
              f"(ready {ready - started:.2f}s, total {time.monotonic() - started:.2f}s)")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        raise SystemExit(child(Path(sys.argv[1]), *sys.argv[2:]))
    run()
