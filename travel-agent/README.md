# AI Multimodal Travel Decision Agent (Pune, Mumbai, Nashik)

Python + FastAPI backend and LangGraph multi-agent workflow for multimodal travel planning across **Pune**, **Mumbai**, and **Nashik**.

> **Offline MVP Scope Note:** Transit schedules, landmarks, walking/crowding/safety/fare estimates, ML predictions, demo ticket bookings, and synthetic monitoring events run against **deterministic simulated sample data and rule-based ML stubs** (`USE_STUB_*=true` by default). No live GTFS/OTP server, real-time transit telemetry, paid ASR/LLM key, or real payment gateway is required to run locally.

## Nine-Agent Architecture

| Agent | Module | Responsibility |
|---|---|---|
| Agent 1 – Orchestrator | `app/agents/orchestrator.py` | LangGraph `StateGraph` coordinating Agents 2–7, clarification short-circuiting, fallback warnings, model version collection, and 2,000 ms latency budget tracking. |
| Agent 2 – Conversation | `app/agents/conversation.py` | Multilingual (`en`/`hi`/`mr`) query parsing, simulated gazetteer/stop geocoding, clarification questions, hard constraint vs. soft weight extraction, and optional ASR/LLM adapters. |
| Agent 3 – Route Planner | `app/agents/route_planner.py` | Multimodal candidate generation (`walk`, `bus`, `metro`, `train`, `auto`, `cab`), 3 upcoming transit departures, deduplication, and optional OTP adapter fallback. |
| Agent 4 – Last-Mile | `app/agents/last_mile.py` | Door-to-door first/last-mile enrichment, walk vs. auto variant creation, accessibility tags, `/predict/lastmile` + `/predict/fare` stub/HTTP calls, and optional OSM adapter fallback. |
| Agent 5 – Scoring | `app/agents/scoring.py` | Batched `/predict/crowd`, `/predict/delay`, `/predict/eta`, `/predict/fare`, and `/predict/safety` model evaluation with independent per-journey fallback (`300 ms` default batch timeout). |
| Agent 6 – Next-Bus & What-If | `app/agents/next_bus.py` | `take_now` vs. `wait` stop-level advice, What-If departure simulations (`now`, `+20 min`, peak, after-peak), latest safe departure, and optional live transit adapter fallback. |
| Agent 7 – Decision & Explain | `app/agents/decision.py` | Hard constraint filtering, Pareto-dominance filtering, min-max normalization, weighted scoring, `/predict/rank` reordering, verified numeric `facts`, deterministic `en`/`hi`/`mr` explanations, and optional LLM explanation verifier. |
| Agent 8 – Demo Booking | `app/booking.py` | In-memory demo ticket reservation (`is_demo=True`, `DEMO|TKT|...` QR payload) for planned request-scoped journey IDs; passenger validation without real payment processing. |
| Agent 9 – Monitoring & Feedback | `app/feedback.py` | Thread-safe SQLite persistence (`data/feedback.sqlite3`) for anonymized crowd/boarding reports, route/stop aggregation, conservative heuristic alerts, and simulated event monitoring. |

## Folder Structure

```text
travel-agent/
├── README.md
├── requirements.txt
├── .env.example
├── .gitignore
├── app/
│   ├── __init__.py
│   ├── main.py              # FastAPI endpoints & Swagger/OpenAPI wiring
│   ├── schemas.py           # Pydantic v2 contracts & JSON Schema exporter
│   ├── model_client.py      # Switchable stub/HTTP batch client (300 ms timeout)
│   ├── stubs.py             # Deterministic rule-based stubs for all 7 models
│   ├── sample_data.py       # Simulated Pune/Mumbai/Nashik stops, landmarks & routes
│   ├── booking.py           # Agent 8: In-memory demo ticket service
│   ├── feedback.py          # Agent 9: SQLite anonymized feedback & monitoring
│   └── agents/
│       ├── __init__.py
│       ├── conversation.py  # Agent 2
│       ├── route_planner.py # Agent 3
│       ├── last_mile.py     # Agent 4
│       ├── scoring.py       # Agent 5
│       ├── next_bus.py      # Agent 6
│       ├── decision.py      # Agent 7
│       └── orchestrator.py  # Agent 1
├── contracts/               # Regenerated from app/schemas.py
│   ├── agents/              # parsed_request, journey, scored_journey, final_response
│   └── models/              # *.input.json & *.output.json for all 7 ML models
├── exports/
│   └── openapi.json         # Synchronized OpenAPI specification
└── tests/
    └── test_agents.py       # Unit, contract, workflow, API & audit tests
```

## Quick Start & Server Startup (Windows PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Interactive documentation is available at:
- Swagger UI: `http://127.0.0.1:8000/docs`
- OpenAPI JSON: `http://127.0.0.1:8000/openapi.json`

## Environment Configuration (`.env.example`)

All external services are **disabled / stubbed by default**:
- `USE_STUB_CROWD`, `USE_STUB_DELAY`, `USE_STUB_ETA`, `USE_STUB_SAFETY`, `USE_STUB_LASTMILE`, `USE_STUB_FARE`, `USE_STUB_RANK` (`true` by default; point `MODEL_BASE_URL` and toggle individual flags to `false` to connect ML endpoints).
- `MODEL_TIMEOUT_MS=300` per remote model batch request.
- `USE_STUB_ROUTING=true` (`OTP_URL`, `ROUTING_TIMEOUT_MS=400`), `USE_STUB_OSM=true` (`OSM_WALKING_URL`), `USE_STUB_LIVE_TRANSIT=true` (`LIVE_TRANSIT_URL`), `USE_STUB_ASR=true` (`ASR_URL`), `LLM_API_KEY=` (empty offline).
- `FEEDBACK_DB_PATH=data/feedback.sqlite3` (local SQLite DB created automatically on startup; excluded from Git via `.gitignore`).

## API Endpoints & Example Workflows

- **`GET /health`**: Reports service mode (`simulated_mvp`), active model stub flags, feedback observation count, and `feedback_storage_ok`.
- **`POST /v1/plan`**: Runs Agents 1–7 and returns recommendations, removed options, next-bus advice, What-If scenarios, verified `facts`, explanation, warnings, and latency.

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/v1/plan -ContentType "application/json" -Body '{
  "request_id": "demo_1",
  "text": "Hinjewadi Phase 1 to COEP under Rs 100 by 9 AM",
  "language_hint": "en",
  "now": "2026-11-10T07:40:00+05:30"
}'
```

- **`POST /v1/book`** (Demo Booking): Pass `journey_id` returned by `/v1/plan` with `passengers` (1–10) and `payment_mode: "demo"`. Issues an in-memory demo ticket (`is_demo: true`, `DEMO|TKT|...` QR payload). In-memory bookings do not survive server restarts and no real payment is processed.
- **`POST /v1/feedback`**: Persists anonymized `(route_id, stop_id, time, crowd, could_board)` reports into local SQLite (`data/feedback.sqlite3`). Extra personal fields (`user_id`, `phone`, `email`, etc.) are rejected (`422`). Persistence errors return `503` without affecting `/v1/plan`.
- **`GET /v1/monitor`**: Reads persisted SQLite observations (optional `route_id`, `stop_id`, `since` query filters), returns route/stop aggregates, `status="empty"` when no observations exist, and deduplicated alerts (`persistent_high_crowd`, `repeated_unable_to_board`) only once prototype evidence thresholds are met (`>= 2` reports, `>= 60%` `High`/`Packed`, or `>= 2` unable-to-board reports).
- **`POST /v1/monitor`**: Processes optional inline feedback and `[SIMULATED]` events (`delay`, `cancellation`, `crowd_surge`) alongside persisted observations.

## Regenerating Contracts & OpenAPI Exports

```powershell
python -c "from app.schemas import export_contract_schemas; export_contract_schemas('contracts')"
python -c "import json, os; from pathlib import Path; os.environ['FEEDBACK_DB_PATH']=':memory:'; from app.main import create_app; Path('exports/openapi.json').write_text(json.dumps(create_app().openapi(), indent=2), encoding='utf-8')"
```

## Lint & Tests

```powershell
python -m ruff check app tests
python -m pytest -v
```

## Known Limitations & Boundaries

- **Simulated Routing & ML**: Candidate routes, stop coordinates, timetables, accessibility statuses, and stub ML outputs are deterministic offline sample models—not live agency GTFS/GTFS-RT or live traffic feeds.
- **No Real Payments or Operator Ticketing**: `/v1/book` generates in-memory demo tickets only (`is_demo=True`).
- **Feedback-Based Monitoring Only**: `/v1/monitor` aggregates anonymous user submissions and simulated events; it does **not** track live bus GPS positions, stop cameras, or official agency crowding feeds.
- **Single-Node SQLite**: `data/feedback.sqlite3` works cleanly for local MVP use with WAL mode and `busy_timeout`, but high-concurrency multi-worker deployments would require an external transactional database.
