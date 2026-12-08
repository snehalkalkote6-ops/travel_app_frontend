# CLAUDE.md — AI Multimodal Travel Decision Agent (backend)

I own the backend (FastAPI + 9 agents + LangGraph orchestrator) and final integration.
Cities: Pune, Mumbai, Nashik. Start with Pune only.

## Source of truth (read before coding)
- docs/Backend_Guide_AI_Multimodal_Travel_Decision_Agent.md  ← my main guide
- docs/Document_2_AI_Agents_Input_Output_Contracts_and_Project_Folder_Structure.md  ← agent contracts, folder structure
- docs/Document_1_AI_ML_Models_Data_Collection_and_Google_Drive_Guide.md  ← ML model contracts (/predict/*)
- docs/Frontend_App_Guide_AI_Multimodal_Travel_Decision_Agent.md  ← what the app expects from my API

## Golden rules
1. Never depend on a trained model. Every model has a stub with the same input/output; stubs are also the fallback. Never delete a stub.
2. Routing, filtering, scoring, ranking and the next-bus rule are plain deterministic Python. The LLM only parses the request and words the explanation.
3. Files in contracts/ change only by a pull request both backend and ML person approve. Never rename a field silently; bump the version instead.
4. A failed model, API or LLM never kills a request: fallback + warning code + continue. Only "OTP down" is fatal.
5. Conventions: ISO 8601 times with +05:30; distance_km / distance_m; _min; _inr; coordinates {lat, lon}; crowd Low/Medium/High + crowd_score 0–1; safety 0–1 (1 safest); probabilities 0–1; IDs prefixed PUN:, MUM:, NSK:; languages en, hi, mr; model_version on every model output.

## Stack
Python 3.11, FastAPI, Pydantic v2, uvicorn, LangGraph, PostgreSQL + PostGIS + pg_trgm (Alembic migrations), Redis, OpenTripPlanner 2, arq for jobs, pytest, ruff, mypy, jsonschema, Docker Compose.

## Layout rules
- One folder per agent under app/agents/<name>/ with a single entry function run(input) -> output.
- Every outside call (OTP, models, traffic, weather, LLM, ASR, TTS) lives in app/clients/.
- GTFS, OSM and model files never go in Git.
- Secrets only in .env (never committed); keep .env.example up to date.

## How to work with me
- Build one section / agent / endpoint per session, following the week plan in Backend Guide section 16.
- Write unit tests for every piece of decision logic (filter, Pareto, normalisation, scoring, next-bus rule, aggregation).
- After writing a module, explain briefly how it works so I can defend it in a viva.
- Run `ruff`, `mypy` and `pytest` before saying a task is done.

## Live tests (real internet)
- `python -m pytest` must stay green WITHOUT the internet: pyproject.toml adds `-m "not live"` to every run.
- Any test that calls a real outside service (Gemini, gTTS, any Google API) gets `@pytest.mark.live`
  (or `pytestmark = pytest.mark.live`) and the skip guard from `tests/live.py` (`busy_reason`), so HTTP
  503 / 429 or a timeout SKIPS it with a clear message instead of failing. Other errors still fail.
- Run them on purpose: `.\tasks.ps1 test-live` (= `python -m pytest -m live -rs`). A skip there means
  Google was busy, not that the code is broken; don't "fix" the code for it.
- Markers are strict (`--strict-markers`): register new markers in pyproject.toml.

## Windows note
Smart App Control blocks .exe files inside .venv (pip.exe, uvicorn.exe, pytest.exe...).
Always run tools as modules: `python -m pip`, `python -m uvicorn`, `python -m pytest`,
`python -m ruff`, `python -m mypy`, `python -m alembic`. Use the same form in tasks.ps1 and docs.

- asyncpg is pinned for Windows only (`asyncpg==0.31.0; sys_platform == "win32"` in requirements.txt): newer builds are blocked by Windows Smart App Control on this PC. Do not upgrade the Windows pin without checking it still imports. Linux (Docker, CI) gets the latest compatible asyncpg.
- Do not run pytest with --cov on this Windows PC: Smart App Control blocks coverage's C tracer and the Python fallback crashes on async code. Use plain `python -m pytest`; coverage runs in Docker (`.\tasks.ps1 dtest`) and CI.

## Docker (preferred way to run and test)
- `.\tasks.ps1 up` (build + start api, worker, postgres, redis, otp, wait for health), `dtest`, `dlint`, `dmigrate`, `dseed`, `ddemo`, `logs`, `down`. Everything runs in Linux containers, so Smart App Control is not involved.
- One image, `deploy/Dockerfile`; the api container runs `alembic upgrade head` before uvicorn (`deploy/start-api.sh`). `docker-compose.override.yml` mounts the source for reload.
- Inside containers the addresses come from docker-compose.yml (service names), everything else from .env. Tests that check defaults must state values explicitly (e.g. `Settings(_env_file=None, asr_url="")`), because .env values arrive as environment variables there.
- `ml` profile: `deploy/ml_placeholder.py` serves the stubs at /predict/<model> on port 9000 until the ML person's server replaces it.
- CI: `.github/workflows/ci.yml` (ruff, mypy, contracts, migrate + seed, pytest with coverage, image build).