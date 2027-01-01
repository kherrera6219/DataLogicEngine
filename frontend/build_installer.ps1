# build_installer.ps1
# This script handles the NSIS installer build for DataLogicEngine.
# It requires elevation to extract winCodeSign components properly on Windows.

$ErrorActionPreference = "Stop"

# Check for administrative privileges
if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host "Re-launching as Administrator..." -ForegroundColor Cyan
    Start-Process powershell -Verb RunAs -ArgumentList "-ExecutionPolicy Bypass -File `"$PSCommandPath`""
    exit 0
}

try {
    Write-Host "--- DataLogicEngine Production Build Orchestrator ---" -ForegroundColor Green
    $FrontendDir = $PSScriptRoot
    $RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
    Write-Host "Frontend Directory: $FrontendDir"
    Write-Host "Repository Root: $RepoRoot"

    Set-Location $FrontendDir

    # 1. Environment Preparation (signing mode + deterministic build flags, UP-6.3 / UP-7.5)
    if (-not $env:SOURCE_DATE_EPOCH) {
        $gitEpoch = (& git -C $RepoRoot log -1 --format=%ct 2>$null | Out-String).Trim()
        if ($LASTEXITCODE -eq 0 -and $gitEpoch -match '^\d+$') {
            $env:SOURCE_DATE_EPOCH = $gitEpoch
        }
        else {
            Write-Host "Warning: unable to derive SOURCE_DATE_EPOCH from git; continuing without it." -ForegroundColor Yellow
        }
    }
    $env:PYTHONHASHSEED = "0"
    $env:PYTHONUTF8 = "1"
    $env:TZ = "UTC"
    $env:NEXT_TELEMETRY_DISABLED = "1"
    Write-Host "Deterministic flags: SOURCE_DATE_EPOCH=$($env:SOURCE_DATE_EPOCH) PYTHONHASHSEED=0 PYTHONUTF8=1 TZ=UTC NEXT_TELEMETRY_DISABLED=1" -ForegroundColor DarkGray

    $hasCodeSigningMaterial = [bool]($env:CSC_LINK) -or [bool]($env:WIN_CSC_LINK)
    if ($hasCodeSigningMaterial) {
        Write-Host "Code signing material detected. Enabling signed build mode..." -ForegroundColor Yellow
        Remove-Item Env:CSC_SKIP -ErrorAction SilentlyContinue
    }
    else {
        Write-Host "No code signing material detected. Building unsigned installer..." -ForegroundColor Yellow
        $env:CSC_SKIP = "true"
    }

    # 2. Rebuild the Python backend (PyInstaller) so the packaged app always
    #    ships the current backend code. Fail fast if no project venv exists.
    Write-Host "Rebuilding Python backend (PyInstaller)..." -ForegroundColor Cyan
    $BackendPy = $null
    foreach ($cand in @(
        (Join-Path $RepoRoot ".venv311\Scripts\python.exe"),
        (Join-Path $RepoRoot ".venv\Scripts\python.exe")
    )) {
        if (Test-Path -LiteralPath $cand) {
            $BackendPy = $cand
            break
        }
    }
    if (-not $BackendPy) {
        throw "No project virtual environment Python found under $RepoRoot (.venv311 or .venv)."
    }

    Push-Location $RepoRoot
    try {
        & $BackendPy (Join-Path $RepoRoot "scripts\build_backend.py")
        if ($LASTEXITCODE -ne 0) {
            throw "Backend build failed (exit $LASTEXITCODE)"
        }
        $BackendExe = Join-Path $RepoRoot "dist\DataLogic_Backend\DataLogic_Backend.exe"
        if (-not (Test-Path -LiteralPath $BackendExe)) {
            throw "Backend executable not produced at $BackendExe"
        }
        Write-Host "Backend rebuilt successfully." -ForegroundColor Green
    }
    finally {
        Pop-Location
    }

    # 3. Re-trigger Next.js Build (Ensure up to date)
    # IMPORTANT: BUILD_MODE=electron must be set so next.config.ts switches to
    # output:'export' and writes to out/ (the directory electron-builder bundles).
    Write-Host "Running Next.js production build (electron export mode)..." -ForegroundColor Cyan
    $env:BUILD_MODE = "electron"
    try {
        npm run build
        if ($LASTEXITCODE -ne 0) {
            throw "Next.js build failed (exit $LASTEXITCODE)"
        }
    }
    finally {
        $env:BUILD_MODE = ""
    }

    # 4. Compiling Electron Main Process
    Write-Host "Compiling Electron source..." -ForegroundColor Cyan
    npm run electron:build
    if ($LASTEXITCODE -ne 0) {
        throw "Electron TypeScript build failed (exit $LASTEXITCODE)"
    }

    # 4b. Re-apply electron-builder npm-collector patch (Windows + NVM)
    Write-Host "Applying electron-builder npm-collector patch..." -ForegroundColor Cyan
    npm run fix:eb
    if ($LASTEXITCODE -ne 0) {
        throw "electron-builder patch script failed (exit $LASTEXITCODE)"
    }

    # 5. Packaging with electron-builder (capture exit code from native command before Tee-Object)
    Write-Host "Running electron-builder for NSIS distribution..." -ForegroundColor Green
    $BuildLog = Join-Path $FrontendDir "nsis_build.log"
    npx electron-builder --win --config electron-builder.yml -c.compression=normal --publish never 2>&1 | Tee-Object -FilePath $BuildLog
    $BuilderExitCode = $LASTEXITCODE
    if ($BuilderExitCode -ne 0) {
        throw "electron-builder failed (exit $BuilderExitCode); see $BuildLog"
    }

    # 6. Copy installer to repository root for easier manual discovery
    $CopyScript = Join-Path $FrontendDir "scripts\copy-installer-to-root.ps1"
    if (Test-Path -LiteralPath $CopyScript) {
        & powershell -NoProfile -ExecutionPolicy Bypass -File $CopyScript
        if ($LASTEXITCODE -ne 0) {
            throw "copy-installer-to-root.ps1 failed (exit $LASTEXITCODE)"
        }
    }
    else {
        Write-Host "Warning: copy-installer-to-root script not found at $CopyScript" -ForegroundColor Yellow
    }

    Write-Host "`nBuild process finished. Installer is available in repo root and frontend/dist." -ForegroundColor Green
    exit 0
}
catch {
    Write-Host "`nFATAL ERROR: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Details: $($_.ScriptStackTrace)" -ForegroundColor Gray
    exit 1
}
