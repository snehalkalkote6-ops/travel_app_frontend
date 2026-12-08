"""Delete the cached crowd and safety answers in Redis (crowd:*, safety:*) after a model switch.

    python scripts/flush_model_cache.py                 crowd and safety
    python scripts/flush_model_cache.py --model crowd   one model only
    docker compose exec -T api python scripts/flush_model_cache.py

Run by scripts/sync_models.ps1 after every sync (a switch to a new version and a rollback both
go through it) and listed in docs/ML_HANDOVER.md. The cache guard in app/clients/model_client.py
already refuses entries whose model_version differs from registry.json's current one; the flush
also frees the memory and covers a setup without registry.json. Weather and every other key
stay. REDIS_URL comes from .env (Docker: the redis service). Exit code 1 when Redis is not
reachable, so the caller can say the flush did not happen.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import redis  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.data.model_cache import MODEL_TTL_S, flush_model_answers  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--model", choices=sorted(MODEL_TTL_S), action="append", help="default: all cached models"
    )
    parser.add_argument("--redis-url", help="default: REDIS_URL from the settings")
    args = parser.parse_args(argv)

    url = args.redis_url or get_settings().redis_url
    client = redis.Redis.from_url(url, socket_connect_timeout=3, socket_timeout=10)
    try:
        deleted = flush_model_answers(client, args.model or tuple(MODEL_TTL_S))
    except redis.RedisError as exc:
        print(f"flush failed, Redis at {url.split('@')[-1]} not reachable: {exc}", file=sys.stderr)
        return 1
    finally:
        client.close()
    print("flushed " + ", ".join(f"{model}:* {n} keys" for model, n in deleted.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
