"""Presentation-only protection for unfinished library episodes."""
from i18n import tr
from media import normalize_key


def finished(episode):
    return bool(episode.get("finished") or (episode.get("progress") or {}).get("finished"))


def eligible(episode, kind):
    return bool(episode.get("path") and kind != "movie" and not finished(episode))


def hidden(episode, kind, enabled, revealed):
    return bool(enabled and eligible(episode, kind) and normalize_key(episode["path"]) not in revealed)


def safe_label(episode):
    season = int(episode.get("season") or 0)
    number = int(episode.get("episode") or episode.get("episodeNumber") or 0)
    if number:
        return f"S{season:02d}E{number:02d}" if season else f"E{number:02d}"
    return tr("Серия") + ((" " + episode["numberText"]) if episode.get("numberText") else "")


def protected_episode(episode, kind, enabled, revealed):
    if not enabled or not eligible(episode, kind):
        return episode
    result = dict(episode, spoilerAvailable=True, spoilerHidden=hidden(episode, kind, enabled, revealed))
    if result["spoilerHidden"]:
        result.update(
            episodeTitle="", stillUrl="", filename="", label=safe_label(episode),
            hasRating=False, rating=0.0, ratingText="", ratingVotes=0, ratingSource="",
        )
    return result


def protected_player(view, index, enabled, revealed):
    if not enabled or not view.get("current"):
        return view
    current = view["current"]
    hit = index.get(normalize_key(current.get("path")))
    if not hit or hit["show"].get("kind") == "movie":
        return view
    kind = hit["show"].get("kind")
    if hidden(hit["episode"], kind, enabled, revealed):
        label = safe_label(hit["episode"])
        current = dict(current, episodeTitle="", stillUrl="", filename="", label=label, subtitle=label,
                       hasRating=False, rating=0.0, ratingText="", ratingVotes=0, ratingSource="")
        view = dict(view, current=current, filename="", media_title="")
    target = hit.get("next")
    if target and hidden(target, kind, enabled, revealed):
        label = safe_label(target)
        current = dict(current, next=dict(current.get("next") or {}, label=label, title="", filename=""))
        view = dict(view, current=current, nextLabel=label)
    return view
