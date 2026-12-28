"""Disposable, completely separate preview of the development checkout."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
import tempfile
import uuid
import urllib.error
import urllib.request


class OfflineMetadata(urllib.request.BaseHandler):
    """Deny catalog HTTP requests in this preview process, including keyless APIs."""
    handler_order = 100

    def http_open(self, request):
        raise urllib.error.URLError("Catalog access is disabled in the offline preview")

    https_open = http_open


def preview(folder: Path, smoke: bool) -> int:
    config = folder / "config"
    state = folder / "state"
    config.mkdir()
    state.mkdir()
    # Do this before importing Qt or the app: neither their default paths nor
    # their optional metadata credentials should point to the running release.
    os.environ.update(
        APPDATA=str(folder / "roaming"), LOCALAPPDATA=str(folder / "local"),
        XDG_CONFIG_HOME=str(folder / "config-home"), XDG_STATE_HOME=str(state),
        XDG_CACHE_HOME=str(folder / "cache"), MPV_HOME=str(config),
        TMDB_BEARER_TOKEN="", OMDB_API_KEY="", QML_DISABLE_DISK_CACHE="1",
    )
    urllib.request.install_opener(urllib.request.build_opener(OfflineMetadata()))
    if smoke:
        os.environ.update(QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mpv" / "gui"))
    import main
    from journal import Journal

    main.SERVER_NAME = "better_mpv_preview_" + uuid.uuid4().hex
    main.EXTERNAL_IPC_PIPE = None  # never connect to the production F9/mpv pipe
    main.APP_NAME = "BetterMPV Preview"
    main.APP_DISPLAY_NAME = "BetterMPV · Предпросмотр"
    main.APP_USER_MODEL_ID = "BetterMPV.IsolatedPreview"
    journal = Journal(state / "control_center")
    journal.add_manual("movie", "Демо: Северный маяк", watched=True)
    journal.add_manual("series", "Демо: Письма из обсерватории", bookmark=True)
    journal.add_manual("anime", "Демо: Город над облаками", bookmark=True)
    if smoke:
        original = main._run_center

        def run_then_close(app, *args):
            main.QTimer.singleShot(900, app.quit)
            return original(app, *args)

        main._run_center = run_then_close
    result = main.main([
        "--config-dir", str(config), "--state-dir", str(state),
        "--mpv-arg=--no-config", "--mpv-arg=--load-scripts=no",
        "--mpv-arg=--no-save-position-on-quit",
    ])
    if smoke:
        log = (state / "control_center" / "native.log").read_text(encoding="utf-8")
        if result or "QML window created:" not in log or len(journal.manual_entries()) != 3:
            raise RuntimeError("The isolated preview did not open with its sample titles.")
        print("PASS isolated preview window, disposable profile, three sample cards")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke-test", action="store_true", help="open offscreen and close automatically")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="bettermpv-preview-", ignore_cleanup_errors=True) as tmp:
        raise SystemExit(preview(Path(tmp), args.smoke_test))
