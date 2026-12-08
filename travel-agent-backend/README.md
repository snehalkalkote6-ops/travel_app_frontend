# AI Multimodal Travel Decision Agent — backend

FastAPI + 9 agents + LangGraph orchestrator for Pune, Mumbai and Nashik (Pune first).
Guides live in `docs/`; `docs/Backend_Guide_AI_Multimodal_Travel_Decision_Agent.md` is the source of truth.

**Integrating the frontend, ML models or real data?** Start with the
[integration guide](docs/INTEGRATION_GUIDE.md): setup, endpoints, auth, team rules and troubleshooting.

The backend runs in two ways:

- **Docker (recommended):** everything runs in Linux containers. Use this on a fresh machine, for
  demos and for teammates. It also avoids Windows Smart App Control, which blocks some compiled
  Python libraries on the backend laptop.
- **Local Windows venv:** for quick edits in the IDE (see [Local Windows setup](#local-windows-setup)).

## Quick start (Docker)

Needs Docker Desktop. Run from the repo root in PowerShell:

```powershell
Copy-Item .env.example .env     # once; then fill in LLM_API_KEY (optional: without it the
                                # app uses its fallbacks)
.\tasks.ps1 up                  # build the image, start everything, wait until all are healthy
.\tasks.ps1 dseed               # load demo data: demo user, Pune gazetteer, demo GTFS, headways
.\tasks.ps1 ddemo               # "Rs 100, college by 9 AM" request against the running API
.\tasks.ps1 dtest               # all offline tests inside the api container, with coverage
```

`up` starts five containers: `api`, `worker`, `postgres` (PostGIS), `redis` and `otp`. Each has a
health check. The api container runs `alembic upgrade head` before it starts serving.

| What | Where |
|------|-------|
| API, interactive docs | http://localhost:8000/docs |
| Health (200 when Postgres and Redis answer) | http://localhost:8000/health |
| Which models are stubs | http://localhost:8000/v1/models/status |
| OpenTripPlanner | http://localhost:8080 |
| ML placeholder (only with the `ml` profile) | http://localhost:9000/health |

**First time only, OTP:** the `otp` container serves `routing/graph.obj`, which is not in Git. Build
it once from the files in `routing/` (see `routing/README.md`), before `.\tasks.ps1 up`:

```powershell
docker compose run --rm --no-deps api python scripts/make_demo_gtfs.py   # demo GTFS, if missing
docker compose run --rm --no-deps otp --build --save                     # ~3 GB RAM, a few minutes
```

### Docker tasks

| Task | PowerShell | Make | Underneath |
|------|------------|------|------------|
| Build and start, wait for health | `.\tasks.ps1 up` | `make up` | `docker compose up -d --build --wait` |
| Stop (database kept) | `.\tasks.ps1 down` | `make down` | `docker compose down` |
| Follow logs | `.\tasks.ps1 logs` / `.\tasks.ps1 logs api` | `make logs` | `docker compose logs -f` |
| Tests + coverage | `.\tasks.ps1 dtest` (extra args go to pytest) | `make dtest` | `docker compose exec api python -m pytest --cov ...` |
| ruff, mypy, contracts | `.\tasks.ps1 dlint` | `make dlint` | in the api container |
| Migrate | `.\tasks.ps1 dmigrate` | `make dmigrate` | `alembic upgrade head` (also runs on every api start) |
| Demo data | `.\tasks.ps1 dseed` | `make dseed` | `scripts/seed_db.py` (safe to re-run) |
| Demo request | `.\tasks.ps1 ddemo` | `make ddemo` | `scripts/run_demo.py` |

Examples: `.\tasks.ps1 dtest tests/unit -x`, `.\tasks.ps1 logs worker`, `.\tasks.ps1 up --profile ml`.
`docker compose down -v` also deletes the database volume (then run `dseed` again).

### How the Docker setup works

- **One image** (`deploy/Dockerfile`, Python 3.11 slim, non-root user `travel`) runs the API, the
  worker, the tests and the ML placeholder. Each service only changes the command.
- **Code reloads without a rebuild.** `docker-compose.override.yml` mounts `app/`, `scripts/`,
  `tests/` and the other source folders into the containers, and the API runs `uvicorn --reload`.
  After editing worker code, run `docker compose restart worker`. Rebuild (`.\tasks.ps1 up`) only
  after `requirements.txt` or `deploy/Dockerfile` changes. For a prod-like run with the code baked
  in and no reload: `docker compose -f docker-compose.yml up -d --build`.
- **Settings and secrets come from `.env`**, which Compose passes to the containers at run time.
  `.env` is never copied into the image (`.dockerignore`). Inside the containers, Compose replaces
  the addresses with the service names (`postgres`, `redis`, `otp`, `ml-serving`), so the same `.env`
  keeps `localhost` for local Windows runs. Any other `localhost` URL in `.env` (for example
  `ASR_URL`) points at the container itself. For a service running on the Windows host, use
  `http://host.docker.internal:<port>`.
- **Data lives in volumes, never in the image:** `routing/` (GTFS, OSM, OTP graph), `models_cache/`
  (model files and registry) and `voice_uploads/` (voice notes and spoken replies). Postgres data is
  in the named volume `pgdata`.
- **requirements.txt works in both places.** asyncpg is pinned to 0.31.0 only on Windows, where Smart
  App Control blocks newer builds; Linux (Docker, CI) gets the latest compatible release.

## Connecting teammates

### Frontend (mobile / web app)

Set the app's `API_BASE_URL` to the machine that runs `.\tasks.ps1 up`:

| App runs on | API_BASE_URL |
|-------------|--------------|
| Web app or iOS simulator on the same PC | `http://localhost:8000` |
| Android emulator on the same PC | `http://10.0.2.2:8000` |
| Phone or another laptop on the same Wi-Fi | `http://<this PC's LAN IP>:8000` (`ipconfig`, IPv4 address); allow port 8000 in Windows Firewall |

- Add the app's origin (for example `http://localhost:5173`) to `CORS_ORIGINS` in `.env`, then run
  `.\tasks.ps1 up`. Native apps do not need CORS.
- Demo login: phone `+91 99999 99999`, OTP `123456` (with `DEMO_MODE=true`, after `.\tasks.ps1 dseed`).
- The API contract is at http://localhost:8000/docs. Fixture responses for a mock server are in
  `tests/fixtures/api/`.

### ML (model serving)

The backend never needs a trained model: every model has a stub, which is also the fallback. To
work against a real server:

```powershell
.\tasks.ps1 up --profile ml        # also starts ml-serving on port 9000
```

- `ml-serving` is a **placeholder**: `deploy/ml_placeholder.py` serves the backend's stubs at
  `POST /predict/<model>`, in exactly the format of `contracts/models` (`{"items": [...]}` in and
  out, `model_version` on every output). Replace the service's `build`/`image`/`command` in
  `docker-compose.yml` with the real server. It must use the same port (9000), the same routes and
  `GET /health`. Model files go in `models_cache/`, which is mounted read-only. They are never
  baked into the image.
- The API finds the server through `MODEL_BASE_URL`. Inside Docker this is `http://ml-serving:9000`.
  To use a server elsewhere, set `DOCKER_MODEL_BASE_URL` in `.env`, for example
  `http://host.docker.internal:9000` for one running on the Windows host. For a local Windows API run,
  `MODEL_BASE_URL=http://127.0.0.1:9000` reaches the same published port.
- Turn a model on with `USE_STUB_<MODEL>=false` in `.env` (for example `USE_STUB_CROWD=false`), then
  run `.\tasks.ps1 up`. `GET /v1/models/status` shows which models are remote. If the server is
  down, slow or off-contract, the request still succeeds with the stub and a warning code.
- `USE_STUB_FARE` is `false` by default. Without the `ml` profile, fare calls fall back to the stub
  with a warning.

## CI

`.github/workflows/ci.yml` runs on every push and pull request:

1. ruff (check and format), mypy, and the contracts check (`scripts/export_schemas.py --check`).
2. `alembic upgrade head` and `scripts/seed_db.py` against Postgres/PostGIS and Redis service
   containers.
3. pytest, the default run. `live` tests are excluded, and the tests that need a real OTP skip with
   "OTP not reachable". The coverage table is printed in the log and in the run summary.
4. A second job checks the compose file and builds the Docker image.

To reproduce CI locally: `.\tasks.ps1 dlint` and `.\tasks.ps1 dtest`.

## Local Windows setup

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
docker compose up -d postgres redis otp   # only the services; the API runs on Windows
.\tasks.ps1 migrate
.\tasks.ps1 run                           # = python -m uvicorn app.main:app --reload --port 8000
```

Stop the Docker `api` first (`docker compose stop api`). Otherwise both want port 8000.

### Windows note (Smart App Control)

Smart App Control blocks the `.exe` launchers inside `.venv` (pip.exe, uvicorn.exe, pytest.exe ...),
so always run tools as modules: `python -m pip`, `python -m uvicorn`, `python -m pytest`,
`python -m ruff`, `python -m mypy`, `python -m alembic`. `tasks.ps1` does this for you.

It also blocks some compiled extensions: mypy's C extension, xxhash (used by langsmith),
SQLAlchemy's Cython helpers, psycopg's libpq DLL, newer asyncpg builds, ormsgpack and coverage's C
tracer. So do not pass `--cov` on Windows; use `.\tasks.ps1 dtest` for coverage. Install mypy and
SQLAlchemy as pure Python and keep the `-p no:langsmith_plugin` pytest option in `pyproject.toml`:

```powershell
python -m pip install --force-reinstall --no-deps --no-binary mypy "mypy>=1.11"
python -m pip install --force-reinstall --no-deps --no-binary sqlalchemy "sqlalchemy>=2.0"
```

### Local tasks

| Task | PowerShell | Make |
|------|------------|------|
| Run API | `.\tasks.ps1 run` | `make run` |
| Tests (offline, no internet) | `.\tasks.ps1 test` | `make test` |
| Live tests (real Gemini / gTTS) | `.\tasks.ps1 test-live` | `make test-live` |
| Lint + types | `.\tasks.ps1 lint` | `make lint` |
| Everything (ruff, mypy, contracts, pytest) | `.\tasks.ps1 check` | |
| Export agent contracts | `.\tasks.ps1 schemas` | `make schemas` |
| New migration | `.\tasks.ps1 makemigration "message"` | |

Underneath, every task is `python -m <tool>`; the Makefile uses the same form.

## Offline tests and live tests

`python -m pytest` (and `.\tasks.ps1 test` / `check` / `dtest`) never calls the internet:
`pyproject.toml` adds `-m "not live"` to every run. Tests that call the real Gemini API or gTTS carry
the `live` marker (today: `tests/integration/test_llm_live.py`) and run only when asked for:

```powershell
.\tasks.ps1 test-live          # = python -m pytest -m live -rs   (needs LLM_API_KEY in .env)
```

A live test is **skipped, not failed** when Google is busy or slow: HTTP 503, HTTP 429, or no
answer within the timeout. The skip message says so (`-rs` prints it). Any other failure (a wrong
answer, HTTP 400, a JSON error) still fails. Without `LLM_API_KEY` every live test is skipped.
The skip rule lives in `tests/live.py`, and `tests/unit/test_live_skip.py` tests it offline.
When you add a test that touches the internet, mark it `live`. Markers must be registered
(`--strict-markers`), so a typo in the marker name is an error, not a silent online test.

Shared data objects are Pydantic models in `app/schemas/`; their JSON schemas are exported to
`contracts/agents/` and change only through a pull request approved by both backend and ML.
