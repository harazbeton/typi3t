# Download the optional speaker-diarization models (~34 MB).
#
#   .\scripts\get-diarization-models.ps1                  # into .\models\diarization
#   .\scripts\get-diarization-models.ps1 -Target C:\dir
#   .\scripts\get-diarization-models.ps1 -Force
#
# Needed only for `typi3t transcribe recording.wav --diarize`, which labels
# who spoke when (classroom / meeting recordings). Normal dictation does not
# use these files.
#
# Models come from the sherpa-onnx project (Apache-2.0); they are fetched at
# runtime and are not part of the installer.

[CmdletBinding()]
param(
    [string]$Target,
    [switch]$Force
)

$ErrorActionPreference = "Stop"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
if (-not $Target) {
    $Target = Join-Path $Root "models\diarization"
}

$SegmentationUrl = "https://huggingface.co/csukuangfj/sherpa-onnx-pyannote-segmentation-3-0/resolve/main/model.onnx"
$SegmentationSize = 5992913
$EmbeddingUrl = "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"
$EmbeddingSize = 28281165

New-Item -ItemType Directory -Force -Path $Target | Out-Null
$segmentation = Join-Path $Target "segmentation.onnx"
$embedding = Join-Path $Target "embedding.onnx"

function Test-Size($path, $expected) {
    return (Test-Path $path) -and ((Get-Item $path).Length -eq $expected)
}

if (-not $Force -and (Test-Size $segmentation $SegmentationSize) -and (Test-Size $embedding $EmbeddingSize)) {
    Write-Host "[diarize] models already present in $Target" -ForegroundColor DarkGray
    Write-Host "[diarize] ready: $Target" -ForegroundColor Green
    exit 0
}

if (-not (Test-Size $segmentation $SegmentationSize) -or $Force) {
    Write-Host "[diarize] downloading the pyannote segmentation model..." -ForegroundColor Cyan
    Invoke-WebRequest -Uri $SegmentationUrl -OutFile $segmentation
    if ((Get-Item $segmentation).Length -ne $SegmentationSize) {
        Remove-Item $segmentation -Force -ErrorAction SilentlyContinue
        throw "unexpected size for segmentation.onnx"
    }
} else {
    Write-Host "[diarize] segmentation.onnx already present" -ForegroundColor DarkGray
}

if (-not (Test-Size $embedding $EmbeddingSize) -or $Force) {
    Write-Host "[diarize] downloading the CAM++ voice-print model..." -ForegroundColor Cyan
    Invoke-WebRequest -Uri $EmbeddingUrl -OutFile $embedding
    if ((Get-Item $embedding).Length -ne $EmbeddingSize) {
        Remove-Item $embedding -Force -ErrorAction SilentlyContinue
        throw "unexpected size for embedding.onnx"
    }
} else {
    Write-Host "[diarize] embedding.onnx already present" -ForegroundColor DarkGray
}

$total = [math]::Round(((Get-ChildItem $Target -File | Measure-Object Length -Sum).Sum / 1MB), 1)
Write-Host "[diarize] ready: $Target ($total MB)" -ForegroundColor Green
Write-Host ""
Write-Host "Try it with:"
Write-Host "  typi3t transcribe recording.wav --diarize"
Write-Host "  typi3t transcribe recording.wav --diarize --speaker most"
Write-Host "  typi3t transcribe recording.wav --diarize --speaker-ref teacher.wav"
