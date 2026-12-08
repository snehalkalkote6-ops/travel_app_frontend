PY ?= python
DC ?= docker compose

.PHONY: run worker test test-live lint schemas seed demo migrate \
	up down logs dtest dlint dmigrate dseed ddemo

# ---- local (a Python 3.11 venv on the host)
run:
	$(PY) -m uvicorn app.main:app --reload --port 8000

worker:
	$(PY) -m app.worker

test:
	$(PY) -m pytest -q

test-live:
	$(PY) -m pytest -m live -rs

lint:
	$(PY) -m ruff check . && $(PY) -m ruff format --check . && $(PY) -m mypy app scripts tests deploy

schemas:
	$(PY) scripts/export_schemas.py

migrate:
	$(PY) -m alembic upgrade head

seed:
	$(PY) scripts/seed_db.py

demo:
	$(PY) scripts/run_demo.py

# ---- Docker (same as .\tasks.ps1 up / down / logs / dtest / dlint / dmigrate / dseed / ddemo)
up:
	$(DC) up -d --build --wait --wait-timeout 300 && $(DC) ps

down:
	$(DC) --profile ml down

logs:
	$(DC) logs -f --tail 200

dtest:
	$(DC) exec api python -m pytest -q --cov=app --cov=scripts --cov-report=term:skip-covered

dlint:
	$(DC) exec api sh -c "python -m ruff check . && python -m ruff format --check . && python -m mypy app scripts tests deploy && python scripts/export_schemas.py --check"

dmigrate:
	$(DC) exec api python -m alembic upgrade head

dseed:
	$(DC) exec api python scripts/seed_db.py

ddemo:
	$(DC) exec api python scripts/run_demo.py
