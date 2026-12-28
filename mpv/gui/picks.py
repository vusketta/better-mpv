"""Bounded, asynchronous recommendation batches. No network or DB on the GUI request path."""
from collections import Counter, OrderedDict, defaultdict, deque
from dataclasses import dataclass
import random
import re
import threading
import time

import card_links
from tmdb import genre_key

BATCH = 3
RECENT = 24
CACHE_PAGES = 30
CACHE_SECONDS = 20 * 60
_PROVIDER = re.compile(r"https://www[.]themoviedb[.]org/(movie|tv)/([1-9][0-9]{0,15})")


def provider_key(url):
    m = _PROVIDER.fullmatch(url) if isinstance(url, str) and url else None
    return f"tmdb:{m[1]}:{m[2]}" if m else ""


def identity(row):
    supplied = provider_key(row.get("url"))
    if supplied:
        return supplied
    number = row.get("tmdbId")
    if type(number) is not int or not 0 < number < 10**16:
        stable = str(row.get("linkedId") or row.get("id") or "")
        number = card_links.pick_identity(row) if stable.startswith("manual:pick-") else 0
    if number:
        return f"tmdb:{card_links.tmdb_type(row)}:{number}"
    # A linked entry follows its stable manual ID. Legacy TMDB URLs also
    # identify known titles; custom download links never become identities.
    return (provider_key(row.get("manualUrl")) or row.get("linkedId")
            or str(row.get("id") or ""))


def signals(row, key=None):
    return {k for k in (key or identity(row), row.get("id"), row.get("linkedId"),
                        row.get("url"), provider_key(row.get("manualUrl"))) if k}


def canonical_hidden(items):
    return {provider_key(k) or k for k in items if isinstance(k, str)}


def profile(views, kind, ratings, favorites):
    weights, counts = Counter(), Counter()
    favorite = {genre_key(g) for g in favorites if genre_key(g)}
    for row in views:
        if row.get("kind") != kind:
            continue
        score = ratings.get(row.get("linkedId"), ratings.get(row.get("id")))
        watched = row.get("watchedCount") or row.get("manualWatched")
        if not score and not watched:
            continue
        value = (score - 5.5) / 4.5 if score else .16
        for g in {genre_key(g) for g in row.get("genres", ())}:
            weights[g] += value
            counts[g] += 1
    # Regularize sparse evidence and cap volume: one prolific genre doesn't
    # outweigh a deliberate favorite, and negative ratings are heard too.
    learned = {g: w / (counts[g] + 1) for g, w in weights.items()}
    return favorite, learned


def score_card(row, favorite, learned, key):
    genres = list(row.get("genres") or ())
    labels = {genre_key(g): g for g in genres}
    keys = set(labels)
    favorite_hits = keys & favorite
    positive = [g for g in keys if learned.get(g, 0) > .05]
    genre_score = sum(learned.get(g, 0) for g in keys) / max(1, len(keys))
    # One favorite is meaningful; many tags do not inflate the result.
    affinity = (1.3 if favorite_hits else 0.0) + genre_score
    rating = float(row.get("rating") or 0)
    votes = int(row.get("votes") or 0)
    quality = max(0., min(10., rating))
    if row.get("url"):
        quality = (quality * votes + 6.5 * 100) / (votes + 100)
    score = affinity + (quality - 6.5) * .085 if rating else affinity
    if favorite_hits:
        reason, genre = "favorite", labels[sorted(favorite_hits)[0]]
    elif positive:
        g = max(positive, key=lambda x: (learned[x], x))
        reason, genre = "ratings", labels[g]
    else:
        reason, genre = ("popular" if row.get("url") else "library"), ""
    return score, frozenset(keys), key, row, rating, reason, genre


def make_card(item):
    _, _, key, row, rating, reason, genre = item
    return dict(identity=key, key=row.get("id", ""), title=row.get("displayTitle", ""),
                kind=row.get("kind", ""), year=row.get("yearText", ""),
                genres=" · ".join(row.get("genres") or ()), url=row.get("url", ""),
                poster=row.get("posterUrl", ""), rating=f"{rating:.1f}" if 0 < rating <= 10 else "",
                reason=reason, reasonGenre=genre)


def unique_candidates(rows, hidden, excluded=()):
    seen = set(excluded)
    result = []
    for row in rows:
        key = identity(row)
        if not key or key in seen or (hidden and signals(row, key) & hidden):
            continue
        seen.add(key)
        result.append(row)
    return result


def choose(rows, favorite, learned, recent, seen, seed, limit=BATCH):
    scored = []
    for row in rows:
        key = identity(row)
        if key not in seen:
            scored.append(score_card(row, favorite, learned, key))
    # Stable input order and explicit seed make the policy reproducible in
    # tests but permit different batches across launches and refreshes.
    scored.sort(key=lambda t: (-t[0], t[2]))
    rng = random.Random(seed)
    shown = []
    used_genres = Counter()
    recent = set(recent)
    while scored and len(shown) < limit:
        best = scored[0][0]
        band = []
        wider = []
        fresh = []
        for item in scored:
            if item[0] < best - .60:
                break
            if item[2] not in recent:
                wider.append(item)
            if item[0] >= best - .35:
                band.append(item)
                if item[2] not in recent:
                    fresh.append(item)
        # Sample only within a relevance band, not the entire library.
        # Large tied libraries remain varied without evaluating every title's
        # presentation/overlap on the GUI's Python interpreter for each pick.
        pool = fresh or wider or band
        if len(pool) > 96:
            pool = rng.sample(pool, 96)
        def priority(item):
            value, tags = item[:2]
            overlap = sum(min(2, used_genres[g]) for g in tags) / max(1, len(tags))
            return value - .13 * overlap + rng.uniform(0, .13)
        winner = max(pool, key=priority)
        scored.remove(winner)
        shown.append(make_card(winner))
        used_genres.update(winner[1])
    return shown


@dataclass(frozen=True)
class Request:
    number: int
    external: bool
    kind: str
    locale: str
    online: bool
    views: list
    ratings: dict
    favorites: tuple
    hidden: tuple
    pending: frozenset
    page: int


class Engine:
    """One running + one replaceable pending job per lane, with latest-wins publication."""
    def __init__(self, service, publish):
        self.service = service
        self.publish = publish
        self.lock = threading.RLock()
        self.latest = 0
        self.closed = False
        self.pending = {}
        self.running = set()
        self.recent = defaultdict(lambda: deque(maxlen=RECENT))
        self.seen = defaultdict(set)
        self.pages = OrderedDict()  # only accessed by the online worker
        self.epoch = random.SystemRandom().getrandbits(64)

    def valid(self, number):
        with self.lock:
            return not self.closed and self.latest == number

    def cancel(self, number):
        with self.lock:
            self.latest = number
            self.pending.clear()

    def close(self):
        with self.lock:
            self.closed = True
            self.pending.clear()

    def submit(self, request):
        lane = request.external
        with self.lock:
            if self.closed:
                return
            self.latest = request.number
            self.pending.clear()
            self.pending[lane] = request
            if lane not in self.running:
                self.running.add(lane)
                threading.Thread(target=self._run, args=(lane,), daemon=True,
                                 name="picks-online" if lane else "picks-local").start()

    def _run(self, lane):
        while True:
            with self.lock:
                request = self.pending.pop(lane, None)
                if request is None or self.closed:
                    self.running.discard(lane)
                    return
            try:
                cards, error, next_page = self._build(request)
            except Exception:
                # A failed/malformed provider response must always release
                # the spinner; no provider payload/tokens in error messages.
                cards, error, next_page = [], "Проверьте токен TMDB и подключение к сети" if lane else "Не удалось обновить рекомендации", 0
            if self.valid(request.number):
                try:
                    self.publish(request.number, cards, error, next_page)
                except RuntimeError:
                    # Qt owner can be destroyed between the final generation
                    # check and signal delivery during shutdown.
                    with self.lock:
                        self.running.discard(lane)
                    return

    def _page(self, request, category, preferred, page):
        key = (request.locale, self.service.cache_epoch, request.kind, tuple(preferred), page)
        now = time.monotonic()
        old = self.pages.get(key)
        if old and now - old[0] < CACHE_SECONDS:
            self.pages.move_to_end(key)
            return old[1], old[2]
        rows, next_page = self.service.discover_picks(
            category, preferred, set(), anime=request.kind == "anime",
            page=page, locale=request.locale)
        # Cache raw results, never a filtered snapshot of library contents.
        self.pages[key] = (time.monotonic(), [dict(row) for row in rows], next_page)
        self.pages.move_to_end(key)
        while len(self.pages) > CACHE_PAGES:
            self.pages.popitem(last=False)
        return self.pages[key][1:]

    def _build(self, req):
        favorite, learned = profile(req.views, req.kind, req.ratings, req.favorites)
        hidden = canonical_hidden(req.hidden) | set(req.pending)
        category = "movie" if req.kind == "movie" else "tv"
        group = (req.external, req.kind, req.locale)
        with self.lock:
            seen = set() if req.page == 1 else set(self.seen[group])
            recent = tuple(self.recent[group])
        if req.external:
            if not req.online:
                return [], "Включите онлайн-метаданные", 0
            excluded = {k for row in req.views for k in signals(row) if k.startswith("tmdb:")}
            preferred = sorted(favorite, key=lambda g: (-learned.get(g, 0), g))[:3]
            preferred += [g for g, weight in sorted(learned.items(), key=lambda p: (-p[1], p[0]))
                          if weight > .05 and g not in preferred][:3 - len(preferred)]
            rows = []
            next_provider = 1
            # Reuse cached pages on each visit; pull a new page only as needed.
            # Up to two network misses per request, then return partial results
            # and an honest continuation so the event loop never chases pages.
            misses = 0
            max_provider = min(500, max(2, req.page * 2, len(recent) // BATCH + 2))
            while next_provider and next_provider <= max_provider:
                if not self.valid(req.number):
                    return [], "", 0
                provider_page = next_provider
                key = (req.locale, self.service.cache_epoch, req.kind, tuple(preferred), provider_page)
                entry = self.pages.get(key)
                if not entry or time.monotonic() - entry[0] >= CACHE_SECONDS:
                    if misses >= 2:
                        break
                    misses += 1
                found, next_provider = self._page(req, category, preferred, provider_page)
                rows.extend(dict(r, kind=req.kind) for r in found)
                usable = unique_candidates(rows, hidden, excluded)
                unseen = [r for r in usable if identity(r) not in seen and identity(r) not in recent]
                if len(unseen) >= BATCH * 2:
                    break
            candidates = unique_candidates(rows, hidden, excluded)
            available = [r for r in candidates if identity(r) not in seen]
            more_online = bool(next_provider)
        else:
            raw = [r for r in req.views if r.get("kind") == req.kind
                   and not r.get("missing") and not r.get("offline") and not r.get("watchedCount")
                   and not r.get("manualWatched") and not req.ratings.get(r.get("id"))
                   and not req.ratings.get(r.get("linkedId"))]
            available = [r for r in unique_candidates(raw, hidden) if identity(r) not in seen]
            more_online = False
        cards = choose(available, favorite, learned, recent, set(), self.epoch ^ req.number)
        # On an empty filtered provider page preserve continuation to the next
        # cached/remote page; never pretend the whole catalog was exhausted.
        return cards, "", min(500, req.page + 1) if (more_online or len(available) > len(cards)) and req.page < 500 else 0

    def accepted(self, request, cards, *, refresh):
        """Commit impression history only after the current GUI receives the result."""
        group = (request.external, request.kind, request.locale)
        with self.lock:
            if self.closed or request.number != self.latest:
                return
            if refresh:
                self.seen[group].clear()
            ids = [row["identity"] for row in cards]
            self.seen[group].update(ids)
            self.recent[group].extend(ids)
