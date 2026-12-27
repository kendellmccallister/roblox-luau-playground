# One-step setup for Windows: Python deps + official Luau CLI.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Qa = Join-Path $Root "roblox-qa"
$Tools = Join-Path $Qa ".tools"
$Bin = Join-Path $Tools "bin"
$LuauVersion = if ($env:LUAU_VERSION) { $env:LUAU_VERSION } else { "0.751" }

Write-Host "== roblox-qa setup =="

function Find-Python {
    foreach ($cmd in @("py -3", "python", "python3")) {
        try {
            $out = Invoke-Expression "$cmd --version" 2>$null
            if ($LASTEXITCODE -eq 0 -or $out) { return $cmd }
        } catch {}
    }
    return $null
}

$py = Find-Python
if (-not $py) {
    Write-Host "Python 3 is required. Install it from https://www.python.org/downloads/"
    Write-Host "On the installer, tick 'Add python.exe to PATH', then re-run setup.bat."
    exit 1
}

Write-Host "Using $py"
$VenvPy = Join-Path $Qa ".venv\Scripts\python.exe"
try {
    Invoke-Expression "$py -m venv `"$Qa\.venv`""
    if (-not (Test-Path $VenvPy)) { throw "venv python missing" }
    & $VenvPy -m pip install --upgrade pip
    & $VenvPy -m pip install -r (Join-Path $Qa "requirements.txt")
} catch {
    Write-Host "venv is not available; installing Pillow for the current user instead."
    Invoke-Expression "$py -m pip install --user -r `"$Qa\requirements.txt`""
}

New-Item -ItemType Directory -Force -Path $Bin | Out-Null
$Download = Join-Path $Tools "download"
New-Item -ItemType Directory -Force -Path $Download | Out-Null
$ZipName = "luau-windows.zip"
$Url = "https://github.com/luau-lang/luau/releases/download/$LuauVersion/$ZipName"
$ZipPath = Join-Path $Download $ZipName
Write-Host "Downloading Luau $LuauVersion from official GitHub releases..."
Write-Host "  $Url"
Invoke-WebRequest -Uri $Url -OutFile $ZipPath

$Unpacked = Join-Path $Download "unpacked"
if (Test-Path $Unpacked) { Remove-Item -Recurse -Force $Unpacked }
Expand-Archive -Path $ZipPath -DestinationPath $Unpacked -Force

Get-ChildItem -Path $Unpacked -Recurse -File | Where-Object {
    $_.Name -match '^luau.*\.exe$'
} | ForEach-Object {
    Copy-Item $_.FullName -Destination (Join-Path $Bin $_.Name) -Force
}

$LuauExe = Join-Path $Bin "luau.exe"
if (-not (Test-Path $LuauExe)) {
    Write-Host "Download finished but luau.exe was not found in the zip."
    Get-ChildItem -Path $Unpacked -Recurse | Select-Object -First 30 FullName
    exit 1
}

Write-Host ""
Write-Host "Luau installed at $LuauExe"
Write-Host "Setup complete."
Write-Host ""
Write-Host "Try:"
Write-Host "  roblox-qa.bat check sample"
Write-Host "  start-gui.bat"
Write-Host ""
Write-Host "Optional tools (auto-detected, skipped if missing): selene, luau-lsp, ffmpeg, rojo"
