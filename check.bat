@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "PY=%~dp0.venv\Scripts\python.exe"
if defined BETTER_MPV_CHECK_PYTHON set "PY=%BETTER_MPV_CHECK_PYTHON%"
for %%I in ("%PY%") do set "PY=%%~fI"
if not exist "%PY%" (
    echo Run setup.bat first.
    popd
    if /i not "%~1"=="--ci" pause
    exit /b 1
)
for %%I in ("%PY%") do set "PY_DIR=%%~dpI"
for %%D in ("%PY_DIR%..\Lib\site-packages\PySide6") do if exist "%%~fD" set "PATH=%%~fD;%PATH%"
set "TMDB_BEARER_TOKEN="
set "OMDB_API_KEY="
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
