# Exercise the build script offline. These local functions replace network,
# delay and staging only inside this PowerShell process.
$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Prepare = Join-Path $Root 'scripts\windows\prepare_ocr.ps1'
$Lock = Get-Content -Raw -LiteralPath (Join-Path $Root 'config\windows-ocr.json') | ConvertFrom-Json
$Targets = @(
    "https://github.com/tesseract-ocr/tesseract/releases/download/$($Lock.release)/$($Lock.installer)"
    "https://github.com/tesseract-ocr/tesseract/releases/download/$($Lock.release)/$($Lock.inventory)"
    "https://github.com/tesseract-ocr/tessdata_fast/raw/$($Lock.model_revision)/eng.traineddata"
)

function Invoke-WebRequest {
    param([switch]$UseBasicParsing, [string]$Uri, [string]$OutFile)
    if ($Uri -notin $Targets -or (Split-Path -Parent $OutFile) -ne $Sandbox) {
        throw 'Unexpected download target'
    }
    $Probe.Calls += $Uri
    if ($Uri -eq $Probe.Target -and $Probe.Failures -gt 0) {
        $Probe.Failures--
        $failure = [System.InvalidOperationException]::new('Synthetic download failure')
        $failure | Add-Member -NotePropertyName Response -NotePropertyValue @{ StatusCode = $Probe.Status }
        throw $failure
    }
}

function Start-Sleep {
    param([int]$Seconds)
    $Probe.Delays += $Seconds
}

function Invoke-FixtureStage {
    if ($args[0] -ne (Join-Path $Root 'scripts\stage_windows_ocr.py') -or $args[2] -ne $Sandbox) {
        throw 'Unexpected staging command'
    }
    $Probe.Stages++
    $global:LASTEXITCODE = $Probe.StageExit
}

function Test-OcrFetch {
    param(
        [int]$Target = 2, [int]$Status = 503, [int]$Failures = 0,
        [int]$Attempts = 1, [int]$StageExit = 0, [switch]$Offline
    )
    $Probe = @{
        Calls = @()
        Delays = @()
        Target = $Targets[$Target]
        Failures = $Failures
        Status = $Status
        StageExit = $StageExit
        Stages = 0
    }
    $downloadFailed = $Failures -ge $Attempts
    $expected = @()
    if (-not $Offline) {
        for ($i = 0; $i -lt $Targets.Count; $i++) {
            $expected += $Targets[$i]
            if ($i -eq $Target) {
                $expected += @($Targets[$i]) * ($Attempts - 1)
                if ($downloadFailed) { break }
            }
        }
    }
    $message = ''
    try {
        & $Prepare -Fetch:(-not $Offline) -Inputs $Sandbox -Python Invoke-FixtureStage
    } catch {
        $message = $_.Exception.Message
    }
    if ($downloadFailed) {
        if ($message -ne 'Synthetic download failure' -or $Probe.Stages -ne 0) { throw 'Download error lost' }
    } elseif ($StageExit) {
        if ($message -notlike 'OCR staging failed*' -or $Probe.Stages -ne 1) { throw 'Stage error lost' }
    } elseif ($message -or $Probe.Stages -ne 1) { throw "Staging did not succeed. $message" }
    if (($Probe.Calls -join ',') -ne ($expected -join ',')) { throw 'Wrong URL sequence or attempt count' }
    $delays = @('', '2', '2,4')
    if (($Probe.Delays -join ',') -ne $delays[$Attempts - 1]) { throw 'Wrong delay sequence' }
}

$Sandbox = [System.IO.Directory]::CreateDirectory(
    (Join-Path ([System.IO.Path]::GetTempPath()) ('dle-ocr-' + [guid]::NewGuid()))
).FullName
try {
    Test-OcrFetch -Offline
    Test-OcrFetch -Failures 2 -Attempts 3
    Test-OcrFetch -Target 0 -Status 502 -Failures 1 -Attempts 2
    Test-OcrFetch -Target 1 -Status 500 -Failures 1 -Attempts 2
    Test-OcrFetch -Status 504 -Failures 3 -Attempts 3
    Test-OcrFetch -Status 404 -Failures 1
    Test-OcrFetch -Status 403 -Failures 1
    Test-OcrFetch -StageExit 1
    Test-OcrFetch
    Write-Output 'All nine offline OCR build checks passed.'
} finally {
    [System.IO.Directory]::Delete($Sandbox, $false)
}
