"""Offline tests for timeline frame previews (no real mpv, no ffmpeg)."""
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

HERE = Path(__file__).resolve().parent
GUI = HERE.parent
if str(GUI) not in sys.path:
    sys.path.insert(0, str(GUI))

from PySide6.QtCore import QUrl
from PySide6.QtGui import QImage

import thumbs
from thumbs import THUMB_HEIGHT, THUMB_WIDTH, ThumbnailService


class FakeHelper:
    def __init__(self, path, start, *, fail_first=False, fail_seek=False, slow_seek=0.0, created_event=None):
        self.path = path
        self.start = float(start)
        self.fail_first = fail_first
        self.fail_seek = fail_seek
        self.slow_seek = slow_seek
        self.created_event = created_event
        self.seeks = []
        self.stopped = False
        self.stop_calls = 0
        if created_event is not None:
            created_event.set()

    @staticmethod
    def frame(position):
        value = int(abs(float(position) * 7)) % 200
        pixel = bytes((value, (value * 3) % 256, 180, 255))
        return pixel * (THUMB_WIDTH * THUMB_HEIGHT)

    def wait_first(self, timeout, closed):
        if self.fail_first:
            raise thumbs._ThumbError("first failed")
        return self.frame(self.start)

    def seek(self, position, timeout, closed):
        if self.slow_seek:
            end = time.monotonic() + self.slow_seek
            while time.monotonic() < end:
                if closed():
                    raise thumbs._ThumbError("closed")
                time.sleep(0.01)
        self.seeks.append(float(position))
        if self.fail_seek:
            raise thumbs._ThumbError("seek failed")
        return self.frame(position)

    def stop(self):
        self.stopped = True
        self.stop_calls += 1


class Collector:
    def __init__(self):
        self.cond = threading.Condition()
        self.items = []

    def __call__(self, result):
        with self.cond:
            self.items.append(result)
            self.cond.notify_all()

    def wait_for(self, predicate, timeout=4.0):
        deadline = time.monotonic() + timeout
        with self.cond:
            while True:
                for item in reversed(self.items):
                    if predicate(item):
                        return item
                left = deadline - time.monotonic()
                if left <= 0:
                    raise AssertionError(f"no matching thumbnail result in {self.items!r}")
                self.cond.wait(left)


class ThumbnailHelperArgsTests(unittest.TestCase):
    def test_helper_args_are_isolated_from_user_config(self):
        output = Path("C:/tmp/raw.bgra")
        args = thumbs.helper_args("mpv.exe", "D:/video.mkv", 123.5, r"\\.\pipe\test-thumb", output)
        self.assertEqual(args[0], "mpv.exe")
        for flag in ("--no-config", "--load-scripts=no", "--no-sub", "--no-audio", "--pause",
                     "--idle=yes", "--keep-open=always", "--hr-seek=yes", "--hwdec=no"):
            self.assertIn(flag, args)
        self.assertIn("--start=123.500", args)
        self.assertIn("--o=" + str(output), args)
        self.assertIn("--input-ipc-server=\\\\.\\pipe\\test-thumb", args)
        self.assertEqual(args[-2:], ["--", "D:/video.mkv"])
        vf = next(arg for arg in args if arg.startswith("--vf="))
        self.assertIn(f"scale=w={THUMB_WIDTH}:h={THUMB_HEIGHT}", vf)
        self.assertTrue(vf.endswith("format=bgra"))
        self.assertIn("--ovc=rawvideo", args)
        self.assertIn("--of=image2", args)
        self.assertIn("--ofopts=update=1", args)
        self.assertNotIn("--vo", args)


class ThumbnailServiceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.control = self.root / "control"
        self.control.mkdir()
        self.video = self.root / "episode.mkv"
        self.video.write_bytes(b"video")
        self.video2 = self.root / "episode2.mkv"
        self.video2.write_bytes(b"video2")
        self.results = Collector()
        self.helpers = []
        self.created = threading.Event()
        self.service = None
        self.addCleanup(self._shutdown)

    def _shutdown(self):
        if self.service is not None:
            self.service.shutdown()

    def make_service(self, factory=None, **kwargs):
        self.service = ThumbnailService(self.control, mpv_exe="mpv.exe", on_result=self.results, **kwargs)
        if factory is None:
            def factory(path, start):
                helper = FakeHelper(path, start)
                self.helpers.append(helper)
                self.created.set()
                return helper
        def open_helper(path, start):
            helper = factory(path, start)
            if helper not in self.helpers:
                self.helpers.append(helper)
            return helper
        self.service._open_helper = open_helper
        return self.service

    def test_saves_jpeg_caches_and_prunes(self):
        svc = self.make_service(preview_limit=3)
        svc.request(str(self.video), 10.0, 1)
        first = self.results.wait_for(lambda r: r["token"] == 1)
        self.assertTrue(first["ok"])
        self.assertEqual((first["path"], first["time"]), (str(self.video), 10.0))
        self.assertTrue(first["url"].startswith("file:///"))
        frame_path = QUrl(first["url"]).toLocalFile()
        image = QImage(frame_path)
        self.assertFalse(image.isNull())
        self.assertEqual((image.width(), image.height()), (THUMB_WIDTH, THUMB_HEIGHT))
        self.assertTrue(os.path.isfile(frame_path))

        # Тот же момент: сервис отвечает из кэша, не открывая новый помощник и не ища кадр.
        svc.request(str(self.video), 10.02, 2)
        cached = self.results.wait_for(lambda r: r["token"] == 2)
        self.assertTrue(cached["ok"])
        self.assertEqual(cached["url"], first["url"])
        self.assertEqual(len(self.helpers), 1)
        self.assertEqual(self.helpers[0].seeks, [])

        # Новый момент времени перематывает помощник и обновляет JPEG.
        svc.request(str(self.video), 42.0, 3)
        second = self.results.wait_for(lambda r: r["token"] == 3)
        self.assertTrue(second["ok"])
        self.assertEqual(second["time"], 42.0)
        self.assertNotEqual(second["url"], first["url"])
        self.assertEqual(self.helpers[0].seeks, [42.0])

        for index, position in enumerate((50.0, 60.0, 70.0, 80.0), start=4):
            svc.request(str(self.video), position, index)
            self.results.wait_for(lambda r, token=index: r["token"] == token and r["ok"])
        previews = list((self.control / "thumbs").glob("preview_*.jpg"))
        self.assertEqual(len(previews), 3)

    def test_latest_request_wins(self):
        def factory(path, start):
            helper = FakeHelper(path, start, slow_seek=0.2)
            self.helpers.append(helper)
            return helper
        svc = self.make_service(factory)
        for index, position in enumerate((100.0, 110.0, 120.0, 130.0, 140.0), start=1):
            svc.request(str(self.video), position, index)
        last = self.results.wait_for(lambda r: r["token"] == 5 and r["ok"], timeout=5.0)
        self.assertEqual(last["time"], 140.0)
        tokens = [item["token"] for item in self.results.items]
        self.assertEqual(tokens[-1], 5)
        self.assertEqual(tokens, sorted(tokens))
        self.assertLessEqual(len(self.helpers[0].seeks), 3)

    def test_path_switch_stops_previous_helper(self):
        svc = self.make_service()
        svc.request(str(self.video), 10.0, 1)
        self.results.wait_for(lambda r: r["token"] == 1 and r["ok"])
        svc.request(str(self.video2), 20.0, 2)
        second = self.results.wait_for(lambda r: r["token"] == 2 and r["ok"])
        self.assertEqual(second["path"], str(self.video2))
        self.assertEqual(len(self.helpers), 2)
        self.assertTrue(self.helpers[0].stopped)
        self.assertEqual(self.helpers[0].stop_calls, 1)
        self.assertEqual(self.helpers[1].path, str(self.video2))

    def test_failure_cooldown_and_missing_file(self):
        def factory(path, start):
            helper = FakeHelper(path, start, fail_seek=True)
            self.helpers.append(helper)
            return helper
        svc = self.make_service(factory, fail_cooldown=0.3)
        svc.request(str(self.video), 10.0, 1)
        self.assertTrue(self.results.wait_for(lambda r: r["token"] == 1)["ok"])
        svc.request(str(self.video), 20.0, 2)
        failed = self.results.wait_for(lambda r: r["token"] == 2)
        self.assertFalse(failed["ok"])
        self.assertEqual(failed["url"], "")
        self.assertTrue(self.helpers[0].stopped)
        # Во время бэккоффа помощник не запускается повторно.
        svc.request(str(self.video), 30.0, 3)
        self.assertFalse(self.results.wait_for(lambda r: r["token"] == 3)["ok"])
        self.assertEqual(len(self.helpers), 1)
        time.sleep(0.35)
        svc.request(str(self.video), 40.0, 4)
        self.assertTrue(self.results.wait_for(lambda r: r["token"] == 4 and r["ok"]))
        self.assertEqual(len(self.helpers), 2)
        # Несуществующий файл отклоняется сразу, без рабочего потока.
        svc.request(str(self.root / "missing.mkv"), 1.0, 5)
        missing = self.results.wait_for(lambda r: r["token"] == 5)
        self.assertFalse(missing["ok"])

    def test_idle_helper_and_worker_exit_then_restart(self):
        svc = self.make_service(helper_idle=0.15, worker_idle=0.35)
        svc.request(str(self.video), 10.0, 1)
        self.results.wait_for(lambda r: r["token"] == 1 and r["ok"])
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and (not self.helpers[0].stopped or svc._worker is not None):
            time.sleep(0.02)
        self.assertTrue(self.helpers[0].stopped)
        self.assertIsNone(svc._worker)
        svc.request(str(self.video), 55.0, 2)
        self.assertTrue(self.results.wait_for(lambda r: r["token"] == 2 and r["ok"]))
        self.assertEqual(len(self.helpers), 2)
        self.assertEqual(self.helpers[1].start, 55.0)
        self.assertEqual(self.helpers[1].seeks, [])

    def test_cancel_and_reset(self):
        svc = self.make_service()
        svc.request(str(self.video), 10.0, 1)
        self.results.wait_for(lambda r: r["token"] == 1 and r["ok"])
        svc.cancel(reset=True)
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and not self.helpers[0].stopped:
            time.sleep(0.02)
        self.assertTrue(self.helpers[0].stopped)
        svc.request(str(self.video), 10.0, 2)
        result = self.results.wait_for(lambda r: r["token"] == 2 and r["ok"])
        self.assertEqual(len(self.helpers), 2)
        self.assertEqual(result["time"], 10.0)

    def test_shutdown_stops_worker_and_removes_files(self):
        started = threading.Event()
        release = threading.Event()

        class BlockingHelper(FakeHelper):
            def seek(self, position, timeout, closed):
                started.set()
                deadline = time.monotonic() + 2.0
                while time.monotonic() < deadline:
                    if closed():
                        raise thumbs._ThumbError("closed")
                    if release.wait(0.02):
                        break
                return super().seek(position, timeout, closed)

        def factory(path, start):
            helper = BlockingHelper(path, start)
            self.helpers.append(helper)
            return helper
        svc = self.make_service(factory)
        svc.request(str(self.video), 10.0, 1)
        self.results.wait_for(lambda r: r["token"] == 1 and r["ok"])
        svc.request(str(self.video), 20.0, 2)
        self.assertTrue(started.wait(2.0))
        before = list((self.control / "thumbs").glob("preview_*.jpg"))
        self.assertTrue(before)
        sw = time.monotonic()
        svc.shutdown()
        release.set()
        self.assertLess(time.monotonic() - sw, 2.5)
        self.assertTrue(self.helpers[0].stopped)
        self.assertEqual(list((self.control / "thumbs").glob("preview_*.jpg")), [])
        self.assertEqual(list((self.control / "thumbs").glob("raw_*.bgra")), [])
        # После shutdown новые запросы игнорируются.
        count = len(self.results.items)
        svc.request(str(self.video), 30.0, 3)
        time.sleep(0.05)
        self.assertEqual(len(self.results.items), count)

    def test_resolve_mpv_failure_is_reported(self):
        self.service = ThumbnailService(self.control, mpv_exe="", on_result=self.results, fail_cooldown=0.0)
        with patch("thumbs.resolve_mpv_exe", side_effect=thumbs.PlayerError("mpv not found")):
            self.service.request(str(self.video), 5.0, 1)
            failed = self.results.wait_for(lambda r: r["token"] == 1)
        self.assertFalse(failed["ok"])


if __name__ == "__main__":
    unittest.main()
