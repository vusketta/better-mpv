"""Only provider-confirmed, one-hop anime relations of titles the user marked.

Worker inputs are immutable ID batches. Workers never touch Qt models, journals,
or file paths. No public/trending/similar-title endpoint is a fallback.
"""
from datetime import timedelta
import sqlite3
import threading
import time

from PySide6.QtCore import QObject, QDateTime, QTimer, QTimeZone, Signal, Slot, Property

import anilist
import card_links
import release_calendar as calendar
from i18n import tr

RELATIONS = """query($ids:[Int!]!) {
  Page(page:1,perPage:8) {
    media(id_in:$ids,type:ANIME) {
      id
      relations { edges {
        relationType(version:3)
        node { id type format isAdult status title { romaji english }
               nextAiringEpisode { airingAt episode } startDate { year month day } }
      } }
    }
  }
}"""
RELATION_LABELS = {
    "SEQUEL": "Продолжение", "PREQUEL": "Приквел", "PARENT": "Основной тайтл",
    "SIDE_STORY": "Дополнительная история", "SPIN_OFF": "Спин-офф",
    "SAME_UNIVERSE": "Одна вселенная",
}
FORMATS = {"TV", "TV_SHORT", "ONA", "OVA", "SPECIAL"}
BATCH_SIZE = 8
MAX_SEEDS = 48
MAX_CACHE = 256
FRESH = 6 * 3600
MAX_STALE = 7 * 86400
RETRY = 600
ROUND_DELAY = 60


def valid_id(value):
    return type(value) is int and 0 < value < 2**31


def fetch_relations(ids):
    """Return sanitized next-airing facts keyed by the requested seed ID."""
    ids = tuple(dict.fromkeys(i for i in ids if valid_id(i)))
    if not ids or len(ids) > BATCH_SIZE:
        return {}
    response = anilist.request(RELATIONS, {"ids": list(ids)})["Page"]["media"]
    if not isinstance(response, list):
        raise ValueError("Invalid AniList relations")
    result = {}
    for parent in response:
        if not isinstance(parent, dict) or parent.get("id") not in ids or not valid_id(parent.get("id")):
            continue
        parent_id = parent["id"]
        relation = parent.get("relations")
        edges = relation.get("edges") if isinstance(relation, dict) else None
        if not isinstance(edges, list):
            continue
        rows = []
        for edge in edges[:120]:
            if (not isinstance(edge, dict) or not isinstance(edge.get("relationType"), str)
                    or edge["relationType"] not in RELATION_LABELS):
                continue
            node = edge.get("node")
            if (not isinstance(node, dict) or not valid_id(node.get("id")) or node["id"] == parent_id
                    or node.get("type") != "ANIME" or node.get("isAdult") is not False
                    or not isinstance(node.get("format"), str) or node["format"] not in FORMATS
                    or node.get("status") not in ("RELEASING", "NOT_YET_RELEASED")):
                continue
            names = node.get("title")
            if not isinstance(names, dict):
                continue
            names = {language: value.strip()[:200] for language, value in names.items()
                     if language in ("romaji", "english") and isinstance(value, str) and value.strip()}
            if not names:
                continue
            airing = node.get("nextAiringEpisode")
            stamp, episode = (airing.get("airingAt"), airing.get("episode")) if isinstance(airing, dict) else (None, None)
            day = ""
            if not (type(stamp) is int and 0 < stamp < 4102444800
                    and type(episode) is int and 0 < episode <= 99999):
                day = anilist.premiere_day(node)
                if not day:
                    continue
                stamp, episode = 0, 1
            rows.append(dict(ref=node["id"], names=names, relation=edge["relationType"],
                             stamp=stamp, episode=episode, day=day))
        result[parent_id] = rows
    return result


def related_rows(seeds, cache, *, excluded, zone, language, now=None):
    """Project cached facts onto the current interests; deduplicate exact IDs."""
    now = time.time() if now is None else now
    today = QDateTime.fromSecsSinceEpoch(int(now), zone).date().toPython()
    earliest = (today - timedelta(days=1)).isoformat()
    latest = (today + timedelta(days=89)).isoformat()
    found = {}
    for seed, title in seeds.items():
        updated, rows = cache.get(seed, (0, ()))
        if not 0 <= now - updated <= MAX_STALE:
            continue
        for item in rows:
            ref = item["ref"]
            if ref in excluded or ref in seeds:
                continue
            stamp = item["stamp"]
            local = QDateTime.fromSecsSinceEpoch(stamp, zone) if stamp else None
            day = local.date().toPython().isoformat() if local else item["day"]
            clock = local.toString("HH:mm") if local else ""
            if not earliest <= day <= latest:
                continue
            if ref in found:
                # The freshest source wins if provider dates changed; provenance remains exact.
                if found[ref][0] >= updated:
                    continue
            names = item["names"]
            name = names.get("english" if language == "en" else "romaji") or next(iter(names.values()))
            found[ref] = (updated, dict(
                showId="", title=name, poster="", kind="anime", related=True, ref=ref,
                day=day, clock=clock, timestamp=stamp, episode=item["episode"],
                season=0, localSeason=0, localEpisode=0, path="", started=False, finished=False, aired=False,
                stale=now - updated >= FRESH, relation=RELATION_LABELS[item["relation"]], seedTitle=title,
                source="AniList", premiere=item["episode"] == 1))
    return sorted((entry[1] for entry in found.values()),
                  key=lambda r: (r["day"], r["clock"] or "99", r["title"].casefold(), r["ref"]))


class Discovery(QObject):
    changed = Signal()
    completed = Signal(object)

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.completed.connect(self.finish)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.start)
        self.cache = {}
        self.failed_until = 0
        self.active = False
        self.opened = False
        self.serial = 0
        self.pending = ()
        self.state = {}
        self.signature = ()
        self.requested = set()
        self.round_started = time.monotonic()

    @Property("QVariantMap", notify=changed)
    def data(self):
        return self.state

    def _context(self):
        opts = calendar.interest_options(self.app.journal.options)
        links = opts.get("anime_links")
        prefs = opts.get("release_tracking") or {}
        # Remember both vetoes and formerly followed catalog IDs. A deleted
        # title must not be reintroduced by the suggestions worker.
        excluded = set()
        for key in prefs:
            if key.startswith("anilist:") or key.startswith("manual:anilist-"):
                suffix = key.rsplit(":", 1)[-1].removeprefix("anilist-")
                if suffix.isascii() and suffix.isdecimal() and len(suffix) <= 10:
                    excluded.add(int(suffix))
        seeds, missing = {}, 0
        ranked = []
        for key, show in self.app._built_by_id.items():
            if show.get("kind") != "anime":
                continue
            meta = self.app.tmdb.cached(show) or {}
            view = self.app._by_id.get(key, {})
            media = calendar.anilist_identity(show, links)
            reason = calendar.interest_reason(show, meta, opts, view=view)
            if media and (reason or calendar.preference(show, meta, prefs, links) is False):
                excluded.add(media)
            if not reason:
                continue
            if media:
                order = {"follow": 0, "watchlist": 1, "saved": 2, "watched": 3, "rating": 4}
                ranked.append((order.get(reason, 9), media, view.get("displayTitle") or show.get("folder") or ""))
            else:
                missing += 1
        for _, media, title in sorted(ranked):
            seeds.setdefault(media, title)
        return seeds, excluded, missing

    def _publish(self, seeds, excluded, missing):
        online = bool(self.app.features["online"])
        zone = QTimeZone.systemTimeZone()
        now = time.time()
        state = dict(rows=related_rows(seeds, self.cache, excluded=excluded, zone=zone,
                                       language=self.app.languageId, now=now),
                     loading=online and (bool(self.pending) or self.active),
                     offline=not online, errors=["AniList"] if self.failed_until > time.monotonic() else [],
                     seeds=len(seeds), unbound=missing,
                     remaining=sum(1 for media in seeds if not 0 <= now - self.cache.get(media, (0, ()))[0] < FRESH))
        if state != self.state:
            self.state = state
            self.changed.emit()

    @Slot(bool)
    def setActive(self, opened):
        if self.opened == opened:
            return
        self.opened = opened
        if opened:
            self.requested.clear()
            self.refresh(False)
        else:
            self.cancel()

    def sync(self):
        if self.opened and not self.app._closing:
            self.refresh(False)

    @Slot(bool)
    def refresh(self, force=False):
        if not self.opened or self.app._closing:
            return
        seeds, excluded, missing = self._context()
        signature = tuple(seeds)
        if signature != self.signature:
            if set(self.signature) - set(signature):
                # Stop the old request at the next batch boundary and discard late results.
                self.serial += 1
                self.pending = ()
                self.timer.stop()
                self.requested.clear()
            else:
                self.requested.intersection_update(seeds)
            self.signature = signature
        if not self.app.features["online"]:
            self.pending = ()
            self.timer.stop()
        elif force:
            self.requested.clear()
            self.round_started = time.monotonic()
            self.failed_until = 0  # manual retry still uses the shared AniList limiter
            # Recheck at most one bounded batch set, including previously cached seeds.
            ordered = sorted(seeds, key=lambda media: self.cache.get(media, (0, ()))[0])
            self.pending = tuple(ordered[:MAX_SEEDS])
            self.requested.update(self.pending)
            self.timer.start(250)
        elif not self.active and not self.pending and self.failed_until <= time.monotonic():
            monotonic = time.monotonic()
            elapsed = monotonic - self.round_started
            # A large marked library must not be stranded after its first
            # 48-seed pass. Rotate bounded batches after a short cooldown.
            if (self.failed_until or elapsed >= FRESH or
                    len(self.requested) >= MAX_SEEDS and elapsed >= ROUND_DELAY):
                self.requested.clear()
                self.failed_until = 0
                self.round_started = monotonic
            now = time.time()
            # On every fresh opening rotate toward seeds not yet cached.
            needed = [media for media in seeds if media not in self.requested
                      and not 0 <= now - self.cache.get(media, (0, ()))[0] < FRESH]
            budget = max(0, MAX_SEEDS - len(self.requested))
            self.pending = tuple(needed[:budget])
            if self.pending:
                self.requested.update(self.pending)
                self.timer.start(250)
        self._publish(seeds, excluded, missing)

    @Slot()
    def cancel(self):
        self.serial += 1
        self.timer.stop()
        self.pending = ()
        self.signature = ()
        self.requested.clear()
        if self.state:
            self.state = {}
            self.changed.emit()

    def start(self):
        if self.active or not self.pending or not self.opened or not self.app.features["online"] or self.app._closing:
            return
        eligible, _, _ = self._context()
        ids = tuple(i for i in self.pending if i in eligible)
        self.pending = ()
        if not ids:
            self.refresh(False)
            return
        self.active = True
        serial = self.serial

        def worker():
            values, error_delay = {}, 0
            for index in range(0, len(ids), BATCH_SIZE):
                if serial != self.serial:
                    break
                batch = ids[index:index + BATCH_SIZE]
                try:
                    response = fetch_relations(batch)
                    values.update(response)
                    if set(response) != set(batch):
                        error_delay = max(error_delay, RETRY)
                except anilist.RateLimited as exc:
                    error_delay = max(error_delay, exc.retry_after)
                    break
                except Exception:
                    # No fallback to recommendations on provider failure.
                    error_delay = max(error_delay, RETRY)
                    break
            try:
                self.completed.emit((serial, values, error_delay))
            except RuntimeError:
                pass

        threading.Thread(target=worker, daemon=True, name="release-relations").start()

    def finish(self, result):
        self.active = False
        serial, values, error_delay = result
        if serial == self.serial and self.opened and self.app.features["online"] and not self.app._closing:
            eligible, _, _ = self._context()
            now = time.time()
            self.cache.update({key: (now, value) for key, value in values.items() if key in eligible})
            if len(self.cache) > MAX_CACHE:
                obsolete = sorted(self.cache, key=lambda key: self.cache[key][0])
                for key in obsolete[:len(self.cache) - MAX_CACHE]:
                    self.cache.pop(key)
            if error_delay:
                self.failed_until = time.monotonic() + error_delay
            elif values:
                self.failed_until = 0
        if self.pending:
            self.start()
        self.refresh(False)

    @Slot(str, int, result=str)
    def existing(self, kind, ref):
        if not valid_id(ref) or kind not in ("series", "anime"):
            return ""
        for key, show in self.app._built_by_id.items():
            if show.get("kind") != kind:
                continue
            if kind == "anime":
                if calendar.anilist_identity(show, self.app.journal.options.get("anime_links")) == ref:
                    return key
            else:
                canonical = card_links.pick_key(kind, f"https://www.themoviedb.org/tv/{ref}")
                if (key == canonical or show.get("linked_id") == canonical
                        or show.get("manual_url") == f"https://www.themoviedb.org/tv/{ref}"
                        or (self.app.tmdb.cached(show) or {}).get("tmdb_id") == ref):
                    return key
        return ""

    def _candidate(self, ref):
        if not valid_id(ref):
            return None
        seeds, excluded, _ = self._context()
        return next((row for row in related_rows(seeds, self.cache, excluded=excluded,
                                                 zone=QTimeZone.systemTimeZone(), language=self.app.languageId)
                     if row["ref"] == ref), None)

    @Slot(str, int, result=bool)
    def plan(self, kind, ref):
        # A click on a current, independently verified candidate is the only way to add.
        row = self._candidate(ref) if kind == "anime" else None
        if not row:
            return False
        existing = self.existing(kind, ref)
        if existing:
            return self.app.setReleaseTracking(existing, True)
        entry = f"manual:anilist-{ref}"
        prefs = dict(self.app.journal.options.get("release_tracking", {}))
        links = dict(self.app.journal.options.get("anime_links", {}))
        prefs.update({entry: True, f"anilist:{ref}": True})
        links[entry] = dict(media=ref, first=1, season=1, episode=1, localSeason=1, localEpisode=1)
        try:
            self.app.journal.ensure_catalog_entry(entry, kind, row["title"])
            # Retain this actual provider fact during the transition from a
            # suggestion to a tracked title; refresh it via the normal client.
            cache = dict(self.app.journal.options.get("anilist_cache", {}))
            hint = dict(updated=0, times={})
            if row["timestamp"]:
                hint["times"][str(row["episode"])] = row["timestamp"]
            elif row["premiere"]:
                hint["premiere"] = row["day"]
            cache[str(ref)] = hint
            self.app.journal.save_options({"release_tracking": prefs, "anime_links": links,
                                           "anilist_cache": cache})
        except sqlite3.Error:
            self.app.toast.emit(tr('Не удалось сохранить запись'), "error")
            return False
        self.app._reload_library()
        self.app._anime_check = 0
        self.app._check_anime()
        self.app.optionsChanged.emit()
        self.app.toast.emit(tr('Добавлено в библиотеку'), "success")
        return True

    @Slot(int, result=bool)
    def hide(self, ref):
        if not self._candidate(ref):
            return False
        prefs = dict(self.app.journal.options.get("release_tracking", {}))
        prefs[f"anilist:{ref}"] = False
        return self.app._save("release_tracking", prefs)
