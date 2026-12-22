#requires -Version 5.1
[CmdletBinding()]
param(
    [string]$ConfigDir,
    [switch]$OverwriteConfig,
    [switch]$SkipGuiDeps,
    [switch]$SkipShortcut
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

# Отдельные файлы. Конфиги (mpv.conf, script-opts\*.conf, mappings.json)
# по умолчанию не перезаписываются, чтобы сохранить настройки пользователя.
# thumbfast.lua + thumbfast.conf — превью кадров над таймлайном uosc (MPL-2.0).
$items = @(
    'mpv.conf',
    'scripts\censor_blur.lua',
    'scripts\resume_last.lua',
    'scripts\comfort.lua',
    'scripts\intro_skip.lua',
    'scripts\better_ui.lua',
    'scripts\open_gui.lua',
    'scripts\watch_time.lua',
    'scripts\thumbfast.lua',
    'scripts\thumbfast.LICENSE',
    'script-opts\censor_blur.conf',
    'script-opts\resume_last.conf',
    'script-opts\comfort.conf',
    'script-opts\intro_skip.conf',
    'script-opts\uosc.conf',
    'script-opts\open_gui.conf',
    'script-opts\watch_time.conf',
    'script-opts\thumbfast.conf',
    'intro_skip\intro_skip_helper.py',
    'intro_skip\mappings.json',
    'fonts\uosc_icons.otf',
    'fonts\uosc_textures.ttf'
)

foreach ($relative in $items) {
    $source = Join-Path $sourceRoot $relative
    if (-not (Test-Path -LiteralPath $source -PathType Leaf)) {
        throw "Source file not found: $source"
    }

    $destination = Join-Path $ConfigDir $relative
    $destinationDir = Split-Path -Parent $destination
    if (-not (Test-Path -LiteralPath $destinationDir -PathType Container)) {
        New-Item -ItemType Directory -Path $destinationDir -Force | Out-Null
    }

    $isConfig = ($relative -like 'script-opts\*.conf') -or ($relative -eq 'intro_skip\mappings.json') -or ($relative -eq 'mpv.conf')
    if ($isConfig -and (Test-Path -LiteralPath $destination -PathType Leaf) -and -not $OverwriteConfig) {
        Write-Host "Existing config kept: $destination (use -OverwriteConfig to replace it)"
        continue
    }

    Copy-Item -LiteralPath $source -Destination $destination -Force
    Write-Host "Installed: $destination"
}

# Каталоги устанавливаются целиком и всегда обновляются (это код, не конфиги):
#   scripts\uosc — вендоренный uosc 5.13.0 (LGPL-2.1, лицензия внутри);
#   gui          — нативный центр управления (Python + Qt Quick/QML + ассеты).
# Каталог назначения очищается, чтобы не оставались файлы старой версии
# (например, браузерный server.py/static от предыдущей реализации GUI).
$directories = @('scripts\uosc', 'gui')
foreach ($relativeDir in $directories) {
    $sourceDir = Join-Path $sourceRoot $relativeDir
    if (-not (Test-Path -LiteralPath $sourceDir -PathType Container)) {
        throw "Source directory not found: $sourceDir"
    }
    $destinationDir = Join-Path $ConfigDir $relativeDir
    if (Test-Path -LiteralPath $destinationDir -PathType Container) {
        Remove-Item -LiteralPath $destinationDir -Recurse -Force
    }
    New-Item -ItemType Directory -Path $destinationDir -Force | Out-Null

    $files = Get-ChildItem -LiteralPath $sourceDir -Recurse -File -Force | Where-Object {
        $_.FullName -notmatch '\\__pycache__\\' -and $_.Extension -ne '.pyc'
    }
    foreach ($file in $files) {
        $subPath = $file.FullName.Substring($sourceDir.Length).TrimStart('\')
        $target = Join-Path $destinationDir $subPath
        $targetParent = Split-Path -Parent $target
        if (-not (Test-Path -LiteralPath $targetParent -PathType Container)) {
            New-Item -ItemType Directory -Path $targetParent -Force | Out-Null
        }
        Copy-Item -LiteralPath $file.FullName -Destination $target -Force
    }
    Write-Host "Installed directory: $destinationDir ($($files.Count) files)"
}

# The first version used a custom GLSL shader. The current version uses
# FFmpeg's built-in gblur via a video filter, so remove the obsolete file.
$legacyShader = Join-Path $ConfigDir 'shaders\censor_blur.glsl'
if (Test-Path -LiteralPath $legacyShader -PathType Leaf) {
    Remove-Item -LiteralPath $legacyShader -Force
    Write-Host "Removed legacy shader: $legacyShader"
}

# Secret TMDB token for intro_skip_helper.py and the control center (kept
# outside mpv's scripts dir and never copied into the GUI folder).
$envSource = Join-Path $PSScriptRoot '.env'
$introSkipDir = Join-Path $ConfigDir 'intro_skip'
if ((Test-Path -LiteralPath $envSource -PathType Leaf) -and (Test-Path -LiteralPath $introSkipDir -PathType Container)) {
    $envDestination = Join-Path $introSkipDir '.env'
    Copy-Item -LiteralPath $envSource -Destination $envDestination -Force
    Write-Host "Installed token env: $envDestination"
}

# --- Нативный GUI: Python-окружение с PySide6 ---------------------------------
# .venv создаётся в папке проекта (D:\Projects\better-mpv\.venv), потому что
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

    & $venvPython -c "import PySide6" *> $null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Installing PySide6-Essentials into $venvDir ..."
        & $venvPython -m pip install --disable-pip-version-check -r (Join-Path $sourceRoot 'gui\requirements.txt')
        if ($LASTEXITCODE -ne 0) {
            throw 'Failed to install PySide6-Essentials. Check network/pip and rerun install.ps1.'
        }
        & $venvPython -c "import PySide6" *> $null
        if ($LASTEXITCODE -ne 0) {
            throw 'PySide6 cannot be imported after installation.'
        }
    }
    $pythonExeForConfig = $venvPythonw
    Write-Host "GUI dependency OK: PySide6-Essentials ($venvDir)"
} else {
    $cmdPythonw = Get-Command pythonw.exe -ErrorAction SilentlyContinue
    if ($cmdPythonw) { $pythonExeForConfig = $cmdPythonw.Source }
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
$venvSite = Join-Path $venvDir 'Lib\site-packages'
if (Test-Path -LiteralPath $venvPython -PathType Leaf) {
    $basePrefix = $null
    try {
        $basePrefix = [string](& $venvPython -B -c "import sys; print(sys.base_prefix)" 2>$null | Select-Object -First 1)
        $basePrefix = $basePrefix.Trim()
    } catch { $basePrefix = $null }
    $runtimeMarker = Join-Path $runtimeDir '.runtime-source'
    $runtimeReady = (Test-Path -LiteralPath $runtimePythonw -PathType Leaf) -and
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
        if (Test-Path -LiteralPath $runtimeDir) { Remove-Item -LiteralPath $runtimeDir -Recurse -Force }
        New-Item -ItemType Directory -Path $runtimeDir -Force | Out-Null
        $runtimeSourcew = Join-Path $basePrefix 'pythonw3.13.exe'
        if (-not (Test-Path -LiteralPath $runtimeSourcew -PathType Leaf)) { $runtimeSourcew = Join-Path $basePrefix 'pythonw.exe' }
        $runtimeSource = Join-Path $basePrefix 'python3.13.exe'
        if (-not (Test-Path -LiteralPath $runtimeSource -PathType Leaf)) { $runtimeSource = Join-Path $basePrefix 'python.exe' }
        if (Test-Path -LiteralPath $runtimeSourcew -PathType Leaf) { Copy-Item -LiteralPath $runtimeSourcew -Destination $runtimePythonw -Force }
        if (Test-Path -LiteralPath $runtimeSource -PathType Leaf) { Copy-Item -LiteralPath $runtimeSource -Destination $runtimePython -Force }
        foreach ($name in @('python313.dll', 'python3.dll', 'vcruntime140.dll', 'vcruntime140_1.dll')) {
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
        Set-Content -LiteralPath (Join-Path $siteDir 'better-mpv-venv.pth') -Value $venvSite -Encoding ASCII
        Set-Content -LiteralPath $runtimeMarker -Value $basePrefix -Encoding UTF8
        Write-Host "Portable Python runtime ready: $runtimeDir"
    }
    $siteDir = Join-Path $runtimeDir 'Lib\site-packages'
    if (Test-Path -LiteralPath $siteDir -PathType Container) {
        Set-Content -LiteralPath (Join-Path $siteDir 'better-mpv-venv.pth') -Value $venvSite -Encoding ASCII
    }
    if (Test-Path -LiteralPath $runtimePythonw -PathType Leaf) {
        $pythonExeForConfig = $runtimePythonw
        Write-Host "GUI launcher runtime: $runtimePythonw (portable, own taskbar icon)"
    }
}

# Миграция open_gui.conf: старый ключ server_script (браузерный сервер) заменяется
# на main_script (нативный Qt Quick), python_exe указывает на venv с PySide6.
$openGuiConf = Join-Path $ConfigDir 'script-opts\open_gui.conf'
if (Test-Path -LiteralPath $openGuiConf -PathType Leaf) {
    $lines = @(Get-Content -LiteralPath $openGuiConf -Encoding UTF8)
    $newLines = New-Object System.Collections.Generic.List[string]
    $hasEnabled = $false
    $hasKey = $false
    foreach ($line in $lines) {
        $trim = $line.Trim()
        if ($trim -match '^(?i)(server_script|main_script|python_exe)\s*=') { continue }
        if ($trim -match '^(?i)enabled\s*=') { $hasEnabled = $true }
        if ($trim -match '^(?i)key\s*=') { $hasKey = $true }
        $newLines.Add($line)
    }
    if (-not $hasEnabled) { $newLines.Add('enabled=yes') }
    if (-not $hasKey) { $newLines.Add('key=F9') }
    $newLines.Add("python_exe=$pythonExeForConfig")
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
    $desktopDir = [Environment]::GetFolderPath('Desktop')
    $guiInstallDir = Join-Path $ConfigDir 'gui'
    $mainScriptPath = Join-Path $guiInstallDir 'main.py'
    $iconSourcePath = Join-Path $guiInstallDir 'assets\better-mpv.ico'
    $iconInstallPath = $iconSourcePath
    if (Test-Path -LiteralPath $iconSourcePath -PathType Leaf) {
        # Имя с хэшем содержимого: Проводник и панель задач кэшируют иконки по пути,
        # поэтому обновлённая иконка должна получить новый путь.
        $iconHash = (Get-FileHash -LiteralPath $iconSourcePath -Algorithm SHA256).Hash.Substring(0, 10).ToLowerInvariant()
        $iconInstallPath = Join-Path $guiInstallDir ("assets\better-mpv-icon-$iconHash.ico")
        Copy-Item -LiteralPath $iconSourcePath -Destination $iconInstallPath -Force
        Get-ChildItem -LiteralPath (Join-Path $guiInstallDir 'assets') -Filter 'better-mpv-icon-*.ico' -File -ErrorAction SilentlyContinue |
            Where-Object { $_.FullName -ne $iconInstallPath } | Remove-Item -Force -ErrorAction SilentlyContinue
    }
    if ($shortcutPythonw -and $desktopDir -and (Test-Path -LiteralPath $mainScriptPath -PathType Leaf) -and (Test-Path -LiteralPath $desktopDir -PathType Container)) {
        $appDisplayName = 'BetterMPV — Центр управления'
        $appUserModelId = 'BetterMPV.Center'
        $appUserModelKey = 'HKCU:\Software\Classes\AppUserModelId\' + $appUserModelId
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
Write-Host 'Desktop shortcut: BetterMPV — Центр управления (standalone, without mpv).'
