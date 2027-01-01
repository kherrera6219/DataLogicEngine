# Exercise the build script offline under native Windows.Media.Ocr (OG-05).
# Zero Invoke-WebRequest calls are permitted when engine=windows_media_ocr.
$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Prepare = Join-Path $Root 'scripts\windows\prepare_ocr.ps1'
$Lock = Get-Content -Raw -LiteralPath (Join-Path $Root 'config\windows-ocr.json') | ConvertFrom-Json

if ($Lock.engine -ne 'windows_media_ocr') {
    throw "Expected config/windows-ocr.json engine=windows_media_ocr, got '$($Lock.engine)'"
}

function Invoke-WebRequest {
    param([switch]$UseBasicParsing, [string]$Uri, [string]$OutFile)
    throw "Unexpected network download under native Windows.Media.Ocr: $Uri"
}

function Invoke-FixtureVerify {
    if ($args[0] -ne (Join-Path $Root 'scripts\stage_windows_ocr.py') -or $args[1] -ne '--verify-native') {
        throw "Unexpected verify command: $($args -join ' ')"
    }
    $Probe.Verifies++
    # Simulate the native command exit in prepare_ocr.ps1 only. The expected
    # failure must not be inherited by the GitHub Actions PowerShell wrapper.
    Set-Variable -Name LASTEXITCODE -Scope 1 -Value $Probe.VerifyExit
}

function Test-NativeOcrPrepare {
    param([switch]$Fetch, [int]$VerifyExit = 0)
    $Probe = @{ Verifies = 0; VerifyExit = $VerifyExit }
    $message = ''
    try {
        & $Prepare -Fetch:$Fetch -Python Invoke-FixtureVerify
    } catch {
        $message = $_.Exception.Message
    }
    if ($VerifyExit -ne 0) {
        if ($message -notlike 'Native Windows OCR verification failed*' -or $Probe.Verifies -ne 1) {
            throw "Native verify error was lost: $message"
        }
    } elseif ($message -or $Probe.Verifies -ne 1) {
        throw "Native verify did not succeed: $message"
    }
}

Test-NativeOcrPrepare
Test-NativeOcrPrepare -Fetch
Test-NativeOcrPrepare -Fetch -VerifyExit 1
Write-Output 'All three offline native Windows.Media.Ocr build checks passed.'
