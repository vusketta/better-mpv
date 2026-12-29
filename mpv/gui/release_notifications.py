"""Local changes for opted-in desktop alerts. Persist IDs and dates, never titles or paths."""
from datetime import datetime, timedelta
import sqlite3

from PySide6.QtCore import QObject, QTimer, Signal

from i18n import tr
from media import show_id_for
from release_calendar import interest_options, interest_reason

CHANNELS = ("notifyRelease", "notifyMove", "notifyFile")
STATE = "release_alert_state"


def when(day, clock):
    return datetime.fromisoformat(day).strftime("%d.%m.%Y") + (" " + clock if clock else "")


def compare_schedule(previous, rows, today, features):
    current, changes = {}, []
    since = (today - timedelta(days=1)).isoformat()
    for row in rows:
        day = row["day"]
        if not day or day < since or row.get("finished") or row.get("related") or row.get("seasonPremiere"):
            continue
        key = f'{row["showId"]}/{row["season"]}/{row["episode"]}'
        stamp = row.get("timestamp") or 0
        aired = bool(row["aired"] and day <= today.isoformat())
        old = previous.get(key)
        # A provider fallback or change of PC time zone isn't a postponement.
        source = row.get("animeId", 0) if stamp else row.get("tmdbId", 0)
        if row.get("animePremiere"):
            # A date-only AniList premiere is not a TMDB date, even with the same numeric ID.
            source = f"anilist:{row['animeId']}"
        if old and len(old) > 3 and bool(stamp) == bool(old[1]) and old[3] != source:
            old = None
        value = [day, stamp, aired, source]
        current[key] = value
        if not old or old[2]:
            if old and old[2]:
                value[2] = True
            continue
        title = f'{row["title"]} · S{row["season"]} E{row["episode"]}'
        if aired:
            if features["notifyRelease"]:
                changes.append(("notifyRelease", title))
        elif features["notifyMove"] and bool(stamp) == bool(old[1]):
            if stamp and stamp != old[1]:
                start = datetime.fromtimestamp(old[1]).strftime("%d.%m.%Y %H:%M")
            elif not stamp and day != old[0]:
                start = when(old[0], "")
            else:
                continue
            changes.append(("notifyMove", f'{title} · {start} → {when(day, row.get("clock"))}'))
    return current, changes


def compare_files(previous, built, views, cached, options=None):
    # A newly configured directory, or one first seen after being offline, starts quietly.
    roots = {show_id_for(r["path"]) for r in built["roots"] if r.get("exists")}
    before = set(previous.get("roots", []))
    known = set(previous.get("files", []))
    changes = []
    options = interest_options(options)
    for show in built["shows"]:
        if show.get("manual") or show.get("offline") or show.get("missing"):
            continue
        view = views.get(show["id"])
        if not view:
            continue
        root = show_id_for(show["root"])
        movie = show["kind"] == "movie"
        interested = True if movie else None
        for ep in show["episodes"]:
            if ep.get("offline") or ep.get("missing") or ep["id"] in known:
                continue
            known.add(ep["id"])
            if root not in before or (ep.get("progress") or {}).get("finished"):
                continue
            if interested is None:
                interested = bool(interest_reason(show, cached(show) or {}, options, view=view))
            if not interested:
                continue
            title = view["displayTitle"]
            if not movie and ep.get("episode"):
                title += f' · S{ep["season"]} E{ep["episode"]}'
            changes.append(("notifyFile", title))
    return dict(roots=sorted(before | roots), files=sorted(known)), changes


def summary(changes):
    labels = {"notifyRelease": tr("Вышла серия"), "notifyMove": tr("Изменилось расписание"),
              "notifyFile": tr("Новый файл в библиотеке")}
    channel, first = changes[0]
    if len(changes) == 1:
        return labels[channel], first
    lines = [labels[k] + " · " + text[:80] for k, text in changes[:2]]
    if len(changes) > 2:
        lines.append(tr("Ещё событий: {}").format(len(changes) - 2))
    return tr("Новости библиотеки · {}").format(len(changes)), "\n".join(lines)


class ReleaseAlerts(QObject):
    message = Signal(str, str)

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.pending = QTimer(self)
        self.pending.setSingleShot(True)
        self.pending.setInterval(1400)
        self.pending.timeout.connect(self.check)
        app.calendarChanged.connect(self.schedule)
        self.file_revision = None

    def enabled(self):
        return [name for name in CHANNELS if self.app.features[name]]

    def schedule(self):
        if self.enabled() and not self.pending.isActive():
            self.pending.start()

    def check(self):
        app = self.app
        if app._closing or not app._built or app.loading or app.libraryError:
            return
        if app._scan_active:
            self.schedule()
            return
        enabled = self.enabled()
        previous = app.journal.options.get(STATE, {})
        state = dict(enabled=enabled)
        changes = []
        if app.features["notifyRelease"] or app.features["notifyMove"]:
            state["schedule"], events = compare_schedule(previous.get("schedule", {}), app.calendarRows,
                                                          datetime.now().date(), app.features)
            changes.extend(events)
        if app.features["notifyFile"]:
            revision = app._library_snapshot
            if revision is not None and revision == self.file_revision and "library" in previous:
                state["library"] = previous["library"]
            else:
                state["library"], files = compare_files(previous.get("library", {}), app._built, app._by_id,
                                                        app.tmdb.cached, app.journal.options)
                changes.extend(files)
        if state != previous:
            try:
                app.journal.save(STATE, state)
            except sqlite3.Error:
                app.logger.warning("Could not save notification state")
                return
        self.file_revision = app._library_snapshot if "library" in state else None
        changes = [(kind, text) for kind, text in changes if kind in previous.get("enabled", [])]
        if changes:
            self.message.emit(*summary(changes))
