"""Opt-in real mpv track-memory test; creates all silent MKV fixtures without ffmpeg."""
import logging
import os
from pathlib import Path
import struct
import sys
import tempfile
import time

os.environ.update(QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main  # Load PySide6's DLL search paths on Windows.
from PySide6.QtCore import QByteArray, QBuffer, QIODevice
from PySide6.QtGui import QGuiApplication, QImage, QColor
from bridge import ControlBridge
from media import normalize_key


def element(code, data):
    ident = code.to_bytes((code.bit_length() + 7) // 8, "big")
    for n in range(1, 9):
        if len(data) < (1 << (7*n)) - 1:
            return ident + ((1 << (7*n)) | len(data)).to_bytes(n, "big") + data
    raise ValueError("fixture too large")


def uint(code, value):
    return element(code, value.to_bytes(max(1, (value.bit_length() + 7)//8), "big"))


def string(code, value):
    return element(code, value.encode("utf-8"))


def number(code, value):
    return element(code, struct.pack(">d", value))


def silent_fixture(path, audios, subs):
    """Make an 8s MKV with a tiny synthetic frame, PCM zeros and generic words."""
    header = element(0x1A45DFA3, uint(0x4286, 1) + uint(0x42F7, 1)
                     + uint(0x42F2, 4) + uint(0x42F3, 8) + string(0x4282, "matroska")
                     + uint(0x4287, 4) + uint(0x4285, 2))
    info = element(0x1549A966, uint(0x2AD7B1, 1000000)
                   + number(0x4489, 8000.0) + string(0x4D80, "Synthetic fixture") + string(0x5741, "Synthetic fixture"))
    image = QImage(160, 90, QImage.Format_RGB32)
    image.fill(QColor("#264e75"))
    out = QBuffer()
    out.open(QIODevice.WriteOnly)
    assert image.save(out, "JPEG")
    jpeg = bytes(out.data())

    def track(n, kind, codec, details, title="", lang="", default=False, forced=False):
        return element(0xAE, uint(0xD7, n) + uint(0x73C5, n) + uint(0x83, kind)
                       + string(0x86, codec) + uint(0x88, int(default)) + uint(0x55AA, int(forced))
                       + (string(0x536E, title) if title else b"") + (string(0x22B59C, lang) if lang else b"")
                       + details)

    tracks = track(1, 1, "V_MJPEG", element(0xE0, uint(0xB0, 160) + uint(0xBA, 90)), default=True)
    for n, (lang, title) in enumerate(audios, 2):
        tracks += track(n, 2, "A_PCM/INT/LIT",
                        element(0xE1, number(0xB5, 8000) + uint(0x9F, 1) + uint(0x6264, 16)),
                        title, lang, n == 2)
    sub_start = 2 + len(audios)
    for n, (lang, title, forced) in enumerate(subs, sub_start):
        tracks += track(n, 17, "S_TEXT/UTF8", b"", title, lang, n == sub_start, forced)

    def packet(n, data):
        return bytes([128 + n]) + struct.pack(">hB", 0, 128) + data

    clusters = b""
    for sec in range(8):
        blocks = element(0xA3, packet(1, jpeg))
        for n in range(2, sub_start):
            blocks += element(0xA3, packet(n, bytes(16000)))
        for n in range(sub_start, sub_start + len(subs)):
            blocks += element(0xA0, element(0xA1, packet(n, b"Test")) + uint(0x9B, 1000))
        clusters += element(0x1F43B675, uint(0xE7, sec * 1000) + blocks)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + element(0x18538067, info + element(0x1654AE6B, tracks) + clusters))
    return str(path)


def run(qt, root, exe):
    series = root / "Series"
    en, ru, jp = ("eng", "English"), ("rus", "Russian"), ("jpn", "Japanese original")
    subs = [("eng", "English full", False), ("rus", "Russian signs", True), ("rus", "Russian full", False)]
    paths = [
        silent_fixture(series/"Example"/"S01E01.mkv", [en, ru, jp], subs),
        silent_fixture(series/"Example"/"S01E02.mkv", [jp, en, ru], [subs[2], subs[0], subs[1]]),
        silent_fixture(series/"Example"/"S01E03.mkv", [en, ru], subs[:2]),
        silent_fixture(series/"Example"/"S01E04.mkv", [en, jp, ru], subs),
        silent_fixture(series/"Example"/"S01E05.mkv", [en], subs[:1]),
        silent_fixture(series/"Other"/"S01E01.mkv", [en, ru], subs),
        silent_fixture(series/"Other"/"S01E02.mkv", [ru, en], subs),
    ]
    app = ControlBridge(str(root), str(root), exe, [
        "--no-config", "--no-load-scripts", "--no-ytdl", "--vo=null", "--ao=null",
        "--mute=yes", "--force-window=no", "--no-resume-playback",
        "--no-save-position-on-quit", "--alang=eng", "--slang=eng", "--keep-open=yes",
    ], logger=logging.getLogger("track-test"))
    app.player_manager.try_reconnect = lambda *a, **k: False
    app.settings["library_roots"] = [str(series)]
    app.settings["features"]["online"] = False
    app.tmdb._token = lambda: ""
    app.enable_async_commands()
    app.enable_async_scans()
    errors = []
    app.toast.connect(lambda msg, kind: errors.append(str(msg)) if kind == "error" else None)

    def pump():
        qt.processEvents()
        time.sleep(.025)
        if errors:
            raise AssertionError(errors)

    def wait(condition, label):
        deadline = time.monotonic() + 18
        while not condition():
            assert time.monotonic() < deadline, (label, app._player_raw, app._series_session, errors)
            pump()
        pump()
        print("PASS", label, flush=True)

    def show_key(path):
        return app._episode_index[normalize_key(path)]["show"]["id"]

    def is_idle():
        return not app.playerBusy and not app._command_active and not app._pending_commands

    def play(n, aid, sid):
        path = paths[n]
        app.playEpisode(path, show_key(path), True)
        wait(lambda: is_idle() and app._player_raw.get("path") == path
             and app._series_session and app._series_session[2] == normalize_key(path)
             and app._player_raw.get("aid") == aid
             and (app._player_raw.get("sid") == sid or (sid == "no" and app._player_raw.get("sid") is False)),
             f"episode {n+1}: audio={aid}, subtitle={sid}")
        until = time.monotonic() + .6
        while time.monotonic() < until:
            pump()

    def preference(key):
        return app.journal.options.get("tracks/" + key, {})

    try:
        app.initialize()
        wait(lambda: not app.loading and len(app._episode_index) == 7, "isolated library")
        a, b = show_key(paths[0]), show_key(paths[5])
        play(0, 1, 1)
        assert not preference(a)
        app.selectAudio(3)
        app.selectSubtitle("3")
        wait(lambda: preference(a).get("audio", {}).get("id") == 3
             and preference(a).get("sub", {}).get("id") == 3 and is_idle(), "confirmed explicit choices")
        chosen = preference(a).copy()
        play(1, 1, 1)
        assert preference(a) == chosen
        play(2, 2, "no")
        assert preference(a) == chosen
        play(3, 2, 3)
        assert preference(a) == chosen
        play(4, 1, "no")
        assert preference(a) == chosen
        play(5, 1, 1)
        assert not preference(b)
        app.selectSubtitle("no")
        wait(lambda: preference(b).get("sub") == {"id": "no"} and is_idle(), "explicit subtitles off")
        play(6, 2, "no")
        assert preference(b).get("sub") == {"id": "no"}
        assert preference(a) == chosen
        print("PASS previous choice survives missing streams, reordered IDs, unrelated title and explicit off", flush=True)
    finally:
        app.shutdown()


if __name__ == "__main__":
    qt = QGuiApplication(["isolated-track-test"])
    with tempfile.TemporaryDirectory() as tmp:
        run(qt, Path(tmp), sys.argv[1])
