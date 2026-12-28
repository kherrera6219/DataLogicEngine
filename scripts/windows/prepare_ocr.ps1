Param(
    [string]$Python = "python",
    [string]$SevenZip = "$env:ProgramFiles\7-Zip\7z.exe",
    [string]$Inputs,
    [switch]$Fetch
)

# Build host only. An offline builder can pass the three locked inputs instead.
$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Lock = Get-Content -Raw -LiteralPath (Join-Path $Root 'config\windows-ocr.json') | ConvertFrom-Json
if (-not $Inputs) { $Inputs = Join-Path $Root '.build-tools\ocr-inputs' }
if ($Fetch) {
    New-Item -ItemType Directory -Force -Path $Inputs | Out-Null
    foreach ($File in @($Lock.installer, $Lock.inventory)) {
        $Url = "https://github.com/tesseract-ocr/tesseract/releases/download/$($Lock.release)/$File"
        Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile (Join-Path $Inputs $File)
    }
    $ModelUrl = "https://github.com/tesseract-ocr/tessdata_fast/raw/$($Lock.model_revision)/eng.traineddata"
    Invoke-WebRequest -UseBasicParsing -Uri $ModelUrl -OutFile (Join-Path $Inputs 'eng.traineddata')
}
& $Python (Join-Path $Root 'scripts\stage_windows_ocr.py') --inputs $Inputs --seven-zip $SevenZip
if ($LASTEXITCODE -ne 0) { throw "OCR staging failed with exit code $LASTEXITCODE" }
