# PowerShell task runner (Windows equivalent of the Makefile).
# Usage: .\tasks.ps1 <task> [extra arguments]
#
# Local Windows tasks (the venv's python.exe):
#   run, worker, jobs, test, test-live, lint, check, schemas, seed, demo, install, migrate,
#   makemigration "message"
#   test       offline tests only (pyproject.toml excludes the `live` marker)
#   test-live  ONLY the live tests, which call the real Gemini / gTTS (needs LLM_API_KEY in .env)
#
# ML hand-over tasks (docs/ML_HANDOVER.md):
#   sync-models <bundle>    copy an approved 06_serving_bundle (folder or rclone remote) into
#                           models_cache/, show registry.json, run check_features (no argument:
#                           only show registry.json)
#   check-features <model>  can the backend build every feature in feature_list.json? (--all)
#   compare <model> <cases> stub vs real endpoint on the ML person's test cases (metrics,
#                           latency of a batch of 30, timeout fallback)
#   export-feedback         crowd_feedback / route_choices CSVs for yesterday (--days N, --date)
#   push-feedback           rclone copy of exports/feedback to the ML person's Drive
#   flush-model-cache       delete the cached crowd:* / safety:* answers in Redis (sync-models
#                           does it on every switch and rollback; inside the api container when
#                           it runs, else locally with REDIS_URL from .env)
#
# Docker tasks (everything runs in Linux containers, so Smart App Control is not involved):
#   up         build and start api, worker, postgres, redis, otp; waits until all are healthy
#              (.\tasks.ps1 up --profile ml   also starts the ML placeholder on port 9000)
#   down       stop and remove the containers (the database volume is kept)
#   logs       follow the logs (.\tasks.ps1 logs api   for one service)
#   dtest      pytest inside the api container, with a coverage report
#              (.\tasks.ps1 dtest tests/unit -x   passes arguments to pytest)
#   dlint      ruff check, ruff format --check, mypy, contracts check inside the api container
#   dmigrate   alembic upgrade head inside the api container (also runs on every api start)
#   dseed      scripts/seed_db.py inside the api container (demo user, gazetteer, GTFS, headways)
#   ddemo      scripts/run_demo.py inside the api container, against the running api
#
# Smart App Control blocks the .exe launchers inside .venv (pip.exe, pytest.exe, uvicorn.exe ...),
# so every local tool is run as a module through the venv's python.exe: python -m <tool>.

# A plain (not "advanced") script on purpose: no [Parameter()] attributes, so everything after the
# task name reaches $args unchanged, including flags such as -p, -v or -x that an advanced script
# would take as its own common parameters (-PipelineVariable, -Verbose ...).
param(
    [ValidateSet("run", "worker", "jobs", "test", "test-live", "lint", "check", "schemas", "seed", "demo",
        "install", "migrate", "makemigration",
        "sync-models", "check-features", "compare", "export-feedback", "push-feedback", "flush-model-cache",
        "up", "down", "logs", "dtest", "dlint", "dmigrate", "dseed", "ddemo")]
    [string]$Task = "check"
)
$Rest = @($args)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

function Invoke-Step([string]$Label, [string[]]$Arguments) {
    Write-Host ">> $Label" -ForegroundColor Cyan
    & $py @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Label failed (exit $LASTEXITCODE)" }
}

function Invoke-Compose([string]$Label, [string[]]$Arguments) {
    Write-Host ">> $Label" -ForegroundColor Cyan
    & docker compose @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Label failed (exit $LASTEXITCODE)" }
}

# a command inside the running api container (start it first with .\tasks.ps1 up)
function Invoke-InApi([string]$Label, [string[]]$Arguments) {
    Invoke-Compose $Label (@("exec", "api") + $Arguments)
}

switch ($Task) {
    "install" { Invoke-Step "pip install" @("-m", "pip", "install", "-r", "requirements.txt") }
    "run"     { Invoke-Step "uvicorn" @("-m", "uvicorn", "app.main:app", "--reload", "--port", "8000") }
    "worker"  { Invoke-Step "arq worker" @("-m", "app.worker") }
    "jobs"    { Invoke-Step "retention jobs once" @("-m", "app.worker", "--once") }
    "test"    { Invoke-Step "pytest" (@("-m", "pytest", "-q") + $Rest) }
    "test-live" { Invoke-Step "pytest live (real Gemini / gTTS)" (@("-m", "pytest", "-m", "live", "-rs") + $Rest) }
    "lint" {
        Invoke-Step "ruff check" @("-m", "ruff", "check", ".")
        Invoke-Step "ruff format --check" @("-m", "ruff", "format", "--check", ".")
        Invoke-Step "mypy" @("-m", "mypy", "app", "scripts", "tests", "deploy")
    }
    "check" {
        Invoke-Step "ruff check" @("-m", "ruff", "check", ".")
        Invoke-Step "ruff format --check" @("-m", "ruff", "format", "--check", ".")
        Invoke-Step "mypy" @("-m", "mypy", "app", "scripts", "tests", "deploy")
        Invoke-Step "contracts up to date" @("scripts/export_schemas.py", "--check")
        Invoke-Step "pytest" @("-m", "pytest", "-q")
    }
    "schemas" { Invoke-Step "export contracts" @("scripts/export_schemas.py") }
    "migrate" { Invoke-Step "alembic upgrade head" @("-m", "alembic", "upgrade", "head") }
    "makemigration" {
        $msg = if ($Rest.Count -gt 0) { $Rest[0] } else { "auto" }
        Invoke-Step "alembic revision" @("-m", "alembic", "revision", "--autogenerate", "-m", $msg)
    }
    "seed"    { Invoke-Step "seed_db" @("scripts/seed_db.py") }
    "demo"    { Invoke-Step "run_demo" @("scripts/run_demo.py") }

    # ---------------------------------------------------------------- ML hand-over
    "sync-models" {
        Write-Host ">> sync_models" -ForegroundColor Cyan
        & (Join-Path $PSScriptRoot "scripts\sync_models.ps1") @Rest
    }
    "check-features"  { Invoke-Step "check_features" (@("scripts/check_features.py") + $Rest) }
    "compare"         { Invoke-Step "compare_models" (@("scripts/compare_models.py") + $Rest) }
    "export-feedback" { Invoke-Step "export_feedback" (@("scripts/export_feedback.py") + $Rest) }
    "flush-model-cache" {
        $running = $null
        try { $running = docker compose ps --status running --quiet api 2>$null } catch { }
        if ($running) { Invoke-InApi "flush_model_cache" (@("python", "scripts/flush_model_cache.py") + $Rest) }
        else { Invoke-Step "flush_model_cache" (@("scripts/flush_model_cache.py") + $Rest) }
    }
    "push-feedback" {
        # FEEDBACK_REMOTE: rclone remote + Drive folder (default gdrive:TravelAI/01_data/raw)
        $remote = if ($env:FEEDBACK_REMOTE) { $env:FEEDBACK_REMOTE } else { "gdrive:TravelAI/01_data/raw" }
        $src = Join-Path $PSScriptRoot "exports/feedback"
        foreach ($pair in @(@("crowd_feedback_*.csv", "crowd_feedback"), @("route_choices_*.csv", "app_usage"))) {
            Write-Host ">> rclone copy $($pair[0]) -> $remote/$($pair[1])" -ForegroundColor Cyan
            & rclone copy $src "$remote/$($pair[1])" --include $pair[0] --ignore-existing
            if ($LASTEXITCODE -ne 0) { throw "rclone copy failed (exit $LASTEXITCODE)" }
        }
    }

    # ---------------------------------------------------------------- Docker
    "up" {
        # $Rest may hold compose options that go before `up`, e.g. --profile ml
        Invoke-Compose "docker compose up (build, wait for health checks)" ($Rest + @("up", "-d", "--build", "--wait", "--wait-timeout", "300"))
        & docker compose ps
    }
    "down"    { Invoke-Compose "docker compose down" (@("--profile", "ml", "down") + $Rest) }
    "logs"    { Invoke-Compose "docker compose logs" (@("logs", "-f", "--tail", "200") + $Rest) }
    "dtest" {
        Invoke-InApi "pytest in the api container" (@("python", "-m", "pytest", "-q",
                "--cov=app", "--cov=scripts", "--cov-report=term:skip-covered") + $Rest)
    }
    "dlint" {
        Invoke-InApi "ruff check" @("python", "-m", "ruff", "check", ".")
        Invoke-InApi "ruff format --check" @("python", "-m", "ruff", "format", "--check", ".")
        Invoke-InApi "mypy" @("python", "-m", "mypy", "app", "scripts", "tests", "deploy")
        Invoke-InApi "contracts up to date" @("python", "scripts/export_schemas.py", "--check")
    }
    "dmigrate" { Invoke-InApi "alembic upgrade head" @("python", "-m", "alembic", "upgrade", "head") }
    "dseed"    { Invoke-InApi "seed_db" @("python", "scripts/seed_db.py") }
    "ddemo"    { Invoke-InApi "run_demo" (@("python", "scripts/run_demo.py") + $Rest) }
}
Write-Host "OK: $Task" -ForegroundColor Green
