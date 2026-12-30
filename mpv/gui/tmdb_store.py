"""TMDB metadata and override JSON persistence.

This module owns only file encoding, validation and atomic replacement.
Snapshots, locks, revisions, dirty counters and rollback remain in the
metadata service. Callers must provide the same serialized snapshot and hold
their existing locks when writing.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from config import parse_int


def load_meta(path: Path) -> dict[str, Any]:
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            raw = json.load(handle)
        if isinstance(raw, dict) and isinstance(raw.get("shows"), dict):
            ratings = raw.get("episode_ratings")
            return {
                "version": 1,
                "shows": raw["shows"],
                "episode_ratings": ratings if isinstance(ratings, dict) else {},
            }
    except (OSError, ValueError, RecursionError):
        pass
    return {"version": 1, "shows": {}, "episode_ratings": {}}


def load_overrides(path: Path) -> dict[str, dict[str, Any]]:
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            raw = json.load(handle)
        shows = raw.get("shows") if isinstance(raw, dict) else None
        if not isinstance(shows, dict):
            return {}
        result: dict[str, dict[str, Any]] = {}
        for key, value in shows.items():
            if not isinstance(key, str) or not key or not isinstance(value, dict):
                continue
            tmdb_id = max(0, parse_int(value.get("tmdb_id"), 0))
            title = value.get("title")
            title = title.strip() if isinstance(title, str) else ""
            if tmdb_id > 0 or title:
                result[key] = {"tmdb_id": tmdb_id, "title": title}
        return result
    except (OSError, ValueError, RecursionError):
        return {}


def _write_json_atomic(path: Path, directory: Path, payload: dict[str, Any]) -> None:
    """Replace the original JSON only after writing its same-directory temporary file."""
    tmp = path.with_suffix(".json.tmp")
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def save_meta(path: Path, cache_dir: Path, snapshot: dict[str, Any]) -> bool:
    # Metadata is a disposable cache. A failed write leaves pending dirty
    # counters untouched in the service so the next flush can retry it.
    try:
        _write_json_atomic(path, cache_dir, snapshot)
        return True
    except OSError:
        return False


def save_overrides(path: Path, control_dir: Path, overrides: dict[str, dict[str, Any]], *, strict=False) -> None:
    # The durable binding must never diverge from the live one; strict writes
    # propagate the original disk error so the service can roll back.
    try:
        _write_json_atomic(path, control_dir, {"version": 1, "shows": overrides})
    except OSError:
        if strict:
            raise
