"""Opt-in native Windows shell + real mpv smoke test. Run with the project's .venv."""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

from windows_release import stage_files

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.IsIconic.argtypes = [wintypes.HWND]
user32.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]


def wait(check, label, timeout=16):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(.08)
    raise AssertionError("Timeout: " + label)


def run(root, mpv):
    source = root / "Проект с пробелами"
    desktop = root / "Desktop"
    profile = root / "Roaming" / "mpv"
    local = root / "Local"
    state = local / "mpv"
    for folder in (source, desktop, state):
        folder.mkdir(parents=True)
    stage_files(source)
    os.environ.update(APPDATA=str(profile.parent), LOCALAPPDATA=str(local), MPV_HOME=str(profile),
                      QT_QPA_PLATFORM="windows", QT_QUICK_BACKEND="software", PYTHONUTF8="1")
    for key in ("TMDB_BEARER_TOKEN", "OMDB_API_KEY", "PYTHONHOME", "PYTHONPATH"):
        os.environ.pop(key, None)
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    assert pythonw.is_file()
    os.environ["PATH"] = str(pythonw.parent) + os.pathsep + os.environ["PATH"]
    token = uuid.uuid4().hex
    pipe = r"\\.\pipe\better-mpv-release-" + token
    marker = root / "window.txt"
    # Isolate single-instance activation and IPC from any running user instance.
    entry = source / "mpv/gui/main.py"
    code = entry.read_text(encoding="utf-8-sig")
    start = code.index("SERVER_NAME = ")
    code = code[:start] + f"SERVER_NAME = {token!r}\nEXTERNAL_IPC_PIPE = {pipe!r}\n" + code[code.index("\n", start):]
    hook = '        bridge.logger.info("QML window created:'
    assert hook in code
    code = code.replace(hook, f'        Path({str(marker)!r}).write_text(str(int(window.winId())), encoding="ascii")\n' + hook)
    entry.write_text(code, encoding="utf-8")
    # Use the same installed shortcut code, with desktop registration isolated.
    def install():
        subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                        source / "install.ps1", "-SkipGuiDeps", "-ShortcutDir", desktop],
                       check=True, stdout=subprocess.DEVNULL, timeout=45, cwd=source)

    install()
    assert "python_exe=" + str(pythonw) in (profile / "script-opts/open_gui.conf").read_text(
        encoding="utf-8-sig").splitlines(), "F9 uses an unexpected interpreter"
    links = list(desktop.glob("*.lnk"))
    assert len(links) == 1 and "Центр управления" in links[0].stem, [p.name for p in links]
    os.environ["BETTER_TEST_LINK"] = str(links[0])
    os.environ["BETTER_TEST_PYTHON"] = str(pythonw)
    os.environ["BETTER_TEST_MAIN"] = str(profile / "gui/main.py")
    subprocess.run(["powershell.exe", "-NoProfile", "-Command", """
        $ErrorActionPreference = 'Stop'
        $folder = (New-Object -ComObject Shell.Application).NameSpace((Split-Path $env:BETTER_TEST_LINK))
        $item = $folder.ParseName((Split-Path -Leaf $env:BETTER_TEST_LINK))
        $link = $item.GetLink
        if ($link.Path -ne $env:BETTER_TEST_PYTHON) { throw 'Wrong interpreter' }
        if ($link.Arguments -ne ('-B "' + $env:BETTER_TEST_MAIN + '"')) { throw 'Wrong arguments' }
        if ($link.WorkingDirectory -ne (Split-Path $env:BETTER_TEST_MAIN)) { throw 'Wrong working directory' }
        $icon = ''
        $null = $link.GetIconLocation([ref]$icon)
        if (-not (Test-Path -LiteralPath $icon -PathType Leaf)) { throw 'Missing icon' }
        if ($item.ExtendedProperty('System.AppUserModel.ID') -ne 'BetterMPV.Center') { throw 'Wrong AppUserModelID' }
    """], check=True, timeout=20)
    log = state / "control_center/native.log"

    def logs():
        return log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""

    def window():
        return int(marker.read_text(encoding="ascii") or 0) if marker.exists() else 0

    def close():
        hwnd = window()
        if hwnd:
            user32.PostMessageW(hwnd, 0x0010, 0, 0)
            wait(lambda: not user32.IsWindow(hwnd), "close center")
            marker.unlink(missing_ok=True)
            time.sleep(.5)

    try:
        os.startfile(links[0])
        wait(window, "shortcut startup")
        print("PASS Windows shell shortcut and QML", flush=True)
        close()
        install()
        assert list(desktop.glob("*.lnk")) == links
        # The installed script is the only Lua extension loaded in this profile.
        (profile / "mpv.conf").write_bytes(b"")
        with subprocess.Popen([mpv, "--config-dir=" + str(profile), "--load-scripts=no",
                               "--script=" + str(profile / "scripts/open_gui.lua"), "--idle=yes",
                               "--ao=null", "--vo=null", "--no-terminal", "--input-ipc-server=" + pipe],
                              cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL) as player:
            try:
                sys.path.insert(0, str(profile / "gui"))
                from player import MpvIpc
                ipc = MpvIpc(pipe)
                try:
                    ipc.connect(timeout=8)
                    wait(lambda: any(b["key"] == "F9" for b in ipc.get_property("input-bindings")), "F9 binding")
                    ipc.command(["keypress", "F9"])
                    hwnd = wait(window, "F9 launch")
                    wait(lambda: f"reconnected to mpv pid={player.pid}" in logs(), "mpv connection")
                    user32.ShowWindowAsync(hwnd, 6)
                    wait(lambda: user32.IsIconic(hwnd), "minimize")
                    ipc.command(["keypress", "F9"])
                    wait(lambda: not user32.IsIconic(hwnd), "F9 reactivation")
                    assert window() == hwnd and logs().count("QML window created:") == 2
                    close()
                    assert ipc.get_property("pid") == player.pid
                    print("PASS F9 opens, attaches, restores the same window and leaves mpv running", flush=True)
                finally:
                    ipc.close()
            finally:
                player.terminate()
    finally:
        close()


if __name__ == "__main__":
    exe = shutil.which("mpv.exe")
    if not exe or not __debug__:
        raise SystemExit("Requires mpv.exe on PATH and Python without -O")
    with tempfile.TemporaryDirectory(prefix="better-mpv-release-", dir=Path.cwd()) as temp:
        run(Path(temp), exe)
