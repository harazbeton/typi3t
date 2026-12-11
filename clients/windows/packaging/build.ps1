# Build typi3t executables and (optionally) the per-user Windows installer.
#
#   .\build.ps1                       # executables only
#   .\build.ps1 -ModelDir C:\models\shenava
#   .\build.ps1 -ModelDir C:\models\shenava -Installer
#
# tinyasr (GPL-3.0) is optional and never bundled unless -TinyAsrDir is given:
#
#   .\build.ps1 -ModelDir ... -TinyAsrDir .\models\tinyasr
#
# Requires: pyinstaller in .venv, Inno Setup 6 for -Installer.

[CmdletBinding()]
param(
    [string]$ModelDir,
    [string]$TinyAsrDir,
    [string]$Version = "0.1.0",
    [switch]$Installer,
    [switch]$Clean
)

$ErrorActionPreference = "Stop"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Spec = Join-Path $PSScriptRoot "typi3t.spec"
$Dist = Join-Path $Root "dist"
$Work = Join-Path $Root "build\pyinstaller"
$AppDir = Join-Path $Dist "typi3t"

$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    $Python = "python"
}

if ($Clean) {
    foreach ($path in @($AppDir, $Work)) {
        if (Test-Path $path) { Remove-Item -Recurse -Force $path }
    }
}

Write-Host "[build] pyinstaller..." -ForegroundColor Cyan
& $Python -m PyInstaller --noconfirm --clean --distpath $Dist --workpath $Work $Spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }

foreach ($name in @("typi3t.exe", "typi3t-core.exe", "typi3t-client.exe")) {
    $path = Join-Path $AppDir $name
    if (-not (Test-Path $path)) { throw "missing build output: $path" }
}

if ($ModelDir) {
    $source = (Resolve-Path $ModelDir).Path
    foreach ($file in @("model.onnx", "tokens.txt")) {
        if (-not (Test-Path (Join-Path $source $file))) {
            throw "model directory is missing ${file}: $source"
        }
    }
    $target = Join-Path $AppDir "models\shenava"
    New-Item -ItemType Directory -Force -Path $target | Out-Null
    foreach ($file in @("model.onnx", "tokens.txt", "manifest.json")) {
        $candidate = Join-Path $source $file
        if (Test-Path $candidate) {
            Copy-Item $candidate (Join-Path $target $file) -Force
        }
    }
    $size = [math]::Round(((Get-ChildItem $target | Measure-Object Length -Sum).Sum / 1MB), 1)
    Write-Host "[build] model copied to $target ($size MB)" -ForegroundColor Cyan
}

if ($TinyAsrDir) {
    $source = (Resolve-Path $TinyAsrDir).Path
    foreach ($file in @("tinyasr.dll", "en-fa.tzf", "silero_vad.onnx")) {
        if (-not (Test-Path (Join-Path $source $file))) {
            throw "tinyasr directory is missing ${file}: $source"
        }
    }
    $target = Join-Path $AppDir "models\tinyasr"
    New-Item -ItemType Directory -Force -Path $target | Out-Null
    foreach ($file in @("tinyasr.dll", "en-fa.tzf", "silero_vad.onnx")) {
        Copy-Item (Join-Path $source $file) (Join-Path $target $file) -Force
    }
    Write-Host "[build] tinyasr copied to $target (GPL-3.0, see THIRD_PARTY_NOTICES.md)" -ForegroundColor Yellow
}

$total = [math]::Round(((Get-ChildItem $AppDir -Recurse -File | Measure-Object Length -Sum).Sum / 1MB), 1)
Write-Host "[build] app ready: $AppDir ($total MB)" -ForegroundColor Green

if ($Installer) {
    $Iscc = Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"
    if (-not (Test-Path $Iscc)) {
        $Iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
    }
    if (-not (Test-Path $Iscc)) {
        throw "Inno Setup 6 not found (ISCC.exe). Install it or drop -Installer."
    }

    Write-Host "[build] compiling the installer..." -ForegroundColor Cyan
    & $Iscc "/DAppVersion=$Version" (Join-Path $PSScriptRoot "typi3t.iss")
    if ($LASTEXITCODE -ne 0) { throw "ISCC failed with exit code $LASTEXITCODE" }
    Write-Host "[build] installer ready: $(Join-Path $Dist 'installer')" -ForegroundColor Green
}
