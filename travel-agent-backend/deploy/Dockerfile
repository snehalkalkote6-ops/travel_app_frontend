# One image for the API, the arq worker, the tests and the ML placeholder (Backend Guide section 14).
#   docker compose build                                   (build context = repo root)
#   docker build -f deploy/Dockerfile -t travel-agent .    the image alone
#
# Never baked in: secrets (.env comes from docker compose at run time), GTFS / OSM / OTP graph
# (routing/), model files (models_cache/) and voice files (voice_uploads/). Those are volumes; see
# docker-compose.yml. .dockerignore keeps them out of the build context as well.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Non-root user. /app itself belongs to it so tools can write their caches (.pytest_cache,
# .mypy_cache, .coverage); the code stays root-owned and read-only for the app.
RUN useradd --create-home --uid 10001 travel
WORKDIR /app
RUN chown travel /app

# Dependencies first: this layer is rebuilt only when requirements.txt changes
COPY requirements.txt .
RUN python -m pip install -r requirements.txt

# .env.example is the key list without values (tests check Settings against it); .env never
COPY pyproject.toml alembic.ini .env.example ./
COPY app ./app
COPY contracts ./contracts
COPY scripts ./scripts
COPY tests ./tests
COPY data ./data
COPY deploy/start-api.sh deploy/ml_placeholder.py ./deploy/

# Mount points for the volumes (empty in the image)
RUN mkdir -p voice_uploads routing models_cache exports \
    && chown travel voice_uploads routing models_cache exports

USER travel
EXPOSE 8000

# alembic upgrade head, then uvicorn (deploy/start-api.sh). The worker and the ML placeholder
# override this command in docker-compose.yml.
CMD ["sh", "deploy/start-api.sh"]
