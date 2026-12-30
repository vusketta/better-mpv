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
$checksums = @{}
foreach ($line in (Get-Content -LiteralPath $manifestFile -Encoding UTF8)) {
    # Distribution paths are ASCII relative paths, including on Windows.
    # No hidden files, aliases, traversal or trailing dots/device names.
    if ($line -cnotmatch '^([A-Za-z0-9_][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_][A-Za-z0-9_.-]*)*)(?: ([0-9a-f]{64}))?$') {
        throw 'Invalid installation manifest entry.'
    }
    $name = $Matches[1]
    $digest = $Matches[2]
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
        if (-not $digest) { throw "Expected reviewed template checksum: $name" }
    } elseif ($extension -eq '.json' -and -not $name.StartsWith('mpv/scripts/uosc/', [StringComparison]::OrdinalIgnoreCase)) {
        throw "Unexpected JSON in installation manifest: $name"
    }
    if ($name.StartsWith('mpv/', [StringComparison]::OrdinalIgnoreCase)) {
        $relative = $name.Substring(4).Replace('/', '\')
        $items.Add($relative)
        if ($digest) { $checksums[$relative] = $digest }
    }
}
foreach ($name in @('mpv/mpv.conf', 'mpv/gui/main.py', 'mpv/gui/qml/Main.qml', 'mpv/gui/requirements.txt',
                    'mpv/scripts/uosc/main.lua', 'mpv/scripts/open_gui.lua', 'mpv/script-opts/open_gui.conf')) {
    if (-not $seen.Contains($name)) { throw "Missing installation file in manifest: $name" }
}

$ConfigDir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($ConfigDir)
$sourceBoundary = $sourceRoot.TrimEnd('\')
$targetRoot = $ConfigDir.TrimEnd('\')
if ($targetRoot -eq $sourceBoundary -or $targetRoot.StartsWith($sourceBoundary + '\', [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Install outside the source mpv directory.'
}
function Get-FileSha256([string]$path) {
    # Use the .NET implementation rather than relying on PowerShell module
    # autoloading (which may be disabled or inherited from a different host).
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        $stream = [IO.File]::OpenRead($path)
        try { return [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-', '') }
        finally { $stream.Dispose() }
    } finally { $sha.Dispose() }
}

# Validate the complete source and destination shape before touching
# dependencies or the profile. Copy-Item would otherwise silently put a file
# inside an existing directory of the same name, or fail midway at a blocked
# ancestor. Checksums cover the reviewed config templates and attributed art.
$checkedDirectories = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
foreach ($file in $items) {
    $source = Join-Path $sourceRoot $file
    if (-not (Test-Path -LiteralPath $source -PathType Leaf)) {
        throw "Missing installation file: $file"
    }
    if ($checksums.ContainsKey($file) -and (Get-FileSha256 $source) -ne $checksums[$file]) {
        throw "Installation checksum mismatch: $file"
    }
    $destination = Join-Path $ConfigDir $file
    $directory = Split-Path -Parent $destination
    while ($directory -and $checkedDirectories.Add($directory)) {
        if (Test-Path -LiteralPath $directory -PathType Leaf) { throw "Installation directory is a file: $directory" }
        if (Test-Path -LiteralPath $directory -PathType Container) { break }
        $parent = Split-Path -Parent $directory
        if ($parent -eq $directory) { break }
        $directory = $parent
    }
    if (Test-Path -LiteralPath $destination -PathType Container) { throw "Installation file is a directory: $destination" }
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

function Test-RuntimeFiles([string]$directory, [string]$versionDll) {
    foreach ($relative in @('python.exe', 'pythonw.exe', $versionDll, 'Lib\os.py')) {
        if (-not (Test-Path -LiteralPath (Join-Path $directory $relative) -PathType Leaf)) { return $false }
    }
    return $true
}

function Copy-RuntimeTree([string]$source, [string]$destination, [string[]]$exclude = @()) {
    New-Item -ItemType Directory -Path $destination | Out-Null
    foreach ($entry in (Get-ChildItem -LiteralPath $source -Force)) {
        if ($entry.Name -eq '__pycache__' -or $exclude -contains $entry.Name) { continue }
        $target = Join-Path $destination $entry.Name
        if ($entry.PSIsContainer) {
            # Do not follow linked directory trees when assembling a runtime.
            if ($entry.LinkType -in @('Junction', 'SymbolicLink')) { throw "Unexpected linked Python directory: $($entry.Name)" }
            Copy-RuntimeTree $entry.FullName $target
        } else {
            Copy-Item -LiteralPath $entry.FullName -Destination $target -Force
        }
    }
}

function Copy-RuntimeFiles([string]$base, [string]$candidate, [string]$pyVersion, [string]$versionDll) {
    New-Item -ItemType Directory -Path $candidate | Out-Null
    foreach ($binary in @('pythonw', 'python')) {
        $src = Join-Path $base "$binary$pyVersion.exe"
        if (-not (Test-Path -LiteralPath $src -PathType Leaf)) { $src = Join-Path $base "$binary.exe" }
        if (Test-Path -LiteralPath $src -PathType Leaf) { Copy-Item -LiteralPath $src -Destination (Join-Path $candidate "$binary.exe") -Force }
    }
    foreach ($name in @($versionDll, 'python3.dll', 'vcruntime140.dll', 'vcruntime140_1.dll')) {
        $src = Join-Path $base $name
        if (Test-Path -LiteralPath $src -PathType Leaf) { Copy-Item -LiteralPath $src -Destination (Join-Path $candidate $name) -Force }
    }
    $dllsSrc = Join-Path $base 'DLLs'
    if (Test-Path -LiteralPath $dllsSrc -PathType Container) {
        Copy-RuntimeTree $dllsSrc (Join-Path $candidate 'DLLs')
    }
    $libSrc = Join-Path $base 'Lib'
    $libDst = Join-Path $candidate 'Lib'
    if (Test-Path -LiteralPath $libSrc -PathType Container) {
        # Third-party packages belong to the pinned venv, not the base Python.
        # Copying the base site-packages can shadow that venv via import order.
        $excludeLib = @('__pycache__', 'test', 'tests', 'idlelib', 'tkinter', 'turtledemo', 'ensurepip', 'venv', 'site-packages')
        Copy-RuntimeTree $libSrc $libDst $excludeLib
    }
}

if (-not $SkipGuiDeps -and (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
    $basePrefix = $null
    try {
        # Windows PowerShell's native stdout code page can otherwise make a
        # Cyrillic/other non-ASCII installation path impossible to discover.
        $encodedPrefix = [string](& $venvPython -B -c "import base64,sys; print(base64.b64encode(sys.base_prefix.encode('utf-8')).decode('ascii'))" 2>$null)
        if ($LASTEXITCODE -eq 0 -and $encodedPrefix) {
            $basePrefix = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($encodedPrefix.Trim()))
        }
    } catch { $basePrefix = $null }
    $fullVersion = [string](& $venvPython -B -c "import sys; print('%d.%d.%d' % sys.version_info[:3])")
    if ($LASTEXITCODE -ne 0 -or $fullVersion -notmatch '^(\d+\.\d+)\.\d+$') { throw 'Cannot detect Python version.' }
    $pyVersion = $Matches[1]
    $versionDll = 'python' + $pyVersion.Replace('.', '') + '.dll'
    # The layout marker changes when the staged runtime policy changes and also
    # invalidates a copied interpreter after a patch update at the same path.
    $runtimeLayout = "2:$fullVersion"
    $sourceMarker = Join-Path $runtimeDir '.runtime-source'
    $layoutMarker = Join-Path $runtimeDir '.runtime-layout'
    $siteLink = Join-Path $runtimeDir 'Lib\site-packages\better-mpv-venv.pth'

    if ($basePrefix -and (Test-Path -LiteralPath $basePrefix -PathType Container)) {
        $runtimeReady = (Test-RuntimeFiles $runtimeDir $versionDll) -and
                        (Test-Path -LiteralPath $sourceMarker -PathType Leaf) -and
                        (Test-Path -LiteralPath $layoutMarker -PathType Leaf) -and
                        (Test-Path -LiteralPath $siteLink -PathType Leaf)
        if ($runtimeReady) {
            try {
                $runtimeReady = ((Get-Content -LiteralPath $sourceMarker -Raw -Encoding UTF8).Trim() -eq $basePrefix) -and
                                ((Get-Content -LiteralPath $layoutMarker -Raw -Encoding UTF8).Trim() -eq $runtimeLayout) -and
                                ((Get-Content -LiteralPath $siteLink -Raw -Encoding ASCII).Trim() -eq $venvSite)
            } catch { $runtimeReady = $false }
        }
        if ($runtimeReady) {
            & $runtimePython -I -B -c $checkQt
            $runtimeReady = ($LASTEXITCODE -eq 0)
        }
        if (-not $runtimeReady) {
            # Prepare and validate the replacement at the same depth as the
            # final directory (so the relative .pth works). Never move the
            # existing runtime out of the launch path until this succeeds.
            $candidate = Join-Path $PSScriptRoot ('python-runtime.new-' + [guid]::NewGuid().ToString('N'))
            $oldRuntime = $null
            try {
                Write-Host "Creating portable Python runtime: $candidate"
                Copy-RuntimeFiles $basePrefix $candidate $pyVersion $versionDll
                if (-not (Test-RuntimeFiles $candidate $versionDll)) { throw 'Portable Python runtime is incomplete.' }
                $siteDir = Join-Path $candidate 'Lib\site-packages'
                New-Item -ItemType Directory -Path $siteDir | Out-Null
                Set-Content -LiteralPath (Join-Path $siteDir 'better-mpv-venv.pth') -Value $venvSite -Encoding ASCII
                & (Join-Path $candidate 'python.exe') -I -B -c $checkQt
                if ($LASTEXITCODE -ne 0) { throw 'Portable Python failed to load Qt Quick or SQLite.' }
                Set-Content -LiteralPath (Join-Path $candidate '.runtime-source') -Value $basePrefix -Encoding UTF8
                Set-Content -LiteralPath (Join-Path $candidate '.runtime-layout') -Value $runtimeLayout -Encoding ASCII

                if (Test-Path -LiteralPath $runtimeDir) {
                    if (-not (Test-Path -LiteralPath $runtimeDir -PathType Container)) { throw 'Portable Python destination is not a directory.' }
                    $oldRuntime = Join-Path $PSScriptRoot ('python-runtime.old-' + [guid]::NewGuid().ToString('N'))
                    # Directory.Move refuses an existing destination, unlike
                    # Move-Item which could nest the candidate in that folder.
                    Write-Host "Backing up current runtime: $oldRuntime"
                    [IO.Directory]::Move($runtimeDir, $oldRuntime)
                }
                try {
                    [IO.Directory]::Move($candidate, $runtimeDir)
                } catch {
                    $failure = $_
                    if ($oldRuntime -and -not (Test-Path -LiteralPath $runtimeDir)) {
                        try { [IO.Directory]::Move($oldRuntime, $runtimeDir) }
                        catch { Write-Warning "Previous runtime remains saved at: $oldRuntime" }
                    }
                    throw $failure
                }
                if ($oldRuntime) { Write-Host "Previous runtime saved: $oldRuntime" }
                Write-Host "Portable Python runtime ready: $runtimeDir"
            } catch {
                if (Test-Path -LiteralPath $candidate) { Write-Warning "Uninstalled runtime candidate saved: $candidate" }
                throw
            }
        }
        $pythonExeForConfig = $runtimePythonw
        Write-Host "GUI launcher runtime: $runtimePythonw (portable, own taskbar icon)"
    } else {
        # Never silently downgrade a profile to a different launcher after a
        # discovery failure when a prior portable runtime is still present.
        if (Test-Path -LiteralPath $runtimeDir) { throw 'Cannot locate base Python. Existing portable runtime kept; profile not updated.' }
        if (-not (Test-Path -LiteralPath $venvPythonw -PathType Leaf)) { throw 'Cannot locate base Python or a usable venv launcher.' }
        Write-Warning 'Cannot locate base Python; using the validated venv launcher for this installation.'
    }
}

# A fresh template contains the bare pythonw placeholder. Only preserve an
# existing interpreter during scripts-only upgrades.
$keepLauncher = $SkipGuiDeps -and -not $OverwriteConfig -and
    (Test-Path -LiteralPath (Join-Path $ConfigDir 'script-opts\open_gui.conf') -PathType Leaf)
$installedFiles = Join-Path $ConfigDir 'gui\installed-files.txt'
$oldManifest = Get-Item -LiteralPath $installedFiles -Force -ErrorAction SilentlyContinue
if ($oldManifest -and ($oldManifest.PSIsContainer -or ($oldManifest.Attributes -band [IO.FileAttributes]::ReparsePoint))) {
    throw 'Unsafe installed-files.txt destination.'
}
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
# Record the installer allowlist for the status page, not any user files.
[System.IO.File]::WriteAllLines($installedFiles, [string[]]($items | ForEach-Object { $_.Replace('\', '/') }), (New-Object System.Text.UTF8Encoding($false)))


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
        $iconHash = (Get-FileSha256 $iconSourcePath).Substring(0, 10).ToLowerInvariant()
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
