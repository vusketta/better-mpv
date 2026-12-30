"""Qt bindings for the local journal, library facets and episode transitions."""
import i18n
import picture
import series_tracks
import card_links
import backlog
from i18n import tr
import re
import sqlite3
import picks
import pick_feedback as feedback
from tmdb import genre_key, canonical_pick_genres, pick_filter_genre_choices, canonical_pick_age
import time
from datetime import date

from PySide6.QtCore import QObject, Property, Qt, Signal, Slot

from config import parse_bool
from player import SUB_DEFAULTS
from journal import Journal, match_track, preference
from media import normalize_key
import spoilers
from theme import DEFAULT_THEME, ThemeBackend
from release_notifications import CHANNELS


class PersonalBridge(QObject):
    languageChanged = Signal()
    optionsChanged = Signal()
    filtersChanged = Signal()
    filterSelectionChanged = Signal()
    activityChanged = Signal()
    countdownChanged = Signal()
    spoilersChanged = Signal()

    picksReady = Signal(int, "QVariantList", str, int)
    _picksResult = Signal(int, object, str, int)
    picksProgress = Signal(int, "QVariantList")
    _picksProgress = Signal(int, object)
    pickPosterReady = Signal(str, str, str)
    _pickArtResult = Signal(int, str, str, str)
    pickOverviewReady = Signal(int, str, str, str, str)
    _pickOverviewResult = Signal(int, int, str, str, str, str)

    @Property(int, constant=True)
    def pickBatchSize(self):
        return picks.BATCH

    @Property("QVariantMap", notify=optionsChanged)
    def myRatings(self):
        saved = self.journal.options.get("myRatings", {})
        result = dict(saved)
        for manual, scanned in getattr(self, "_linked_ids", {}).items():
            if manual in saved:
                result[scanned] = saved[manual]
        return result

    @Slot(str, int, result=bool)
    def rateTitle(self, key, score):
        # A newly saved manual entry can precede the asynchronous library scan.
        if not 0 <= score <= 10 or (key not in self._by_id and not self.journal.manual_entry(key)):
            return False
        ratings = dict(self.journal.options.get("myRatings", {}))
        stable = self._by_id.get(key, {}).get("linkedId") or key
        if key != stable:
            ratings.pop(key, None)
        key = stable
        if score:
            ratings[key] = score
        else:
            ratings.pop(key, None)
        return self._save("myRatings", ratings)

    @Property("QVariantList", notify=optionsChanged)
    def favoriteGenres(self):
        return self.journal.options.get("favoriteGenres", [])

    @Slot("QVariantList", result="QVariantList")
    def pickGenreChoices(self, choices):
        # A saved favourite or a library facet can use a different locale or
        # capitalization than the default genre chips. Retain the first label,
        # but use the same canonical identity as recommendation ranking.
        result, seen = [], set()
        for value in choices:
            if not isinstance(value, str):
                continue
            label = value.strip()
            key = genre_key(label)
            if key and key not in seen:
                seen.add(key)
                result.append(label)
        return result

    @Slot(bool, str, result="QVariantList")
    def pickFilterGenreChoices(self, external, kind):
        if kind not in ("movie", "series", "anime"):
            return []
        choices = pick_filter_genre_choices(kind, self.tmdb.locale)
        if external:
            return choices
        # Local files may use genres not available from Discover. Keep them,
        # but prefer the selected UI language for known TMDB genre labels.
        known = {row["key"]: row["label"] for row in pick_filter_genre_choices("anime", self.tmdb.locale)}
        available = {}
        for row in self._all_views:
            if not picks.matches_kind(row, kind):
                continue
            for label in row.get("genres") or ():
                if isinstance(label, str) and label.strip() and len(label.strip()) <= 100:
                    key = genre_key(label)
                    available.setdefault(key, known.get(key, label.strip()))
        return sorted((dict(key=key, label=label) for key, label in available.items()),
                      key=lambda row: row["label"].casefold())

    @Slot(str)
    def toggleGenre(self, genre):
        current = self.favoriteGenres
        genre = str(genre).strip()[:100]
        if genre:
            remaining = [g for g in current if genre_key(g) != genre_key(genre)]
            self._save("favoriteGenres", remaining if len(remaining) != len(current) else current + [genre])

    @Slot(str, result=bool)
    def isFavoriteGenre(self, genre):
        return any(genre_key(g) == genre_key(genre) for g in self.favoriteGenres)

    @Slot(str, str, str, bool, result=str)
    @Slot(str, str, str, bool, bool, result=str)
    def addPick(self, kind, title, url, watched, bookmark=False):
        key = card_links.pick_key(kind, url)
        title = str(title or "").strip()[:200]
        if not key or not title:
            return ""
        identity = picks.provider_key(url)
        # Library views may contain the same provider identity as a scanned
        # title. Don't create a duplicate when an old discovery card is clicked.
        existing = next((v for v in self._all_views if identity in picks.signals(v)), None)
        if existing and not existing.get("manual") and not existing.get("linkedId"):
            if bookmark and existing["id"] not in self.watchlist:
                if not self.toggleWatchlist(existing["id"]):
                    return ""
            return existing["id"]
        try:
            existing_key = (existing.get("linkedId") or existing.get("id")) if existing else key
            entry = self.journal.manual_entry(existing_key) or (self.journal.manual_entry(key) if existing_key != key else None)
            if not entry:
                entry = next((e for e in self.journal.manual_entries() if e["url"] == url), None)
            if entry:
                key = entry["id"]
                if watched and not entry["watched"] and not self.journal.set_manual_watched(key, True):
                    return ""
                if bookmark and key not in self.journal.options.get("watchlist", []):
                    if not self._save("watchlist", [*self.journal.options.get("watchlist", []), key]):
                        return ""
            else:
                self.journal.ensure_catalog_entry(key, kind, title, watched=watched, bookmark=bookmark)
        except sqlite3.Error:
            self.toast.emit(tr("Не удалось сохранить запись"), "error")
            return ""
        # A recently added record can precede the next async scan.
        self._pick_added[identity] = (key, time.monotonic())
        if bookmark:
            self.optionsChanged.emit()
            self._refresh_watchlist()
        self._reload_library()
        self.toast.emit(tr("Добавлено в отложенное") if bookmark else tr("Добавлено в библиотеку"), "success")
        return key

    def _indexed_pick_aliases(self, keys, linked_ids=None):
        """Learn aliases from the current stable-id indexes, not a title search."""
        linked_ids = getattr(self, "_linked_ids", {}) if linked_ids is None else linked_ids
        known, visited = set(), set()
        pending = [key for key in keys if isinstance(key, str)
                   and (key in self._by_id or key in linked_ids)]
        while pending:
            key = pending.pop()
            if key in visited:
                continue
            visited.add(key)
            row = self._by_id.get(key) or self._by_id.get(linked_ids.get(key))
            if row:
                extra = picks.feedback_keys(row) - known
                known.update(extra)
                pending.extend(alias for alias in extra
                               if alias in self._by_id or alias in linked_ids)
        return known

    def _learn_hidden_pick_aliases(self, linked_ids):
        """Persist a late verified association before its local row can vanish.

        Catalogue publication already has both indexes. Work is proportional
        to saved hidden IDs, not the size of the library, and SQLite is only
        written when an actual new alias is learned.
        """
        hidden = self.journal.options.get("hiddenPicks", [])
        learned = self._indexed_pick_aliases(hidden, linked_ids)
        extra = sorted(learned - picks.canonical_hidden(hidden)) if learned else []
        if extra:
            try:
                self.journal.save("hiddenPicks", list(hidden) + extra)
            except sqlite3.Error:
                # The original preference survives; retry on the next snapshot.
                self.logger.warning("Could not save recommendation identity aliases")

    def _hide_pick_keys(self, keys):
        hidden = list(self.journal.options.get("hiddenPicks", []))
        extra = sorted((set(keys) | self._indexed_pick_aliases(keys)) - picks.canonical_hidden(hidden))
        return bool(keys) and (not extra or self._save("hiddenPicks", hidden + extra))

    @Slot(str, result=bool)
    def hidePick(self, key):
        row = self._by_id.get(key, {})
        return self._hide_pick_keys(feedback.aliases((key,)) | picks.feedback_keys(row))

    @Slot("QVariantMap", result=bool)
    def dismissPick(self, card):
        return self._hide_pick_keys(picks.feedback_keys(card))

    @Slot("QVariantList", result=bool)
    @Slot("QVariantList", bool, result=bool)
    def skipPicks(self, cards, explicit=False):
        # Called only by explicit UI actions on a delivered batch, never
        # automatic navigation, filtering, retries or speculative candidates.
        keys = set()
        bookmarks = set(self.watchlist)
        for card in cards:
            if isinstance(card, dict) and (explicit or not bookmarks.intersection(
                    (card.get("key"), card.get("linkedKey")))):
                keys.update(picks.feedback_keys(card))
        if not keys:
            return True
        old = self.journal.options.get(feedback.SKIP_OPTION, {})
        return self._save(feedback.SKIP_OPTION, feedback.record_skips(old, keys))

    @Slot("QVariantList", result="QVariantList")
    def visiblePickRows(self, cards):
        return self._visible_pick_cards(cards)

    def _visible_pick_cards(self, cards):
        hidden = picks.canonical_hidden(self.journal.options.get("hiddenPicks", []))
        return ([card for card in cards if not hidden.intersection(picks.feedback_keys(card))]
                if hidden else cards)

    def _persist_pick_feedback(self, request):
        hidden, skips = self._picks_engine.learned_feedback(request)
        old_hidden = list(self.journal.options.get("hiddenPicks", []))
        extra = sorted(set(hidden) - picks.canonical_hidden(old_hidden))
        old_skips = feedback.valid_skips(self.journal.options.get(feedback.SKIP_OPTION, {}))
        # Never erase feedback given since this request began.
        merged = feedback.clean_skips({key: max(skips.get(key, 0), old_skips.get(key, 0))
                                       for key in skips.keys() | old_skips.keys()})
        changes = {}
        if extra:
            changes["hiddenPicks"] = old_hidden + extra
        if merged != old_skips:
            changes[feedback.SKIP_OPTION] = merged
        if changes:
            try:
                self.journal.save_options(changes)
            except sqlite3.Error:
                # The original preference is still intact; retry alias learning
                # on the next catalogue request rather than losing the cards.
                pass

    @Slot()
    def cancelPicks(self):
        self._pick_request += 1
        if self._picks_engine is not None:
            self._picks_engine.cancel(self._pick_request)

    @Slot(bool, str, result=bool)
    @Slot(bool, str, "QVariantList", result=bool)
    @Slot(bool, str, "QVariantList", str, result=bool)
    def hasSeenPicks(self, external, kind, genres=(), age=""):
        return self._picks_engine is not None and self._picks_engine.has_seen(external, kind, genres, age)

    @Slot(bool, str)
    @Slot(bool, str, "QVariantList")
    @Slot(bool, str, "QVariantList", str)
    def restartPicks(self, external, kind, genres=(), age=""):
        self.cancelPicks()
        if self._picks_engine is not None:
            self._picks_engine.restart(external, kind, genres, age)

    @Slot("QVariantList")
    def warmPickPosters(self, cards):
        engine = self._picks_engine
        if engine is not None and engine.art and not self._closing and self.features["online"]:
            engine.art.schedule(cards, generation=self._pick_request)

    @Slot(int, str, str, str)
    def _finish_pick_art(self, epoch, key, source, url):
        if not self._closing and self.features["online"] and epoch == self.tmdb.cache_epoch:
            self.pickPosterReady.emit(key, source, url)

    @Slot()
    def cancelPickOverview(self):
        self._pick_overview_request += 1
        if self._picks_engine and self._picks_engine.overviews:
            self._picks_engine.overviews.cancel()

    @Slot(str, result=int)
    def requestPickOverview(self, identity):
        self.cancelPickOverview()
        number = self._pick_overview_request
        if (self._closing or not self.features["online"] or not self._picks_engine
                or not self._picks_engine.overviews):
            return -1
        return (number if self._picks_engine.overviews.request(number, identity, self.tmdb.locale)
                else -1)

    @Slot(int, int, str, str, str, str)
    def _finish_pick_overview(self, number, epoch, identity, synopsis, locale, status):
        if (not self._closing and self.features["online"] and number == self._pick_overview_request
                and epoch == self.tmdb.cache_epoch):
            self.pickOverviewReady.emit(number, identity, synopsis, locale, status)

    @Slot(bool, str, result=int)
    @Slot(bool, str, int, result=int)
    @Slot(bool, str, int, int, result=int)
    @Slot(bool, str, int, int, "QVariantList", result=int)
    @Slot(bool, str, int, int, "QVariantList", str, result=int)
    def requestPicks(self, external, kind, page=1, limit=picks.BATCH, genres=(), age=""):
        self._pick_request += 1
        number = self._pick_request
        if self._closing or kind not in ("series", "anime", "movie"):
            return number
        if self._picks_engine is None:
            self._picks_engine = picks.Engine(self.tmdb, self._picksResult.emit, self._pickArtResult.emit,
                                              progress_publish=self._picksProgress.emit,
                                              overview_publish=self._pickOverviewResult.emit)
        # _publish_views replaces whole snapshots. No SQLite or full list
        # traversal in this UI slot (including when TMDB is unavailable).
        now = time.monotonic()
        self._pick_added = {identity: (key, stamp) for identity, (key, stamp) in self._pick_added.items()
                            if key not in self._by_id and key not in getattr(self, "_linked_ids", {})
                            and now - stamp < 120}
        request = picks.Request(number, external, kind, self.tmdb.locale, self.features["online"],
                                self._all_views, self.journal.options.get("myRatings", {}),
                                tuple(self.favoriteGenres), tuple(self.journal.options.get("hiddenPicks", [])),
                                frozenset(self._pick_added), max(1, page), self.tmdb.cache_epoch,
                                skipped=self.journal.options.get(feedback.SKIP_OPTION, {}),
                                limit=max(1, min(picks.BATCH, limit)), genres=canonical_pick_genres(genres),
                                age=canonical_pick_age(age))
        self._pick_snapshot = request
        self._pick_delivered = set()
        self._picks_engine.submit(request)
        return number

    def _accept_pick_delta(self, request, cards):
        # Progressive and final messages contain the same stable prefix.
        # Record cards actually delivered to the UI exactly once per request.
        delta = [card for card in cards if card["identity"] not in self._pick_delivered]
        if delta:
            self._picks_engine.accepted(request, delta, refresh=request.page == 1)
            self._pick_delivered.update(card["identity"] for card in delta)

    @Slot(int, object)
    def _finish_pick_progress(self, number, cards):
        request = self._pick_snapshot
        if (self._closing or request is None or number != self._pick_request
                or not self._picks_engine.current(request)):
            return
        self._persist_pick_feedback(request)
        cards = self._visible_pick_cards(cards)
        self._accept_pick_delta(request, cards)
        self.picksProgress.emit(number, cards)
        if request.external and number == self._pick_request:
            self.warmPickPosters(cards)

    @Slot(int, object, str, int)
    def _finish_picks(self, number, cards, error, next_page):
        request = self._pick_snapshot
        if (self._closing or request is None or number != self._pick_request
                or not self._picks_engine.current(request)):
            return
        self._persist_pick_feedback(request)
        cards = self._visible_pick_cards(cards)
        if not error:
            self._accept_pick_delta(request, cards)
        self.picksReady.emit(number, cards, tr(error) if error else "", next_page)
        if request.external and number == self._pick_request and cards:
            self.warmPickPosters(cards)

    def _init_personal(self):
        self._pick_request = 0
        self._pick_overview_request = 0
        self._pick_snapshot = None
        self._pick_delivered = set()
        self._pick_added = {}
        self._picks_engine = None
        self._picksResult.connect(self._finish_picks, Qt.QueuedConnection)
        self._picksProgress.connect(self._finish_pick_progress, Qt.QueuedConnection)
        self._pickArtResult.connect(self._finish_pick_art, Qt.QueuedConnection)
        self._pickOverviewResult.connect(self._finish_pick_overview, Qt.QueuedConnection)
        self.journal = Journal(self.settings["control_dir"], self.settings.get("watch_time_file"))
        self.library.journal = self.journal
        self.settings["language"] = i18n.read_preference(self.settings["control_dir"])
        i18n.set_language(self.languageId)
        self._theme = ThemeBackend(self.journal.options.get("theme", DEFAULT_THEME), self)
        self._ledger_poll = 0.0
        self._level_path = ""
        self._defaults = dict(series=True, anime=True, autoScan=True, tracks=True, record=True, progress=True, online=True,
                              filters=True, collections=True, marks=True, movie=True,
                              notifyRelease=False, notifyMove=False, notifyFile=False,
                              recent=True, history=True, stats=True, storage=True, resume=True,
                              levels=False, custom=bool(self.journal.options.get("sub_style")),
                              intro=parse_bool(self.settings["intro"].get("enabled"), True),
                              blur=True, night=True, sleep=True, continuePage=True, shortcuts=True, spoilers=False)
        saved = self.journal.options.get("features", {})
        self.settings["features"] = {key: saved.get(key, default) for key, default in self._defaults.items()}
        self._revealed_spoilers = set()
        self._spoiler_revision = 0
        self._filters = {}
        self._facets = {}
        self._style_path = ""
        self._track_path = ""
        self._series_session = None
        self._series_catalog = ()
        self._series_baseline = {}
        self._series_choices = {}
        self._series_suppress = False
        self._series_epoch = 0
        self._picture_session = None
        self._previous_tracks = {}
        self._restoring = {}
        self._plan = None
        self._countdown = {}
        self._last_scan = time.monotonic()
        self._watchlist_kind = "all"
        self._download_revision = 0
        self._history_limit = 100
        self._history_from = ""
        self._history_to = ""
        self._history_kind = "all"

    def _save(self, name, value):
        try:
            self.journal.save(name, value)
        except sqlite3.Error as exc:
            self.toast.emit(tr('Не удалось сохранить изменения: {}').format(exc), "error")
            return False
        self.optionsChanged.emit()
        return True

    @Property(str, notify=languageChanged)
    def languageId(self):
        return self.settings["language"]

    @Property("QVariantMap", notify=languageChanged)
    def translations(self):
        return i18n.ENGLISH if self.languageId == "en" else {}

    @Slot(str)
    def setLanguage(self, code):
        if code not in ("ru", "en") or code == self.languageId:
            return
        try:
            i18n.save_preference(self.settings["control_dir"], code)
        except OSError as exc:
            self.toast.emit(tr("Не удалось сохранить изменения: {}").format(exc), "error")
            return
        statuses = ("Не начато", "В процессе", "Просмотрено")
        status = next((s for s in statuses if tr(s) == self._filters.get("status")), None)
        i18n.set_language(code)
        self.settings["language"] = code
        if status:
            self._filters["status"] = tr(status)
        # TMDB genre names are language-specific. A stale selection hides results.
        self._filters.pop("genre", None)
        self.filtersChanged.emit()
        self.filterSelectionChanged.emit()
        self.tmdb.set_language(code)
        self.languageChanged.emit()
        self._language_changed()

    @Property(QObject, constant=True)
    def theme(self):
        return self._theme

    @Slot(str, result=bool)
    def setTheme(self, theme_id):
        """Применить тему оформления и запомнить выбор в журнале."""
        if not self._theme.set_theme(theme_id):
            return False
        try:
            self.journal.save("theme", self._theme.themeId)
        except sqlite3.Error as exc:
            self.toast.emit(tr('Не удалось сохранить тему: {}').format(exc), "error")
        return True

    @Property("QVariantMap", notify=optionsChanged)
    def features(self):
        return self.settings["features"]

    @Slot(str, bool)
    def setFeature(self, key, enabled):
        if key not in self._defaults or self.features[key] == enabled:
            return
        values = {**self.features, key: enabled}
        try:
            if key in ("record", "progress"):
                self.journal.flush()
                self.journal.current = self.journal.last = None
            self.journal.save("features", values)
        except sqlite3.Error as exc:
            self.toast.emit(str(exc), "error")
            return
        if key == "online":
            self._discovery.cancel()
            if not enabled:
                self.cancelPicks()
        self.settings["features"] = values
        self.optionsChanged.emit()
        if key == "spoilers":
            self._revealed_spoilers.clear()
            self._refresh_spoilers()
        if key in CHANNELS:
            self.alerts.check()
        if key == "filters" and not enabled:
            self.setFilter("", "")
        if key == "collections" and not enabled:
            self.setFilter("collection", "")
        if key == "tracks":
            self._track_path = ""
            self._reset_series_tracks(invalidate=True)
        if key == "online":
            self.tmdb.allow_downloads(enabled)
            self.anilist.invalidate()
            self._anime_check = 0
            self._check_anime()
        if key in ("movie", "recent", "storage") or (key in ("autoScan", "online") and enabled):
            self._reload_library(force_scan=True)
        if key == "custom":
            self._apply_style()
        if key == "levels":
            self._level_path = ""
            self._sync_levels(self._player_raw)
        if key == "intro" and self._player_raw.get("running"):
            self.toast.emit(tr("Настройка вступит в силу после перезапуска mpv"), "info")

    @Property(int, notify=spoilersChanged)
    def spoilerRevision(self):
        return self._spoiler_revision

    def _refresh_spoilers(self):
        self._spoiler_revision += 1
        self.spoilersChanged.emit()
        self._refresh_player_view()
        self._update_plan()
        self.countdownChanged.emit()
        self.activityChanged.emit()

    @Slot(str)
    def toggleEpisodeSpoilers(self, path):
        if not self.features.get("spoilers"):
            return
        key = normalize_key(path)
        # Only the selected library episode may be explicitly revealed.
        current = self._selected_view
        row = next((ep for season in current.get("seasons", []) for ep in season["episodes"]
                    if normalize_key(ep["path"]) == key), None)
        if not row or not spoilers.eligible(row, current.get("kind")):
            return
        if key in self._revealed_spoilers:
            self._revealed_spoilers.remove(key)
        else:
            self._revealed_spoilers.add(key)
        self._refresh_spoilers()

    def _resolve_watch_time(self, key, event):
        hit = self._episode_index.get(key)
        if not hit:
            return None
        show_id = hit["show"]["id"]
        return {
            "series": show_id,
            "title": self._by_id.get(show_id, {}).get("displayTitle", ""),
            "label": hit["episode"]["label"],
        }

    def _ingest_watch_time(self):
        if self._closing or self._built is None:
            return
        try:
            changed = self.journal.ingest_ledger(
                self._resolve_watch_time,
                record=bool(self.features.get("record", True)),
                progress=bool(self.features.get("progress", True)),
            )
        except Exception:  # noqa: BLE001
            self.logger.exception("watch time ledger import failed")
            return
        if changed:
            self.activityChanged.emit()
            self._schedule_library_reload(120)

    def _apply_style(self):
        if self._player_raw.get("path") and not self._player_busy:
            self._command("sub_style", {"style": self.subtitleStyle if self.features["custom"] else {}})

    def _sync_levels(self, raw):
        if self._player_busy or not raw.get("connected") or raw.get("idle"):
            self._level_path = ""
            return
        desired = self.features["levels"] and not raw.get("af_night")
        if desired and not any(t["type"] == "audio" for t in raw.get("tracks", [])):
            return
        signature = (raw["path"], desired, raw.get("pid"))
        if signature != self._level_path:
            self._level_path = signature
            if desired != bool(raw.get("levels")):
                self._command("levels", {"enabled": desired})

    @Property("QVariantMap", notify=optionsChanged)
    def subtitleStyle(self):
        return self.journal.options.get("sub_style") or SUB_DEFAULTS

    @Slot(bool)
    def normalizeAudio(self, enabled):
        if enabled == self.features["levels"]:
            self._level_path = ""
            self._sync_levels(self._player_raw)
        else:
            self.setFeature("levels", enabled)

    @Slot(float)
    def subtitleDelay(self, delay):
        if -30 <= delay <= 30:
            self._command("sub_delay", {"delay": round(delay, 2)})

    @Slot(str, int, str, int, int)
    def saveSubtitles(self, font, size, color, outline, position):
        style = {}
        if font:
            if not (10 <= size <= 100 and 0 <= outline <= 8 and 0 <= position <= 100 and
                    re.fullmatch("#[0-9a-fA-F]{6}", color)):
                return
            style = {"sub-font": font, "sub-font-size": size, "sub-color": color,
                     "sub-outline-size": outline, "sub-pos": position, "sub-ass-override": "force"}
        if self._save("sub_style", style):
            if self.features["custom"] == bool(style):
                self._apply_style()
            else:
                self.setFeature("custom", bool(style))

    @Property(int, notify=optionsChanged)
    def rewindSeconds(self):
        return self.journal.options.get("rewind", 7)

    @Slot(int)
    def setRewind(self, seconds):
        if seconds in (0, 5, 7, 10, 15):
            self._save("rewind", seconds)

    def resume_start(self, position):
        return max(0, position - self.rewindSeconds) if self.features["resume"] else 0

    @Property(bool, notify=optionsChanged)
    def autoplay(self):
        return self.journal.options.get("autoplay", parse_bool(self.settings["resume"]["auto_next"]))

    @Slot(bool)
    def setAutoplay(self, enabled):
        if self._save("autoplay", enabled):
            if not enabled and self._countdown:
                self.countdownAction(False)
            self._update_plan()

    @Property("QVariantMap", notify=countdownChanged)
    def countdown(self):
        if self._countdown and self.features.get("spoilers"):
            hit = self._episode_index.get(normalize_key(self._player_raw.get("path")))
            target = hit and hit.get("next")
            if target and spoilers.hidden(target, hit["show"].get("kind"), True, self._revealed_spoilers):
                return dict(self._countdown, label=spoilers.safe_label(target))
        return self._countdown

    @Slot(bool)
    def countdownAction(self, play):
        if self._countdown:
            self._command("night-play" if play else "night-cancel")

    def _update_plan(self):
        raw = self._player_raw
        if self._player_busy:
            self._plan = None
            return
        if not isinstance(raw.get("night"), dict) or raw.get("idle") or not raw.get("connected"):
            self._plan = None
            return
        path = raw["path"]
        hit = self._episode_index.get(normalize_key(path))
        target = hit and hit["next"] if self.autoplay and not raw.get("sleep_active") else None
        if target:
            here = hit["episode"]
            if (here["season"] == target["season"] and here["episode"] and target["episode"]
                    and target["episode"] != here["episode"] + 1 and not hit.get("known_gap")):
                target = None
        target = target or {}
        dest = target.get("path", "")
        label = target.get("label", "")
        if target and spoilers.hidden(target, hit["show"].get("kind"), self.features.get("spoilers"),
                                           self._revealed_spoilers):
            label = spoilers.safe_label(target)
        elif target:
            title = ""
            tmdb = getattr(self, "tmdb", None)
            if tmdb is not None and hit is not None:
                try:
                    title = str(tmdb.episode_title(
                        hit["show"], target.get("season"), target.get("episode")) or "")
                except Exception:  # noqa: BLE001
                    title = ""
            if title and title != label:
                label = f"{label} · {title}" if label else title
        plan = dict(current=path, path=dest, label=label,
                    position=self.resume_start(self._resume_target(dest)[0]) if dest else 0)
        if plan != self._plan:
            self._plan = plan
            self._command("night_plan", plan)

    @Slot(str, str, object)
    def _save_picture_preference(self, path, field, value):
        hit = self._episode_index.get(normalize_key(path))
        if not hit or hit["show"].get("kind") != "anime":
            return
        update = picture.preferences({field: value})
        if not update:
            return
        key = "picture/" + hit["show"]["id"]
        saved = picture.preferences(self.journal.options.get(key))
        if saved.get(field) != value:
            self._save(key, {**saved, **update})

    def _restore_picture(self, raw, hit):
        if (not raw.get("connected") or raw.get("idle") or self._player_busy
                or not raw.get("pictureSupported") or not hit or hit["show"].get("kind") != "anime"):
            self._picture_session = None
            return
        session = (raw.get("pid"), normalize_key(raw.get("path")), hit["show"]["id"])
        if self._picture_session == session:
            return
        self._picture_session = session
        saved = picture.preferences(self.journal.options.get("picture/" + hit["show"]["id"]))
        preset = saved.get("preset")
        if (preset == "off" or preset in raw.get("picturePresets", [])) and preset != raw.get("picturePreset"):
            self._command("picture_preset", {"preset": preset})
        if "deband" in saved and saved["deband"] != raw.get("pictureDeband"):
            self._command("picture_deband", {"enabled": saved["deband"]})

    @staticmethod
    def _series_hit(hit):
        return bool(hit and hit["show"].get("kind") in ("series", "anime"))

    def _reset_series_tracks(self, *, invalidate=False):
        self._series_session = None
        self._series_suppress = False
        self._series_catalog = ()
        self._series_baseline = {}
        self._series_choices = {}
        if invalidate:
            self._series_epoch += 1

    def _series_selection(self, kind, value=None):
        raw = self._player_raw
        hit = self._episode_index.get(normalize_key(raw.get("path")))
        if not self._series_hit(hit) or not self.features["tracks"]:
            return None
        if not raw.get("connected") or raw.get("idle") or raw.get("tracks_ready") is False:
            return {}
        result = {"kind": kind, "file_token": raw.get("file_token"),
                  "epoch": self._series_epoch, "show": hit["show"]["id"]}
        if kind != "visibility":
            pref = series_tracks.preference_for(raw.get("tracks"), kind, value)
            if not pref:
                return {}
            result.update(id=value, preference=pref)
        self._series_suppress = True
        return result

    @Slot(str, object, object)
    def _save_confirmed_series_track(self, path, params, raw):
        if (not self.features["tracks"] or self._series_epoch != params.get("epoch")
                or not isinstance(raw, dict) or normalize_key(raw.get("path")) != normalize_key(path)
                or raw.get("file_token") != params.get("file_token") or not raw.get("connected") or raw.get("idle")
                or raw.get("tracks_ready") is False):
            return
        hit = self._episode_index.get(normalize_key(path))
        if not self._series_hit(hit) or hit["show"]["id"] != params.get("show"):
            return
        kind = params["kind"]
        if kind == "visibility":
            value = raw.get("sub_visibility")
            if type(value) is not bool:
                return
            update = {kind: value}
        else:
            pref = series_tracks.selected(raw, kind)
            if pref != params.get("preference"):
                return
            update = {kind: pref}
            if kind == "sub" and pref["id"] != "no":
                update["visibility"] = bool(raw.get("sub_visibility"))
        self._series_suppress = True
        key = "tracks/" + hit["show"]["id"]
        saved = series_tracks.clean(self.journal.options.get(key))
        if any(saved.get(k) != v for k, v in update.items()):
            self._save(key, {**saved, **update})

    def _observe_series_tracks(self, raw, hit, path):
        if raw.get("tracks_ready") is False or not raw.get("tracks"):
            return
        session = (raw.get("pid"), raw.get("file_token"), path, hit["show"]["id"])
        # While an async worker or queued IPC may be mutating the tracks, the
        # observed values are not proof of an explicit choice.
        if self._command_active or self._pending_commands:
            self._series_suppress = True
            return
        key = "tracks/" + hit["show"]["id"]
        saved = series_tracks.clean(self.journal.options.get(key))
        current = series_tracks.current(raw)
        catalog = series_tracks.catalog(raw)
        goal = series_tracks.choices(raw["tracks"], saved, raw.get("aid"))

        def restore():
            self._series_suppress = True
            self._command("series_restore_tracks", {"preferences": saved, "file_token": raw.get("file_token"),
                                                   "epoch": self._series_epoch})

        if session != self._series_session:
            self._series_session = session
            self._series_baseline = current
            self._series_catalog = catalog
            self._series_choices = goal
            if goal:
                restore()
            return

        if catalog != self._series_catalog:
            # Late external subtitles or a changed demuxer catalog may make
            # an unavailable preference available. Never learn automatic changes.
            previous = self._series_choices
            self._series_catalog = catalog
            self._series_baseline = current
            self._series_choices = goal
            self._series_suppress = False
            if goal and (goal != previous or any(
                    goal[kind] != "auto" and goal[kind] != (current[kind] or {}).get("id")
                    for kind in ("audio", "sub") if kind in goal)):
                restore()
            return

        if self._series_suppress:
            self._series_suppress = False
        else:
            changes = series_tracks.changed(self._series_baseline, current)
            if changes:
                # External mpv/UOSC changes on a stable catalog remain supported.
                saved = {**saved, **changes}
                self._save(key, saved)
        self._series_baseline = current
        self._series_choices = series_tracks.choices(raw["tracks"], saved, raw.get("aid"))

    def _observe_playback(self):
        raw = self._player_raw
        night = raw.get("night") or {}
        countdown = night if isinstance(night, dict) and night.get("seconds") else {}
        if countdown != self._countdown:
            self._countdown = countdown
            self.countdownChanged.emit()
        self._update_plan()
        path = normalize_key(raw.get("path")) if raw.get("connected") and not raw.get("idle") else ""
        self._sync_levels(raw)
        if not self._player_busy and path != self._style_path:
            self._style_path = path
            if path and self.features["custom"]:
                self._command("sub_style", {"style": self.subtitleStyle})
        hit = self._episode_index.get(path)
        self._restore_picture(raw, hit)
        key = hit["show"]["id"] if hit else ""
        title = self._by_id.get(key, {}).get("displayTitle", "")
        try:
            if raw.get("watch_time"):
                # Время ведёт сам mpv (watch_time.lua); живой опрос лишь
                # закрывает старую сессию, оставшуюся от mpv без скрипта.
                if self.journal.current:
                    if self.journal.flush():
                        self.activityChanged.emit()
                    self.journal.current = self.journal.last = None
            elif (self.features["record"] or self.features["progress"]) and self.journal.sample(raw, hit, title):
                self.activityChanged.emit()
                self._schedule_library_reload(120)
        except sqlite3.Error:
            self.logger.exception("Cannot save session")
        now = time.monotonic()
        if self._built is not None and now - self._ledger_poll >= 1.0:
            self._ledger_poll = now
            self._ingest_watch_time()
        if not hit or self._player_busy or not self.features["tracks"]:
            self._track_path = ""
            self._reset_series_tracks()
            return
        if self._series_hit(hit):
            self._track_path = ""
            self._observe_series_tracks(raw, hit, path)
            return
        self._reset_series_tracks()
        if not raw.get("tracks"):
            return
        name = "tracks/" + key
        saved = self.journal.options.get(name, {})
        current = {kind: preference(raw, kind) for kind in ("audio", "sub")}
        current["visibility"] = raw["sub_visibility"]
        if path != self._track_path:
            self._track_path = path
            self._previous_tracks = current
            self._restoring.clear()
            for kind in ("audio", "sub"):
                if kind in saved:
                    choice = match_track(raw["tracks"], kind, saved[kind])
                    if choice is not None and choice != (current[kind] or {}).get("id"):
                        self._restoring[kind] = choice
                        self._command("audio" if kind == "audio" else "subtitle", {"id": choice})
            if "visibility" in saved and saved["visibility"] != current["visibility"]:
                self._command("visibility", {"visible": saved["visibility"]})
        else:
            changes = {k: v for k, v in current.items() if v is not None and v != self._previous_tracks[k]}
            for kind in ("audio", "sub"):
                if kind in changes and self._restoring.pop(kind, None) == changes[kind]["id"]:
                    del changes[kind]
            if changes:
                self._save(name, {**saved, **changes})
            self._previous_tracks = current

    def _remember_selected(self, kind, value):
        # A click on a track already active in mpv produces no state change.
        raw = self._player_raw
        hit = self._episode_index.get(normalize_key(raw.get("path")))
        pref = preference(raw, kind)
        if self.features["tracks"] and hit and pref and str(pref["id"]) == str(value):
            name = "tracks/" + hit["show"]["id"]
            self._save(name, {**self.journal.options.get(name, {}), kind: pref})

    @Slot(str)
    def forgetTracks(self, key):
        if key and self._save("tracks/" + key, {}):
            # Invalidate any outstanding explicit confirmation and baseline
            # while leaving currently playing tracks unchanged.
            self._series_epoch += 1
            self._series_suppress = True
            self.toast.emit(tr('Выбор дорожек сброшен для следующих серий'), "success")

    @Slot(str, result="QVariantMap")
    def completedWatches(self, show_id):
        """One indexed history read for the open title, not a query per row."""
        show = self._built_by_id.get(show_id)
        if not show or show.get("manual"):
            return {"total": 0, "episodes": {}}
        paths = [ep.get("path") for ep in show.get("episodes", [])]
        try:
            counts = self.journal.completed_watch_counts(show_id, paths)
        except sqlite3.Error:
            self.logger.exception("Cannot read completed viewing sessions")
            counts = {}
        # Use the exact path from the existing episode view as the QVariantMap key.
        episodes = {path: counts.get(normalize_key(path), 0) for path in paths if path}
        return {"total": sum(counts.values()), "episodes": episodes}

    @Property("QVariantMap", notify=activityChanged)
    def history(self):
        missing = None

        def resolve(path):
            nonlocal missing
            hit = self._episode_index.get(path)
            if hit:
                show, ep = hit["show"], hit["episode"]
            else:
                # The playback index deliberately excludes retained episodes.
                if missing is None:
                    missing = {normalize_key(item["path"]): (raw, item)
                               for raw in self._built_by_id.values() for item in raw["episodes"]
                               if raw.get("missing") or item.get("missing")}
                if path not in missing:
                    return {}, {}
                show, ep = missing[path]
            title = self.tmdb.episode_title(show, ep["season"], ep["episode"]) if show["kind"] != "movie" else ""
            row = dict(ep, label=tr(ep["label"]), episodeTitle=title)
            if not ep.get("episode"):
                row["numberText"] = f"{show['episodes'].index(ep) + 1:02d}"
            return self._by_id.get(show["id"], {}), row

        return self.journal.history(self._by_id, self._history_limit,
                                    self._history_from, self._history_to, self._history_kind, resolve=resolve,
                                    spoiler_reveals=self._revealed_spoilers if self.features.get("spoilers") else None)

    @Property("QVariantMap", notify=activityChanged)
    def historyFilter(self):
        return dict({"from": self._history_from, "to": self._history_to, "kind": self._history_kind})

    @Slot(str, str, str)
    def setHistoryFilter(self, date_from, date_to, kind):
        def valid(value):
            value = str(value or "").strip()
            if not value:
                return ""
            try:
                return date.fromisoformat(value).isoformat()
            except ValueError:
                return ""
        start, end = valid(date_from), valid(date_to)
        if start and end and start > end:
            start, end = end, start
        kind = str(kind or "all")
        if kind not in ("all", "series", "anime", "movie"):
            kind = "all"
        if (start, end, kind) == (self._history_from, self._history_to, self._history_kind):
            return
        self._history_from, self._history_to, self._history_kind = start, end, kind
        self._history_limit = 100
        self.activityChanged.emit()

    @Slot(str, str, bool)
    def removeHistory(self, key, series, all_days):
        try:
            removed = self.journal.remove_history(key, series, all_days)
        except sqlite3.Error:
            removed = False
        self.activityChanged.emit()
        if removed:
            self.toast.emit(tr("Удалено из истории"), "success")
        else:
            self.toast.emit(tr("Не удалось удалить запись"), "error")

    @Slot()
    def moreHistory(self):
        self._history_limit += 100
        self.activityChanged.emit()

    @Property("QVariantMap", notify=activityChanged)
    def statistics(self):
        return self.journal.stats(self._by_id)

    @Slot(result="QVariantList")
    def annualYears(self):
        return self.journal.annual_years()

    @Slot(int, result="QVariantMap")
    def annualReport(self, year):
        return self.journal.annual_report(self._by_id, year)

    @Slot(str, str, int, bool)
    def markProgress(self, key, path, season, watched):
        show = self._built_by_id.get(key)
        if not show:
            return
        if show.get("manual"):
            try:
                self.journal.set_manual_watched(key, watched)
            except sqlite3.Error as exc:
                self.toast.emit(str(exc), "error")
                return
            self._reload_library()
            self.toast.emit(tr('Отмечено как просмотренное') if watched else tr('Не просмотрено'), "success")
            return
        available_only = show.get("linked_id") and show["kind"] != "movie" and not path and season < 0
        episodes = [e for e in show["episodes"] if (not path or path == e["path"])
                    and (season < 0 or season == e["season"])
                    and not (available_only and e.get("missing"))]
        if not episodes:
            return
        try:
            self.journal.mark(episodes, watched)
        except sqlite3.Error as exc:
            self.toast.emit(str(exc), "error")
            return
        self._reload_library()
        self.toast.emit(tr('Отмечено как просмотренное') if watched else tr('Прогресс сброшен'), "success")

    @Property("QVariantMap", notify=optionsChanged)
    def watchlist(self):
        aliases = getattr(self, "_linked_ids", {})
        return {aliases.get(key, key): True for key in self.journal.options.get("watchlist", [])}

    @Slot(str, result=bool)
    def toggleWatchlist(self, key):
        if key not in self._by_id:
            return False
        aliases = getattr(self, "_linked_ids", {})
        members = self.journal.options.get("watchlist", [])
        updated = [item for item in members if aliases.get(item, item) != key]
        if len(updated) == len(members):
            # A manual entry follows its linked movie even if the old path is reused.
            updated.append(self._by_id[key].get("linkedId") or key)
        priorities = backlog.priorities(self.journal.options.get(backlog.OPTION))
        priorities = {item: value for item, value in priorities.items() if item in updated}
        try:
            self.journal.save_options({"watchlist": updated, backlog.OPTION: priorities})
        except sqlite3.Error as exc:
            self.toast.emit(str(exc), "error")
            return False
        self.optionsChanged.emit()
        self._refresh_watchlist()
        return True

    def _refresh_watchlist(self):
        if self._page == "watchlist":
            self._recompute_library_views()
            self._update_header()

    @Property("QVariantMap", notify=optionsChanged)
    def watchlistPriorities(self):
        return backlog.resolved(self.journal.options.get("watchlist", []),
                                self.journal.options.get(backlog.OPTION),
                                getattr(self, "_linked_ids", {}))

    @Slot(str, str, result=bool)
    def setWatchlistPriority(self, key, value):
        if key not in self.watchlist or value not in backlog.PRIORITIES:
            return False
        aliases = getattr(self, "_linked_ids", {})
        priorities = backlog.priorities(self.journal.options.get(backlog.OPTION))
        for item in self.journal.options.get("watchlist", []):
            if aliases.get(item, item) == key:
                if value == backlog.DEFAULT:
                    priorities.pop(item, None)
                else:
                    priorities[item] = value
        if not self._save(backlog.OPTION, priorities):
            return False
        self._refresh_watchlist()
        return True

    @Property(str, notify=optionsChanged)
    def watchlistSort(self):
        value = self.journal.options.get(backlog.ORDER)
        return value if value in backlog.SORTS else "title"

    @Slot(str, result=bool)
    def setWatchlistSort(self, value):
        if value not in backlog.SORTS or not self._save(backlog.ORDER, value):
            return False
        self._refresh_watchlist()
        return True

    @Property(str, notify=filtersChanged)
    def watchlistKind(self):
        return self._watchlist_kind

    @Slot(str)
    def setWatchlistKind(self, kind):
        if self._page != "watchlist" or kind not in ("all", "movie", "series", "anime"):
            return
        self._watchlist_kind = kind
        self.filtersChanged.emit()
        self.filterSelectionChanged.emit()
        self._recompute_library_views()
        self._update_header()

    @Property(str, notify=optionsChanged)
    def downloadSource(self):
        return card_links.source(self.journal.options.get(card_links.SOURCE_OPTION))

    @Property(int, notify=optionsChanged)
    def downloadRevision(self):
        return self._download_revision

    @Slot(str, result=bool)
    def setDownloadSource(self, source):
        if source not in card_links.SOURCES:
            return False
        if source == self.downloadSource:
            return True
        self._download_revision += 1
        return self._save(card_links.SOURCE_OPTION, source)

    @Property("QVariantMap", notify=optionsChanged)
    def collections(self):
        aliases = getattr(self, "_linked_ids", {})
        return {name: list(dict.fromkeys(aliases.get(key, key) for key in members))
                for name, members in self.journal.options.get("collections", {}).items()}

    @Slot(str, str, str, result=bool)
    def editCollection(self, operation, name, value):
        groups = dict(self.journal.options.get("collections", {}))
        value = value.strip()
        if operation in ("create", "rename"):
            if not value or len(value) > 60 or any(k.casefold() == value.casefold()
                                                   for k in groups if k != name):
                self.toast.emit(tr('Введите уникальное название коллекции'), "error")
                return False
            if operation == "rename" and name not in groups:
                return False
            groups[value] = groups.pop(name) if operation == "rename" else []
        elif operation == "delete" and name in groups:
            del groups[name]
        elif operation == "toggle" and name in groups and value in self._by_id:
            members = groups[name]
            aliases = getattr(self, "_linked_ids", {})
            remaining = [s for s in members if aliases.get(s, s) != value]
            groups[name] = remaining if remaining != members else members + [value]
        else:
            return False
        if not self._save("collections", groups):
            return False
        if name and self._filters.get("collection") == name and operation in ("rename", "delete"):
            self.setFilter("collection", value if operation == "rename" else "")
        else:
            self._recompute_library_views()
        return True

    @Property("QVariantMap", notify=filtersChanged)
    def filters(self):
        return self._filters

    @Property("QVariantMap", notify=filtersChanged)
    def facets(self):
        return self._facets

    @Slot(str, str)
    def setFilter(self, field, value):
        if not field:
            self._filters = {}
        elif field not in {"genre", "year", "status", "collection", "rating"}:
            return
        elif value:
            self._filters[field] = value
        else:
            self._filters.pop(field, None)
        self.filtersChanged.emit()
        self.filterSelectionChanged.emit()
        self._recompute_library_views()
        self._update_header()

    def _filter_library(self, views):
        f = self._filters
        if not f:
            return views
        group = set(self.collections.get(f.get("collection"), []))
        def matches(v):
            status = tr("Просмотрено") if v["completed"] else (
                tr("В процессе") if v["hasProgress"] else tr("Не начато"))
            return (("collection" not in f or v["id"] in group)
                    and ("status" not in f or f["status"] == status)
                    and ("genre" not in f or f["genre"] in v["genres"])
                    and ("year" not in f or f["year"] == v["yearText"])
                    and ("rating" not in f or v["rating"] >= float(f["rating"].rstrip("+"))))
        return [v for v in views if matches(v)]

