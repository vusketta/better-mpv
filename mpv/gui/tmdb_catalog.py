"""Pure TMDB catalogue projections, genre keys and title matching.

The service owns HTTP, cache state and cancellation. These helpers translate
already-received provider values without touching files, network or the clock.
"""
from __future__ import annotations

import difflib
import re
from typing import Any

from config import parse_float, parse_int


# Genre filters use the same local key in RU/EN libraries. Unknown labels
# from other sources remain usable and are never discarded.
_GENRE_EN = dict(line.split(":", 1) for line in (
    "драма:drama", "комедия:comedy", "триллер:thriller", "мультфильм:animation",
    "документальный:documentary", "боевик:action", "приключения:adventure",
    "криминал:crime", "семейный:family", "фэнтези:fantasy", "история:history",
    "ужасы:horror", "музыка:music", "детектив:mystery", "мелодрама:romance",
    "фантастика:science fiction", "телевизионный фильм:tv movie", "военный:war",
    "вестерн:western", "боевик и приключения:action & adventure",
    "детский:kids", "новости:news", "реалити-шоу:reality", "нф и фэнтези:sci-fi & fantasy",
    "мыльная опера:soap", "ток-шоу:talk", "война и политика:war & politics",
))


def genre_key(genre):
    name = str(genre or "").strip().casefold()
    return _GENRE_EN.get(name, name)


# Stable genre IDs from TMDB's movie/TV genre lists. Keeping both labels here
# removes an entire network round trip before the first recommendation.
_PICK_GENRES = {number: (ru[:1].upper() + ru[1:], _GENRE_EN[ru].title())
                for number, ru in (
    (28, "боевик"), (12, "приключения"), (16, "мультфильм"), (35, "комедия"),
    (80, "криминал"), (99, "документальный"), (18, "драма"), (10751, "семейный"),
    (14, "фэнтези"), (36, "история"), (27, "ужасы"), (10402, "музыка"),
    (9648, "детектив"), (10749, "мелодрама"), (878, "фантастика"),
    (10770, "телевизионный фильм"), (53, "триллер"), (10752, "военный"),
    (37, "вестерн"), (10759, "боевик и приключения"), (10762, "детский"),
    (10763, "новости"), (10764, "реалити-шоу"), (10765, "нф и фэнтези"),
    (10766, "мыльная опера"), (10767, "ток-шоу"), (10768, "война и политика"))}
# TMDB publishes different genre IDs for films and TV. A genre filter
# presents only options that the selected provider lane understands.
_MOVIE_GENRE_IDS = frozenset((28, 12, 16, 35, 80, 99, 18, 10751, 14, 36, 27,
                              10402, 9648, 10749, 878, 10770, 53, 10752, 37))
_TV_GENRE_IDS = frozenset((10759, 16, 35, 80, 99, 18, 10751, 10762, 9648, 10763,
                           10764, 10765, 10766, 10767, 10768, 37))


PICK_AGES = frozenset(("0+", "6+", "12+", "16+", "18+", "unknown"))


def canonical_pick_age(value):
    return value if isinstance(value, str) and value in PICK_AGES else ""


def canonical_pick_genres(values):
    if not isinstance(values, (list, tuple, set, frozenset)):
        return ()
    return tuple(sorted({genre_key(g) for g in values
                         if isinstance(g, str) and 0 < len(g.strip()) <= 100})[:64])


def provider_genre_ids(category, genres):
    ids = _MOVIE_GENRE_IDS if category == "movie" else _TV_GENRE_IDS
    wanted = set(canonical_pick_genres(genres))
    return tuple(i for i, labels in _PICK_GENRES.items() if i in ids and genre_key(labels[0]) in wanted)


def provider_genre_keys(category, genres):
    return tuple(genre_key(_PICK_GENRES[i][0]) for i in provider_genre_ids(category, genres))


def pick_filter_genre_choices(kind, locale):
    ids = (_MOVIE_GENRE_IDS if kind == "movie" else _TV_GENRE_IDS if kind == "series"
           else _MOVIE_GENRE_IDS | _TV_GENRE_IDS)
    choices = [dict(key=genre_key(labels[0]), label=labels[locale == "en-US"])
               for i, labels in _PICK_GENRES.items() if i in ids]
    return sorted(choices, key=lambda row: row["label"].casefold())


_PICK_IMAGE_PATH = re.compile(r"/[A-Za-z0-9_-]{1,120}[.](?:jpg|jpeg|png|webp)")


def japanese_animation(genre_ids, row):
    """Classify Japanese animation from provider data, never by title.

    True/False are verified classifications; None means insufficient data.
    Movie lists usually expose original_language rather than origin_country;
    full movie details may instead supply production_countries.
    """
    if not isinstance(genre_ids, (list, tuple)):
        return None
    ids = {g for g in genre_ids if type(g) is int}
    if not ids:
        return None
    if 16 not in ids:
        return False
    countries = row.get("origin_country")
    countries = {c for c in countries if isinstance(c, str) and re.fullmatch(r"[A-Z]{2}", c)} \
        if isinstance(countries, list) else set()
    production = row.get("production_countries")
    if isinstance(production, list):
        countries.update(c["iso_3166_1"] for c in production if isinstance(c, dict)
                         and isinstance(c.get("iso_3166_1"), str)
                         and re.fullmatch(r"[A-Z]{2}", c["iso_3166_1"]))
    language = row.get("original_language")
    if "JP" in countries or language == "ja":
        return True
    if countries or (isinstance(language, str) and re.fullmatch(r"[a-z]{2}", language)
                     and language != "xx"):
        return False
    return None


def pick_overview(value: Any) -> str:
    """Bound and normalize an already available title synopsis for a card."""
    if not isinstance(value, str):
        return ""
    clean = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", value[:2000]).split())
    return clean if len(clean) <= 700 else clean[:699].rstrip() + "…"


def normalize_title(value: Any) -> str:
    text = str(value or "").lower().replace("ё", "е")
    text = re.sub(r"[^\w]+", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


def has_cyrillic(text: Any) -> bool:
    return any("\u0400" <= ch <= "\u04ff" for ch in str(text or ""))


def title_score(query: str, names: list[str]) -> float:
    q = normalize_title(query)
    if not q:
        return 0.0
    best = 0.0
    q_tokens = set(q.split())
    for raw in names:
        n = normalize_title(raw)
        if not n:
            continue
        if q == n:
            return 1.0
        if n.startswith(q) or q.startswith(n):
            score = 0.85 + 0.1 * min(len(q), len(n)) / max(len(q), len(n))
        else:
            ratio = difflib.SequenceMatcher(None, q, n).ratio()
            n_tokens = set(n.split())
            union = q_tokens | n_tokens
            jaccard = len(q_tokens & n_tokens) / len(q_tokens | n_tokens) if union else 0.0
            score = max(ratio, 0.6 * ratio + 0.4 * jaccard)
        if score > best:
            best = score
    return best


def recommendation_page(data, category, excluded, anime, filters, strict_ids,
                        seed_id, page, names, *, image_base):
    """Project a validated provider page; keep provider cursor semantics."""
    cards = []
    for row in data["results"][:20]:
        if not isinstance(row, dict) or row.get("adult") or row.get("media_type", category) != category:
            continue
        number = row.get("id")
        title = row.get("title") or row.get("name")
        if (type(number) is not int or not 0 < number < 10**16 or number in excluded
                or not isinstance(title, str) or not title.strip()):
            continue
        tags = row.get("genre_ids") or []
        if not isinstance(tags, list):
            continue
        if filters and not any(g in strict_ids for g in tags if type(g) is int):
            continue
        classification = japanese_animation(tags, row)
        if category == "movie":
            # Keep western animation and Japanese live-action films;
            # unclassified animated titles are not safe film candidates.
            if classification is not anime:
                continue
        elif (not anime and classification is True) or (
                anime and (classification is False or (seed_id and classification is not True))):
            continue
        image = row.get("poster_path") or ""
        cards.append(dict(displayTitle=title[:250], genres=[names[g] for g in tags if type(g) is int and g in names],
                          overview=pick_overview(row.get("overview")), japaneseAnimation=classification,
                          yearText=str(row.get("release_date") or row.get("first_air_date") or "")[:4],
                          rating=max(0., min(10., parse_float(row.get("vote_average"), 0.))),
                          votes=max(0, parse_int(row.get("vote_count"), 0)),
                          posterUrl=f"{image_base}/w342{image}" if isinstance(image, str) and _PICK_IMAGE_PATH.fullmatch(image) else "",
                          url=f"https://www.themoviedb.org/{category}/{number}"))
    next_page = page + 1 if page < min(500, parse_int(data.get("total_pages"), 1)) else 0
    return cards, next_page

def search_title_rows(items, seen, *, limit=10):
    """Normalize/search-deduplicate a provider response in input order."""
    seen = set(seen)
    results = []
    for item in items:
        if not isinstance(item, dict):
            continue
        tmdb_id = parse_int(item.get("id"), 0)
        if tmdb_id <= 0 or tmdb_id in seen:
            continue
        title = str(item.get("name") or item.get("title") or "").strip()
        if not title:
            continue
        original = str(item.get("original_name") or item.get("original_title") or "").strip()
        date = str(item.get("first_air_date") or item.get("release_date") or "")
        seen.add(tmdb_id)
        results.append({
            "id": tmdb_id,
            "title": title,
            "originalTitle": original if original and original != title else "",
            "year": date[:4] if len(date) >= 4 and date[:4].isdigit() else "",
            "overview": str(item.get("overview") or "").strip(),
        })
        if len(results) >= limit:
            return results
    return results


def search_folder(folder, category):
    """Derive the same movie-folder query and optional release year."""
    year = ""
    if category == "movie":
        title = folder.replace(".", " ").replace("_", " ")
        match = re.search(r"(?<!\d)(?:19|20)\d{2}(?!\d)", title)
        if match and title[:match.start()].strip(" (["):
            year = match.group()
            title = title[:match.start()].strip(" ([")
        folder = re.split(r"\b(?:2160p|1080p|720p|4k|bluray|web-dl)\b", title, flags=re.I)[0].strip(" -[(") or folder
    return folder, year


def best_title_match(results, folder, *, score_title=title_score):
    """Select the first highest-scoring valid TMDB identity above the cutoff."""
    best: tuple[float, int] | None = None
    for item in results or []:
        if not isinstance(item, dict):
            continue
        tmdb_id = parse_int(item.get("id"), 0)
        if tmdb_id <= 0:
            continue
        names = [str(item.get("name") or item.get("title") or ""), str(item.get("original_name") or item.get("original_title") or "")]
        score = score_title(folder, names)
        if best is None or score > best[0]:
            best = (score, tmdb_id)
    if best and best[0] >= 0.55:
        return best[1]
    return None
