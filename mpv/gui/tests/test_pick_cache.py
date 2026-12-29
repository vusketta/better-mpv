"""Offline integration of provider responses, disk artwork and recommendation workers."""
from contextlib import closing
from dataclasses import replace
from io import BytesIO
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch, Mock

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage
import picks
import pick_cache as pc
from tmdb import MetadataService, ProviderError


def remote(i, *, poster=True):
    return {"displayTitle": f"Title {i}", "genres": ["Drama"], "url": f"https://www.themoviedb.org/tv/{i}",
            "posterUrl": f"https://image.tmdb.org/t/p/w342/test{i}.jpg" if poster else ""}


def request(number):
    return picks.Request(number, True, "series", "ru-RU", True, [], {}, (), (), frozenset(), 1)


def until(condition):
    limit = time.monotonic() + 3
    while not condition():
        if time.monotonic() >= limit:
            raise AssertionError("worker did not finish")
        time.sleep(.005)


class CacheTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.service = MetadataService({"control_dir": str(self.root)})

    def test_related_follows_official_api_one_call_typed_seed_and_anime_filter(self):
        service = self.service
        result = {"total_pages": 2, "results": [
            {"id": 10, "name": "Anime", "genre_ids": [16], "origin_country": ["JP"], "poster_path": "/a1.jpg"},
            {"id": 11, "name": "Adult", "genre_ids": [16], "origin_country": ["JP"], "adult": True},
            {"id": 12, "name": "Other", "genre_ids": [16], "origin_country": ["US"]},
            {"id": 13, "name": "Wrong type", "media_type": "movie", "genre_ids": [16], "origin_country": ["JP"]},
        ]}
        with patch.object(service, "_token", return_value="offline-test"), patch("tmdb.http_json", return_value=result) as api:
            cards, nxt = service.related_picks("tv", 123, anime=True, page=1, locale="ru-RU")
        api.assert_called_once()
        url = api.call_args.args[0]
        self.assertIn("/tv/123/recommendations?language=ru-RU&page=1", url)
        self.assertNotIn("offline-test", url)
        self.assertEqual(api.call_args.kwargs["timeout"], 4)
        self.assertEqual((len(cards), cards[0]["displayTitle"], nxt), (1, "Anime", 2))
        self.assertEqual(cards[0]["posterUrl"], "https://image.tmdb.org/t/p/w342/a1.jpg")
        self.assertEqual(cards[0]["genres"], ["Мультфильм"])

    def test_disk_pages_fresh_then_stale_on_network_failure_and_clear(self):
        def new_engine():
            engine = picks.Engine(self.service, lambda *args: None)
            engine.latest = 1
            return engine
        req = request(1)
        with patch.object(self.service, "discover_picks", return_value=([remote(5)], 0)) as api:
            self.assertEqual(new_engine()._build(req)[0][0]["title"], "Title 5")
            self.assertEqual(new_engine()._build(req)[0][0]["title"], "Title 5")
            api.assert_called_once()
        path = self.service.cache_dir / pc.META_NAME
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("UPDATE pages SET stamp=?", (time.time() - pc.FRESH - 5,))
        with patch.object(self.service, "discover_picks", side_effect=ProviderError("offline")) as broken:
            self.assertEqual(new_engine()._build(req)[0][0]["title"], "Title 5")
            broken.assert_called_once()
        self.service.clear_cache()
        self.assertFalse(path.exists())

    def test_impression_rotation_across_process_lifetimes_and_reset(self):
        local = [dict(id=f"show:{i:012x}", kind="series", displayTitle=str(i),
                      genres=["Drama" if i < 3 else "Horror"]) for i in range(20)]
        req = replace(request(1), external=False, views=local, favorites=("Drama",))
        a = picks.Engine(self.service, lambda *args: None)
        a.latest = 1
        cards, _, _ = a._build(req)
        a.accepted(req, cards)
        until(lambda: not a.impressions.writing)
        b = picks.Engine(self.service, lambda *args: None)
        b.latest = 1
        next_cards, _, _ = b._build(req)
        self.assertFalse({x["key"] for x in cards} & {x["key"] for x in next_cards})
        with closing(sqlite3.connect(self.service.cache_dir / pc.META_NAME)) as db:
            data, = db.execute("SELECT data FROM impressions").fetchone()
        self.assertNotIn("show:", data)
        self.assertNotIn("Drama", data)
        b.restart(False, "series")
        until(lambda: not b.impressions.writing)
        self.assertFalse(b.impressions.snapshot((False, "series")))

    def test_images_validate_content_and_are_atomic_and_epoch_fenced(self):
        service = self.service
        data = QImage(10, 15, QImage.Format_RGB32)
        data.fill(0x006e72)
        buffer = QBuffer()
        buffer.open(QIODevice.WriteOnly)
        self.assertTrue(data.save(buffer, "PNG"))
        raw = bytes(buffer.data())
        source = "https://image.tmdb.org/t/p/w342/test.png"
        filename = "pick-w342-test.png"
        target = service.image_dir / filename
        with patch("pick_cache.read_art_bytes", return_value=b"<html>not an image</html>") as read:
            self.assertFalse(pc.download_art(service, source, filename, 0))
            read.return_value = raw
            self.assertTrue(pc.download_art(service, source, filename, 0))
            self.assertEqual(target.read_bytes(), raw)
            self.assertFalse(pc.download_art(service, source, "../test.png", 0))
            self.assertFalse(pc.download_art(service, "https://example.org/a.png", filename, 0))
            service.clear_cache()
            self.assertFalse(pc.download_art(service, source, filename, 0))
            self.assertFalse(target.exists())

    def test_all_metadata_before_images_bounded_workers_failure_recovers_and_disk_hit(self):
        rows = [remote(i) for i in range(1, picks.BATCH + 1)]
        got, release, blocked = threading.Event(), threading.Event(), threading.Event()
        emitted, callbacks, calls = [], [], []
        counter = threading.Lock()
        threads = [0, 0]
        def download(service, source, filename, epoch):
            with counter:
                calls.append(source)
                threads[0] += 1
                threads[1] = max(threads)
                if threads[0] == 3:
                    blocked.set()
            try:
                release.wait(3)
                if "test1." in source:
                    raise ValueError("synthetic decoder exception")
                service.image_dir.mkdir(parents=True, exist_ok=True)
                (service.image_dir / filename).write_bytes(b"synthetic stub after validated download")
                return True
            finally:
                with counter:
                    threads[0] -= 1
        def emit(*args):
            emitted.append(args)
            got.set()
        engine = picks.Engine(self.service, emit, lambda *args: callbacks.append(args))
        try:
            with patch.object(self.service, "discover_picks", return_value=(rows, 0)), patch("pick_cache.download_art", side_effect=download):
                engine.submit(request(1))
                self.assertTrue(got.wait(2))
                cards = emitted[0][1]
                self.assertEqual(len(cards), picks.BATCH)
                self.assertTrue(all(not c["poster"] and c["posterSource"] for c in cards))
                self.assertFalse(calls, "metadata must never depend on image downloads")
                engine.art.schedule(cards)
                self.assertTrue(blocked.wait(1))
                self.assertFalse(callbacks)
                engine.art.schedule(cards)  # coalesces in-flight URLs
                release.set()
                until(lambda: not engine.art.workers)
                self.assertEqual(len(calls), picks.BATCH)
                self.assertEqual(threads[1], 3)
                self.assertEqual(len(callbacks), picks.BATCH - 1)
                self.assertFalse(engine.art.active)
                fresh = [dict(poster=remote(2)["posterUrl"])]
                engine.art.resolve(fresh)
                self.assertTrue(fresh[0]["poster"].startswith("file:"))
                self.assertEqual(fresh[0]["posterSource"], remote(2)["posterUrl"])
        finally:
            release.set()
            engine.close()
            until(lambda: not engine.running and not engine.art.workers)

    def test_returning_session_looks_beyond_an_entire_recent_first_page(self):
        def discover(*args, page, **kwargs):
            start = page * 10
            return [remote(i, poster=False) for i in range(start, start + picks.BATCH)], 2 if page == 1 else 0
        with patch.object(self.service, "discover_picks", side_effect=discover) as api:
            a = picks.Engine(self.service, lambda *args: None)
            a.latest = 1
            first, _, _ = a._build(request(1))
            a.accepted(request(1), first)
            until(lambda: not a.impressions.writing)
            b = picks.Engine(self.service, lambda *args: None)
            b.latest = 1
            second, _, _ = b._build(request(1))
            self.assertEqual(len(second), picks.BATCH)
            self.assertFalse({x["identity"] for x in first} & {x["identity"] for x in second})
            self.assertEqual([x.kwargs["page"] for x in api.call_args_list], [1, 2])

    def test_clear_while_provider_busy_cannot_repopulate_or_publish_from_old_generation(self):
        started, release = threading.Event(), threading.Event()
        emitted = []
        def discover(*args, **kwargs):
            started.set()
            release.wait(2)
            return [remote(3)], 2
        e = picks.Engine(self.service, lambda *args: emitted.append(args))
        try:
            with patch.object(self.service, "discover_picks", side_effect=discover) as api:
                e.submit(request(1))
                self.assertTrue(started.wait(1))
                self.service.clear_cache()
                release.set()
                until(lambda: not e.running)
                self.assertFalse(emitted)
                self.assertFalse((self.service.cache_dir / pc.META_NAME).exists())
                api.assert_called_once()
        finally:
            release.set()
            e.close()

    def test_art_eviction_preserves_unrelated_library_art(self):
        service = self.service
        service.image_dir.mkdir(parents=True)
        other = service.image_dir / "library.jpg"
        other.write_bytes(b"protected")
        for i in range(6):
            (service.image_dir / f"pick-w342-{i}.jpg").write_bytes(b"thumb")
        q = pc.PosterQueue(service, lambda *args: None)
        with patch("pick_cache.ART_FILES", 4), patch("pick_cache.ART_BYTES", 15):
            q._trim()
        self.assertEqual(len(list(service.image_dir.glob("pick-w342-*"))), 3)
        self.assertEqual(other.read_bytes(), b"protected")

    def test_art_reuses_tls_per_worker_and_never_redirects_or_bypasses_proxy(self):
        def response(data, status):
            raw = BytesIO(data)
            raw.status = status
            return raw
        url = "https://image.tmdb.org/t/p/w342/demo.jpg"
        connection = Mock()
        connection.getresponse.side_effect = [response(b"1", 200), response(b"2", 200), response(b"no", 302)]
        with patch("pick_cache._transport", threading.local()), patch("pick_cache.urllib.request.getproxies", return_value={}), \
                patch("pick_cache.http.client.HTTPSConnection", return_value=connection) as connect:
            self.assertEqual(pc.read_art_bytes(url), b"1")
            self.assertEqual(pc.read_art_bytes(url), b"2")
            self.assertEqual(pc.read_art_bytes(url), b"")
            self.assertEqual(pc.read_art_bytes("https://example.org/a.jpg"), b"")
            connect.assert_called_once_with("image.tmdb.org", timeout=4)
            self.assertEqual(connection.request.call_count, 3)
            self.assertEqual(connection.request.call_args.args, ("GET", "/t/p/w342/demo.jpg"))
        with patch("pick_cache._transport", threading.local()), \
                patch("pick_cache.urllib.request.getproxies", return_value={"https": "http://proxy.invalid"}), \
                patch("pick_cache.http.client.HTTPSConnection") as direct, patch("pick_cache.urllib.request.build_opener") as proxy:
            proxy.return_value.open.return_value = response(b"proxy", 200)
            self.assertEqual(pc.read_art_bytes(url), b"proxy")
            direct.assert_not_called()
            self.assertIsInstance(proxy.call_args.args[0], type)
