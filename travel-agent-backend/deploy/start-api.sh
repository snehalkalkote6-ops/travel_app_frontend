#!/bin/sh
# API container start: bring the database schema up to date, then serve.
# Extra arguments go to uvicorn (docker-compose.override.yml adds --reload for development).
set -e

echo "start-api: alembic upgrade head"
python -m alembic upgrade head

echo "start-api: uvicorn on port 8000 $*"
exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 "$@"
