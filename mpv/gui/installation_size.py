"""Logical size of managed installation files, never the mpv profile or media tree."""
from __future__ import annotations

from functools import lru_cache
import os
from pathlib import Path
import re
import stat
import sys
import time


def _plain(path: Path):
    """lstat every ancestor: directory junctions and symlinks are not traversed."""
    try:
        for part in reversed((path, *path.parents)):
            info = part.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                return None
        return info
    except OSError:
        return None


def _manifest_paths(manifest: Path):
    info = _plain(manifest)
    if info is None or not stat.S_ISREG(info.st_mode) or info.st_size > 128_000:
        return None
    try:
        lines = manifest.read_text(encoding='utf-8-sig').splitlines()
    except (OSError, UnicodeError):
        return None
    result = []
    for line in lines:
        name = line.split(' ', 1)[0].removeprefix('mpv/')
        if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_][A-Za-z0-9_.-]*)*', name):
            continue
        path = Path(name)
        if path.parts[0] not in ('gui', 'fonts', 'scripts', 'shaders', 'script-modules', 'intro_skip'):
            continue
        if any(p.lower() in ('cache', 'tests', '__pycache__') or p.endswith('.') for p in path.parts):
            continue
        if path.suffix not in ('.py', '.qml', '.js', '.lua', '.glsl', '.txt', '.md', '.otf', '.ttf', '.svg', '.png', '.ico', '.json', '.webp', '.jpg', '.frag', '.vert', '.exe', '.bat', '.LGPL', '.LICENSE', ''):
            continue
        if path.suffix == '.json' and path.parts[:2] != ('scripts', 'uosc'):
            continue
        result.append(path)
    return result


def measure(config_dir: Path, executable: Path, source_manifest: Path | None = None):
    manifest = config_dir / 'gui' / 'installed-files.txt'
    paths = _manifest_paths(manifest)
    if paths is None and source_manifest is not None:
        paths = _manifest_paths(source_manifest)
    if not paths:
        return None
    seen = set()
    count = 0
    total = 0

    def add(path, info):
        nonlocal count, total
        if info is None or not stat.S_ISREG(info.st_mode):
            return
        identity = (info.st_dev, info.st_ino) if info.st_ino else os.path.normcase(str(path.absolute()))
        if identity not in seen:
            seen.add(identity)
            count += 1
            total += info.st_size

    for relative in paths:
        path = config_dir / relative
        add(path, _plain(path))
    if not count:
        return None
    add(manifest, _plain(manifest))

    # The installer uses a private .venv and optionally stages Python itself
    # in a sibling python-runtime. Never walk a system Python installation.
    parent = executable.parent
    roots = []
    if parent.name.lower() == 'python-runtime' and _plain(parent / '.runtime-layout'):
        roots = [parent, parent.parent / '.venv']
    elif parent.name.lower() == 'scripts' and parent.parent.name.lower() == '.venv':
        roots = [parent.parent]
    for root in roots:
        marker = '.runtime-layout' if root.name == 'python-runtime' else 'pyvenv.cfg'
        if not _plain(root / marker):
            continue
        todo = [root]
        while todo:
            folder = todo.pop()
            if _plain(folder) is None:
                continue
            try:
                with os.scandir(folder) as entries:
                    for entry in entries:
                        if entry.name.lower() in ('__pycache__', 'cache', '.cache'):
                            continue
                        try:
                            info = entry.stat(follow_symlinks=False)
                        except OSError:
                            continue
                        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                            continue
                        if stat.S_ISDIR(info.st_mode):
                            todo.append(Path(entry.path))
                        else:
                            add(Path(entry.path), info)
            except OSError:
                continue
    return total


@lru_cache(maxsize=4)
def _cached(config_dir, executable, source_manifest, interval):
    return measure(config_dir, executable, source_manifest)


def installed_bytes(config_dir):
    if not config_dir:
        return None
    root = Path(config_dir).absolute()
    source_root = Path(__file__).absolute().parents[1]
    source_manifest = source_root.parent / 'tools' / 'distribution.txt' if root == source_root else None
    return _cached(root, Path(sys.executable).absolute(), source_manifest, int(time.monotonic() // 300))
