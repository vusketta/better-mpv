@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo Run setup.bat first.
    popd
    if /i not "%~1"=="--ci" pause
    exit /b 1
)
set "PATH=%~dp0.venv\Lib\site-packages\PySide6;%PATH%"
set "TMDB_BEARER_TOKEN="
set "QT_QPA_PLATFORM=offscreen"
set "QT_QUICK_BACKEND=software"
set "QT_SCALE_FACTOR=1"
if exist "%WINDIR%\Fonts" set "QT_QPA_FONTDIR=%WINDIR%\Fonts"
pushd "%~dp0mpv\gui" || goto failed
"%PY%" -B -X utf8 -m unittest discover -s tests -p "test_*.py" -v
if errorlevel 1 goto failed
"%PY%" -B -X utf8 tests\startup_check.py
if errorlevel 1 goto failed
"%PY%" -B -X utf8 tests\pipe_lifecycle.py
if errorlevel 1 goto failed
echo Windows checks passed.
popd
popd
if /i not "%~1"=="--ci" pause
exit /b 0

:failed
echo Windows checks failed.
popd
popd
if /i not "%~1"=="--ci" pause
exit /b 1
