"""Opt-in Windows install and upgrade test. Uses a private copy and never creates shortcuts."""
from pathlib import Path
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
import zipfile

ROOT = Path(__file__).resolve().parents[3]


def installed(profile, phase):
    # Run beside pythonw.exe from the F9 config, with a console for diagnostics.
    config = profile / "Roaming" / "mpv"
    state = profile / "Local" / "mpv"
    sys.path.insert(0, str(config / "gui"))
    import main
    from config import load_settings, save_library_folders
    from media import normalize_key
    from player import default_state

    settings = load_settings(config, state)
    root = profile / "Media"
    first = root / "Synthetic" / "S01E01.mkv"
    if phase == "seed":
        assert not settings["library_roots"]
        first.parent.mkdir(parents=True)
        for episode in (first, first.with_name("S01E02.mkv")):
            episode.touch()
        save_library_folders(settings, [{"path": str(root), "kind": "series"}])
        Path(settings["resume_state_file"]).write_text(json.dumps({"entries": {
            "test": dict(path=str(first), position=120, duration=600, updated=time.time())
        }}), encoding="utf-8")
    assert load_settings(config, state)["library_roots"] == [str(root)]

    def offline(event, args):
        if event in ("socket.connect", "socket.getaddrinfo"):
            attempts.append(event)
            raise OSError("Offline release test")

    attempts = []
    sys.addaudithook(offline)
    main.SERVER_NAME = "better-mpv-release-" + uuid.uuid4().hex
    original = main.ControlBridge.initialize
    result = []
    snapshot = profile / "expected.json"

    def initialize(app):
        app.player_manager.try_reconnect = lambda: False
        original(app)

        def verify():
            try:
                expected = (profile / "expected-version.txt").read_text(encoding="ascii")
                assert app.version == expected, (app.version, expected)
                if phase == "verify":
                    from PySide6.QtCore import QObject
                    from PySide6.QtTest import QTest
                    app.navigate("status")
                    window = next(w for w in main.QGuiApplication.topLevelWindows() if w.isVisible())
                    deadline = time.monotonic() + 5
                    while time.monotonic() < deadline:
                        label = window.findChild(QObject, "installedVersion")
                        if label and label.property("text").startswith(f"BetterMPV v{expected} · "):
                            break
                        QTest.qWait(20)
                    else:
                        raise AssertionError("Installed status label does not match package version")
                    print("PASS installed version", expected, flush=True)
                    app.navigate("library")
                assert main.QGuiApplication.topLevelWindows()
                assert app.librarySize == 1, (app.librarySize, app.libraryError)
                card = app.libraryCard(0)
                assert card["episodeCount"] == 2
                # A finished later episode can change the card's suggested action.
                episode = app._episode_index[normalize_key(first)]["episode"]
                # The test below advances playback twice before saving to SQLite.
                assert episode["progress"]["position"] == (120 if phase == "seed" else 122)
                assert not app.tmdb._token() and not app.tmdb._omdb_key()
                assert not app.tmdb.prefetch(app._built["shows"])
                assert not app.tmdb.is_fetching()
                assert app.tmdb._fetch_metadata(app._built["shows"][0], app.tmdb.cache_epoch) is None
                assert app.tmdb.last_error == "no_token"
                assert not attempts, attempts
                if phase == "seed":
                    app.setLanguage("en")
                    app.setRewind(10)
                    assert app.editCollection("create", "", "Synthetic")
                    assert app.editCollection("toggle", "Synthetic", card["id"])
                    hit = app._episode_index[normalize_key(first)]
                    raw = dict(default_state(), path=str(first), connected=True, idle=False, duration=600)
                    now = time.time() - 15
                    for i in range(3):
                        app.journal.sample(dict(raw, position=120+i), hit, "Synthetic", now=now+i)
                    app.journal.sample(default_state(), None, "", now=now+9)
                    app.journal.flush()
                    app.markProgress(card["id"], str(first.with_name("S01E02.mkv")), 2, True)
                    # Marking an episode starts an asynchronous library refresh.
                    # Backup export is intentionally blocked until it finishes.
                    from PySide6.QtTest import QTest
                    deadline = time.monotonic() + 5
                    while app.scanActive and time.monotonic() < deadline:
                        QTest.qWait(20)
                    assert not app.scanActive and not app.libraryError
                    assert app.exportBackup(str(profile / "original.json"))
                data = app.journal.backup_data()
                data.pop("created_at")
                assert data["sessions"] and data["progress"] and data["options"]["collections"]
                if phase == "seed":
                    snapshot.write_text(json.dumps(data), encoding="utf-8")
                else:
                    expected_data = json.loads(snapshot.read_bytes())
                    # Pre-1.3 backups have no manual links or confirmed EOF events.
                    expected_data.setdefault("links", [])
                    expected_data.setdefault("rejected", [])
                    for session in expected_data["sessions"]:
                        session.setdefault("eof_confirmed", False)
                    assert data == expected_data, "journal changed"
                    assert app.languageId == "en"
                    assert app.previewBackup(str(profile / "original.json"))
                    app.setRewind(5)
                    app.backups.process_check = lambda: False  # disposable profile only
                    assert app.importBackup(str(profile / "original.json"))
                    restored = app.journal.backup_data()
                    restored.pop("created_at")
                    assert restored == data
                    assert len(list((app.journal.path.parent / "backups").glob("*.json"))) == 1
                result.append(True)
            finally:
                main.QGuiApplication.quit()

        # Wait for the worker rather than assuming a fixed disk/CPU speed.
        def ready():
            if app.loading or app.scanActive:
                main.QTimer.singleShot(100, ready)
            else:
                verify()

        main.QTimer.singleShot(300, ready)
        main.QTimer.singleShot(15000, main.QGuiApplication.quit)

    main.ControlBridge.initialize = initialize
    code = main.main(["--config-dir", str(config), "--state-dir", str(state)])
    assert code == 0 and result and not attempts, (code, result, attempts)


def stage_files(source):
    # Use the same shipping list as the archive builder and installer, instead
    # of a second extension-based approximation (which omitted the uosc helper
    # binary and some dictionaries, and accidentally included tests).
    sys.path.insert(0, str(ROOT / "tools"))
    from build_release import manifest

    for name in manifest():
        dest = source / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, dest)


def exercise(profile, *, full, from_v1=False, package=None):
    source = profile / "Чистая установка"
    source.mkdir()
    sys.path.insert(0, str(ROOT / "tools"))
    from build_release import app_version

    def unpack():
        if package:
            with zipfile.ZipFile(package) as release:
                release.extractall(source)
            version = app_version((source / "mpv/gui/config.py").read_bytes())
            assert package.name.startswith(f"BetterMPV-v{version}-"), "Package version mismatch"
        else:
            stage_files(source)

    if from_v1:
        archive = profile / "previous.zip"
        subprocess.run(["git", "archive", "--format=zip", "-o", str(archive), "refs/tags/v1.0.0",
                        "setup.bat", "install.ps1", "check.bat", "start.bat", "mpv"],
                       check=True, cwd=ROOT)
        with zipfile.ZipFile(archive) as release:
            release.extractall(source)
    else:
        unpack()
    config = profile / "Roaming" / "mpv"
    local = profile / "Local"
    state = local / "mpv"
    state.mkdir(parents=True)
    env = dict(os.environ, APPDATA=str(config.parent), LOCALAPPDATA=str(local), MPV_HOME=str(config),
               QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", PYTHONUTF8="1",
               PIP_DISABLE_PIP_VERSION_CHECK="1", PIP_NO_INPUT="1", PIP_CONFIG_FILE=os.devnull,
               PIP_INDEX_URL="https://pypi.org/simple", PIP_EXTRA_INDEX_URL="", PYTHONPATH="")
    for key in ("TMDB_BEARER_TOKEN", "OMDB_API_KEY", "PYTHONHOME"):
        env.pop(key, None)
    if os.environ.get("BETTER_MPV_TEST_WHEELS"):
        env.update(PIP_NO_INDEX="1", PIP_FIND_LINKS=os.environ["BETTER_MPV_TEST_WHEELS"])

    def run(*cmd, expected_failure=False):
        result = subprocess.run(cmd, env=env, cwd=source, timeout=360, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE if expected_failure else None)
        if expected_failure:
            marker = (expected_failure if isinstance(expected_failure, bytes)
                      else b"Missing installation file")
            assert result.returncode and marker in result.stderr, (result.returncode, result.stderr)
        else:
            result.check_returncode()

        return result.stdout

    def install(*extra, expected_failure=False):
        shortcut = () if "-ShortcutDir" in extra else ("-SkipShortcut",)
        return run("powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", source / "install.ps1",
            *shortcut, *extra, *([] if full else ["-SkipGuiDeps"]), expected_failure=expected_failure)

    def launch(phase):
        conf = (config / "script-opts/open_gui.conf").read_text(encoding="utf-8-sig")
        exe = next(line.split("=", 1)[1] for line in conf.splitlines() if line.startswith("python_exe="))
        assert Path(exe).is_file()
        assert Path(exe).resolve().is_relative_to(source.resolve())
        assert Path(exe).parent == source / "python-runtime"
        assert (config / "gui/backup.py").is_file()
        expected = app_version((source / "mpv/gui/config.py").read_bytes())
        (profile / "expected-version.txt").write_text(expected, encoding="ascii")
        output = run(Path(exe).with_name("python.exe"), "-B", "-X", "utf8", Path(__file__), profile, phase)
        if phase == "verify":
            assert f"PASS installed version {expected}".encode("ascii") in output
            print(f"PASS installed QML shows BetterMPV v{expected}", flush=True)
        else:
            print(f"PASS initial version {expected}", flush=True)

    if full:
        assert not (source / ".venv").exists()
        assert not (source / "python-runtime").exists()
        run("cmd.exe", "/d", "/c", "setup.bat", "--ci")
    # An existing file cannot serve as a desktop directory.
    output = install("-ShortcutDir", source / "install.ps1") if not full else install()
    if not full:
        assert b"Desktop shortcut skipped" in output
        assert b"Desktop shortcut:" not in output and b"Created desktop shortcut" not in output
    assert (config / "gui/qml/Main.qml").is_file()
    assert "library_roots=" in (config / "script-opts/resume_last.conf").read_text(encoding="utf-8-sig").splitlines()
    assert not (config / "intro_skip/.env").exists()
    if full:
        launch("seed")
    print("PASS clean install", flush=True)
    if from_v1:
        old_bridge = (config / "gui/bridge.py").read_bytes()
        unpack()
        assert old_bridge != (source / "mpv/gui/bridge.py").read_bytes(), "Expected distinct builds"
    (state / "watch_history.jsonl").write_bytes(b'{"test":"history"}\n')
    (state / "watch_time.jsonl").write_bytes(b"")
    (state / "intro_skip_cache.json").write_bytes(b"{}")
    if full and not from_v1:
        database = state / "control_center/viewing.sqlite3"
        assert database.is_file()
        # The previous main branch has no table for manual library entries.
        with sqlite3.connect(database) as db:
            assert db.execute("SELECT COUNT(*) FROM manual").fetchone()[0] == 0
            db.execute("DROP TABLE manual")
        db.close()

    user = {"gui/plugin.txt": b"user", "scripts/uosc/local.ini": b"keep",
            "intro_skip/mappings.json": b'{"test":1}', "mpv.conf": b"volume=31\r\n",
            "script-opts/comfort.conf": b"enabled=no\n"}
    user["shaders/censor_blur.glsl"] = b"// local changes"
    for rel, data in user.items():
        (config / rel).parent.mkdir(parents=True, exist_ok=True)
        (config / rel).write_bytes(data)
    local_env = config / "intro_skip/.env"
    local_env.write_bytes(b"TEST_ONLY=existing")
    (source / ".env").write_bytes(b"TEST_ONLY=source")
    launcher = config / "script-opts/open_gui.conf"
    launcher.write_bytes(b"enabled=no\r\nkey=F5\r\nserver_script=old.py\r\n")
    target = config / "gui/main.py"
    if not from_v1:
        target.write_bytes(b"# stale release")
    (source / "mpv/gui/.env").write_bytes(b"TEST_ONLY=private")
    # The installer must copy only shipped assets, even when run from a source
    # checkout with local files. A matching unlisted source may not overwrite
    # a user's existing file, either.
    (source / "mpv/gui/plugin.txt").write_bytes(b"unlisted source plugin")
    unlisted = ("gui/local_snapshot.json", "gui/local_module.py", "scripts/uosc/unreviewed.lua")
    for name in unlisted:
        (source / "mpv" / name).write_bytes(b"synthetic-only, never install")
    assert not (config / "gui/.env").exists()
    for folder in (state, config / "script-opts"):
        for path in folder.rglob("*"):
            if path.name.startswith("native.log") or path == launcher or not path.is_file():
                continue
            user[path] = path.read_bytes()
    if from_v1:
        # Keep the distribution and the profile separate. Only copy closed databases.
        rollback = profile / "rollback"
        shutil.copytree(config, rollback / "config")
        shutil.copytree(state, rollback / "state")
    install()
    if from_v1:
        assert (config / "gui/bridge.py").read_bytes() == (source / "mpv/gui/bridge.py").read_bytes()
        print("PASS v1.0.0 to current bridge", flush=True)
    for path, data in user.items():
        assert (config / path).read_bytes() == data, Path(path).name
    assert target.read_bytes() == (source / "mpv/gui/main.py").read_bytes()
    assert not (config / "gui/.env").exists()
    assert (config / "gui/library_model.py").is_file()
    assert (config / "gui/backup_progress.py").is_file()
    assert (config / "scripts/uosc/bin/ziggy-windows.exe").is_file()
    assert (config / "scripts/uosc/char-conv/zh.json").is_file()
    for name in unlisted:
        assert not (config / name).exists(), name
    if not from_v1:
        assert not (config / "gui/tests").exists()
    assert local_env.read_bytes() == b"TEST_ONLY=existing"
    text = launcher.read_text(encoding="utf-8-sig")
    assert "enabled=no" in text and "key=F5" in text and "server_script" not in text
    assert text.count("python_exe=") == text.count("main_script=") == 1
    print("PASS upgrade and byte comparison", flush=True)
    if full:
        launch("verify")
        print("PASS installed QML, library, history, settings and backup without API keys", flush=True)
    if from_v1:
        # Simulate rollback without touching the upgraded profile.
        restored = profile / "recovered"
        shutil.copytree(rollback, restored)
        assert (restored / "config/gui/bridge.py").read_bytes() == old_bridge
        for path, data in user.items():
            original = config / path
            copy = (restored / "state" / original.relative_to(state) if original.is_relative_to(state)
                    else restored / "config" / original.relative_to(config))
            assert copy.read_bytes() == data, copy.name
        print("PASS offline rollback copy including database and options", flush=True)
    # Missing release assets, including a non-entry-point imported module and
    # the uosc helper binary, must fail before writing anything to the profile.
    def snapshot_config():
        return {p.relative_to(config): p.read_bytes() for p in config.rglob("*") if p.is_file()}

    before = snapshot_config()
    initial = (source / "mpv/gui/main.py").read_bytes()
    (source / "mpv/gui/main.py").write_bytes(b"# incomplete release")
    for name in ("gui/qml/Main.qml", "gui/backup_progress.py", "scripts/uosc/bin/ziggy-windows.exe"):
        bad = source / "mpv" / name
        missing = bad.with_suffix(".missing")
        bad.rename(missing)
        try:
            install(expected_failure=True)
            assert snapshot_config() == before, name
        finally:
            missing.rename(bad)
    # A missing allowlist or malformed entry is not a reason to fall back to
    # recursively copying unreviewed files from the checkout.
    manifest_file = source / "tools/distribution.txt"
    manifest = manifest_file.read_bytes()
    manifest_file.unlink()
    try:
        install(expected_failure=True)
        assert snapshot_config() == before
    finally:
        manifest_file.write_bytes(manifest)
    for entry, marker in (("mpv/gui/../other.py", b"Invalid installation manifest entry"),
                          ("mpv/gui/MAIN.py", b"Duplicate installation file"),
                          ("mpv/gui/NUL.txt", b"Unsafe installation manifest path")):
        manifest_file.write_bytes(manifest + entry.encode("ascii") + b"\n")
        try:
            install(expected_failure=marker)
            assert snapshot_config() == before, entry
        finally:
            manifest_file.write_bytes(manifest)
    # Reviewed templates and attributed logo bytes cannot be corrupted before
    # an explicit configuration reset, either.
    for name in ("mpv.conf", "script-opts/comfort.conf", "intro_skip/mappings.json",
                 "gui/qml/media/tmdb-blue-short.svg"):
        bad = source / "mpv" / name
        data = bad.read_bytes()
        bad.write_bytes(data + b"\n# synthetic corruption")
        try:
            install("-OverwriteConfig", expected_failure=b"Installation checksum mismatch")
            assert snapshot_config() == before, name
        finally:
            bad.write_bytes(data)
    # Windows Copy-Item treats an existing directory as a container, rather
    # than rejecting a file destination of the same name. Avoid partial copy.
    blocked = config / "gui/backup_progress.py"
    previous = blocked.read_bytes()
    blocked.unlink()
    blocked.mkdir()
    sentinel = blocked / "local.txt"
    sentinel.write_bytes(b"local directory content")
    try:
        snapshot = snapshot_config()
        install(expected_failure=b"Installation file is a directory")
        assert snapshot_config() == snapshot
    finally:
        sentinel.unlink()
        blocked.rmdir()
        blocked.write_bytes(previous)
    directory = config / "scripts/uosc/char-conv"
    saved_directory = directory.with_name("char-conv-synthetic-saved")
    directory.rename(saved_directory)
    directory.write_bytes(b"blocked ancestor")
    try:
        snapshot = snapshot_config()
        install(expected_failure=b"Installation directory is a file")
        assert snapshot_config() == snapshot
    finally:
        directory.unlink()
        saved_directory.rename(directory)
    assert snapshot_config() == before
    (source / "mpv/gui/main.py").write_bytes(initial)
    print("PASS incomplete package, checksum, unsafe manifest and profile conflicts rejected before changes", flush=True)
    if full:
        # A scripts-only update must keep the working F9 interpreter.
        previous_python = next(line for line in text.splitlines() if line.startswith("python_exe="))
        install("-SkipGuiDeps")
        assert previous_python in launcher.read_text(encoding="utf-8-sig").splitlines()
    install("-OverwriteConfig")
    assert local_env.read_bytes() == b"TEST_ONLY=existing"
    assert (config / "mpv.conf").read_bytes() == (source / "mpv/mpv.conf").read_bytes()
    print("PASS explicit config reset preserves credentials", flush=True)


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--full"], ["--from-v1"]) and not (
        len(sys.argv) == 3 and (sys.argv[1] in ("--package", "--upgrade-package") or sys.argv[2] in ("seed", "verify"))
    ):
        raise SystemExit("usage: windows_release.py [--full | --from-v1 | --package FILE.zip | --upgrade-package FILE.zip]")
    if sys.platform != "win32":
        raise SystemExit("Windows only")
    if not __debug__:
        raise SystemExit("Run without -O: assertions are required.")
    archived = sys.argv[1:2] in (["--package"], ["--upgrade-package"])
    if len(sys.argv) == 3 and not archived:
        installed(Path(sys.argv[1]), sys.argv[2])
    else:
        with tempfile.TemporaryDirectory(prefix="better-mpv-release-", dir=Path.cwd()) as temp:
            package = Path(sys.argv[2]).resolve(strict=True) if archived else None
            exercise(Path(temp), full=len(sys.argv) > 1,
                     from_v1=sys.argv[1:2] in (["--from-v1"], ["--upgrade-package"]), package=package)
