param(
    [switch]$NoAutostart,
    [switch]$SkipDeps,
    [switch]$Uninstall
)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Venv = Join-Path $Root '.venv'
$PyW = Join-Path $Venv 'Scripts\pythonw.exe'
$Py = Join-Path $Venv 'Scripts\python.exe'
$Entry = Join-Path $Root 'vortis.pyw'
$Icon = Join-Path $Root 'config\vortis.ico'
$RunKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
$Desktop = [Environment]::GetFolderPath('Desktop')
$StartMenu = Join-Path ([Environment]::GetFolderPath('StartMenu')) 'Programs'
$Shim = Join-Path $env:LOCALAPPDATA 'Microsoft\WindowsApps\vortis.cmd'
$Links = @((Join-Path $Desktop 'Vortis.lnk'), (Join-Path $StartMenu 'Vortis.lnk'))

function Step($text) { Write-Host "  > $text" -ForegroundColor Cyan }

if ($Uninstall) {
    $Links + $Shim | Where-Object { Test-Path $_ } | Remove-Item -Force
    Remove-ItemProperty -Path $RunKey -Name 'Vortis' -ErrorAction SilentlyContinue
    Write-Host 'Vortis shortcuts, command and autostart removed.'
    exit 0
}

function Find-Python {
    foreach ($v in '3.12', '3.13', '3.11') {
        try {
            $exe = & py "-$v" -c 'import sys; print(sys.executable)' 2>$null
            if ($LASTEXITCODE -eq 0 -and $exe) { return $exe.Trim() }
        } catch {}
    }
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) {
        $ok = & $cmd.Source -c 'import sys; print(int((3,11) <= sys.version_info[:2] <= (3,13)))'
        if ($ok -eq '1') { return $cmd.Source }
    }
    throw 'Python 3.11-3.13 not found. Install it from python.org and run this again.'
}

if (-not (Test-Path $PyW)) {
    $base = Find-Python
    Step "virtual environment from $base"
    & $base -m venv $Venv
}

if (-not $SkipDeps) {
    Step 'dependencies'
    & $Py -m pip install --upgrade pip --quiet
    & $Py -m pip install -r (Join-Path $Root 'requirements.txt') --quiet
    if ($LASTEXITCODE -ne 0) { throw 'pip install failed' }
}

Step 'shortcuts (Ctrl+Alt+J)'
$shell = New-Object -ComObject WScript.Shell
foreach ($path in $Links) {
    New-Item -ItemType Directory -Force -Path (Split-Path $path) | Out-Null
    $lnk = $shell.CreateShortcut($path)
    $lnk.TargetPath = $PyW
    $lnk.Arguments = "`"$Entry`""
    $lnk.WorkingDirectory = $Root
    $lnk.IconLocation = "$Icon,0"
    $lnk.Description = 'Vortis'
    $lnk.Hotkey = if ($path -like "$StartMenu*") { 'CTRL+ALT+J' } else { '' }
    $lnk.Save()
    Push-Location $Root; & $Py -m core.shortcut $path; Pop-Location
    if ($LASTEXITCODE -ne 0) { Write-Host "    (taskbar grouping id not set for $path)" -ForegroundColor Yellow }
}

Step "command 'vortis'"
Set-Content -Path $Shim -Encoding ASCII -Value "@start `"`" `"$PyW`" `"$Entry`" %*"

Remove-ItemProperty -Path $RunKey -Name 'JARVIS_AI' -ErrorAction SilentlyContinue
if ($NoAutostart) {
    Remove-ItemProperty -Path $RunKey -Name 'Vortis' -ErrorAction SilentlyContinue
} else {
    Step 'autostart at sign-in, waiting for the wake word'
    Set-ItemProperty -Path $RunKey -Name 'Vortis' -Value "`"$PyW`" `"$Entry`" --background"
}

Write-Host ''
Write-Host 'Vortis is ready. Start it any of these ways:' -ForegroundColor Green
Write-Host '  Ctrl+Alt+J        anywhere in Windows'
Write-Host '  Win+R -> vortis   or type vortis in any terminal'
Write-Host '  Vortis icon       on the desktop or in the Start menu'
if (-not $NoAutostart) { Write-Host '  sign-in           starts hidden and wakes on the wake word' }
