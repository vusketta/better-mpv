"""Library ordering, title search and the lazy card model exposed to Qt Quick."""
from typing import Any

from PySide6.QtCore import QAbstractListModel, QModelIndex, QObject, Qt


def card_at(views: list[dict[str, Any]], index: int) -> dict[str, Any]:
    if not 0 <= index < len(views):
        return {}
    card = views[index].copy()
    card.pop("seasons", None)
    return card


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
        tokens = query.lower().split()
        if tokens:
            # Build search text only for snapshots that actually receive queries.
            if self._searchable is None:
                self._searchable = [
                    (" ".join((str(v.get("displayTitle") or ""), str(v.get("folder") or ""),
                               str(v.get("originalTitle") or ""), v["kindLabel"])).lower(), v)
                    for v in self._ordered
                ]
            # Test the longest token first, without creating an iterator per rejected card.
            first, *rest = sorted(tokens, key=len, reverse=True)
            return [view for text, view in self._searchable
                    if first in text and (not kind or view.get("kind") == kind)
                    and (not rest or all(t in text for t in rest))]
        if kind:
            return [v for v in self._ordered if v.get("kind") == kind]
        return self._ordered


class LibraryRows(QAbstractListModel):
    """Стабильная модель позиций сетки. Qt запрашивает карточки по мере показа."""

    CardRole = int(Qt.ItemDataRole.UserRole) + 1

    def __init__(self, parent: QObject):
        super().__init__(parent)
        self._rows: list[dict[str, Any]] = []

    def roleNames(self):
        return {self.CardRole: b"showCard"}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if role == self.CardRole and index.isValid():
            return card_at(self._rows, index.row())
        return None

    def update_rows(self, rows: list[dict[str, Any]]) -> None:
        if rows is self._rows:
            return
        before, after = len(self._rows), len(rows)
        first = last = None
        for index, (old, new) in enumerate(zip(self._rows, rows)):
            if old is not new:
                if first is None:
                    first = index
                last = index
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
