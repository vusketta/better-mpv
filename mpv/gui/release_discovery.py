"""On-demand public calendars. Network workers never access Qt models or the journal."""
from datetime import date, timedelta
from html import unescape
import re
import sqlite3
import threading
import time
from urllib.parse import urlencode

from PySide6.QtCore import QObject, QDateTime, QTime, QDate, QTimer, QTimeZone, Signal, Slot, Property

import anilist
import card_links
from i18n import tr
from series_status import air_date
from tmdb import http_json, TMDB_BASE


AIRINGS = """query($low:Int!, $high:Int!, $page:Int!) {
 Page(page:$page,perPage:40) {
   pageInfo { hasNextPage }
   airingSchedules(airingAt_greater:$low,airingAt_lesser:$high,sort:TIME) {
     episode airingAt media { id title { romaji english } format isAdult episodes
       description(asHtml:false) countryOfOrigin genres }
   }
 }
}"""
PREMIERES = """query($low:FuzzyDateInt!, $high:FuzzyDateInt!, $page:Int!) {
 Page(page:$page,perPage:40) {
   pageInfo { hasNextPage }
   media(type:ANIME,startDate_greater:$low,startDate_lesser:$high,sort:START_DATE,
         format_in:[TV,TV_SHORT,ONA],isAdult:false) {
     id title {romaji english} startDate {year month day} nextAiringEpisode {airingAt episode}
     description(asHtml:false) countryOfOrigin genres format isAdult
   }
 }
}"""


def bounds(day, zone):
    def midnight(d):
        return QDateTime(QDate(d.year, d.month, d.day), QTime(0, 0), zone).toSecsSinceEpoch()
    return midnight(day), midnight(day + timedelta(days=1))


def anime_page(day, upcoming, page, zone, english):
    if upcoming:
        low = int((day - timedelta(days=2)).strftime("%Y%m%d"))
        high = int((day + timedelta(days=92)).strftime("%Y%m%d"))
    else:
        start, high = bounds(day, zone)
        low = start - 1
    data = anilist.request(PREMIERES if upcoming else AIRINGS, dict(low=low, high=high, page=page))["Page"]
    rows = []
    for item in data["media" if upcoming else "airingSchedules"]:
        media = item if upcoming else item.get("media")
        if not media or media.get("isAdult") or media.get("format") not in ("TV", "TV_SHORT", "ONA"):
            continue
        episode = 1 if upcoming else item.get("episode")
        air = (item.get("nextAiringEpisode") or {}) if upcoming else item
        stamp = air.get("airingAt") if air.get("episode") == episode else None
        clock = ""
        if stamp:
            local = QDateTime.fromSecsSinceEpoch(stamp, zone)
            when = local.date().toPython()
            clock = local.toString("HH:mm")
        elif upcoming:
            try:
                when = date(**item["startDate"])
            except (TypeError, ValueError):
                continue
        else:
            continue
        if not day <= when <= day + timedelta(days=89 if upcoming else 0):
            continue
        names = media["title"]
        title = (names.get("english") if english else "") or names.get("romaji") or names.get("english")
        if not title or not episode or type(media.get("id")) is not int or not 0 < media["id"] < 2**31:
            continue
        rows.append(dict(title=title, episode=episode, day=when.isoformat(), clock=clock, kind="anime",
                         premiere=episode == 1, finale=episode == media.get("episodes"), source="AniList",
                         ref=media["id"], country=media.get("countryOfOrigin") or "",
                         genres=", ".join(media.get("genres") or []),
                         description=unescape(re.sub("<[^>]+>", "", media.get("description") or ""))[:1800]))
    return rows, data["pageInfo"]["hasNextPage"]


def series_page(day, upcoming, page, token, english):
    field = "first_air_date" if upcoming else "air_date"
    end = day + timedelta(days=89 if upcoming else 0)
    params = {field + ".gte": day.isoformat(), field + ".lte": end.isoformat(), "page": page,
              "language": "en-US" if english else "ru-RU", "include_adult": "false",
              "sort_by": "first_air_date.asc" if upcoming else "popularity.desc"}
    data = http_json(TMDB_BASE + "/discover/tv?" + urlencode(params), {"Authorization": "Bearer " + token})
    rows = []
    for item in data["results"]:
        countries = item.get("origin_country") or []
        if item.get("adult") or not item.get("name") or type(item.get("id")) is not int or not 0 < item["id"] < 10**9:
            continue
        if 16 in (item.get("genre_ids") or []) and "JP" in countries:
            continue  # Japanese animation comes from the episode feed.
        first = air_date(item.get("first_air_date"))
        when = first if upcoming else day.isoformat()
        if not when or not day.isoformat() <= when <= end.isoformat():
            continue
        rows.append(dict(title=item["name"], day=when, clock="", kind="series", ref=item["id"],
                         episode=0, premiere=first == when, finale=False, source="TMDB",
                         description=(item.get("overview") or "")[:1800], country=", ".join(countries), genres=""))
    return rows, page < min(500, data["total_pages"])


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
        self.active = False
        self.serial = 0
        self.pending = None
        self.state = {}

    @Property("QVariantMap", notify=changed)
    def data(self):
        return self.state

    @Slot(str, int, result=str)
    def existing(self, kind, ref):
        url = self.source_url(kind, ref)
        entry_id = self.catalog_key(kind, ref)
        if not entry_id:
            return ""
        links = self.app.journal.options.get("anime_links", {})
        for key, show in self.app._built_by_id.items():
            if show.get("kind") != kind:
                continue
            if key == entry_id or show.get("linked_id") == entry_id or show.get("manual_url") == url:
                return key
            if kind == "anime":
                if (links.get(key) or links.get(show.get("linked_id")) or {}).get("media") == ref:
                    return key
            elif (self.app.tmdb.cached(show) or {}).get("tmdb_id") == ref:
                return key
        return ""

    @staticmethod
    def source_url(kind, ref):
        base = "https://anilist.co/anime/" if kind == "anime" else "https://www.themoviedb.org/tv/"
        return base + str(ref)

    @classmethod
    def catalog_key(cls, kind, ref):
        if type(ref) is not int or ref < 1:
            return ""
        if kind == "anime" and ref < 2**31:
            return f"manual:anilist-{ref}"
        if kind == "series" and ref < 10**9:
            return card_links.pick_key(kind, cls.source_url(kind, ref))
        return ""

    @Slot(str, int, result=bool)
    def plan(self, kind, ref):
        row = next((r for r in self.state.get("rows", []) if r["kind"] == kind and r["ref"] == ref), None)
        if not row or self.existing(kind, ref):
            return False
        url = self.source_url(kind, ref)
        entry = self.catalog_key(kind, ref)
        title = str(row.get("title") or "").strip()[:200]
        if (not entry or not title or any(item["url"] == url or item["id"] == entry
                                          for item in self.app.journal.manual_entries())):
            return False
        try:
            self.app.journal.ensure_catalog_entry(entry, kind, title)
        except sqlite3.Error:
            self.app.toast.emit(tr('Не удалось сохранить запись'), "error")
            return False
        self.app._reload_library()
        self.app.toast.emit(tr('Добавлено в библиотеку'), "success")
        if kind == "anime":
            # A new manual title has no files. The user can adjust the offset once linked.
            self.app._store_anime_link(entry, None, dict(media=ref, first=1, season=1, episode=1,
                                                         localSeason=1, localEpisode=1))
        return bool(entry)

    @Slot()
    def cancel(self):
        self.serial += 1
        self.timer.stop()
        self.pending = None
        self.state = {}
        self.changed.emit()

    @Slot(str, bool, str, int, bool)
    def load(self, selected, upcoming, kind, page, force):
        try:
            day = date.fromisoformat(selected)
        except ValueError:
            return
        if not 1 <= page <= 500 or kind not in ("", "series", "anime") or not 1971 <= day.year <= 2099:
            return
        self.serial += 1
        self.pending = None
        self.timer.stop()
        zone = QTimeZone.systemTimeZone()
        key = (day, upcoming, kind, page, bytes(zone.id()), self.app.languageId)
        saved, state = self.cache.get(key, (0, {}))
        self.state = dict(state)
        if not self.app.features["online"]:
            self.state["offline"] = True
        elif force or time.monotonic() - saved >= 1800 or not state:
            self.state["loading"] = True
            self.pending = (self.serial, key, zone)
            self.timer.start(300)
        self.changed.emit()

    def start(self):
        if self.active or not self.pending or not self.app.features["online"] or self.app._closing:
            return
        serial, key, zone = self.pending
        self.pending = None
        self.active = True
        day, upcoming, kind, page, _, language = key
        token = self.app.tmdb._token() if kind != "anime" else ""
        old = self.cache.get(key, (0, {}))[1]

        def worker():
            rows, errors, pages = [], [], {}
            for source in ("anime", "series"):
                if kind and source != kind:
                    continue
                if serial != self.serial:
                    break
                try:
                    if source == "anime":
                        batch, extra = anime_page(day, upcoming, page, zone, language == "en")
                    elif token:
                        batch, extra = series_page(day, upcoming, page, token, language == "en")
                    else:
                        batch = None
                except Exception:
                    batch = None
                if batch is None:
                    errors.append("AniList" if source == "anime" else ("TMDB" if token else "token"))
                    batch = [r for r in old.get("rows", []) if r["kind"] == source]
                    extra = old.get("pages", {}).get(source, False)
                rows.extend(batch)
                pages[source] = extra
            rows.sort(key=lambda r: (r["day"], r["clock"] or "99", r["title"].casefold()))
            try:
                state = dict(rows=rows, errors=errors, more=any(pages.values()), pages=pages)
                self.completed.emit((serial, key, state))
            except RuntimeError:
                pass

        threading.Thread(target=worker, daemon=True, name="release-discovery").start()

    def finish(self, result):
        self.active = False
        serial, key, state = result
        if serial == self.serial and self.app.features["online"] and not self.app._closing:
            self.state = state
            if not state["errors"] or state["rows"]:
                if len(self.cache) >= 32:
                    self.cache.pop(next(iter(self.cache)))
                saved = time.monotonic() if not state["errors"] else -1800
                self.cache[key] = (saved, state)
            self.changed.emit()
        if self.pending and not self.timer.isActive():
            self.start()
