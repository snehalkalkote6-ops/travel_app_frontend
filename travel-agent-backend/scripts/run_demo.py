"""Send the demo request to a running API and print the ranked answer (Backend Guide section 15).

    docker compose up -d                      # otp, postgres, redis
    python scripts/seed_db.py                 # once: demo user, gazetteer, GTFS, headways
    python -m uvicorn app.main:app --port 8000
    python scripts/run_demo.py                # or: .\\tasks.ps1 demo  /  make demo

"Rs 100, college by 9 AM, don't walk much": the form request (open item O1) from Hinjewadi
Phase 1 to COEP, leaving after 07:00 on the next weekday, max_cost_inr 100, arrive_by 09:00,
max_walk_m 500, with the slider weights of Document 2's example. The script logs in as the
demo user (DEMO_MODE=true, OTP from DEMO_OTP), posts to POST /v1/plan and prints what
scripts/try_orchestrator.py prints: status, ranked recommendations, removed journeys, the
explanation, warnings and latency_ms. Exit code 0 when status is ok.

    --base-url http://127.0.0.1:8000   where the API runs
    --lang en|hi|mr                     language of the explanation and stop names
"""

from __future__ import annotations

import argparse
import sys
import uuid
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))  # sibling scripts, as plain modules

import httpx  # noqa: E402
from seed_db import DEMO_PHONE  # noqa: E402
from try_orchestrator import next_weekday, print_response  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.schemas.common import IST, Place  # noqa: E402
from app.schemas.response import FinalResponse  # noqa: E402

HINJEWADI = Place(name="Hinjewadi Phase 1", lat=18.5913, lon=73.7389)
COEP = Place(name="COEP (college)", lat=18.5293, lon=73.8568)
BUDGET_INR = 100
MAX_WALK_M = 500
DEPART_AFTER = time(7, 0)
ARRIVE_BY = time(9, 0)
SLIDERS = {"time": 0.20, "cost": 0.25, "safety": 0.10, "crowd": 0.15, "walk": 0.20,
           "on_time": 0.10}  # fmt: skip


def demo_body(day: date, now: datetime, lang: str) -> dict[str, Any]:
    depart = datetime.combine(day, DEPART_AFTER, tzinfo=IST)
    return {
        "request_id": f"r_demo_{uuid.uuid4().hex[:8]}",
        "input_type": "form",
        "language_hint": lang,
        "user_location": {"lat": HINJEWADI.lat, "lon": HINJEWADI.lon},
        "now": now.isoformat(timespec="seconds"),
        "ui_overrides": {"weights": SLIDERS, "night_mode": False},
        "form": {
            "origin": HINJEWADI.model_dump(),
            "destination": COEP.model_dump(),
            "depart_after": depart.isoformat(),
            "constraints": {
                "max_cost_inr": BUDGET_INR,
                "arrive_by": datetime.combine(day, ARRIVE_BY, tzinfo=IST).isoformat(),
                "max_walk_m": MAX_WALK_M,
                "modes_allowed": ["bus", "metro", "train", "auto", "cab"],
            },
        },
    }


def login(client: httpx.Client, otp: str) -> str:
    """Access token of the demo user (demo OTP; the user is created on first login)."""
    r = client.post("/v1/auth/otp/request", json={"phone": DEMO_PHONE})
    r.raise_for_status()
    r = client.post("/v1/auth/otp/verify", json={"phone": DEMO_PHONE, "otp": otp})
    r.raise_for_status()
    return str(r.json()["access_token"])


def run(base_url: str, lang: str, *, transport: httpx.BaseTransport | None = None) -> int:
    cfg = get_settings()
    now = datetime.now(IST)
    day = next_weekday(now.date() + timedelta(days=1 if now.time() > DEPART_AFTER else 0))
    print(
        f"=== POST {base_url}/v1/plan: {HINJEWADI.name} -> {COEP.name}, leave after "
        f"{day:%a %Y-%m-%d} {DEPART_AFTER:%H:%M}, Rs {BUDGET_INR}, by {ARRIVE_BY:%H:%M}, "
        f"walk <= {MAX_WALK_M} m, language {lang}\n"
    )
    with httpx.Client(base_url=base_url, timeout=30.0, transport=transport) as client:
        try:
            token = login(client, cfg.demo_otp)
            r = client.post(
                "/v1/plan",
                json=demo_body(day, now, lang),
                headers={"Authorization": f"Bearer {token}"},
            )
        except httpx.HTTPError as exc:
            print(f"request failed: {exc}")
            return 1
    if r.status_code != 200:
        print(f"HTTP {r.status_code}: {r.text}")
        return 1
    response = FinalResponse.model_validate(r.json())
    print_response(response, {})
    return 0 if response.status == "ok" else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Send the demo request to POST /v1/plan.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--lang", choices=("en", "hi", "mr"), default="en")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Hindi / Marathi on a Windows console
    return run(args.base_url, args.lang)


if __name__ == "__main__":
    raise SystemExit(main())
