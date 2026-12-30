"""Bounded, asynchronous recommendation batches. No network or DB on the GUI request path."""
from collections import Counter, OrderedDict, defaultdict, deque
from dataclasses import dataclass, field, replace
import json
from queue import Queue, Empty
import pick_cache
from age_ratings import AgeFact, VERSION as AGE_VERSION
import pick_feedback as feedback
import random
import re
import threading
import time

import card_links
from tmdb import (MissingPickToken, genre_key, pick_overview, canonical_pick_genres,
                  provider_genre_keys, canonical_pick_age)

BATCH = 6
RECENT = 24
MAX_DECKS = 9
MAX_FILTER_SCOPES = 24
MAX_AGE_LOOKUPS = 20  # One verification wave; also the local request budget.
MAX_AGE_SCAN_LOOKUPS = 80  # At most four complete verification waves online.
MAX_AGE_FETCH = 6  # Discover pages per explicit age-filter request.
AGE_SCAN_WAIT = 12.0  # Total soft scan budget; each provider call also has a timeout.
MAX_AGE_WORKERS = 3
AGE_WAIT = 3.5
AGE_RETRY = 30.0
AGE_FAILURE_LIMIT = MAX_AGE_WORKERS * 2
AGE_MEMORY = 1024
AGE_VALUE_TTL = 86400
RESERVOIR = 160
MAX_FETCH = 2  # Normal two-page fast path.
MAX_REFILL_FETCH = 6  # Underfilled external shelves may scan further.
REFILL_WAIT = 8.0
CURSOR_WAIT = 4.2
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
    return feedback.aliases(items)


def feedback_keys(row):
    # The bridge's cards contain identity/key/linkedKey, the source views
    # contain id/linkedId. Never infer identity from a name or download URL.
    stable = row.get("identity") or identity(row)
    return feedback.aliases((stable, row.get("key") or row.get("id"),
                             row.get("linkedKey") or row.get("linkedId"),
                             provider_key(row.get("url")), provider_key(row.get("manualUrl"))))


def expand_feedback(rows, hidden, skips):
    """Link permanent/soft feedback through known aliases, before eligibility filters."""
    hidden = set(hidden)
    skips = dict(skips)
    if not hidden and not skips:
        return hidden, skips
    by_alias = defaultdict(list)
    seeds = {}
    for row in rows:
        keys = feedback_keys(row)
        for key in keys:
            by_alias[key].append(keys)
            if skips:
                stamp = skips.get(feedback.fingerprint(key), 0)
                if stamp:
                    seeds[key] = stamp
    todo = deque(key for key in hidden if key in by_alias)
    expanded = set()
    while todo:
        key = todo.popleft()
        if key in expanded:
            continue
        expanded.add(key)
        for keys in by_alias.get(key, ()):
            for key in keys - hidden:
                hidden.add(key)
                todo.append(key)
    if skips:
        # Keep a skip attached when a local ID later receives TMDB metadata.
        # Only hashed aliases are serialized, and the original timestamp is
        # retained: metadata refresh must not prolong the user's cooldown.
        propagated = set()
        for start, stamp in sorted(seeds.items(), key=lambda pair: pair[1], reverse=True):
            todo = deque([start])
            while todo:
                key = todo.popleft()
                if key in propagated:
                    continue
                propagated.add(key)
                digest = feedback.fingerprint(key)
                skips[digest] = max(stamp, skips.get(digest, 0))
                for keys in by_alias.get(key, ()):
                    todo.extend(keys - propagated)
        # Keep all learned aliases in this request, then bound the persisted
        # map on write. Evicting a canonical identity here could undo a skip.
    return hidden, skips


def is_skipped(row, skips):
    return bool(skips and skips.get(feedback.fingerprint(identity(row))))


def choose_available(available, favorite, learned, recent, carry, skips, seed,
                     *, limit=BATCH, allow_skipped=True):
    """New titles first, ordinary impressions second, explicit skips last."""
    fresh, familiar, deferred = [], [], []
    for row in available:
        stamp = skips.get(feedback.fingerprint(identity(row)), 0) if skips else 0
        if stamp:
            deferred.append((stamp, row))
        elif carry and pick_cache.Impressions.fingerprint(identity(row)) in carry:
            familiar.append(row)
        else:
            fresh.append(row)
    cards = choose(fresh, favorite, learned, recent, set(), seed, limit)
    if len(cards) < limit and familiar:
        cards += choose(familiar, favorite, learned, recent, set(), seed, limit - len(cards))
    if not cards and allow_skipped and deferred:
        # A finite collection is still browseable after alternatives run out.
        # Oldest skips return first; newer explicit skips keep their priority.
        oldest = sorted(deferred, key=lambda pair: pair[0])[:limit]
        cards = choose([r for _, r in oldest], favorite, learned, recent, set(), seed, limit)
    return cards


def matches_genres(row, genres):
    if not genres:
        return True
    labels = row.get("genres")
    return (isinstance(labels, (list, tuple))
            and any(genre_key(label) in genres for label in labels if isinstance(label, str)))


def pick_scope(external, kind, genres=(), age=""):
    keys = canonical_pick_genres(genres)
    age = canonical_pick_age(age)
    return (external, kind, keys, age) if keys or age else (external, kind)


def movie_classification(row):
    """Legacy normalized rows retain all known genres but no country/language."""
    classified = row.get("japaneseAnimation")
    if type(classified) is bool:
        return classified
    genres = row.get("genres")
    if not isinstance(genres, (list, tuple)) or not genres:
        return None
    keys = {genre_key(g) for g in genres if isinstance(g, str) and g}
    if "animation" in keys or not keys:
        return None
    return False


def matches_kind(row, kind):
    """Keep the original movie/TV media type, separate from a recommendation lane."""
    raw = row.get("kind")
    if raw == "movie":
        classified = row.get("japaneseAnimation")
        if classified is True:
            return kind == "anime"
        # Old animated catalogue rows lack origin/language. Don't train the
        # movie deck from uncertain animation; ordinary unbound local files
        # without genre metadata still belong to their chosen folder kind.
        if classified is not False and "animation" in {genre_key(g) for g in row.get("genres") or ()}:
            return False
    return raw == kind


def profile(views, kind, ratings, favorites):
    weights, counts = Counter(), Counter()
    favorite = {genre_key(g) for g in favorites if genre_key(g)}
    for row in views:
        if not matches_kind(row, kind):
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
    if row.get("seedTitle"):
        score += .50
        reason, genre = "similar", ""
    elif favorite_hits:
        reason, genre = "favorite", labels[sorted(favorite_hits)[0]]
    elif positive:
        g = max(positive, key=lambda x: (learned[x], x))
        reason, genre = "ratings", labels[g]
    else:
        reason, genre = ("popular" if row.get("url") else "library"), ""
    return score, frozenset(keys), key, row, rating, reason, genre


def make_card(item):
    _, _, key, row, rating, reason, genre = item
    return dict(identity=key, key=row.get("id", ""), linkedKey=row.get("linkedId", ""),
                title=row.get("displayTitle", ""),
                overview=pick_overview(row.get("overview")),
                overviewLocale=row.get("overviewLocale", ""),
                ageRating=canonical_pick_age(row.get("ageRating")),
                ageRatingRegion=row.get("ageRatingRegion", ""),
                ageRatingLabel=row.get("ageRatingLabel", ""),
                kind=row.get("kind", ""), year=row.get("yearText", ""),
                genres=" · ".join(row.get("genres") or ()), url=row.get("url", ""),
                poster=row.get("posterUrl", ""), rating=f"{rating:.1f}" if 0 < rating <= 10 else "",
                reason=reason, reasonGenre=genre, reasonTitle=row.get("seedTitle", ""))


def expand_local_seen(rows, excluded):
    """Learn current identities from stable aliases, even for ineligible titles."""
    seen = set(excluded)
    if not seen:
        return seen
    # Local aliases can be linked after the title was first shown. Use a
    # bounded traversal of the current same-kind rows' alias connections so
    # ordering (including a duplicate before its original) cannot affect it.
    by_alias = defaultdict(list)
    for row in rows:
        local, linked = row.get("id"), row.get("linkedId")
        if local:
            by_alias[local].append(row)
        if linked and linked != local:
            by_alias[linked].append(row)
    pending = deque(alias for alias in seen if alias in by_alias)
    while pending:
        for row in by_alias.pop(pending.popleft(), ()):
            for alias in (row.get("id"), row.get("linkedId")):
                if alias and alias not in seen:
                    seen.add(alias)
                    pending.append(alias)
            key = identity(row)
            if key:
                seen.add(key)
    return seen


def unique_candidates(rows, hidden, excluded=()):
    seen = set(excluded)
    result = []
    for row in rows:
        key = identity(row)
        aliases = (row.get("id"), row.get("linkedId"))
        if (not key or key in seen or any(alias and alias in seen for alias in aliases)
                or (hidden and signals(row, key) & hidden)):
            continue
        seen.add(key)
        seen.update(alias for alias in aliases if alias)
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
    used_genres, used_sources = Counter(), Counter()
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
        # Every third slot explores a slightly wider *relevant* neighborhood.
        pool = (wider if len(shown) % 3 == 2 and wider else fresh or wider or band)
        if len(pool) > 96:
            pool = rng.sample(pool, 96)
        def priority(item):
            value, tags = item[:2]
            overlap = sum(min(2, used_genres[g]) for g in tags) / max(1, len(tags))
            source = item[3].get('seedTitle') or ''
            return value - .13 * overlap - .18 * min(3, used_sources[source]) + rng.uniform(0, .13)
        winner = max(pool, key=priority)
        scored.remove(winner)
        shown.append(make_card(winner))
        used_genres.update(winner[1])
        used_sources[winner[3].get('seedTitle') or ''] += 1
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
    cache_epoch: int | None = None
    skipped: dict = field(default_factory=dict)
    limit: int = BATCH
    genres: tuple = ()
    age: str = ""


def seed_titles(req, salt):
    """Select positive evidence only; send typed IDs, never the history/ratings themselves."""
    items = {}
    default_type = "movie" if req.kind == "movie" else "tv"
    for row in req.views:
        if not matches_kind(row, req.kind):
            continue
        if req.kind == "movie" and movie_classification(row) is not False:
            continue
        score = req.ratings.get(row.get("linkedId"), req.ratings.get(row.get("id"), 0))
        watched = row.get("watchedCount") or row.get("manualWatched")
        if (score and score < 7) or (not score and not watched):
            continue
        key = identity(row)
        parts = key.split(":")
        if (len(parts) != 3 or parts[0] != "tmdb" or parts[1] not in ("movie", "tv")
                or not parts[2].isdigit()):
            continue
        category, number = parts[1], int(parts[2])
        if category != default_type and not (req.kind == "anime" and category == "movie"
                                             and row.get("japaneseAnimation") is True):
            continue
        items[(category, number)] = (score or 6, row.get("displayTitle") or "")
    rng = random.Random(salt)
    ranked = sorted(sorted(items), key=lambda k: (items[k][0], rng.random()), reverse=True)
    return {i: items[i][1] for i in ranked[:4]}


@dataclass
class Deck:
    key: tuple
    sources: deque
    # Source cursors live independently from cached pages; evicting artwork,
    # pages or previously shown candidates never rewinds the TMDB traversal.
    busy: set = field(default_factory=set)
    rows: OrderedDict = field(default_factory=OrderedDict)
    calls: int = 0


class Engine:
    """Bounded latest-wins workers with a per-source cursor and a warm candidate pool."""
    def __init__(self, service, publish, poster_publish=None, *, progress_publish=None, overview_publish=None):
        self.service = service
        self.publish = publish
        self.progress_publish = progress_publish
        self.art = pick_cache.PosterQueue(service, poster_publish) if poster_publish else None
        self.overviews = pick_cache.OverviewQueue(service, overview_publish) if overview_publish else None
        self.lock = threading.RLock()
        self.changed = threading.Condition(self.lock)
        self.latest = 0
        self.closed = False
        self.pending = {}
        self.running = {}  # at most two online jobs and one local
        self.recent = defaultdict(lambda: deque(maxlen=RECENT))
        self.seen = defaultdict(set)
        self.filter_scopes = OrderedDict()
        self.age_values = OrderedDict()
        self.age_failures = OrderedDict()
        self.age_probed = OrderedDict()
        self.age_slots = threading.BoundedSemaphore(MAX_AGE_WORKERS)
        self.decks = OrderedDict()
        self.feedback_snapshot = (0, (), {})
        self.epoch = random.SystemRandom().getrandbits(64)
        self.impressions = pick_cache.Impressions(service) if hasattr(service, 'cache_dir') else None

    def valid(self, number):
        with self.lock:
            return not self.closed and self.latest == number

    def current(self, req):
        return self.valid(req.number) and (not req.external or req.cache_epoch is None
                                           or self.service.cache_epoch == req.cache_epoch)

    def cancel(self, number):
        with self.changed:
            self.latest = number
            self.pending.clear()
            self.changed.notify_all()
        if self.art:
            self.art.cancel(number)

    def close(self):
        with self.changed:
            self.closed = True
            self.pending.clear()
            self.changed.notify_all()
        if self.art:
            self.art.close()
        if self.overviews:
            self.overviews.close()

    def forget_cache(self):
        if self.overviews:
            self.overviews.cancel(clear=True)
        with self.lock:
            self.decks.clear()
            self.age_values.clear()
            self.age_failures.clear()
            self.age_probed.clear()
            if self.impressions:
                self.impressions = pick_cache.Impressions(self.service)

    def _touch_scope(self, group):
        if len(group) == 2:
            return
        self.filter_scopes[group] = None
        self.filter_scopes.move_to_end(group)
        while len(self.filter_scopes) > MAX_FILTER_SCOPES:
            old, _ = self.filter_scopes.popitem(last=False)
            self.seen.pop(old, None)
            self.recent.pop(old, None)

    def restart(self, external, kind, genres=(), age=""):
        filters = canonical_pick_genres(genres)
        age = canonical_pick_age(age)
        group = pick_scope(external, kind, filters, age)
        with self.lock:
            self.seen.pop(group, None)
            self.filter_scopes.pop(group, None)
            if filters or age:
                self.recent.pop(group, None)
            # Durable impressions remain soft and shared between filters.
            # Only an unfiltered replay resets the original impression scope.
            if self.impressions and not filters and not age:
                self.impressions.record(group, (), reset=True)
            if external:
                self.decks = OrderedDict((k, v) for k, v in self.decks.items()
                                         if not (k[0] == kind and k[-2:] == (filters, age)))

    def has_seen(self, external, kind, genres=(), age=""):
        with self.lock:
            return bool(self.seen.get(pick_scope(external, kind, genres, age)))

    def submit(self, request):
        lane = request.external
        if lane and request.cache_epoch is None:
            request = replace(request, cache_epoch=self.service.cache_epoch)
        with self.changed:
            if self.closed:
                return
            self.latest = request.number
            if self.art:
                self.art.cancel(request.number)
            self.pending.clear()
            self.pending[lane] = request
            self.changed.notify_all()
            running = self.running.get(lane, 0)
            if running < (2 if lane else 1):
                self.running[lane] = running + 1
                threading.Thread(target=self._run, args=(lane,), daemon=True,
                                 name="picks-online" if lane else "picks-local").start()

    def _run(self, lane):
        try:
            while True:
                with self.lock:
                    request = self.pending.pop(lane, None)
                    if request is None or self.closed:
                        return
                try:
                    cards, error, nxt = self._build(request)
                    if self.art and cards and request.external:
                        self.art.resolve(cards)
                except MissingPickToken:
                    cards, error, nxt = [], "Токен TMDB не найден", 0
                except Exception:
                    # No credentials or raw provider payloads in the UI.
                    cards, error, nxt = [], ("Проверьте токен TMDB и подключение к сети" if lane
                                             else "Не удалось обновить рекомендации"), 0
                if self.current(request):
                    try:
                        self.publish(request.number, cards, error, nxt)
                    except RuntimeError:
                        return
                    if (lane and nxt and cards and not error and self.current(request)
                            and (not request.age or self.art)):
                        # Predict the actual next request. A partial batch fills
                        # only its remaining slots; a completed replacement
                        # returns to normal full-page navigation. Age-filtered
                        # speculation is cache-only, not a certificate scan.
                        try:
                            limit = (request.limit - len(cards)) if len(cards) < request.limit else BATCH
                            upcoming = replace(request, page=nxt, limit=limit)
                            preview, _, _ = self._build(upcoming, warm=True, anticipated=cards)
                            if self.art and self.current(request):
                                self.art.resolve(preview)
                                self.art.schedule(preview, speculative=True, generation=request.number)
                        except Exception:
                            pass
        finally:
            # Atomically retire, including a request arriving between pop and exit.
            with self.lock:
                count = self.running[lane] - 1
                if count:
                    self.running[lane] = count
                else:
                    del self.running[lane]
                if lane in self.pending and not self.closed:
                    self.running[lane] = count + 1
                    threading.Thread(target=self._run, args=(lane,), daemon=True,
                                     name="picks-online" if lane else "picks-local").start()

    def _emit_partial(self, req, cards):
        """Publish only a stable prefix; resolve art on copies, not the selection."""
        if self.progress_publish is None or not cards or not self.current(req):
            return
        preview = [dict(card) for card in cards]
        if self.art:
            self.art.resolve(preview)
        if self.current(req):
            self.progress_publish(req.number, preview)

    def _deck(self, req, favorite, learned):
        preferred = sorted(favorite, key=lambda g: (-learned.get(g, 0), g))[:3]
        preferred += [g for g, weight in sorted(learned.items(), key=lambda p: (-p[1], p[0]))
                      if weight > .05 and g not in preferred][:3 - len(preferred)]
        filters = canonical_pick_genres(req.genres)
        age = canonical_pick_age(req.age)
        if filters or age:
            preferred = []  # Explicit discovery is independent of favorite changes.
        seeds = seed_titles(req, self.epoch) if not filters and not age and hasattr(self.service, "related_picks") else {}
        sources = list(seeds)
        default_type = "movie" if req.kind == "movie" else "tv"
        if filters:
            # Explicit genres use Discover, not unrelated seed pages. For
            # anime, (animation AND A) OR (animation AND B) is represented by
            # separate bounded cursors rather than ambiguous mixed operators.
            categories = (default_type, "movie") if req.kind == "anime" else (default_type,)
            for category in categories:
                supported = provider_genre_keys(category, filters)
                if not supported:
                    continue
                if req.kind == "anime":
                    queries = [("animation",)] if "animation" in supported else [(g,) for g in supported]
                    sources.extend((category, 0, query) for query in queries)
                else:
                    sources.append((category, 0, supported))
            if req.kind == "anime":
                # Interleave movie/TV sources so both are reachable promptly.
                tv = [s for s in sources if s[0] == "tv"]
                movie = [s for s in sources if s[0] == "movie"]
                sources = [s for i in range(max(len(tv), len(movie))) for s in
                           (tv[i:i+1] + movie[i:i+1])]
        else:
            # Original favorite/learned and related recommendation workflow.
            sources.insert(min(1, len(sources)), (default_type, 0))
            if req.kind == "anime":
                sources.insert(min(2, len(sources)), ("movie", 0))
        key = (req.kind, req.locale, self.service.cache_epoch, tuple(preferred), tuple(seeds), filters, age)
        with self.lock:
            deck = self.decks.get(key)
            if deck is None:
                deck = self.decks[key] = Deck(key, deque((s, 1, 0.) for s in sources))
            self.decks.move_to_end(key)
            while len(self.decks) > MAX_DECKS:
                self.decks.popitem(last=False)
        return deck, seeds

    def _load(self, deck, source, page):
        kind, locale, epoch, genres, _, filters, age = deck.key
        category, number = source[:2]
        query_genres = source[2] if len(source) > 2 else ()
        default_type = "movie" if kind == "movie" else "tv"
        # Preserve old cache keys for the original provider lane; the new
        # anime movie source has a typed key, separate even for equal IDs.
        cache_source = number if category == default_type and not query_genres else source
        cache_key = (kind, locale, cache_source, () if number else genres, page)
        if filters or age:
            # All age bands scan ordinary public pages. Reuse the same
            # pages across bands; a separate per-band deck owns its cursor.
            cache_key += (filters, "age-scan" if age else "")
        if age:
            cache_key += (AGE_VERSION,)
        key = json.dumps(cache_key, ensure_ascii=False)
        saved = pick_cache.read_page(self.service, key)
        unsafe = False
        def valid_movie(row):
            return (provider_key(row.get("url")).startswith("tmdb:movie:")
                    and movie_classification(row) is (kind == "anime"))

        if saved and category == "movie":
            verified = [r for r in saved[1] if valid_movie(r)]
            unsafe = len(verified) != len(saved[1])
            # Legacy animated rows have no verified origin. Revalidate only
            # affected pages and keep verified non-anime rows for offline use.
            saved = (saved[0] and not unsafe, verified, saved[2])
        if saved and saved[0]:
            return saved[1:]
        try:
            if number:
                rows, nxt = self.service.related_picks(category, number, anime=kind == "anime",
                                                       page=page, locale=locale)
            else:
                options = {"filter_genres": query_genres} if query_genres else {}
                rows, nxt = self.service.discover_picks(category, genres, set(), anime=kind == "anime",
                                                        page=page, locale=locale, **options)
        except MissingPickToken:
            if category == "movie" and saved and saved[1]:
                return saved[1:]
            raise
        except Exception:
            if saved and (saved[1] or not unsafe):
                return saved[1:]
            raise
        if category == "movie":
            rows = [r for r in rows if valid_movie(r)]
        pick_cache.write_page(self.service, key, rows, nxt, epoch)
        return rows, nxt

    def _step(self, req, deck, seeds, warm, *, scan_deadline=None):
        """Reserve one cursor; stale/cancelled responses cannot change UI impressions."""
        with self.changed:
            deadline = time.monotonic() + CURSOR_WAIT
            if scan_deadline is not None:
                deadline = min(deadline, scan_deadline)
            while self.current(req) and deck.key[2] == self.service.cache_epoch:
                now = time.monotonic()
                if scan_deadline is not None and now >= scan_deadline:
                    return False
                claim = next((v for v in deck.sources if v[2] <= now), None)
                if claim:
                    deck.sources.remove(claim)
                    source, page, _ = claim
                    deck.busy.add(source)
                    break
                if deck.busy and not warm:
                    remaining = deadline - now
                    if remaining <= 0:
                        return False
                    self.changed.wait(min(.10, remaining))
                    continue
                if deck.sources:
                    raise RuntimeError("Provider temporarily unavailable")
                return False
            else:
                return False
        try:
            rows, nxt = self._load(deck, source, page)
        except Exception:
            with self.changed:
                deck.busy.discard(source)
                deck.sources.append((source, page, time.monotonic() + 1.))
                self.changed.notify_all()
            raise
        with self.changed:
            deck.busy.discard(source)
            if type(nxt) is int and page < nxt <= 500:
                deck.sources.append((source, nxt, 0.))
            if not self.closed and deck.key[2] == self.service.cache_epoch:
                for r in rows:
                    k = identity(r)
                    if k and k not in deck.rows:
                        # Age evidence is resolved from the typed certificate
                        # cache, independent of the Discover cursor.
                        media_kind = "movie" if source[0] == "movie" else req.kind
                        deck.rows[k] = dict(r, kind=media_kind, seedTitle=seeds.get(source, ""))
                    # Retain recently fetched items; prioritize discarding cards
                    # already delivered if a long-lived deck reaches its bound.
                    if len(deck.rows) > RESERVOIR:
                        seen = self.seen.get(pick_scope(True, req.kind, req.genres, req.age), ())
                        victim = next((v for v in deck.rows if v in seen), next(iter(deck.rows)))
                        del deck.rows[victim]
                deck.calls += 1
            self.changed.notify_all()
        return True

    def hidden_for(self, req):
        hidden, skips = expand_feedback(req.views, canonical_hidden(req.hidden),
                                       feedback.valid_skips(req.skipped))
        with self.lock:
            if self.current(req):
                self.feedback_snapshot = req.number, tuple(sorted(hidden)), skips
        return hidden, skips

    def learned_feedback(self, req):
        with self.lock:
            number, hidden, skips = self.feedback_snapshot
            return (hidden, skips) if number == req.number else ((), {})

    def _age_key(self, row):
        key = identity(row)
        parts = key.split(":")
        if (len(parts) == 3 and parts[0] == "tmdb" and parts[1] in ("movie", "tv")
                and 0 < len(parts[2]) <= 16 and parts[2].isascii() and parts[2].isdigit()
                and 0 < int(parts[2]) < 10**16):
            return self.service.cache_epoch, key
        return None

    @staticmethod
    def _age_evidence(value):
        """Normalize typed provider results; accept legacy helper/test strings."""
        if isinstance(value, AgeFact):
            rating = canonical_pick_age(value.rating)
            return (rating, value.region, value.label) if rating and value.region != "RU" else None
        rating = canonical_pick_age(value)
        # Legacy helper strings/test fixtures have no geographical provenance;
        # never manufacture a Russian source for them.
        return (rating, "", "") if rating else None

    def _cached_age(self, key):
        helper = getattr(self.service, "age_ratings", None)
        if not helper:
            return None
        _, category, number = key[1].split(":")
        value = None
        try:
            # No network: resolve both movie and TV cached certificates
            # before assigning scarce per-title lookup slots.
            peek = getattr(helper, "peek_fact", None) or getattr(helper, "peek", None)
            if peek:
                value = self._age_evidence(peek(category, int(number)))
            if not value:
                with self.lock:
                    already = key in self.age_probed
                    self.age_probed[key] = None
                    self.age_probed.move_to_end(key)
                    while len(self.age_probed) > AGE_MEMORY:
                        self.age_probed.popitem(last=False)
                cached = getattr(helper, "cached_fact", None) or getattr(helper, "cached", None)
                if cached and not already:
                    value = self._age_evidence(cached(category, int(number)))
        except Exception:
            pass
        if value:
            with self.lock:
                if key[0] == self.service.cache_epoch:
                    self.age_values[key] = (time.monotonic() + AGE_VALUE_TTL, value)
                    self.age_values.move_to_end(key)
                    while len(self.age_values) > AGE_MEMORY:
                        self.age_values.popitem(last=False)
        return value

    def _age_partition(self, req, rows):
        """Return verified/indicative matches and unresolved typed candidates."""
        age = canonical_pick_age(req.age)
        if not age:
            return rows, []
        matched, pending = [], []
        for row in rows:
            known = canonical_pick_age(row.get("ageRating"))
            region = row.get("ageRatingRegion", "")
            # Never keep evidence from the retired Russian certification
            # policy, including any Discover row cached under an old policy.
            evidence = ((known, region, row.get("ageRatingLabel", ""))
                        if known and region != "RU" and row.get("ageRatingSource") != "discover" else None)
            key = self._age_key(row)
            if key:
                with self.lock:
                    checked = self.age_values.get(key)
                value = checked[1] if checked and checked[0] > time.monotonic() else None
                if not value and not evidence:
                    value = self._cached_age(key)
                if value:
                    evidence = value
            if evidence:
                if evidence[0] == age:
                    matched.append(dict(row, ageRating=evidence[0], ageRatingRegion=evidence[1],
                                        ageRatingLabel=evidence[2]))
            elif not req.external and (not key or not req.online):
                # Local files without a recorded tag may be browsed as
                # unlabelled, but do not claim a provider's failed verification.
                if age == "unknown":
                    matched.append(row)
            elif key and req.online:
                pending.append(row)
        return matched, pending

    def _pending_age_more(self, pending):
        """Do not advertise a dead next-page button during failure cooldown."""
        with self.lock:
            now = time.monotonic()
            return any((key := self._age_key(row)) and (key not in self.age_failures or
                       now - self.age_failures[key] >= AGE_RETRY) for row in pending)

    def _verify_ages(self, req, pending, budget, deadline, on_update, attempted_keys):
        """At most three daemon workers and a bounded explicit-filter budget."""
        helper = getattr(self.service, "age_ratings", None)
        if not helper or budget <= 0 or time.monotonic() >= deadline:
            return 0, False
        with self.lock:
            now = time.monotonic()
            keys = list(dict.fromkeys(self._age_key(row) for row in pending))
            fresh = [k for k in keys if k and k not in attempted_keys and
                     (k not in self.age_failures or now - self.age_failures[k] >= AGE_RETRY)]
        jobs = deque(fresh[:budget])
        queued = len(jobs)
        if not queued:
            return 0, False
        attempted = 0
        results = Queue()
        stop = threading.Event()
        work_lock = threading.Lock()

        def current():
            return not stop.is_set() and self.current(req) and time.monotonic() < deadline

        def worker():
            nonlocal attempted
            try:
                while current():
                    with work_lock:
                        if not jobs:
                            return
                        key = jobs.popleft()
                    if not self.age_slots.acquire(timeout=max(0., deadline - time.monotonic())):
                        return
                    try:
                        if not current() or self.service.cache_epoch != key[0]:
                            return
                        with work_lock:
                            if not current():
                                return
                            attempted += 1
                            attempted_keys.add(key)
                        _, category, number = key[1].split(":")
                        lookup = getattr(helper, "lookup_fact", None) or helper.lookup
                        value = lookup(category, int(number), should_continue=current, deadline=deadline)
                        results.put((key, self._age_evidence(value)))
                    except Exception:
                        results.put((key, ""))
                    finally:
                        self.age_slots.release()
            finally:
                results.put(None)

        active = min(MAX_AGE_WORKERS, queued)
        consecutive_failures = 0
        unavailable = False
        for _ in range(active):
            threading.Thread(target=worker, name="pick-age", daemon=True).start()
        try:
            while active and current():
                try:
                    result = results.get(timeout=max(.001, min(.05, deadline - time.monotonic())))
                except Empty:
                    continue
                if result is None:
                    active -= 1
                    continue
                key, value = result
                with self.lock:
                    if not self.current(req) or key[0] != self.service.cache_epoch:
                        break
                    if value:
                        self.age_values[key] = (time.monotonic() + AGE_VALUE_TTL, value)
                        self.age_values.move_to_end(key)
                        self.age_failures.pop(key, None)
                    else:
                        self.age_failures[key] = time.monotonic()
                        self.age_failures.move_to_end(key)
                    for store in (self.age_values, self.age_failures):
                        while len(store) > AGE_MEMORY:
                            store.popitem(last=False)
                consecutive_failures = 0 if value else consecutive_failures + 1
                if consecutive_failures >= AGE_FAILURE_LIMIT:
                    unavailable = True
                    break  # Do not keep hammering an unavailable provider.
                if on_update():
                    break
        finally:
            # A late worker cannot start another lookup after this wave ends.
            # Its network slot remains owned until it actually returns.
            with work_lock:
                stop.set()
                remaining_budget = attempted
        return remaining_budget, unavailable

    def _build(self, req, *, warm=False, anticipated=()):
        favorite, learned = profile(req.views, req.kind, req.ratings, req.favorites)
        # A prediction is only a disposable cache: never change the request's
        # learned feedback snapshot or record a speculative impression.
        hidden, skips = (expand_feedback(req.views, canonical_hidden(req.hidden),
                                         feedback.valid_skips(req.skipped))
                         if warm else self.hidden_for(req))
        hidden |= set(req.pending)
        filters = frozenset(canonical_pick_genres(req.genres))
        age = canonical_pick_age(req.age)
        age_budget = MAX_AGE_SCAN_LOOKUPS if req.external else MAX_AGE_LOOKUPS
        age_attempted = set()
        age_unavailable = False
        age_deadline = (time.monotonic() + AGE_SCAN_WAIT if req.external and age and not warm else None)
        group = pick_scope(req.external, req.kind, req.genres, req.age)
        with self.lock:
            if warm:
                seen, recent = set(self.seen.get(group, ())), tuple(self.recent.get(group, ()))
            else:
                self._touch_scope(group)
                seen, recent = set(self.seen[group]), tuple(self.recent[group])
        if anticipated:
            ids = [r["identity"] for r in anticipated]
            recent += tuple(i for i in ids if i not in seen)
            seen.update(ids)
        carry = self.impressions.snapshot((req.external, req.kind)) if self.impressions else ()
        def not_recent(row):
            return (not is_skipped(row, skips)
                    and (not carry or pick_cache.Impressions.fingerprint(identity(row)) not in carry))

        more = False
        selected = []
        # The warm request has the likely following page's limit. Use the
        # exact same selection and seed as its future foreground equivalent.
        target = max(1, min(BATCH, req.limit))

        def select(available, *, fresh_only=False):
            remaining = target - len(selected)
            if remaining <= 0:
                return
            seed = self.epoch ^ len(seen)
            selected_ids = {c['identity'] for c in selected}
            candidates = [r for r in available if identity(r) not in selected_ids]
            if fresh_only:
                candidates = [r for r in candidates if not_recent(r)]
            selected.extend(choose_available(candidates, favorite, learned, recent, carry, skips, seed,
                                             limit=remaining, allow_skipped=not more and not fresh_only and not selected))

        def enough(available):
            return (sum(map(not_recent, available)) if req.external else len(available)) >= target

        def filter_age(eligible, *, drain=False):
            nonlocal age_budget, age_unavailable
            available, pending = self._age_partition(req, eligible)
            while age and pending and not enough(available) and age_budget and not warm:
                # A verification wave has a short independent deadline, while
                # foreground age discovery may scan several provider pages.
                # It never spawns more than the global three network workers.
                wave_deadline = time.monotonic() + AGE_WAIT
                if age_deadline is not None:
                    wave_deadline = min(wave_deadline, age_deadline)
                def progress():
                    current, _ = self._age_partition(req, eligible)
                    more_before = len(selected)
                    if self.progress_publish:
                        select(current, fresh_only=True)
                        if more_before < len(selected) < target:
                            self._emit_partial(req, selected)
                    return enough(current)
                # Emit already cached matches before waiting on missing facts.
                progress()
                spent, unavailable = self._verify_ages(req, pending, min(age_budget, MAX_AGE_LOOKUPS),
                                                       wave_deadline, progress, age_attempted)
                age_budget -= spent
                age_unavailable |= unavailable
                available, pending = self._age_partition(req, eligible)
                # If no further provider page exists, use the remaining budget
                # on already fetched unresolved titles. Do not retry a stalled
                # wave or re-verify the same title within this request.
                if (age_unavailable or not drain or not spent or time.monotonic() >= wave_deadline
                        or not any(self._age_key(row) not in age_attempted for row in pending)):
                    break
            return available, pending

        if not req.external:
            local = [r for r in req.views if matches_kind(r, req.kind)]
            expanded = expand_local_seen(local, seen)
            # Learned aliases belong only to a currently valid local request
            # and its per-kind runtime history. A replay resets them too.
            if expanded != seen:
                with self.lock:
                    if not self.current(req):
                        return [], "", 0
                    self.seen[group].update(expanded)
                seen = expanded
            raw = [r for r in local
                   if matches_genres(r, filters)
                   and not r.get("missing") and not r.get("offline") and not r.get("watchedCount")
                   and not r.get("manualWatched") and not req.ratings.get(r.get("id"))
                   and not req.ratings.get(r.get("linkedId"))]
            available, pending = filter_age(unique_candidates(raw, hidden, seen))
            more = self._pending_age_more(pending)
        else:
            if not req.online:
                return [], "Включите онлайн-метаданные", 0
            excluded = seen | {k for row in req.views for k in signals(row) if k.startswith("tmdb:")}
            deck, seeds = self._deck(req, favorite, learned)
            failure = None
            with self.lock:
                initial_calls = deck.calls
            # At most one extra public page, only if the existing reservoir
            # cannot supply enough new cards. Age previews use verified facts
            # already available in memory/disk and do not request TMDB.
            max_fetch = (0 if age else 1) if warm else MAX_AGE_FETCH if age else MAX_REFILL_FETCH
            refill_deadline = time.monotonic() + REFILL_WAIT
            for i in range(max_fetch + 1):
                with self.lock:
                    rows = list(deck.rows.values())
                    provider_more = bool(deck.sources or deck.busy)
                    more = provider_more
                eligible = unique_candidates((r for r in rows if matches_genres(r, filters)), hidden, excluded)
                available, pending = filter_age(eligible, drain=not provider_more)
                more = provider_more or self._pending_age_more(pending)
                # A partially filtered provider page is not a complete shelf.
                # Emit fresh cards now while bounded foreground refill continues;
                # the final result preserves that prefix, even after a failure.
                fresh_count = sum(map(not_recent, available))
                usable_count = sum(not is_skipped(row, skips) for row in available)
                if (not self.current(req) or not provider_more or i == max_fetch
                        or (not age and not warm and i >= MAX_FETCH and
                            (usable_count >= target or time.monotonic() >= refill_deadline))
                        or (age and (age_unavailable or not age_budget or (age_deadline is not None
                                                       and time.monotonic() >= age_deadline)))
                        or fresh_count >= target):
                    break
                if not warm and self.progress_publish and fresh_count:
                    before = len(selected)
                    select(available, fresh_only=True)
                    if len(selected) > before:
                        self._emit_partial(req, selected)
                try:
                    if age:
                        stepped = self._step(req, deck, seeds, warm, scan_deadline=age_deadline)
                    elif not warm and i >= MAX_FETCH:
                        stepped = self._step(req, deck, seeds, warm, scan_deadline=refill_deadline)
                    else:
                        stepped = self._step(req, deck, seeds, warm)
                    if not stepped:
                        break
                except MissingPickToken:
                    raise
                except Exception as exc:
                    failure = exc
            # A speculative fetch can publish its final provider page between
            # our snapshot and _step(). In that case _step sees no remaining
            # cursor and returns False; the previous snapshot is now stale.
            # Re-read after the bounded fetch loop without making another call.
            with self.lock:
                if not self.current(req):
                    return [], "", 0
                rows = list(deck.rows.values())
                provider_more = bool(deck.sources or deck.busy)
                made_progress = deck.calls > initial_calls
            eligible = unique_candidates((r for r in rows if matches_genres(r, filters)), hidden, excluded)
            available, pending = self._age_partition(req, eligible)
            more = provider_more or self._pending_age_more(pending)
            if failure and not available and not (age and (made_progress or self._pending_age_more(pending))):
                raise failure
        if not self.current(req):
            return [], "", 0
        # Unlike strict in-session suppression, previous runs only demote
        # impressions: a tiny finite library can still be browsed on restart.
        # If more discovery is necessary, only predict its stable fresh
        # prefix. Familiar/skipped items may be displaced by the next fetch;
        # do not spend speculative poster bandwidth on those candidates.
        select(available, fresh_only=warm and more)
        if age and not selected and (age_unavailable or (not more and pending)):
            return [], "Не удалось загрузить метаданные из TMDB", 0
        selected_ids = {card["identity"] for card in selected}
        unseen_available = any(identity(row) not in selected_ids for row in available)
        return selected, "", req.page + 1 if more or unseen_available else 0

    def accepted(self, request, cards, *, refresh=False):
        """Only delivered titles are impressions. Refresh is not a history reset."""
        group = pick_scope(request.external, request.kind, request.genres, request.age)
        with self.lock:
            if not self.current(request):
                return
            self._touch_scope(group)
            ids = [row["identity"] for row in cards]
            self.seen[group].update(ids)
            if not request.external:
                # Keep stable local/manual aliases even as an automatic match
                # is learned, reset or rebound. These never enter the page cache.
                self.seen[group].update(alias for row in cards
                                        for alias in (row.get("key"), row.get("linkedKey")) if alias)
            self.recent[group].extend(ids)
            if self.impressions and ids:
                self.impressions.record((request.external, request.kind), ids)
