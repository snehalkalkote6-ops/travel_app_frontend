# Copy the ML person's approved 06_serving_bundle into models_cache/ and show registry.json
# (Backend Guide 10.4 step 1 and 10.5; Document 1 section 7).
#
# Usage (or through the task runner: .\tasks.ps1 sync-models <source>):
#   .\scripts\sync_models.ps1 "G:\My Drive\TravelAI\06_serving_bundle"   Drive for desktop folder
#   .\scripts\sync_models.ps1 gdrive:TravelAI/06_serving_bundle          an rclone remote
#   .\scripts\sync_models.ps1                                            only show what is there
#
# What it does:
#   1. rclone remote: copies the bundle into a temporary folder first (needs rclone in PATH).
#   2. Checks the bundle: registry.json must exist; every model folder should hold metadata.json,
#      metrics.json, feature_list.json, input_schema.json and output_schema.json.
#   3. Moves the current models_cache content to models_cache\.previous (one step of rollback;
#      README.md stays), then copies the bundle in.
#   4. Flushes the cached crowd and safety answers in Redis (crowd:*, safety:*), so no answer of
#      the replaced version is served: scripts/flush_model_cache.py, inside the api container when
#      it runs, else with the local python and REDIS_URL from .env (B7). A failed flush is only
#      a warning: the cache already refuses entries whose version differs from registry.json.
#   5. Prints registry.json (current / previous per model) and runs scripts/check_features.py --all.
# Model files never go in Git (models_cache/ is git-ignored). After a sync, restart the ML
# server (docker compose --profile ml restart ml-serving) so it loads the new files.
# Undo the last sync: .\scripts\sync_models.ps1 models_cache\.previous

$ErrorActionPreference = "Stop"
$Source = if ($args.Count -gt 0) { [string]$args[0] } else { "" }

$Root = Split-Path -Parent $PSScriptRoot
$Cache = Join-Path $Root "models_cache"
$Previous = Join-Path $Cache ".previous"
$Required = @("metadata.json", "metrics.json", "feature_list.json", "input_schema.json", "output_schema.json")
$Models = @("crowd", "delay", "eta", "safety", "lastmile", "fare", "rank")
$Keep = @("README.md", ".previous")

function Show-Registry([string]$Folder) {
    $registry = Join-Path $Folder "registry.json"
    if (-not (Test-Path $registry)) {
        Write-Host "No registry.json in $Folder" -ForegroundColor Yellow
        return
    }
    $data = Get-Content $registry -Raw -Encoding utf8 | ConvertFrom-Json
    Write-Host ""
    Write-Host "registry.json ($registry)" -ForegroundColor Cyan
    $rows = foreach ($p in $data.PSObject.Properties) {
        $modelDir = Join-Path $Folder $p.Name
        [pscustomobject]@{
            model    = $p.Name
            current  = $p.Value.current
            previous = $p.Value.previous
            folder   = if (Test-Path $modelDir) { "yes" } else { "-" }
        }
    }
    $rows | Format-Table -AutoSize | Out-String | Write-Host
}

function Clear-ModelCache {
    # crowd:* and safety:* hold answers of the version just replaced (switch or rollback)
    Write-Host ">> flushing cached crowd and safety answers (crowd:*, safety:*)" -ForegroundColor Cyan
    $ErrorActionPreference = "Continue"
    $flushed = $false
    if (Get-Command docker -ErrorAction SilentlyContinue) {
        Push-Location $Root
        $running = docker compose ps --status running --quiet api 2>$null
        if ($LASTEXITCODE -eq 0 -and $running) {
            docker compose exec -T api python scripts/flush_model_cache.py
            $flushed = $LASTEXITCODE -eq 0
        }
        Pop-Location
    }
    if (-not $flushed) {
        $py = Join-Path $Root ".venv\Scripts\python.exe"
        if (-not (Test-Path $py)) { $py = "python" }
        & $py (Join-Path $Root "scriptslush_model_cache.py")
        $flushed = $LASTEXITCODE -eq 0
    }
    $ErrorActionPreference = "Stop"
    if (-not $flushed) {
        Write-Host "WARNING: the model cache was not flushed (Redis not reachable). Run .	asks.ps1 flush-model-cache once Redis is up." -ForegroundColor Yellow
    }
}

function Test-Bundle([string]$Folder) {
    if (-not (Test-Path (Join-Path $Folder "registry.json"))) {
        throw "$Folder has no registry.json: is this the 06_serving_bundle folder?"
    }
    foreach ($model in $Models) {
        $dir = Join-Path $Folder $model
        if (-not (Test-Path $dir)) { continue }
        # the files may sit in the model folder or in one version folder below it
        $files = Get-ChildItem -Path $dir -Recurse -File | ForEach-Object { $_.Name }
        $missing = @($Required | Where-Object { $files -notcontains $_ })
        if ($missing.Count -gt 0) {
            Write-Host "WARNING ${model}: missing $($missing -join ', ') (Document 1 section 4 rule 2)" -ForegroundColor Yellow
        }
        else {
            Write-Host "${model}: all files present" -ForegroundColor Green
        }
    }
}

if ($Source -eq "") {
    Show-Registry $Cache
    exit 0
}

$staging = $null
if ($Source -match '^[A-Za-z0-9_-]{2,}:') {
    # an rclone remote such as gdrive:TravelAI/06_serving_bundle (a drive letter is one character)
    if (-not (Get-Command rclone -ErrorAction SilentlyContinue)) {
        throw "rclone is not installed or not in PATH (https://rclone.org/install/)"
    }
    $staging = Join-Path ([System.IO.Path]::GetTempPath()) ("serving_bundle_" + [guid]::NewGuid().ToString("N"))
    Write-Host ">> rclone copy $Source -> $staging" -ForegroundColor Cyan
    & rclone copy $Source $staging
    if ($LASTEXITCODE -ne 0) { throw "rclone copy failed (exit $LASTEXITCODE)" }
    $Source = $staging
}
elseif (-not (Test-Path $Source -PathType Container)) {
    throw "Not a folder: $Source"
}
$Source = (Resolve-Path $Source).Path

try {
    $restoring = $Source -eq (Resolve-Path $Previous -ErrorAction SilentlyContinue).Path
    if (-not $restoring) {
        Write-Host ">> checking $Source" -ForegroundColor Cyan
        Test-Bundle $Source
    }
    # (a rollback may restore "no models at all": the state before the first sync)

    New-Item -ItemType Directory -Force $Cache | Out-Null
    if ($restoring) {
        # rolling back: swap through a temporary folder so the current copy becomes .previous
        $swap = Join-Path ([System.IO.Path]::GetTempPath()) ("models_swap_" + [guid]::NewGuid().ToString("N"))
        Move-Item $Previous $swap
        $Source = $swap
    }
    Write-Host ">> keeping the current models_cache as models_cache\.previous" -ForegroundColor Cyan
    if (Test-Path $Previous) { Remove-Item -Recurse -Force $Previous -Confirm:$false }
    New-Item -ItemType Directory -Force $Previous | Out-Null
    Get-ChildItem -Path $Cache -Force | Where-Object { $Keep -notcontains $_.Name } |
        ForEach-Object { Move-Item $_.FullName (Join-Path $Previous $_.Name) }

    Write-Host ">> copying $Source -> $Cache" -ForegroundColor Cyan
    Get-ChildItem -Path $Source -Force | Where-Object { $Keep -notcontains $_.Name } |
        ForEach-Object { Copy-Item $_.FullName (Join-Path $Cache $_.Name) -Recurse -Force }
    if ($restoring) { Remove-Item -Recurse -Force $Source -Confirm:$false }
}
finally {
    if ($staging -and (Test-Path $staging)) { Remove-Item -Recurse -Force $staging -Confirm:$false }
}

Clear-ModelCache
Show-Registry $Cache

if (-not (Test-Path (Join-Path $Cache "registry.json"))) {
    Write-Host "models_cache holds no models now: every model runs on its stub (USE_STUB_<MODEL>)." -ForegroundColor Yellow
    exit 0
}
$py = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }
Write-Host ">> scripts/check_features.py --all (open item M2)" -ForegroundColor Cyan
# informational: Windows PowerShell must not turn python's stderr into a terminating error
$ErrorActionPreference = "Continue"
& $py (Join-Path $Root "scripts\check_features.py") --all --root $Cache
if ($LASTEXITCODE -ne 0) {
    Write-Host "check_features found features or schemas to agree on (see above); the copy itself is done." -ForegroundColor Yellow
}
Write-Host ""
Write-Host "Next: docker compose --profile ml restart ml-serving, then compare each model:" -ForegroundColor Cyan
Write-Host "  python scripts/compare_models.py <model> <test_cases.json>   (docs/ML_HANDOVER.md)"
Write-Host "Answers the old server still gives before the restart carry the old version: never served from the cache."

exit 0
