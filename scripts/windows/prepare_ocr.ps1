Param(
    [string]$Python = "python",
    [string]$SevenZip = "$env:ProgramFiles\7-Zip\7z.exe",
    [string]$Inputs,
    [switch]$Fetch
)

# Build host only. Native Windows.Media.Ocr requires zero downloads or 7-Zip.
$ErrorActionPreference = 'Stop'

function Save-LockedOcrInput {
    param([string]$Uri, [string]$Path)
    for ($attempt = 1; $attempt -le 3; $attempt++) {
        try {
            Invoke-WebRequest -UseBasicParsing -Uri $Uri -OutFile $Path
            return
        } catch {
            $response = $_.Exception.Response
            if ($attempt -eq 3 -or -not $response -or [int]$response.StatusCode -notin @(500, 502, 503, 504)) {
                throw
            }
            $delay = 2 * $attempt
            Write-Warning "OCR download returned HTTP $([int]$response.StatusCode). Retrying in $delay seconds."
            Start-Sleep -Seconds $delay
        }
    }
}

$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Lock = Get-Content -Raw -LiteralPath (Join-Path $Root 'config\windows-ocr.json') | ConvertFrom-Json
if ($Lock.engine -eq 'windows_media_ocr') {
    & $Python (Join-Path $Root 'scripts\stage_windows_ocr.py') --verify-native
    if ($LASTEXITCODE -ne 0) { throw "Native Windows OCR verification failed with exit code $LASTEXITCODE" }
    return
}

if (-not $Inputs) { $Inputs = Join-Path $Root '.build-tools\ocr-inputs' }
if ($Fetch) {
    New-Item -ItemType Directory -Force -Path $Inputs | Out-Null
    foreach ($File in @($Lock.installer, $Lock.inventory)) {
        $Url = "https://github.com/tesseract-ocr/tesseract/releases/download/$($Lock.release)/$File"
        Save-LockedOcrInput -Uri $Url -Path (Join-Path $Inputs $File)
    }
    $ModelUrl = "https://github.com/tesseract-ocr/tessdata_fast/raw/$($Lock.model_revision)/eng.traineddata"
    Save-LockedOcrInput -Uri $ModelUrl -Path (Join-Path $Inputs 'eng.traineddata')
}
& $Python (Join-Path $Root 'scripts\stage_windows_ocr.py') --inputs $Inputs --seven-zip $SevenZip
if ($LASTEXITCODE -ne 0) { throw "OCR staging failed with exit code $LASTEXITCODE" }
