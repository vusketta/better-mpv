@echo off
setlocal
chcp 65001 >nul
pushd "%~dp0" || exit /b 1
if not defined BETTER_MPV_MPV_EXE if not defined MPV_EXE if exist "mpv.local" set /p "BETTER_MPV_MPV_EXE="<"mpv.local"
if exist ".venv\Scripts\python.exe" goto install
if exist ".venv" (
    echo This .venv folder is incomplete. Check it before retrying setup.
    goto failed
)
py -3.13 -V >nul 2>&1
if not errorlevel 1 (
    py -3.13 -m venv .venv
    goto after_venv
)
py -3.12 -V >nul 2>&1
if not errorlevel 1 (
    py -3.12 -m venv .venv
    goto after_venv
)
python -c "import sys; sys.exit(not ((3, 10) <= sys.version_info[:2] <= (3, 13)))" >nul 2>&1
if errorlevel 1 (
    echo Install Python 3.10-3.13 for Windows, then run setup.bat again.
    goto failed
)
python -m venv .venv

:after_venv
if errorlevel 1 goto failed
if not exist ".venv\Scripts\python.exe" goto failed

:install
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r "mpv\gui\requirements.txt"
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -B -c "from PySide6 import QtQuick, QtQuickControls2, QtNetwork"
if errorlevel 1 goto failed
pushd "mpv\gui"
"%~dp0.venv\Scripts\python.exe" -B -c "from player import resolve_mpv_exe; import os,shutil,sys; p=resolve_mpv_exe(); sys.exit(not (os.path.isfile(p) or shutil.which(p)))" >nul 2>&1
if errorlevel 1 echo For playback, put the full path to mpv.exe in mpv.local next to start.bat.
popd
echo Ready. Double-click start.bat to open BetterMPV.
popd
if /i not "%~1"=="--ci" pause
exit /b 0

:failed
echo Setup failed. Check the message above.
popd
if /i not "%~1"=="--ci" pause
exit /b 1
