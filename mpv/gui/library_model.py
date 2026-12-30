"""Library ordering, title search and the lazy card model exposed to Qt Quick."""
import re
import unicodedata
from functools import lru_cache
from typing import Any

from PySide6.QtCore import QAbstractListModel, QModelIndex, QObject, Property, Qt, Signal, Slot

from i18n import ENGLISH

from media import normalize_key


def index_shows(built: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    index: dict[str, dict[str, Any]] = {}
    by_id: dict[str, dict[str, Any]] = {}
    for show in built.get("shows") or []:
        by_id[show["id"]] = show
        if show.get("missing"):
            continue
        previous = None
        skipped = set()
        for ep in show.get("episodes") or []:
            if ep.get("missing"):
                if previous and ep["season"] == previous["episode"]["season"]:
                    skipped.add(ep["episode"])
                continue
            if previous:
                previous["next"] = ep
                # Autoplay may cross a known missing episode, never an unexplained gap.
                start = previous["episode"]["episode"]
                end = ep["episode"]
                if skipped and start and end and end > start + 1:
                    previous["known_gap"] = sum(start < n < end for n in skipped) == end - start - 1
            skipped.clear()
            previous = {"show": show, "episode": ep, "next": None}
            index[normalize_key(ep["path"])] = previous
    return by_id, index

def update_episode_indices(built: dict[str, Any], before: dict, by_path: dict) -> tuple[dict, dict]:
    # The caller only overlays progress updates within the same catalog revision.
    shows = built["shows"]
    changed = [s for s in shows if before.get(s["id"]) is not s]
    if (len(before) != len(shows) or len(changed) == len(shows)
            or any(s["id"] not in before or s.get("missing") != before[s["id"]].get("missing")
                   for s in changed)):
        return index_shows(built)
    if not changed:
        return before, by_path
    by_id, index = index_shows({"shows": changed})
    return before | by_id, by_path | index

def catalog_kind(view):
    """Presentation category; raw playback kind remains authoritative elsewhere."""
    return view.get("catalogKind") or view.get("kind")


# Read-only catalogue projections. The bridge owns publication order, cache
# generations, selection, and notifications; these helpers never touch them.
def same_rows(views, previous):
    return len(views) == len(previous) and all(a is b for a, b in zip(views, previous))


def activity_projection_changed(previous, current, views):
    return previous.keys() != current.keys() or any(
        previous[v["id"]].get(field) != v.get(field)
        for v in views for field in ("posterUrl", "backdropUrl", "displayTitle"))


def view_facets(views):
    return dict(genre=sorted({g for v in views for g in v["genres"]}),
                year=sorted({v["yearText"] for v in views if v["yearText"]}, reverse=True))


def view_index(views):
    return {view["id"]: view for view in views}


def linked_aliases(views):
    return {v["linkedId"]: v["id"] for v in views if v.get("linkedId")}


def continuing_views(views):
    return [view for view in views if view["canContinue"]]


def view_counts(views, continuing_count, *, catalog_kind=catalog_kind):
    series_count = sum(1 for view in views if catalog_kind(view) == "series")
    anime_count = sum(1 for view in views if catalog_kind(view) == "anime")
    counts = {
        "continue": continuing_count,
        "series": series_count,
        "anime": anime_count,
        "movie": sum(1 for view in views if catalog_kind(view) == "movie"),
        "missing": sum(1 for view in views if view["kind"] == "movie" and view.get("missing") and not view.get("offline")),
        "all": len(views),
    }
    return counts


def watchlist_selection(views, saved, kind, *, catalog_kind=catalog_kind):
    # Return a new list for the bridge's optional priority sort; never mutate the index.
    return [v for v in views if v["id"] in saved and (kind == "all" or catalog_kind(v) == kind)]


def calendar_progress_changed(previous, current):
    # Within the same catalog and metadata revision only start/finish transitions
    # affect calendar rows. Check each episode, including moves between episodes
    # that leave the aggregate counts unchanged.
    if previous.keys() != current.keys():
        return True
    for key, show in current.items():
        old = previous[key]
        if old is show:
            continue
        if show.get("manual") or old.get("linked_id") != show.get("linked_id"):
            return True
        for a, b in zip(old["episodes"], show["episodes"]):
            before, after = a.get("progress") or {}, b.get("progress") or {}
            if (bool(before.get("finished")) != bool(after.get("finished")) or
                    ((before.get("position") or 0) > 0) != ((after.get("position") or 0) > 0)):
                return True
    return False


def manual_link_candidates(entry, built_by_id, by_id):
    source = built_by_id.get(entry, {})
    if not source.get("manual") or source.get("pending_link"):
        return []
    reserved = {s.get("pending_link") for s in built_by_id.values()}
    return [dict(key=s["id"], title=by_id[s["id"]]["displayTitle"], path=s["show_dir"])
            for s in built_by_id.values()
            if s["kind"] == source["kind"] and not s.get("manual") and not s.get("linked_id")
            and s["id"] not in reserved
            and not s.get("missing") and not s.get("offline")
            and any(not e.get("missing") for e in s["episodes"])]


# The grid never displays the full overview, episode paths or playback actions.
# Limit QVariant conversion to the values consumed by PosterCard and its children.
_POSTER_FIELDS = (
    "id", "displayTitle", "folder", "posterUrl", "completed", "kindLabel",
    "hasRating", "ratingText", "missing", "offline", "manual", "manualStatus",
    "hasYear", "yearText", "episodeCountText", "addedText", "newestUnfinished",
    "newestSpoilerLabel", "newestTitle", "newestLabel",
)


# Status strings are owned by the app. Accept both supported locales so
# incremental comparison can safely handle old and new language snapshots.
_SIMPLE_WATCH_LABELS = frozenset(
    label for ru in ("Просмотрено", "Не просмотрено") for label in (ru, ENGLISH[ru])
)


def poster_secondary_text(view):
    """Normal PosterCard subtitle; recent cards use their own date/episode line."""
    if not view:
        return ""
    if view.get("manual"):
        status = str(view.get("manualStatus") or "")
        return "" if status in _SIMPLE_WATCH_LABELS else status
    if progress := view.get("progress"):
        status = str(progress.get("cardStatus") or "")
        if status not in _SIMPLE_WATCH_LABELS:
            return status
    parts = []
    if view.get("hasYear"):
        parts.append(str(view.get("yearText") or ""))
    if view.get("episodeCountText"):
        parts.append(str(view["episodeCountText"]))
    return " \u00b7 ".join(parts)


def _poster_card(view):
    card = {key: view[key] for key in _POSTER_FIELDS if key in view}
    card["secondaryText"] = poster_secondary_text(view)
    if progress := view.get("progress"):
        card["progress"] = {key: progress.get(key) for key in
                            ("cardStatus", "remainingLabel", "percentBar", "barGreen")}
    return card


def card_at(views: list[dict[str, Any]], index: int) -> dict[str, Any]:
    if not 0 <= index < len(views):
        return {}
    card = views[index].copy()
    card.pop("seasons", None)
    return card


_PLAIN = re.compile(r"[a-zа-яё0-9 \x00._-]*")
_SEPARATORS = re.compile(r"[.,:;!?«»“”\"()/\\_–—‑-]")
_LATIN = re.compile(r"[\u00c0-\u024f\u1e00-\u1eff]")
_EN = "qwertyuiop[]asdfghjkl;'zxcvbnm,.\x60"
_RU = "йцукенгшщзхъфывапролджэячсмитьбюё"
_SWAP = str.maketrans(_EN + _RU, _RU + _EN)


@lru_cache(maxsize=512)
def _unaccent(letter: str) -> str:
    return unicodedata.normalize("NFD", letter)[0]


def _fold(text: str) -> str:
    text = text.lower()
    # Common titles and folder names need neither Unicode normalization nor accent lookup.
    if _PLAIN.fullmatch(text):
        text = text.replace("ё", "е").replace("-", " ").replace(".", " ").replace("_", " ")
    else:
        # Only decompose Latin letters so й stays distinct from и.
        text = unicodedata.normalize("NFC", text).replace("ё", "е")
        for letter in set(_LATIN.findall(text)):
            text = text.replace(letter, _unaccent(letter))
        text = _SEPARATORS.sub(" ", text)
    return " ".join(text.split()) if "  " in text else text.strip()


def _alternate_layout(query: str) -> str:
    text = query.lower()
    letters = [ch for ch in text if ch.isalpha()]
    if len(letters) >= 3 and (all(ch in _EN for ch in letters) or all(ch in _RU for ch in letters)):
        alternate = text.translate(_SWAP)
        if sum(ch.isalpha() for ch in alternate) >= 3:
            return alternate
    return ""


class LibraryIndex:
    """The bridge publishes a new list whenever a card changes, including locale changes."""

    def __init__(self):
        self._source = None
        self._ordered = []
        self._searchable = None

    def select(self, source: list[dict[str, Any]], page: str, query: str) -> list[dict[str, Any]]:
        if self._source is not source:
            self._ordered = sorted(source, key=lambda v: str(v.get("displayTitle") or v.get("folder") or "").casefold())
            self._source = source
            self._searchable = None

        kind = page if page in ("series", "anime", "movie") else None
        if query.strip():
            # Build search text only for snapshots that actually receive queries.
            if self._searchable is None:
                self._searchable = []
                for v in self._ordered:
                    raw = "\0".join((str(v.get("displayTitle") or ""), str(v.get("folder") or ""),
                                    str(v.get("originalTitle") or ""), v["kindLabel"]))
                    self._searchable.append((_fold(raw), raw, v))

            def matches(value):
                # Keep punctuation-only tokens literal and hyphenated phrases together.
                terms = [_fold(word) for word in value.split()]
                literal = not all(terms)
                if literal:
                    terms = value.lower().split()
                first, *rest = sorted(terms, key=len, reverse=True)
                result = []
                for folded, raw, view in self._searchable:
                    text = raw.lower() if literal else folded
                    if first not in text or (kind and catalog_kind(view) != kind):
                        continue
                    if rest and rest[0] not in text:
                        continue
                    if len(rest) < 2 or all(t in text for t in rest[1:]):
                        result.append(view)
                return result

            # Status and watchlist filters are applied by the bridge afterwards.
            found = matches(query)
            if not found:
                alternate = _alternate_layout(query)
                if alternate:
                    return matches(alternate)
            return found
        if kind:
            return [v for v in self._ordered if catalog_kind(v) == kind]
        return self._ordered


class LibraryRows(QAbstractListModel):
    """Стабильная модель позиций сетки. Qt запрашивает карточки по мере показа."""

    CardRole = int(Qt.ItemDataRole.UserRole) + 1
    metadataChanged = Signal()

    def __init__(self, parent: QObject):
        super().__init__(parent)
        self._rows: list[dict[str, Any]] = []
        self._metadata_count = 0
        self.posters = None

    @Property(bool, notify=metadataChanged)
    def hasMetadata(self):
        return bool(self._metadata_count)

    @Slot("QVariantMap", result=str)
    def posterSubtitle(self, card):
        # Non-grid posters use the same presentation rule without a grid DTO.
        return poster_secondary_text(card)

    def install_posters(self, engine, image_dir):
        from grid_posters import GridPosters, PosterProvider
        self.posters = GridPosters(image_dir)
        engine.addImageProvider("grid", PosterProvider(self))

    @Slot(str, int, result=str)
    def posterSource(self, url, width):
        return self.posters.source(url, width) if self.posters else url

    @Slot(QObject)
    def orderDelegates(self, content):
        # Tab follows sibling order, while GridView can reuse a row in reverse.
        # QQuickItem.stackAfter is not exposed to QML. Only touch live cards.
        items = [item for item in content.childItems()
                 if item.objectName() == "library-poster-row" and not item.property("pooled")]
        ordered = sorted(items, key=lambda item: item.property("index"))
        if items != ordered:
            for previous, item in zip(ordered, ordered[1:]):
                item.stackAfter(previous)

    @Slot(int, int, int, int, int, bool)
    def prefetchPosters(self, first, end, columns, ahead, width, refresh):
        if self.posters:
            from grid_posters import poster_window
            self.posters.schedule(poster_window(self._rows, first, end, columns, ahead), width,
                                  refresh=refresh)

    def roleNames(self):
        return {self.CardRole: b"showCard"}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if role == self.CardRole and index.isValid() and 0 <= index.row() < len(self._rows):
            return _poster_card(self._rows[index.row()])
        return None

    def update_rows(self, rows: list[dict[str, Any]]) -> None:
        if rows is self._rows:
            return
        before, after = len(self._rows), len(rows)
        first = last = None
        had_metadata = self.hasMetadata
        metadata_count = self._metadata_count
        for index, (old, new) in enumerate(zip(self._rows, rows)):
            if old is not new:
                metadata_count += bool(poster_secondary_text(new)) - bool(poster_secondary_text(old))
                if first is None:
                    first = index
                last = index
        # Reuse the existing identity diff. Only changed positions and the
        # added/removed tail affect this aggregate; resize/scroll do no scans.
        for index in range(after, before):
            metadata_count -= bool(poster_secondary_text(self._rows[index]))
        for index in range(before, after):
            metadata_count += bool(poster_secondary_text(rows[index]))
        if after < before:
            self.beginRemoveRows(QModelIndex(), after, before - 1)
        elif after > before:
            self.beginInsertRows(QModelIndex(), before, after - 1)
        self._rows = rows
        if after < before:
            self.endRemoveRows()
        elif after > before:
            self.endInsertRows()
        if first is not None:
            self.dataChanged.emit(self.index(first), self.index(last), [self.CardRole])
        self._metadata_count = metadata_count
        if self.hasMetadata != had_metadata:
            self.metadataChanged.emit()
