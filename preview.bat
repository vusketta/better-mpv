@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "PY="
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH="
set "SHARED_GIT="
call :find_local "%~dp0."
if defined PY goto run
for /f "delims=" %%G in ('git rev-parse --path-format^=absolute --git-common-dir 2^>nul') do set "SHARED_GIT=%%G"
if not defined SHARED_GIT goto system_python
for %%D in ("%SHARED_GIT%\..") do call :find_local "%%~fD"
if defined PY goto run
:system_python
python -B -c "import PySide6; assert PySide6.__version__ == '6.12.1'" >nul 2>&1
if errorlevel 1 goto missing
set "PY=python"
:run
"%PY%" -B -X utf8 "%~dp0tools\preview.py" %*
set "CODE=%ERRORLEVEL%"
popd
if not "%CODE%"=="0" if "%~1"=="" pause
exit /b %CODE%
:missing
echo Preview requires an existing Python with PySide6-Essentials 6.12.1.
echo No dependencies were installed.
popd
if "%~1"=="" pause
exit /b 1
:find_local
if not exist "%~1\python-runtime\python.exe" goto try_venv
if not exist "%~1\.venv\Lib\site-packages\PySide6\__init__.py" goto try_venv
set "PYTHONPATH=%~1\.venv\Lib\site-packages"
"%~1\python-runtime\python.exe" -B -c "import PySide6; assert PySide6.__version__ == '6.12.1'" >nul 2>&1
if errorlevel 1 goto clear_portable
set "PY=%~1\python-runtime\python.exe"
exit /b
:clear_portable
set "PYTHONPATH="
:try_venv
if not exist "%~1\.venv\Scripts\python.exe" exit /b
"%~1\.venv\Scripts\python.exe" -B -c "import PySide6; assert PySide6.__version__ == '6.12.1'" >nul 2>&1
if not errorlevel 1 set "PY=%~1\.venv\Scripts\python.exe"
exit /b
