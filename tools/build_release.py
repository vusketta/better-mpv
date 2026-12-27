"""Build the offline-tested Windows source distribution in a clean checkout."""
import ast
import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "tools/distribution.txt"


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT).decode("utf-8").strip()


def require_clean(commit):
    if git("status", "--porcelain", "--untracked-files=normal") or git("rev-parse", "HEAD") != commit:
        raise RuntimeError("Use a clean checkout of the same commit")


def manifest():
    files = {}
    seen = set()
    for line in MANIFEST.read_text(encoding="utf-8").splitlines():
        name, _, digest = line.partition(" ")
        path = PurePosixPath(name)
        if (path.is_absolute() or path.as_posix() != name or ".." in path.parts
                or "\\" in name or ":" in name or name.lower() in seen
                or any(part.startswith(".") or part in {"cache", "tests", "__pycache__", "mpv.local"}
                       for part in path.parts)
                or path.suffix.lower() in {".sqlite3", ".log", ".db", ".jsonl", ".mkv", ".mp4", ".pyc"}):
            raise ValueError(f"Unsafe distribution path: {name}")
        if path.suffix == ".conf" or path.name == "mappings.json":
            if not re.fullmatch("[0-9a-f]{64}", digest):
                raise ValueError(f"Expected reviewed template checksum: {name}")
        elif path.suffix == ".json" and not name.startswith("mpv/scripts/uosc/"):
            raise ValueError(f"Unexpected JSON: {name}")
        seen.add(name.lower())
        files[name] = digest
    return files


def package(source, target, files):
    with zipfile.ZipFile(source) as checkout, zipfile.ZipFile(target, "x") as archive:
        for name, digest in sorted(files.items()):
            info = checkout.getinfo(name)
            if info.is_dir() or (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError(f"Not a regular file: {name}")
            data = checkout.read(info)
            if digest and hashlib.sha256(data).hexdigest() != digest:
                raise ValueError(f"Review updated template: {name}")
            entry = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data)
    with zipfile.ZipFile(target) as archive:
        if archive.namelist() != sorted(files) or archive.testzip() is not None:
            raise RuntimeError("Archive verification failed")


def app_version(source):
    # Parse the constant without loading Qt, local settings or an installed copy.
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == "APP_VERSION" for target in node.targets):
            version = ast.literal_eval(node.value)
            if isinstance(version, str) and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[a-z0-9]+(?:\.[a-z0-9]+)*)?", version):
                return version
    raise ValueError("Invalid or missing APP_VERSION in mpv/gui/config.py")


def archive_name(version, commit):
    return f"BetterMPV-v{version}-{commit[:12]}-windows.zip"


def verify_startup(archive):
    """Run the actual entry point with only the packaged application on the import path."""
    with tempfile.TemporaryDirectory() as folder:
        with zipfile.ZipFile(archive) as package_zip:
            package_zip.extractall(folder)
        env = os.environ.copy()
        env.pop("PYTHONPATH", None)
        env["TMDB_BEARER_TOKEN"] = ""
        subprocess.run([ROOT / ".venv/Scripts/python.exe", "-B", "-X", "utf8",
                        ROOT / "mpv/gui/tests/startup_check.py"],
                       cwd=Path(folder) / "mpv/gui", env=env, check=True, timeout=110)


def build():
    commit = git("rev-parse", "HEAD")
    require_clean(commit)
    files = manifest()
    subprocess.run(["cmd.exe", "/d", "/c", "check.bat", "--ci"], cwd=ROOT, check=True)
    require_clean(commit)
    dest = ROOT / "dist"
    dest.mkdir(exist_ok=True)
    version = app_version(git("show", f"{commit}:mpv/gui/config.py"))
    target = dest / archive_name(version, commit)
    with tempfile.TemporaryDirectory(dir=dest) as folder:
        source = Path(folder) / "tree.zip"
        subprocess.run(["git", "archive", "--format=zip", "-o", str(source), commit, "--", *files],
                       cwd=ROOT, check=True)
        candidate = Path(folder) / target.name
        package(source, candidate, files)
        verify_startup(candidate)
        candidate.replace(target)
    print(target.name, len(files), hashlib.sha256(target.read_bytes()).hexdigest())


if __name__ == "__main__":
    build()
