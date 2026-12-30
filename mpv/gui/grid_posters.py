"""Local library poster look-ahead. Only decoded images cross into the Qt render path."""
from collections import OrderedDict
import os
from pathlib import Path
import re
import threading
import time

from PySide6.QtCore import QIODevice, QSaveFile, QSize, Qt, QUrl
from PySide6.QtGui import QImage, QImageReader
from PySide6.QtQuick import QQuickImageProvider


RAM_LIMIT = 32 * 1024 * 1024
# A bounded handoff keeps a selected decoded image alive until Qt can ask
# for it, even if a decoder evicts its ordinary RAM entry in the meantime.
HANDOFF_LIMIT = 4 * 1024 * 1024
DISK_LIMIT = 96 * 1024 * 1024
SAVE_IDLE_SECONDS = 0.3
_POSTER = re.compile(r"poster_(?:en_)?(?:movie_)?[0-9]+[.]jpg")
_THUMBNAIL = re.compile(r"poster_(?:en_)?(?:movie_)?[0-9]+-[0-9]+-[0-9]+-[0-9]+[.]jpg")


def poster_window(rows, first, end, columns, ahead):
    """Nearest row first. The sign of ahead selects the scrolling direction."""
    first = max(0, first)
    end = max(first, end)
    count = min(3, abs(ahead)) * columns
    if ahead < 0:
        upcoming = reversed(rows[max(0, first - count):first])
    else:
        upcoming = rows[end:end + count]
    return [v["posterUrl"] for v in upcoming if v.get("posterUrl")]


class GridPosters:
    def __init__(self, image_dir):
        self.root = image_dir
        self.folder = image_dir / "grid-v1"
        self._changed = threading.Condition()
        self._pending = []
        self._window = set()
        self._workers = []
        self._limit = min(5, max(1, (os.cpu_count() or 2) - 1))
        self._busy = set()
        self._closed = False
        self._images = OrderedDict()
        self._by_name = {}
        self._bytes = 0
        self._handoff = OrderedDict()
        self._handoff_bytes = 0
        self._unsaved = {}
        self._save_after = 0
        self._files = None
        self._disk_bytes = 0

    def schedule(self, urls, width, *, refresh=False):
        with self._changed:
            if self._closed:
                return
            keys = dict.fromkeys((url, width) for url in urls) if 128 <= width <= 512 else {}
            # Adjacent windows overlap by up to two rows. Recheck a RAM hit when
            # it re-enters the window or the model changes, not at every step.
            fresh, validate = [], []
            for key in keys:
                if key in self._busy:
                    continue
                if key not in self._images:
                    fresh.append(key)
                elif refresh or key not in self._window:
                    validate.append(key)
            self._window = set(keys)
            self._pending = fresh + validate
            self._save_after = time.monotonic() + SAVE_IDLE_SECONDS
            limit = min(self._limit, len(self._pending))
            while len(self._workers) < limit:
                worker = threading.Thread(target=self._run, args=(not self._workers,),
                                          name="grid-posters", daemon=True)
                self._workers.append(worker)
                worker.start()
            self._changed.notify_all()

    def stop(self):
        with self._changed:
            self._closed = True
            self._pending.clear()
            self._window.clear()
            self._images.clear()
            self._by_name.clear()
            self._handoff.clear()
            self._handoff_bytes = 0
            self._unsaved.clear()
            self._bytes = 0
            self._changed.notify_all()
        for worker in self._workers:
            worker.join()

    def source(self, url, width):
        with self._changed:
            key = (url, width)
            name = self._images.get(key)
            if not name:
                return url
            self._images.move_to_end(key)
            # The source binding and Qt's provider call are separate. A
            # concurrent decoder can evict between them. Retain the already
            # decoded image (no pixel copy) for a bounded recent handoff.
            image = self._by_name[name]
            if name in self._handoff:
                self._handoff.move_to_end(name)
            elif image.sizeInBytes() > HANDOFF_LIMIT:
                # An unusual oversized aspect ratio cannot be handed off
                # within the memory budget; let Qt decode the original.
                return url
            else:
                self._handoff[name] = image
                self._handoff_bytes += image.sizeInBytes()
                while self._handoff_bytes > HANDOFF_LIMIT:
                    _, evicted = self._handoff.popitem(last=False)
                    self._handoff_bytes -= evicted.sizeInBytes()
            return "image://grid/" + name

    def image(self, name):
        with self._changed:
            return self._by_name.get(name) or self._handoff.get(name) or QImage()

    def _discard(self, key):
        name = self._images.pop(key, None)
        if name:
            self._bytes -= self._by_name.pop(name).sizeInBytes()
            self._unsaved.pop(name, None)

    def _run(self, writer):
        # One decoder also persists thumbnails during idle time. Never queue pixel
        # copies for disk: eviction drops the corresponding write request too.
        while True:
            with self._changed:
                while not self._closed and not self._pending:
                    if writer and self._unsaved and not self._busy:
                        delay = self._save_after - time.monotonic()
                        if delay <= 0:
                            break
                        self._changed.wait(delay)
                    else:
                        self._changed.wait()
                if self._closed:
                    return
                if self._pending:
                    key = self._pending.pop(0)
                    self._busy.add(key)
                else:
                    key = None
                    name, _ = self._unsaved.popitem()
                    image = self._by_name[name]
            try:
                if key:
                    self._prepare(*key)
                else:
                    self._save(self.folder / name, image)
            except (OSError, ValueError):
                # Missing or locked originals are handled by the normal Poster fallback.
                continue
            finally:
                if key:
                    with self._changed:
                        self._busy.discard(key)
                        # The last job may finish long after schedule(). Start the
                        # idle period here so writing cannot race the first frames.
                        if not self._busy and not self._pending and self._unsaved:
                            self._save_after = time.monotonic() + SAVE_IDLE_SECONDS
                            self._changed.notify_all()

    def _prepare(self, url, width):
        source = Path(QUrl(url).toLocalFile())
        if source.parent != self.root or not _POSTER.fullmatch(source.name):
            return
        key = (url, width)
        try:
            info = source.stat()
        except OSError:
            with self._changed:
                self._discard(key)
            return
        name = f"{source.stem}-{info.st_mtime_ns}-{info.st_size}-{width}.jpg"
        with self._changed:
            if self._images.get(key) == name:
                return
            self._discard(key)
        target = self.folder / name
        image = QImage(str(target)) if target.is_file() else QImage()
        save = image.isNull()
        if save:
            reader = QImageReader(str(source))
            size = reader.size()
            if size.isEmpty():
                return
            scaled = size.scaled(QSize(width, width * 3 // 2), Qt.KeepAspectRatioByExpanding)
            if scaled.width() < size.width():
                reader.setScaledSize(scaled)
            image = reader.read()
        if image.isNull() or image.sizeInBytes() > RAM_LIMIT:
            return
        with self._changed:
            if self._closed:
                return
            if name in self._by_name:
                return
            self._by_name[name] = image
            self._images[key] = name
            self._bytes += image.sizeInBytes()
            if save:
                self._unsaved[name] = None
            while self._bytes > RAM_LIMIT:
                self._discard(next(iter(self._images)))

    def _save(self, target, image):
        self.folder.mkdir(exist_ok=True)
        out = QSaveFile(str(target))
        if out.open(QIODevice.WriteOnly) and image.save(out, "JPEG", 90) and out.commit():
            self._trim(target)

    def _trim(self, target):
        if self._files is None:
            files = []
            for path in self.folder.glob("poster_*.jpg"):
                if not _THUMBNAIL.fullmatch(path.name):
                    continue
                info = path.stat()
                files.append((info.st_mtime_ns, path, info.st_size))
            self._files = OrderedDict((path, size) for _, path, size in sorted(files))
            self._disk_bytes = sum(self._files.values())
        size = target.stat().st_size
        self._disk_bytes += size - self._files.get(target, 0)
        self._files[target] = size
        while self._disk_bytes > DISK_LIMIT:
            path = next(iter(self._files))
            path.unlink(missing_ok=True)
            self._disk_bytes -= self._files.pop(path)


class PosterProvider(QQuickImageProvider):
    """Synchronous RAM hits or recent handoffs; QML owns original-file fallback."""

    def __init__(self, model):
        super().__init__(QQuickImageProvider.Image)
        self.model = model

    def requestImage(self, name, size, requestedSize):
        image = self.model.posters.image(name)
        size.setWidth(image.width())
        size.setHeight(image.height())
        return image
