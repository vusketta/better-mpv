#requires -Version 5.1
[CmdletBinding()]
param(
    [string]$ConfigDir,
    [switch]$OverwriteConfig,
    [switch]$SkipGuiDeps,
    [switch]$SkipShortcut,
    [ValidateNotNullOrEmpty()]
    [string]$ShortcutDir
)

$ErrorActionPreference = 'Stop'

if ([string]::IsNullOrWhiteSpace($ConfigDir)) {
    if (-not [string]::IsNullOrWhiteSpace($env:MPV_HOME)) {
        $ConfigDir = $env:MPV_HOME
    } else {
        $ConfigDir = Join-Path $env:APPDATA 'mpv'
    }
}

$sourceRoot = Join-Path $PSScriptRoot 'mpv'

# The release allowlist is also the install allowlist. Do not copy entire
# checkout directories: local tests, state, caches and plugins may be present.
$manifestFile = Join-Path $PSScriptRoot 'tools\distribution.txt'
if (-not (Test-Path -LiteralPath $manifestFile -PathType Leaf)) {
    throw 'Missing installation file: tools\distribution.txt'
}
$seen = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
$items = New-Object 'System.Collections.Generic.List[string]'
foreach ($line in (Get-Content -LiteralPath $manifestFile -Encoding UTF8)) {
    # Distribution paths are ASCII relative paths, including on Windows.
    # No hidden files, aliases, traversal or trailing dots/device names.
    if ($line -cnotmatch '^([A-Za-z0-9_][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_][A-Za-z0-9_.-]*)*)(?: [0-9a-f]{64})?$') {
        throw 'Invalid installation manifest entry.'
    }
    $name = $Matches[1]
    if (-not $seen.Add($name)) { throw "Duplicate installation file: $name" }
    foreach ($part in $name.Split('/')) {
        if ($part.EndsWith('.') -or $part -match '^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)' -or
            $part -in @('cache', 'tests', '__pycache__', 'mpv.local')) {
            throw "Unsafe installation manifest path: $name"
        }
    }
    $extension = [IO.Path]::GetExtension($name)
    if ($extension -in @('.sqlite3', '.log', '.db', '.jsonl', '.mkv', '.mp4', '.pyc')) {
        throw "Unsafe installation manifest path: $name"
    }
    if ($extension -eq '.conf' -or [IO.Path]::GetFileName($name) -eq 'mappings.json') {
        if (-not $line.Contains(' ')) { throw "Expected reviewed template checksum: $name" }
    } elseif ($extension -eq '.json' -and -not $name.StartsWith('mpv/scripts/uosc/', [StringComparison]::OrdinalIgnoreCase)) {
        throw "Unexpected JSON in installation manifest: $name"
    }
    if ($name.StartsWith('mpv/', [StringComparison]::OrdinalIgnoreCase)) {
        $items.Add($name.Substring(4).Replace('/', '\'))
    }
}
foreach ($name in @('mpv/mpv.conf', 'mpv/gui/main.py', 'mpv/gui/qml/Main.qml', 'mpv/gui/requirements.txt',
                    'mpv/scripts/uosc/main.lua', 'mpv/scripts/open_gui.lua', 'mpv/script-opts/open_gui.conf')) {
    if (-not $seen.Contains($name)) { throw "Missing installation file in manifest: $name" }
}

$ConfigDir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($ConfigDir)
if ($ConfigDir.TrimEnd('\') -eq $sourceRoot.TrimEnd('\')) {
    throw 'Install outside the source mpv directory.'
}
# Validate every file to be installed before touching dependencies or the
# destination. A partial extraction should never turn a working GUI into a
# mixture of old and new modules (or leave a clean install missing an import).
foreach ($file in $items) {
    if (-not (Test-Path -LiteralPath (Join-Path $sourceRoot $file) -PathType Leaf)) {
        throw "Missing installation file: $file"
    }
}

# --- Нативный GUI: Python-окружение с PySide6 ---------------------------------
# Окружение хранится рядом с установщиком.
# Store-версия Python перенаправляет venv из %LOCALAPPDATA% в скрытый каталог.
$venvDir = Join-Path $PSScriptRoot '.venv'
$venvPython = Join-Path $venvDir 'Scripts\python.exe'
$venvPythonw = Join-Path $venvDir 'Scripts\pythonw.exe'
$pythonExeForConfig = 'pythonw'

if (-not $SkipGuiDeps) {
    if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
        $basePython = Get-Command python -ErrorAction SilentlyContinue
        if (-not $basePython) {
            throw 'Python not found in PATH. Install Python 3.10+ or rerun with -SkipGuiDeps.'
        }
        Write-Host "Creating Python venv: $venvDir"
        & $basePython.Source -m venv $venvDir
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
            throw "Failed to create venv: $venvDir"
        }
    }

    & $venvPython -m pip install --disable-pip-version-check -r (Join-Path $sourceRoot 'gui\requirements.txt')
    if ($LASTEXITCODE -ne 0) { throw 'Failed to install GUI dependencies. Check pip and network access.' }
    $checkQt = 'from PySide6 import QtQuick, QtQuickControls2, QtNetwork; import sqlite3'
    & $venvPython -B -c $checkQt
    if ($LASTEXITCODE -ne 0) { throw 'Cannot load Qt Quick or SQLite from .venv.' }
    $pythonExeForConfig = $venvPythonw
    Write-Host "GUI dependency OK: PySide6-Essentials ($venvDir)"
} else {
    $cmdPythonw = Get-Command pythonw.exe -ErrorAction SilentlyContinue
    if (Test-Path -LiteralPath $venvPythonw -PathType Leaf) {
        $pythonExeForConfig = $venvPythonw
    } elseif ($cmdPythonw) {
        $pythonExeForConfig = $cmdPythonw.Source
    }
    Write-Host "GUI dependency check skipped (-SkipGuiDeps); open_gui.conf python_exe=$pythonExeForConfig"
}

# --- Переносимый Python-runtime вне WindowsApps ---
# Store-версия Python (MSIX) запускает дочерний pythonw3.13.exe из WindowsApps:
# Windows считает его упакованным приложением и рисует в панели задач иконку
# Python вместо иконки окна. Копия базового Python в проект вне WindowsApps
# (python-runtime, ~35 МБ) запускается как обычная Win32-программа, поэтому
# панель задач показывает нашу иконку. Пакеты берутся из .venv через .pth.
$runtimeDir = Join-Path $PSScriptRoot 'python-runtime'
$runtimePythonw = Join-Path $runtimeDir 'pythonw.exe'
$runtimePython = Join-Path $runtimeDir 'python.exe'
# Relative to python-runtime\Lib\site-packages. Avoid lossy ASCII conversion of user paths.
$venvSite = '..\..\..\.venv\Lib\site-packages'
if (-not $SkipGuiDeps -and (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
    $basePrefix = $null
    try {
        $basePrefix = [string](& $venvPython -B -c "import sys; print(sys.base_prefix)" 2>$null | Select-Object -First 1)
        $basePrefix = $basePrefix.Trim()
    } catch { $basePrefix = $null }
    $pyVersion = & $venvPython -B -c "import sys; print('%d.%d' % sys.version_info[:2])"
    if ($LASTEXITCODE -ne 0) { throw 'Cannot detect Python version.' }
    $versionDll = 'python' + $pyVersion.Replace('.', '') + '.dll'
    $runtimeMarker = Join-Path $runtimeDir '.runtime-source'
    $runtimeReady = (Test-Path -LiteralPath (Join-Path $runtimeDir $versionDll) -PathType Leaf) -and
                    (Test-Path -LiteralPath $runtimePythonw -PathType Leaf) -and
                    (Test-Path -LiteralPath $runtimePython -PathType Leaf) -and
                    (Test-Path -LiteralPath (Join-Path $runtimeDir 'Lib\os.py') -PathType Leaf) -and
                    (Test-Path -LiteralPath $runtimeMarker -PathType Leaf)
    if ($runtimeReady -and $basePrefix) {
        $oldSource = ''
        try {
            $oldSource = ((Get-Content -LiteralPath $runtimeMarker -Raw -ErrorAction SilentlyContinue) -replace "^\uFEFF", "").Trim()
        } catch { $oldSource = '' }
        if ($oldSource -ne $basePrefix) { $runtimeReady = $false }
    }
    if ($basePrefix -and (Test-Path -LiteralPath $basePrefix -PathType Container) -and -not $runtimeReady) {
        Write-Host "Creating portable Python runtime: $runtimeDir"
        if (Test-Path -LiteralPath $runtimeDir) {
            # Never recursively delete an unknown folder or a user's runtime additions.
            $oldRuntime = Join-Path $PSScriptRoot ('python-runtime.old-' + [guid]::NewGuid().ToString('N'))
            Move-Item -LiteralPath $runtimeDir -Destination $oldRuntime
            Write-Host "Previous runtime saved: $oldRuntime"
        }
        New-Item -ItemType Directory -Path $runtimeDir -Force | Out-Null
        $runtimeSourcew = Join-Path $basePrefix "pythonw$pyVersion.exe"
        if (-not (Test-Path -LiteralPath $runtimeSourcew -PathType Leaf)) { $runtimeSourcew = Join-Path $basePrefix 'pythonw.exe' }
        $runtimeSource = Join-Path $basePrefix "python$pyVersion.exe"
        if (-not (Test-Path -LiteralPath $runtimeSource -PathType Leaf)) { $runtimeSource = Join-Path $basePrefix 'python.exe' }
        if (Test-Path -LiteralPath $runtimeSourcew -PathType Leaf) { Copy-Item -LiteralPath $runtimeSourcew -Destination $runtimePythonw -Force }
        if (Test-Path -LiteralPath $runtimeSource -PathType Leaf) { Copy-Item -LiteralPath $runtimeSource -Destination $runtimePython -Force }
        foreach ($name in @($versionDll, 'python3.dll', 'vcruntime140.dll', 'vcruntime140_1.dll')) {
            $src = Join-Path $basePrefix $name
            if (Test-Path -LiteralPath $src -PathType Leaf) { Copy-Item -LiteralPath $src -Destination (Join-Path $runtimeDir $name) -Force }
        }
        $dllsSrc = Join-Path $basePrefix 'DLLs'
        if (Test-Path -LiteralPath $dllsSrc -PathType Container) {
            Copy-Item -LiteralPath $dllsSrc -Destination (Join-Path $runtimeDir 'DLLs') -Recurse -Force
            Get-ChildItem -LiteralPath (Join-Path $runtimeDir 'DLLs') -Recurse -Directory -Filter '__pycache__' -ErrorAction SilentlyContinue |
                Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
        }
        $libSrc = Join-Path $basePrefix 'Lib'
        $libDst = Join-Path $runtimeDir 'Lib'
        if (Test-Path -LiteralPath $libSrc -PathType Container) {
            $excludeLib = @('__pycache__', 'test', 'tests', 'idlelib', 'tkinter', 'turtledemo', 'ensurepip', 'venv')
            New-Item -ItemType Directory -Path $libDst -Force | Out-Null
            Get-ChildItem -LiteralPath $libSrc -Force | Where-Object { $excludeLib -notcontains $_.Name } | ForEach-Object {
                Copy-Item -LiteralPath $_.FullName -Destination $libDst -Recurse -Force
            }
            Get-ChildItem -LiteralPath $libDst -Recurse -Directory -Filter '__pycache__' -ErrorAction SilentlyContinue |
                Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
        }
        $siteDir = Join-Path $libDst 'site-packages'
        if (-not (Test-Path -LiteralPath $siteDir -PathType Container)) { New-Item -ItemType Directory -Path $siteDir -Force | Out-Null }
        Write-Host "Portable Python runtime ready: $runtimeDir"
    }
    $siteDir = Join-Path $runtimeDir 'Lib\site-packages'
    if (Test-Path -LiteralPath $siteDir -PathType Container) {
        Set-Content -LiteralPath (Join-Path $siteDir 'better-mpv-venv.pth') -Value $venvSite -Encoding ASCII
    }
    if (Test-Path -LiteralPath $runtimePythonw -PathType Leaf) {
        & $runtimePython -B -c $checkQt
        if ($LASTEXITCODE -ne 0) { throw 'Portable Python failed to load Qt Quick or SQLite.' }
        if ($basePrefix) { Set-Content -LiteralPath $runtimeMarker -Value $basePrefix -Encoding UTF8 }
        $pythonExeForConfig = $runtimePythonw
        Write-Host "GUI launcher runtime: $runtimePythonw (portable, own taskbar icon)"
    }
}

# A fresh template contains the bare pythonw placeholder. Only preserve an
# existing interpreter during scripts-only upgrades.
$keepLauncher = $SkipGuiDeps -and -not $OverwriteConfig -and
    (Test-Path -LiteralPath (Join-Path $ConfigDir 'script-opts\open_gui.conf') -PathType Leaf)
$installedCount = 0
foreach ($relative in $items) {
    $source = Join-Path $sourceRoot $relative
    $destination = Join-Path $ConfigDir $relative
    $isConfig = ($relative -like 'script-opts\*.conf') -or ($relative -eq 'intro_skip\mappings.json') -or ($relative -eq 'mpv.conf')
    if ($isConfig -and (Test-Path -LiteralPath $destination -PathType Leaf) -and -not $OverwriteConfig) {
        Write-Host "Existing config kept: $destination (use -OverwriteConfig to replace it)"
        continue
    }
    $destinationDir = Split-Path -Parent $destination
    if (-not (Test-Path -LiteralPath $destinationDir -PathType Container)) {
        New-Item -ItemType Directory -Path $destinationDir -Force | Out-Null
    }
    Copy-Item -LiteralPath $source -Destination $destination -Force
    $installedCount++
}
Write-Host "Installed $installedCount distribution files: $ConfigDir"

# Secret TMDB token for intro_skip_helper.py and the control center (kept
# outside mpv's scripts dir and never copied into the GUI folder).
$envSource = Join-Path $PSScriptRoot '.env'
$introSkipDir = Join-Path $ConfigDir 'intro_skip'
if ((Test-Path -LiteralPath $envSource -PathType Leaf) -and (Test-Path -LiteralPath $introSkipDir -PathType Container)) {
    $envDestination = Join-Path $introSkipDir '.env'
    if (-not (Test-Path -LiteralPath $envDestination)) {
        Copy-Item -LiteralPath $envSource -Destination $envDestination
        Write-Host "Installed token env: $envDestination"
    } else {
        Write-Host 'Keeping installed credentials.'
    }
}

# Миграция open_gui.conf: старый ключ server_script (браузерный сервер) заменяется
# на main_script (нативный Qt Quick), python_exe указывает на venv с PySide6.
$openGuiConf = Join-Path $ConfigDir 'script-opts\open_gui.conf'
if (Test-Path -LiteralPath $openGuiConf -PathType Leaf) {
    $lines = @(Get-Content -LiteralPath $openGuiConf -Encoding UTF8)
    $newLines = New-Object System.Collections.Generic.List[string]
    $hasEnabled = $false
    $hasPython = $false
    $hasKey = $false
    foreach ($line in $lines) {
        $trim = $line.Trim()
        if ($keepLauncher -and $trim -match '^python_exe\s*=\s*(.+)$') {
            $pythonExeForConfig = $Matches[1].Trim()
            $hasPython = $true
            $newLines.Add($line)
            continue
        }
        if ($trim -match '^(server_script|main_script|python_exe)\s*=') { continue }
        if ($trim -match '^(?i)enabled\s*=') { $hasEnabled = $true }
        if ($trim -match '^(?i)key\s*=') { $hasKey = $true }
        $newLines.Add($line)
    }
    if (-not $hasEnabled) { $newLines.Add('enabled=yes') }
    if (-not $hasKey) { $newLines.Add('key=F9') }
    if (-not $hasPython) { $newLines.Add("python_exe=$pythonExeForConfig") }
    $newLines.Add('main_script=~~/gui/main.py')
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllLines($openGuiConf, $newLines.ToArray(), $utf8NoBom)
    Write-Host "Updated launcher config: $openGuiConf"
}

# --- Ярлык на рабочем столе для отдельного запуска центра ---
# Запускает pythonw.exe с main.py напрямую, без mpv и F9; повторный запуск
# просто активирует уже открытое окно (single-instance в main.py).
if (-not $SkipShortcut) {
    $shortcutPythonw = ''
    if ($pythonExeForConfig -and (Test-Path -LiteralPath $pythonExeForConfig -PathType Leaf)) {
        $shortcutPythonw = (Resolve-Path -LiteralPath $pythonExeForConfig).Path
    } else {
        $cmdPythonw = Get-Command pythonw.exe -ErrorAction SilentlyContinue
        if ($cmdPythonw) { $shortcutPythonw = $cmdPythonw.Source }
    }
    $desktopDir = if ($ShortcutDir) {
        (Get-Item -LiteralPath $ShortcutDir -ErrorAction Stop).FullName
    } else {
        [Environment]::GetFolderPath('Desktop')
    }
    $guiInstallDir = Join-Path $ConfigDir 'gui'
    $mainScriptPath = Join-Path $guiInstallDir 'main.py'
    $iconSourcePath = Join-Path $guiInstallDir 'assets\better-mpv.ico'
    $iconInstallPath = $iconSourcePath
    if (Test-Path -LiteralPath $iconSourcePath -PathType Leaf) {
        # Имя с хэшем содержимого: Проводник и панель задач кэшируют иконки по пути,
        # поэтому обновлённая иконка должна получить новый путь.
        $sha = [System.Security.Cryptography.SHA256]::Create()
        try {
            $digest = $sha.ComputeHash([IO.File]::ReadAllBytes($iconSourcePath))
            $iconHash = [BitConverter]::ToString($digest, 0, 5).Replace('-', '').ToLowerInvariant()
        } finally {
            $sha.Dispose()
        }
        $iconInstallPath = Join-Path $guiInstallDir ("assets\better-mpv-icon-$iconHash.ico")
        Copy-Item -LiteralPath $iconSourcePath -Destination $iconInstallPath -Force
        Get-ChildItem -LiteralPath (Join-Path $guiInstallDir 'assets') -Filter 'better-mpv-icon-*.ico' -File -ErrorAction SilentlyContinue |
            Where-Object { $_.FullName -ne $iconInstallPath } | Remove-Item -Force -ErrorAction SilentlyContinue
    }
    if ($shortcutPythonw -and $desktopDir -and (Test-Path -LiteralPath $mainScriptPath -PathType Leaf) -and (Test-Path -LiteralPath $desktopDir -PathType Container)) {
        $appDisplayName = 'BetterMPV — Центр управления'
        $appUserModelId = 'BetterMPV.Center'
        $appUserModelKey = 'HKCU:\Software\Classes\AppUserModelId\' + $appUserModelId
        if (-not $ShortcutDir) {
            try {
                if (-not (Test-Path -LiteralPath $appUserModelKey)) { New-Item -Path $appUserModelKey -Force | Out-Null }
                Set-ItemProperty -Path $appUserModelKey -Name DisplayName -Value $appDisplayName
                if (Test-Path -LiteralPath $iconInstallPath -PathType Leaf) {
                    Set-ItemProperty -Path $appUserModelKey -Name IconUri -Value $iconInstallPath
                }
                Remove-Item -LiteralPath 'HKCU:\Software\Classes\AppUserModelId\BetterMpv.ControlCenter' -Force -ErrorAction SilentlyContinue
            } catch {
                Write-Host "AppUserModelId registration skipped: $($_.Exception.Message)"
            }
        }
        $shortcutPath = Join-Path $desktopDir ($appDisplayName + '.lnk')
        # WScript.Shell плохо работает с не-ASCII именами файлов в системной
        # кодировке, поэтому сохраняем во временный ASCII-путь и переименовываем.
        $tempShortcut = Join-Path ([System.IO.Path]::GetTempPath()) ('better-mpv-center-' + [guid]::NewGuid().ToString('N') + '.lnk')
        $shell = New-Object -ComObject WScript.Shell
        $shortcut = $shell.CreateShortcut($tempShortcut)
        $shortcut.TargetPath = $shortcutPythonw
        $shortcut.Arguments = '-B "' + $mainScriptPath + '"'
        $shortcut.WorkingDirectory = $guiInstallDir
        if (Test-Path -LiteralPath $iconInstallPath -PathType Leaf) {
            $shortcut.IconLocation = $iconInstallPath + ',0'
        }
        $shortcut.Description = 'BetterMPV — Центр управления'
        $shortcut.Save()
        Move-Item -LiteralPath $tempShortcut -Destination $shortcutPath -Force
        # Закреплённый ярлык должен иметь тот же AppUserModelID, который
        # устанавливает main.py для процесса pythonw.exe. Иначе Windows может
        # показать отдельную/пустую иконку вместо значка приложения.
        try {
            Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;

public static class BetterMpvShortcutIdentity {
    [StructLayout(LayoutKind.Sequential, Pack = 4)]
    public struct PropertyKey { public Guid fmtid; public int pid; }

    [StructLayout(LayoutKind.Explicit, Size = 24)]
    public struct PropVariant {
        [FieldOffset(0)] public ushort vt;
        [FieldOffset(8)] public IntPtr pointerValue;
    }

    [ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    public interface IPropertyStore {
        [PreserveSig] int GetCount(out uint count);
        [PreserveSig] int GetAt(uint index, out PropertyKey key);
        [PreserveSig] int GetValue(ref PropertyKey key, out PropVariant value);
        [PreserveSig] int SetValue(ref PropertyKey key, ref PropVariant value);
        [PreserveSig] int Commit();
    }

    [DllImport("shell32.dll", CharSet = CharSet.Unicode, PreserveSig = true)]
    public static extern int SHGetPropertyStoreFromParsingName(
        string path, IntPtr binder, int flags, ref Guid iid, out IPropertyStore store);

    public static void Set(string shortcutPath, string appId) {
        var iid = new Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99");
        IPropertyStore store;
        int hr = SHGetPropertyStoreFromParsingName(shortcutPath, IntPtr.Zero, 2, ref iid, out store);
        if (hr != 0) throw new COMException("open failed", hr);
        try {
            var key = new PropertyKey {
                fmtid = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), pid = 5
            };
            var value = new PropVariant { vt = 31, pointerValue = Marshal.StringToCoTaskMemUni(appId) };
            try {
                hr = store.SetValue(ref key, ref value);
                if (hr != 0) throw new COMException("set failed", hr);
                hr = store.Commit();
                if (hr != 0) throw new COMException("commit failed", hr);
            } finally { Marshal.FreeCoTaskMem(value.pointerValue); }
        } finally { Marshal.ReleaseComObject(store); }
    }
}
'@ -ErrorAction Stop
            [BetterMpvShortcutIdentity]::Set($shortcutPath, $appUserModelId)
        } catch {
            Write-Host "Shortcut AppUserModelID assignment failed: $($_.Exception.Message)"
        }
        Write-Host "Created desktop shortcut: $shortcutPath"
        if (-not $ShortcutDir) {
            try {
                $ie4uinit = Join-Path $env:SystemRoot 'System32\ie4uinit.exe'
                if (Test-Path -LiteralPath $ie4uinit -PathType Leaf) {
                    Start-Process -FilePath $ie4uinit -ArgumentList '-show' -WindowStyle Hidden -Wait
                }
            } catch { }
            try {
                Add-Type -Namespace BetterMpvShell -Name Native -MemberDefinition @'
    [DllImport("shell32.dll")] public static extern void SHChangeNotify(int wEventId, uint uFlags, System.IntPtr dwItem1, System.IntPtr dwItem2);
'@ -ErrorAction SilentlyContinue
                [BetterMpvShell.Native]::SHChangeNotify(0x08000000, 0x0000, [IntPtr]::Zero, [IntPtr]::Zero)
            } catch { }
        }
    } else {
        Write-Host 'Desktop shortcut skipped: pythonw.exe or installed GUI not found'
    }
}

Write-Host ''
Write-Host 'Done. Fully close and restart mpv.'
Write-Host 'Censor Blur: b = toggle blur, h (hold) = momentary blur. EN/RU layouts supported.'
Write-Host 'Resume Last: starting mpv without a file will reopen the last video at its saved position.'
Write-Host 'Intro Skip: openings/recaps/credits are skipped automatically (Enter/Esc during countdown).'
Write-Host 'Comfort: F6 night mode, F7 sleep timer.'
Write-Host 'uosc: modern clickable mpv interface (timeline, volume, track menus, extra buttons).'
Write-Host 'Control center: F9 opens the native PySide6 + Qt Quick window (no browser).'
