# Download the optional tinyasr backend (Persian + English, ~38 MB).
#
#   .\scripts\get-tinyasr.ps1                       # into .\models\tinyasr
#   .\scripts\get-tinyasr.ps1 -Target C:\some\dir
#   .\scripts\get-tinyasr.ps1 -Force                # re-download
#
# tinyasr and its model files are GPL-3.0 (https://github.com/dkaraush/tinyasr).
# They are not part of the typi3t installer by default; this script only fetches
# them for local evaluation. Delete the directory to remove them again.

[CmdletBinding()]
param(
    [string]$Target,
    [switch]$Force
)

$ErrorActionPreference = "Stop"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
if (-not $Target) {
    $Target = Join-Path $Root "models\tinyasr"
}

# The Windows build and the matching model that ship with Seda.
$Base = "https://raw.githubusercontent.com/akitoohashi29-blip/seda/main"
$Files = @(
    @{ Remote = "tinyasr.dll";           Local = "tinyasr.dll";     Size = 2172225 },
    @{ Remote = "models/en-fa.tzf";      Local = "en-fa.tzf";       Size = 34619127 },
    @{ Remote = "models/silero_vad.onnx"; Local = "silero_vad.onnx"; Size = 2327524 }
)

New-Item -ItemType Directory -Force -Path $Target | Out-Null

foreach ($file in $Files) {
    $path = Join-Path $Target $file.Local
    if ((Test-Path $path) -and -not $Force) {
        $size = (Get-Item $path).Length
        if ($size -eq $file.Size) {
            Write-Host "[tinyasr] $($file.Local) already present ($size bytes)" -ForegroundColor DarkGray
            continue
        }
        Write-Host "[tinyasr] $($file.Local) has the wrong size ($size), re-downloading" -ForegroundColor Yellow
    }
    Write-Host "[tinyasr] downloading $($file.Remote)..." -ForegroundColor Cyan
    Invoke-WebRequest -Uri "$Base/$($file.Remote)" -OutFile $path
    $size = (Get-Item $path).Length
    if ($size -ne $file.Size) {
        throw "unexpected size for $($file.Local): $size (expected $($file.Size))"
    }
}

$total = [math]::Round(((Get-ChildItem $Target -File | Measure-Object Length -Sum).Sum / 1MB), 1)
Write-Host "[tinyasr] ready: $Target ($total MB)" -ForegroundColor Green
Write-Host "[tinyasr] license: GPL-3.0 - use it for evaluation, not for a closed-source release."
Write-Host ""
Write-Host "Enable it with:"
Write-Host "  .venv\Scripts\python.exe -m typi3t_client config --backend tinyasr"
Write-Host "  .venv\Scripts\python.exe -m typi3t_client config --backend shenava   # back to the default"
