# Backend status audit

Audit of the code against **Backend_Guide_AI_Multimodal_Travel_Decision_Agent.md** (the guide) and
**Document_2_AI_Agents_Input_Output_Contracts_and_Project_Folder_Structure.md** (Document 2).

- Date: 2026-11-24 (third audit). Code: commit `73bd96f` on `main`, **working tree clean, pushed to `origin/main`**. Weeks 1–5 of the guide's plan (section 16) are built and committed; week 6+ is partly done (Redis caching, nightly export, ML hand-over tools, Docker and CI).
- Method: the code itself was read (not its comments); routes were listed from the running API's OpenAPI, tables from the SQLAlchemy metadata, the migration head from `alembic current`, keys by comparing `config.py`, `.env.example` and `.env` (names only), tests by collecting them; the demo request was sent 4 times to the Docker stack and its timings read from the api log. No code was changed for this audit.
- Tests: 998 collected (unit 704, contract 125, integration 168 of which 5 are live, e2e 1). In the api container with Postgres, Redis, OTP and the `ml` placeholder up: **993 pass, 0 fail, coverage 89 %**; live tests (`-m live`): 4 pass, 1 skipped (Gemini busy, timeout: not a code failure). ruff check, ruff format and mypy (207 files) clean; `scripts/export_schemas.py --check` current. CI on GitHub could not be checked from here (`gh` not installed).
- History: first audit 2026-11-15 at `60bd57d` (543 tests); B1–B3, R1–R4, R6, C5 fixed the same day; R5, R8 fixed 2026-11-16; second audit 2026-11-16 (859 tests); R9, R17, C6 fixed 2026-11-24; B6, B7, R2 (search text), R16, C9 and the saved `night_mode` preference fixed 2026-11-26 (marked **Fixed** below). After those fixes: 1034 tests collected; in the api container **1029 pass, 0 fail, 5 live deselected, coverage 89 %**; ruff check, ruff format, mypy (210 files) and `export_schemas.py --check` clean. Not committed yet.

**Legend**

| Status | Meaning |
|---|---|
| **Done** | Built and working as the guide says (deviations noted) |
| **Partial** | Some of it exists; the note says what is missing |
| **Missing** | Should exist by now (weeks 1–5, or not tied to a week) and does not |
| **Later (wk N)** | Not started yet, planned for week N in section 16 |

---

## Section 3 – Folder structure

| Path | Status | Note |
|---|---|---|
| README.md, requirements.txt, .env.example, .gitignore, docker-compose.yml, Makefile | Done | pyproject.toml holds tool config only; tasks.ps1 mirrors the Makefile for Windows (plus `worker`, `jobs`, Docker tasks, `sync-models`, `check-features`, `compare`, `export-feedback`, `push-feedback`); also `.dockerignore`, `docker-compose.override.yml` |
| contracts/models/ (7 models × input/output) | Done | 14 files, all 7 models including rank; unchanged since week 1 |
| contracts/agents/ parsed_request, journey, scored_journey, final_response | Done | Plus 16 support-endpoint schemas (O7); exported by `scripts/export_schemas.py`; version 1.5.0 (2026-11-26: `alert_read`, `device_token_request`, `delete_me_response`; not committed, needs the approval of golden rule 3) |
| app/main.py | Done | Also builds the language clients, the push client, the model cache and the hourly voice sweep |
| app/worker.py (not in the guide) | Done | arq worker: `python -m app.worker`, `--once`; 7 jobs (retention ×5 incl. `purge_alerts`, `warm_model_cache`, `export_feedback`); docker-compose `worker` with an arq health check |
| app/api/routes_chat.py | Done | POST /v1/plan |
| app/api/routes_feedback.py, routes_auth.py, routes_user.py, routes_places.py, routes_voice.py, routes_admin.py, deps.py | Done | routes_user adds PUT /v1/me/device-token and DELETE /v1/me; routes_admin adds /internal/live-events |
| app/api/routes_booking.py | Done | |
| app/api/routes_alerts.py | Done | |
| app/core/config.py, logging.py, errors.py | Done | |
| app/core/timing.py | Partial | Lives in `app/agents/orchestrator/timing.py` instead |
| app/schemas/ request, journey, scoring, response, common | Done | Plus user.py |
| app/agents/orchestrator/ graph.py, state.py | Done | Plus timing.py, nodes.py, deps.py, form.py, display.py, response.py, _compat.py |
| app/agents/conversation/ agent, parser, asr, translate, tts, geocode, prompts/ | Done | Plus evidence.py, weights.py, partial.py; prompts parse_request, translate, transcribe (each .md + .schema.json) |
| app/agents/route_planner/ agent.py, dedupe.py | Done | Plus convert.py, select.py, shapes.py (OTP leg geometry, C6) |
| app/agents/route_planner/otp_client.py | Partial | Is `app/clients/routing_client.py` (follows the "outside calls in clients/" rule) |
| app/agents/last_mile/ agent, walking, accessibility | Done | |
| app/agents/scoring/ agent, aggregate | Done | Plus inputs.py, context.py, warm_cache.py (the worker's cache warm-up) |
| app/agents/next_bus_whatif/ agent, next_bus_rule, whatif, peak_hours | Done | Plus departures.py |
| app/agents/decision/ agent, filter, pareto, ranker, explain, prompts/ | Done | prompts/explain.md + explain.schema.json; plus candidate.py |
| app/agents/booking/ agent, ticket | Done | |
| app/agents/monitoring/ agent.py, alerts.py, feedback_store.py | Done | Nightly export in `app/data/feedback_export.py`, worker job `export_feedback` |
| app/clients/ model_client, routing_client, weather_client | Done | weather_client: Redis cache in place, provider still a stub that returns None |
| app/clients/ traffic_client, llm_client | Partial | llm_client Done (Gemini, `LLMClient` interface, one retry + LLM_FALLBACK_MODEL on 503/429 inside one deadline); **traffic_client missing** |
| app/clients/ asr_client, translate_client, tts_client, push_client, service_errors, geocoder_client (not in the guide) | Done | Swappable by URL (ASR_URL, TRANSLATE_URL, TTS_URL); FCM behind FCM_ENABLED |
| app/stubs/ crowd, delay, eta, safety, lastmile, fare, rank | Done | All 7 |
| app/data/ cache, db, gazetteer, headways | Done | Plus models.py, gtfs.py, plans.py, voice_store.py, retention.py, user_data.py, model_cache.py, registry.py (registry.json reader, B7), feedback_export.py, migrations/ 0001–0005 (all committed) |
| app/data/holidays.py | Partial | holidays_events is read in scoring/context.py and warm_cache.py; no loader |
| app/utils/ geo, i18n, sunset | Done | Plus privacy.py (DPDP notice), polyline.py |
| app/utils/time.py | Missing | Time helpers are spread out (stubs/_base, schemas/common, model_cache) |
| routing/, models_cache/, frontend/ | Done | Data files git-ignored |
| tests/ unit, contract, integration, e2e, fixtures | Done | See section 15 |
| scripts/ load_gtfs.py, build_headways.py | Done | Plus load_gazetteer, make_demo_gtfs, export_schemas, try_* |
| scripts/ seed_db.py, run_demo.py | Done | |
| scripts/ load_fares.py | Missing | Waits for the D4 fare CSVs (see "Depends on teammates") |
| scripts/ export_feedback.py | Done | Plus compare_models.py, check_features.py, sync_models.ps1, flush_model_cache.py (B7) for the ML hand-over |
| docs/ | Done | Plus ML_HANDOVER.md (for the ML person) |
| deploy/ (Dockerfiles, CI) | Done | `deploy/Dockerfile` (one non-root image), `deploy/start-api.sh` (migrate, then uvicorn), `deploy/ml_placeholder.py`; CI in `.github/workflows/ci.yml` (GitHub's required location) |

## Section 4 – Configuration

| Key (guide section 4) | .env.example | config.py | Status |
|---|---|---|---|
| MODEL_BASE_URL | yes | yes | Done (Docker sets it from DOCKER_MODEL_BASE_URL, default `http://ml-serving:9000`) |
| USE_STUB_CROWD / DELAY / ETA / SAFETY / LASTMILE / FARE / RANK | yes (FARE=false, rest true) | yes | Done |
| MODEL_TIMEOUT_MS (300) | yes | yes | Done (hard limit on the whole call, B1) |
| OTP_URL, REDIS_URL, DATABASE_URL | yes | yes | Done (`postgresql+asyncpg://`; Docker replaces them with service names) |
| LLM_API_KEY, TRAFFIC_API_KEY, WEATHER_API_KEY | yes (all empty; the blanked file is committed since `8756c30`) | yes | Partial: LLM_API_KEY is read (parse, explanation, ASR, translation); TRAFFIC_ and WEATHER_API_KEY are still read by nothing. **The leaked key is still in history and still valid** (R12) |
| ASR_URL, TTS_URL, TRANSLATE_URL | yes (empty) | yes (empty) | Done: empty = Gemini ASR / LLM translation / gTTS; a URL switches to that service. **The local `.env` still sets all three to localhost:9100/9200/9300** (B5, now also inside the Docker containers) |
| JWT_SECRET, DEMO_MODE, DEMO_OTP | yes | yes | Done (start-up guard, R6) |
| DEFAULT_SLACK_MIN (15), CALIBRATED_P_ON_TIME (false) | yes | yes | Done |
| CROWD_WEIGHT_THRESHOLD (0.15), MAX_EXTRA_WAIT_MIN (10), WALK_SPEED_M_PER_MIN (80) | yes | yes | Done |

`config.py` has 79 settings; `.env.example` lists 77 of them (all except APP_NAME and APP_VERSION): the 26 guide keys plus 51 extras. New since the last audit: LLM_FALLBACK_MODEL, MODEL_CACHE_ENABLED, MODEL_CACHE_TIMEOUT_MS, WARM_CACHE_STOPS, EXPORT_DIR. The compose-only variables (POSTGRES_*, DOCKER_MODEL_BASE_URL) are documented as comments. `.env` sets 35 keys, every one known to `.env.example`; the other 42 run on their defaults. INTERNAL_SERVICE_TOKEN is absent from `.env`, so `/internal/live-events` answers 503 locally (by design).

## Section 5 – Database, Redis, retention

### Tables (migrations 0001–0005, extensions postgis and pg_trgm; the dev database is at 0005 (head), all migrations committed)

| Table | Columns vs guide | Data loaded | Status |
|---|---|---|---|
| users | id, phone_hash, language, created_at | via login | Done |
| user_preferences | all guide columns, night_mode check (auto/on/off), + updated_at | via PUT | Done |
| plan_requests | all | via /v1/plan | Done (purged after 90 days) |
| plan_results | all | via /v1/plan | Done (purged after expires_at) |
| bookings | all + `journey` jsonb (migration 0004) | via /v1/book | Done |
| route_choices | all (+ id) | via /v1/book | Done (exported nightly without request_id) |
| crowd_feedback | all; **no user id**; crowd check constraint | via /v1/feedback | Done (exported nightly) |
| trip_ratings | all (+ id); stars 1–5 | via /v1/feedback | Done (not exported: C14) |
| alerts | all | via /internal/live-events | Done |
| model_call_log | all | via /v1/plan | Done (trimmed to 30 days) |
| device_tokens (not in the guide) | user_id (FK, cascade), token, updated_at; migration 0005 | via PUT /v1/me/device-token | Done |
| stops | all; stop_type from name keywords | demo GTFS | Done (synthetic demo feed, not the real PMPML feed: D1) |
| routes | all | demo GTFS | Done |
| headways | all | build_headways.py | Done |
| gazetteer | all + trigram indexes | 46-row seed CSV made by the backend | Done (not the D5 gazetteer) |
| auto_stands | all | **none** | Partial (no loader, no D11 data; lastmile input always null) |
| fare_rules | all (+ id, included_km, max_fare since migration 0002) | **none** | Partial (no loader, no D4 data; the fare stub uses hard-coded tariffs) |
| holidays_events | all (+ id) | **none** | Partial (no loader, no D7 data; is_holiday always false, event_flag none) |
| osm_walkways (used by last_mile/accessibility.py) | not in the guide; migration 0003 | none | Partial (table exists and is queried; no OSM loader, so every walk is "unknown") |

### Redis keys

| Key | Status | Note |
|---|---|---|
| crowd:{route}:{stop}:{hour}:{daytype} (1 h) | Done | `data/model_cache.py`; {hour} = IST hour of day, {daytype} weekday/saturday/sunday/holiday. Only answers of a non-stub call are cached; entries carry source and model_version. Items with weather, a live delay or an event bypass the cache; Agent 6's per-trip crowd items bypass it too. Warmed by `warm_model_cache`; warmed entries live until the end of the warmed hour (B6 fixed). Answers under a stub model_version are never cached, and an entry is served only under registry.json's current version (else the version this process saw answer); `crowd:*`/`safety:*` flushed on every sync (B7 fixed). See R20 |
| safety:{entity}:{hour} (6 h) | Done | entity = stop ID, or `seg:` + hash of a walk/road segment |
| weather:{city}:{hour} (1 h) | Done (cache only) | {hour} = IST calendar hour; `weather_client` caches around `_fetch()`; still a stub, which skips Redis |
| partial:{request_id} (10 min) | Done | Clarify draft (texts, places, parse); removed by Delete my data |
| journeys:{request_id} (2 h) | Partial | Replaced by plan_results in Postgres (24 h) |
| geocode:{normalised_query} (24 h) | Done | Key is `geocode:{city}:{lang}:{query}`, TTL from GEOCODE_CACHE_TTL_S |
| rate:{user_id}:{minute} | Done | 60 s expiry; fails open if Redis is down; plus `feedback:{user}:{hour}` |
| (extra) otp:, otp_attempts:, otp_req:, refresh: | Done | Auth keys; refresh:{jti} is revoked by Delete my data (SCAN over refresh:*) |
| (extra) voice_owner:{user_id} (24 h) | Done | File names of the user's voice uploads and spoken replies, only for Delete my data |
| (extra) arq:* | Done | The worker's queue, cron bookkeeping and health key |

### Retention and privacy (section 5)

| Rule | Status | Note |
|---|---|---|
| plan_results kept 24 h | Done | Worker job purge_plan_results, hourly at :10 IST |
| plan_requests kept 90 days | Done | Worker job purge_plan_requests, daily 03:15 IST; model_call_log trimmed to 30 days, daily 03:30 (no period in the guide) |
| Voice audio deleted after 24 h | Done | Signed URL expires (410); uploads and spoken replies deleted hourly by the worker and, as a safety net, by the API itself (`voice_store.cleanup_forever`) |
| crowd_feedback and route_choices without user id | Done | Neither table has a user column; route_choices.request_id points to the user through plan_requests for 90 days; the export drops request_id and cuts the time to date + hour |
| "Delete my data" removes all user rows | Done | DELETE /v1/me (`data/user_data.py`) |
| (extra) Alerts only while the trip lasts | Done | Worker job `purge_alerts`, hourly at :15: alerts of bookings whose ticket window (`valid_to`) has ended; the booking stays (R16) |

## Section 6 – API

| Endpoint | Status | Auth | Note |
|---|---|---|---|
| GET /health, GET /v1/models/status | Done | none | /health is 503 unless Postgres and Redis answer (used by the Docker health check) |
| GET /v1/config | Done | none | Plus `privacy` (DPDP notice in en/hi/mr, version, delete endpoint) |
| POST /v1/auth/otp/request, /otp/verify, /refresh | Done | none | Demo OTP; 5 OTP requests per hour per phone |
| GET, PUT /v1/me/preferences | Done | Bearer | |
| PUT /v1/me/device-token (not in the guide) | Done | Bearer | FCM token, one device per user; 204. Contract `device_token_request.json` + fixture (C9 fixed) |
| DELETE /v1/me (Delete my data, section 13) | Done | Bearer | Returns counts per kind; old tokens 401 at once. Contract `delete_me_response.json` + fixture (C9 fixed) |
| GET /v1/places/suggest | Done | Bearer | Gazetteer trigram search; geocoder off by default; the search text is logged only as its length (R2) |
| POST /v1/voice/upload (+ GET /v1/voice/files/{f}, signed) | Done | Bearer / signature | The files route also serves spoken replies (MP3) |
| **POST /v1/plan** | Done | Bearer + rate limit | Steps 1–5 all present; see the next table |
| POST /v1/book | Done | Bearer | Own plan only (others 404); 404 plan_expired; journey must be a recommendation; retried tap returns the same booking; 410 journey_departed; 503 booking_unavailable without DEMO_MODE |
| GET /v1/bookings, GET /v1/bookings/{id} | Done | Bearer | Own bookings only (others 404); history keeps the journey after the plan expires; "completed" after the ticket window |
| **POST /v1/feedback** | Done | Bearer + 20 calls/hour/user | Rows carry no user id |
| GET /v1/alerts | Done | Bearer | Unread alerts of the user's own booking (others 404) |
| POST /v1/alerts/{id}/read (not in the guide) | Done | Bearer | Marks the user's own alert read (others and unknown ids 404; idempotent); answers the alert. Contract `alert_read.json` + fixture (R16 fixed) |
| POST /internal/live-events | Done | X-Service-Token only (INTERNAL_SERVICE_TOKEN; empty = 503) | Hidden from the OpenAPI schema |

| POST /v1/plan step | Status | Note |
|---|---|---|
| 1. Pydantic validation, user from token, `now` within 5 min | Done | 400 `clock_skew`; body user_id ignored (tested) |
| 2. Safe retry with the same request_id | Done | Only `status: ok` is replayed; error/clarify run again; 409 if the request_id belongs to another user |
| 3. Run the orchestrator | Done | |
| 4. Store plan_requests, plan_results, model_call_log | Done | One transaction; a DB failure is logged, the response is still returned |
| 5. Return FinalResponse with latency_ms | Done | audio_url filled (absolute, signed) when voice replies are on |
| Input types: form (O1) with slider weights | Done | e2e and route tests |
| Input types: text and voice | Done | listen node: voice → ASR; Devanagari → English for the parser; not understood → clarify + asr_failed |
| Display enrichment (O3) | Done | stop_name/lat/lon/route_short_name from tables; polyline from OTP leg geometry, straight line only for a leg without one (C6) |

| Cross-cutting | Status | Note |
|---|---|---|
| Error format `{error: {code, message}, request_id}` | Done | Handlers for AppError, validation (422), HTTP, unexpected errors |
| Bearer auth (JWT access 15 min, refresh 30 d, refresh whitelist) | Done | A deleted user's tokens fail at once (401) |
| Rate limit: 30 plan calls/min/user | Done | Plus 20 feedback calls/hour/user |

## Section 7 – Shared objects and validators

| Item | Status | Note |
|---|---|---|
| ParsedRequest, Journey, ScoredJourney, FinalResponse as Pydantic models | Done | `extra="forbid"` everywhere |
| JSON schemas exported to contracts/agents (`make schemas`) | Done | `export_schemas.py --check` current at 1.5.0 (CI step too) |
| Weights: exactly six keys, sum to 1, normalise within 1e-6, else reject | Done | `schemas/common.py Weights` |
| All times +05:30 | Done | Naive times rejected; other offsets are **converted** to +05:30 rather than rejected |
| City from ID prefix (PUN:/MUM:/NSK:) | Done | Journey derives and cross-checks city; mixed cities rejected |
| Optional additions only (O3 display, O4 safety_factors, miles/variants, clarification_question) | Done | Plus next_departures, accessibility.is_known, error, latest_safe_departure; config.privacy (1.4.0); 1.5.0 adds three new support schemas only (no field of an existing schema changed) |

## Section 8 – Orchestrator

| Item | Status | Note |
|---|---|---|
| State keys request … deadline | Done | Plus transit_scores, latest_safe_departure, next_bus_rule, error, listened, audio_url, started |
| 1. Start: form built in code; text/voice to Conversation | Done | Text and voice go through the listen node (ASR, translation) first |
| 2. Clarify: return status clarify | Done | |
| 2. Clarify: save partial parse in Redis, merge the answer | Done | |
| 3. Route planner | Done | One retry after a cold-OTP timeout (R3); also records OTP leg shapes |
| 4. Parallel fork: Last-mile ‖ transit scoring (crowd + delay) | Done | Answers reused by finish_scoring (tested: one crowd call per request) |
| 5. Finish scoring (fare, eta, safety, aggregate) | Done | |
| 6. Next-bus and What-If | Done | |
| 7. Decision and explanation | Done | decision node (rules + template) then the explain node (LLM wording with the number check) in parallel with display |
| 8. Display fields, response, persist | Done | Then the speak node (spoken reply when voice replies are on). Persisting is synchronous in the route (C8) |
| Node wrapper: own timeout, catch, fallback, warning, timings | Done | `orchestrator/timing.py guarded()` |
| Timeouts from the section 12 budget | Partial | Configurable in .env; the conversation LLM gets LLM_TIMEOUT_MS (1500) + 300 ms, not 600 ms (C11) |
| Global 1.8 s deadline skips optional work | Done | Skips next_bus_what_if and display; the explain node keeps the template with < LLM_EXPLAIN_MIN_MS left; restarts after ASR/translation, capped by TOTAL_DEADLINE_MS (5.5 s). Measured: on form requests the explain node now usually gets its LLM answer (~1.3 s) inside the deadline (R18) |
| Status error only when there is no candidate | Done | routing_unavailable / no_route / outside_service_area |
| timing.py budgets, logging with request_id (section 9, Agent 1) | Done | request_id bound for the whole run |

## Section 9 – Agents, step by step

**Agent 1 Orchestrator:** Done (see section 8).

**Agent 2 Conversation and constraint: Done** – voice, Hindi and Marathi through the orchestrator's listen node; spoken replies through its speak node.

| Step | Status | Note |
|---|---|---|
| 1. ASR for voice | Done | `asr.py`: Gemini by default (transcript + English in one call, ~2.2 s), ASR_URL for Whisper / AI4Bharat; reads only this server's signed uploads; confidence < ASR_MIN_CONFIDENCE asks to type |
| 2. Translate keeping place names | Done | `translate.py`: Devanagari → English with digits and place names kept; LLM by default, TRANSLATE_URL for IndicTrans2; failure → original text + translate_failed |
| 3. LLM with JSON schema, Pydantic validation | Done | Gemini 3.5 Flash-Lite, response_json_schema; on 503/429 one retry then gemini-3.1-flash-lite, all inside one deadline; median ~1.4 s, so the 600 ms budget is not met (C11) |
| 4. Resolve places (gazetteer trigram, geocoder, landmarks) | Done | Exact / fuzzy / ambiguous → question; landmark words dropped; personal places asked. Gazetteer is a 46-row seed until D5 arrives |
| 5. Soft wishes → weights; saved defaults; night profile | Done | weights.py: high ×3, low ×0.2, renormalised; sliders win. Saved `night_mode` (on/off/auto) now read (see 10.3) |
| 6. Hard limits never invented; min_p_on_time only with arrive_by | Done | evidence.py checks every number/time with its unit in the user's (or translated) words |
| 7. Missing origin/destination → one question | Done | |
| 8. Confidence | Done | LLM confidence × weakest place match × 0.9 if a limit was dropped |
| (extra) Spoken reply (Document 1 TTS) | Done | `tts.py`: gTTS by default (en/hi/mr), TTS_URL to swap; failure → text only + tts_failed (R15) |

**Agent 3 Route planner: Done**

| Step | Status | Note |
|---|---|---|
| 1. OTP on GTFS + OSM | Done | Synthetic demo GTFS for Pune on the real Pune OSM extract; real PMPML feed not loaded (D1) |
| 2. Mode sets walk, bus, metro, train, mixed, CAR → cab and auto | Done | |
| 3. depart_after and arrive_by | Done | Extra backwards search from arrive_by |
| 4. Next 3 departures for the best transit options | Done | `next_departures`, with a page top-up |
| 5. Dedupe identical ordered legs | Done | |
| 6. Journey with prefixed IDs | Done | |
| 7. Cap at 30; no LLM | Done | Leg shapes recorded for the polyline (`shapes.py`) |
| Document 2 output `{candidates, engine, engine_version}` | Partial | `run()` still returns `list[Journey]` (C3) |

**Agent 4 Last-mile: Partial**

| Step | Status | Note |
|---|---|---|
| 1. First/last walk from OSM walking routes | Done | OTP WALK, with a straight-line × detour fallback; auto rides record OTP CAR shapes |
| 2. Accessibility from PostGIS | Partial | Code and table (migration 0003) done; no OSM data loaded, so always "unknown" (step_free false) |
| 3. Auto variant over max_walk_m, kept separately | Done | |
| 4. One lastmile batch, one fare batch | Done | Inputs nearest_auto_stand_m, weather and is_holiday are always null/false (D11, D7) |
| 5. first_mile, last_mile, variants as in Document 2 | Done | |

**Agent 5 Scoring: Done** – one batch per model; stub on failure or timeout; never drops a journey; 10.2 inputs (weather always null, holidays empty); split into transit and finish phases for the parallel fork; crowd and safety read through the Redis cache when the model is not on its stub.

**Agent 6 Next-bus and What-If: Done** – all 7 steps, unchanged. The plan's next 3–4 trips, the what-if times (+20, peak, after peak) and the latest-safe steps are scored together, one batch per model (crowd bypasses the cache). Rule in next_bus_rule.py with a reason code per failed condition; without live positions reason_code is estimate_from_schedule and live_bus_missing is added. Peak windows for Mumbai and Nashik are assumptions to confirm with the ML person. Approximation: what-if and latest-safe move the journey in time without asking OTP again.

**Agent 7 Decision and explanation: Done**

| Step | Status | Note |
|---|---|---|
| 1. Filter (over_budget, too_late on p50 arrival, over_walk_limit, low_on_time_prob) | Done | Unknown fares handled (R1) |
| 2. Pareto on six criteria; logged, not in removed | Done | |
| 3. Min-max normalise (all equal → 0) | Done | |
| 4. Score formula | Done | Exactly the guide's formula |
| 5. Rank, then /predict/rank (stub keeps order) | Done | |
| 6. Reason codes | Done | step_free never appears while accessibility is unknown |
| 7. Facts in code → LLM → number check → template fallback | Done | `explain.word()` in the explain node; number check covers ASCII and Devanagari digits, plus script and length checks. On form requests the LLM wording now usually fits (3 of 4 demo runs; the other hit the deadline → template + `llm_explain_failed`) |
| 8. Nothing passes: closest options + named limit | Done | Ranked closest-first, so scores are not in descending order |

**Agent 8 Booking: Done** – unchanged. Demo only, no payment code. The plan must be the user's own and still stored (else 404 plan_expired); the journey must be one of its recommendations. Ticket valid 10 min before departure to 60 min after arrival; QR `TKT|booking_id|journey_id`; transit fares × passengers, auto/cab per vehicle (3 / 4 seats). DEMO_MODE off → 503 booking_unavailable. Ended journey → 410.

**Agent 9 Monitoring and feedback: Partial**

| Step | Status | Note |
|---|---|---|
| 1. Feedback rows without user id, city from route_id prefix | Done | |
| 2. Live events → alerts for active bookings | Done | Active = confirmed, inside the ticket window, a not-yet-arrived leg on the route. < 3 min: none; 3–9: info; ≥ 10: rebook. Same unread message not repeated. In the user's language. No poller: events come only through the endpoint |
| 3. FCM push, GET /v1/alerts | Partial | FCM HTTP v1 client behind FCM_ENABLED (off: needs the frontend person's Firebase project); device tokens stored; push sent after the answer. Alerts can be marked read (POST /v1/alerts/{id}/read) and are deleted after the ticket window (R16 fixed) |
| 4. Nightly export for the ML person | Done | Worker 00:30 IST: `crowd_feedback_YYYY-MM-DD.csv` and anonymised `route_choices_YYYY-MM-DD.csv` (date + hour, weights, modes; three guards against id columns); Drive copy by `.\tasks.ps1 push-feedback` (rclone). trip_ratings not exported (C14) |

## Section 10 – ML integration

### 10.1 Model client

| Item | Status | Note |
|---|---|---|
| One class, USE_STUB_<MODEL> flag per model | Done | |
| POST /predict/{model} {items}, validate against contracts/models output schema | Done | Also checks that the item count matches (M1) |
| Any failure → stub, logged | Done | |
| Timeout 300 ms per batch | Done | Hard limit on the whole call plus a 30 s hold after a connection failure (B1) |
| model_call_log rows with model_version | Done | Written by /v1/plan from the per-request client; empty batches skipped; cache hits recorded with the cached version |
| Warning codes crowd/delay/safety/fare_is_estimate; eta → traffic_unavailable; lastmile → is_estimate | Done | Also for a remote answer under a stub model_version (the `ml` placeholder, or the ML server's rules fallback): `ModelResult.stub_version`, the stub's warning code, never cached (B7 fixed). So in Docker with the placeholder, fare now carries `fare_is_estimate` too |
| model_version into ScoredJourney.model_versions | Done | |
| (extra) Redis cache for crowd and safety | Done | Read before the call, write after a real answer; an entry is served only under the expected version: registry.json's current one (re-read on change), else the version this process saw answer, else none (a fresh process trusts nothing until the model answered) (B7 fixed); Redis failure = miss + 30 s hold |

### 10.2 Model inputs

| Model | Status | Note |
|---|---|---|
| crowd (Agent 5) | Done | Headway gaps, bus_type, holidays from DB; live_delay 0; weather null |
| crowd (Agent 6, next trips) | Done | One batch with the what-if items; bypasses the cache |
| delay | Done | |
| eta | Partial | api_eta_min always null (no traffic client), so traffic_unavailable is always set |
| safety | Done | Stops plus OTP leg geometry for walk/road segments where the route planner recorded one |
| lastmile | Partial | nearest_auto_stand_m, weather, is_holiday always null/false |
| fare | Done | |
| rank | Done | Called once by Decision with user_id |
| feature_list.json per model (M2) | Partial | `scripts/check_features.py` classifies every feature (sent / derived / ml_side / contract_change / missing) and compares the bundle's schemas with contracts/models; no feature_list.json received yet |

### 10.3 Aggregation rules (`app/agents/scoring/aggregate.py`)

| Rule | Status | Note |
|---|---|---|
| time_min_p50: walk at 80 m/min + waits + transit + delay_p50 + road eta_p50 | Done | Also adds timetable gaps between legs (transfer waits) |
| time_min_p90: same with p90 | Partial | Auto/cab mile waits use wait_p50 (MileLeg has no wait_p90) |
| slack_min: arrive_by − scheduled arrival, else DEFAULT_SLACK_MIN | Done | |
| p_on_time: minimum over transit legs; road-only curve through (p50, 0.5), (p90, 0.9), clipped 0.02–0.98 | Done | |
| total_cost_inr: every paid leg incl. last mile; estimate if any is | Done | A leg with no price makes the cost unknown (R1) |
| crowd: worst transit leg; cab-only Low, 0, seat 1 | Done | No answer at all → Medium 0.5 (extension) |
| safety_score: lowest of stops and segments | Done | Factors kept as safety_factors (O4) |
| walk_m sum; step_free only if all; worst footpath | Done | |
| Night mode: sunset or override; safety gets real time; night profile without user weights | Done | `ui_overrides.night_mode` true wins; otherwise the saved `user_preferences.night_mode`: on, off, or auto (sunset). `false` counts as "no override", because the app sends false whenever its toggle is off (fixtures); a per-request "off" would need a contract change |
| Metro/rail rule table, marked estimate (O6) | Done | |

### 10.4 / 10.5

| Item | Status | Note |
|---|---|---|
| Switch procedure (registry.json, comparison, staging) | Partial | Tools done: `scripts/compare_models.py` (stub vs real on the ML test cases: metrics, p90 latency ≤ 200 ms per 30, fallback check), `check_features.py`, `sync_models.ps1` (with one-step rollback), `docs/ML_HANDOVER.md`; /v1/models/status reads registry.json. No real model or registry.json received. Every sync (switch and rollback) now flushes `crowd:*` and `safety:*` (`flush_model_cache.py`, also `.\tasks.ps1 flush-model-cache`), documented in ML_HANDOVER sections 4 and 5 (B7 fixed) |
| export_feedback.py nightly to Drive | Done | Worker 00:30 IST into EXPORT_DIR; the Drive copy is `.\tasks.ps1 push-feedback` (rclone on the host, needs the Drive remote) |

## Section 12 – Latency and fallbacks

| Budget row | Target | Configured timeout | Status |
|---|---|---|---|
| Conversation | 600 ms | LLM_TIMEOUT_MS 1500 + 300 ms place lookups (BUDGET_CONVERSATION_MS 600 applies to the form path only) | Partial: no Gemini model answers under ~1.1 s (C11) |
| Route planner | 400 ms | 400 ms + one retry up to 1000 ms | Done (measured ~150 ms warm) |
| Last-mile + scoring | 500 ms | 500 ms shared by fork and finish | Done (measured ~45 ms on stubs + placeholder fare) |
| Next-bus and What-if | 200 ms | 200 ms | Done (~12 ms on stubs) |
| Decision and explanation | 300 ms | 300 ms for the decision; the LLM wording waits up to LLM_TIMEOUT_MS, never past the deadline | Done (decision ~0 ms; wording ~1.3 s) |
| Total under 2 s | 2 s | deadline 1.8 s; ASR/translation on top, total cap 5.5 s | Partial: form requests meet it (demo, Docker, real OTP: 1.42–1.80 s over 4 runs; planning itself ~0.2 s, the rest is the LLM wording: R18); text requests spend ~1.4 s in the parse alone; voice ~2.2 s ASR + planning, up to 5.5 s (R13) |
| (extra) ASR, translation, spoken reply | – | ASR_TIMEOUT_MS 3000, TRANSLATE_TIMEOUT_MS 1500, TTS_TIMEOUT_MS 2500, all inside TOTAL_DEADLINE_MS | Done |

| Speed tip | Status |
|---|---|
| Batch calls | Done |
| Run last-mile and transit scoring in parallel | Done (also explain ‖ display) |
| Cache crowd/safety per segment and hour in Redis | Done: real model answers only; worker job `warm_model_cache` at :50 before each peak hour; its entries live until the end of the warmed hour (B6 fixed) |
| Return ranked list first, stream explanation | Later (now the main lever for form latency: R18) |
| Keep OTP warm | Done: one transit query at start-up; the route planner retries once after a 400 ms timeout (R3) |

| Fallback row | Status | Note |
|---|---|---|
| ML endpoint down/slow → stub + warning | Done | Hard 300 ms limit; 30 s hold after a connection failure (B1) |
| Traffic API down → scheduled time + traffic_unavailable | Done | No traffic client, so always this path |
| LLM parse fails → clarify or sliders, llm_parse_failed | Done | No-LLM reading of "from X to Y", else one simple question; sliders still apply |
| LLM explanation fails / numbers mismatch → template | Done | Warning `llm_explain_failed` (seen in 1 of 4 demo runs) |
| No routes pass → closest options + failed limit | Done | |
| Live bus missing → headways, live_bus_missing | Done | Timetable departures; reason_code estimate_from_schedule |
| OTP down → status error with retry message | Done | |
| (extra) ASR fails → ask to type, asr_failed | Done | Also when voice is off or no ASR is configured |
| (extra) Translation fails → original text, translate_failed | Done | The parser LLM reads Hindi/Marathi directly |
| (extra) TTS fails → text only, tts_failed | Done | |
| (extra) LLM overloaded (503/429) → one retry, then fallback model | Done | Within the caller's deadline; otherwise the usual fallback |
| (extra) Redis cache down → miss | Done | 100 ms per Redis call, then 30 s without the cache |

## Section 13 – Security and privacy

| Item | Status | Note |
|---|---|---|
| JWT access 15 min + refresh tokens | Done | Refresh jti whitelisted in Redis |
| Rate limit in deps.py | Done | |
| CORS limited to the app origin | Partial | Configurable list; defaults are localhost dev origins |
| Secrets only in .env | **Not met** | The blanked `.env.example` is committed (`8756c30`), but the real Gemini key is still in history (`bc89b29`) on `origin/main`, `.env` holds the same key, and it still works (the live tests answered with it today): **not rotated** (R12). The image never contains `.env` (`.dockerignore`); CI uses no secrets |
| HTTPS in production | Later | No deployment yet; compose publishes database ports (R19) |
| Store only phone_hash | Done | users has no phone column; logs show an 8-character hash prefix |
| Locations out of logs (rounded to 3 decimals) | Done | `PrivacyFilter` (R2): coordinates cut to 3 decimals and every URL `q=` value replaced by its length (`q=<5 chars>`), in every logger (uvicorn access log, httpx, errors); the conversation logs a failed place lookup by length only |
| crowd_feedback and route_choices carry no user id | Done | Also in the nightly export (column guard) |
| Voice files expire in 24 h | Done | Worker job and the API's own hourly sweep; signed URLs expire (R5) |
| Delete my data | Done | DELETE /v1/me: users, preferences, device token, plan_requests + plan_results, bookings + alerts + ratings, voice files, refresh tokens, drafts, rate counters; crowd_feedback, route_choices and model_call_log stay (no user id) |
| DPDP: consent, purpose, deletion | Partial | /v1/config `privacy` and DELETE /v1/me exist; consent is not recorded server-side; Hindi and Marathi texts need a native review |
| Label safety, crowd, seat chance, cab/auto fares as estimates | Done | In-process stubs and stub-version answers behind /predict alike (B7 fixed) |
| (extra) Internal routes | Done | /internal/live-events needs X-Service-Token (constant-time compare); empty token = switched off (503) |
| (extra) Container | Done | Non-root user (uid 10001), code root-owned; data as volumes |

## Section 15 – Test levels

| Level | Status | What exists |
|---|---|---|
| Unit | Done | 704 tests: decision logic, aggregate rules, sunset, schemas, stubs, route planner and leg shapes, last-mile, orchestrator wrapper, next-bus rule and what-if, conversation, explanation number check, language clients and LLM retry, ticket rules, worker schedule, FCM, model cache, feedback export, compare_models, check_features, demo scripts |
| Contract | Done | 131 tests: stubs vs contracts/models, agent schemas current, fixtures vs schemas (now incl. alert_read, device_token_request, delete_me_response), plan fixtures equal the API shape |
| Integration | Done | 163 offline + 5 live: agent chains, orchestrator graph, /v1/plan, auth, places, feedback, booking, alerts, retention jobs, Delete my data, migrations, real OTP, model cache on real Redis, startup |
| Language (ML evaluation set) | Partial | Live tests: one Marathi and one Hindi request through the real translator and parser, and a Marathi voice round trip; the ML person's evaluation set has not been received |
| End-to-end | Done | Section 15 story: Metro + auto at Rs 120 removed, Bus 125 + walk rank 1, under 2 s |
| Explanation (every number in text is in the facts) | Done | `tests/unit/test_explain_llm.py` with a fake LLM; optional live test |
| API: auth, rate limit, retry with the same request_id | Done | |
| API: booking after plan expiry | Done | `tests/integration/test_booking.py` |
| CI pipeline | Done | `.github/workflows/ci.yml`: ruff, format, mypy, contracts, migrate + seed, pytest with Postgres/PostGIS and Redis and coverage, image build + non-root check. Locally in the container: 993 pass, 89 % coverage. GitHub run status not checked here |
| Live tests opt-in | Done | `-m "not live"` by default, `--strict-markers`; 503/429/timeouts skip with a reason (`tests/live.py`) |

## Section 16 – Week plan

| Week | Status | Detail |
|---|---|---|
| 1 | Done | Repo, schemas and export, model contracts, 7 stubs and model client, FastAPI + health + compose, tables and feedback endpoint, auth and /v1/config, frontend fixtures. ML sign-off not recorded (C1) |
| 2 | Done | OTP, routing_client, route planner and dedupe, load_gtfs and headways, last-mile with walking and fare stub, gazetteer and /v1/places/suggest, voice upload |
| 3 | Done | Scoring and aggregate rules, filter, Pareto, ranking, form-mode /v1/plan end to end on stubs, unit tests, orchestrator graph |
| 4 | Done | Conversation agent (en/hi/mr), constraint parsing with the evidence check, clarification with Redis partial, Next-bus and What-If |
| 5 | Done | Committed in `8756c30`: explanation in en/hi/mr with the number check, ASR, translation and TTS, booking demo, alerts, preferences, retention worker, Delete my data, DPDP notice |
| 6+ | Partial | Done: nightly export, Redis caching and warm-up, ML hand-over tools (compare, feature check, sync, guide), Docker for api/worker/tests/ML placeholder, CI, OTP route geometry, LLM retry and fallback model. Not started: real models (waiting for the ML person), latency work (streamed explanation), Mumbai and Nashik (city boxes and peak windows only), the ranker |

## Section 18 checklist

| Item | Status | Note |
|---|---|---|
| Repo, folders and .env.example created | Done | Missing files listed in section 3 (time.py, load_fares.py, traffic_client, holidays loader) |
| Contracts signed off by both people | Partial | Files exist; 1.4.0 committed, 1.5.0 in the working tree; no record of the ML person's or frontend person's approval (C1) |
| All stubs return the correct format and pass contract tests | Done | |
| Model client with fallback and model_call_log | Done | Estimate labels behind the placeholder fixed (B7) |
| Database migrations, seed and GTFS load working | Done | Migrations 0001–0005 committed and at head; the api container migrates on start; seed and loaders work |
| Orchestrator runs end to end on stubs | Done | |
| Filter, Pareto and ranking covered by unit tests | Done | |
| Next-bus rule and What-If outputs working | Done | |
| Explanation numbers verified against facts in en, hi, mr | Done | LLM text checked (Devanagari digits too); template otherwise |
| Feedback endpoint live; nightly export tested | Done | Export tested on Postgres, including "no user id" |
| Auth, rate limit and demo booking with the Demo label | Done | is_demo always true |
| Latency under 2 seconds on the demo request | Done | 1.42–1.80 s (form, Docker, real OTP); little margin left (R18); text and voice requests do not meet 2 s (R13) |
| Open items O1–O7, M1, M2 closed | Partial | See below |

## Open items (section 17)

| Item | Status | Note |
|---|---|---|
| O1 Form input, same request_id for answers, partial kept 10 min | Done | |
| O2 /v1/book carries request_id | Done | |
| O3 Display fields | Done | Polyline from OTP leg geometry (same encoded format) |
| O4 metrics.safety_factors | Done | In code and contract; PR approval not recorded |
| O5 Warning code list | Partial | 12 codes in `KNOWN_WARNING_CODES` (the 7 agreed + fare_unknown, llm_explain_failed, asr_failed, translate_failed, tts_failed) and 6 orchestrator `*_fallback` codes, all emitted. The 5 new ones are documented by the backend only; the frontend person's agreement is not recorded |
| O6 Rail crowd rule | Done | |
| O7 Support endpoints | Done | Plus device-token, DELETE /v1/me and alert read, all with contracts and fixtures since 1.5.0 (C9) |
| M1 Items list in input order | Done (backend side) | Client checks schema and length; `compare_models.py` checks it against the real server; ML confirmation not recorded |
| M2 feature_list.json per model | Partial | Backend checker ready (`check_features.py`); no feature_list.json from the ML person yet |

---

## Bugs, risks, golden-rule issues and contract differences

### Bugs

| # | Where | Problem | Effect |
|---|---|---|---|
| B1 | `app/clients/model_client.py` | **Fixed 2026-11-15.** Whole call under a hard MODEL_TIMEOUT_MS; 30 s hold after a connection failure | With USE_STUB_FARE=false and no ML server the first call per 30 s still pays 300 ms (in Docker the `ml` placeholder answers in ~5 ms) |
| B2 | `Makefile`, `tasks.ps1` | **Fixed 2026-11-15.** `scripts/seed_db.py` and `scripts/run_demo.py` exist | |
| B3 | `app/agents/last_mile/accessibility.py` | **Fixed 2026-11-15** (table): migration 0003 creates `osm_walkways` | Still no OSM data loaded, so accessibility stays unknown |
| B4 | `app/agents/orchestrator/timing.py` (by design, documented) | **Open.** A timed-out agent keeps running in its worker thread and can use clients after they were closed; the same holds for a timed-out gTTS thread | Log noise and wasted work after timeouts |
| B5 | local `.env` (not in Git) | **Open.** ASR_URL, TTS_URL and TRANSLATE_URL are still `http://localhost:9100/9200/9300`. The Docker containers read the same `.env`, where `localhost` is the container itself, so the problem now exists there too | Typed Hindi/Marathi requests try a dead translator (up to 1.5 s, then translate_failed); voice would fail if switched on. Fix: empty the three keys in `.env` |
| B6 | `app/agents/scoring/warm_cache.py` + `clients/model_client.py` | **Fixed 2026-11-26.** The warm-up passes `min_ttl_s` = time left until the end of the warmed hour (`entry_ttl_s`); the client stores `max(section 5 TTL, min_ttl_s)`, so a crowd entry written at 07:50 lives 70 min (safety keeps 6 h) | Tested in unit tests and on real Redis (warm-up integration test) |
| B7 | `app/clients/model_client.py`, `deploy/ml_placeholder.py` | **Fixed 2026-11-26.** (a) A remote answer whose model_version is in `app.stubs.MODEL_VERSIONS` gets the stub's warning code and is neither cached nor served from the cache; (b) a cache entry is served only under registry.json's current version (`app/data/registry.py`, re-read when the file changes), else the version this process saw answer, else not at all; a server/registry mismatch is logged; (c) `scripts/flush_model_cache.py` runs in every `sync_models.ps1` (switch and rollback) and is in ML_HANDOVER. Was: (a) An answer from the `ml` placeholder (rule stubs behind /predict) has `used_stub=False`: crowd/delay/safety lose their `*_is_estimate` warning and crowd/safety answers are cached as real model answers (1 h / 6 h). (b) The stale-version guard only works after the process has seen one fresh answer (`live is None` accepts every entry), so after a restart, a model switch or a rollback, older entries are served under the old model_version until a cache miss happens | Not hit today (crowd, delay, safety run on in-process stubs; fare carries its own is_estimate). Hit as soon as someone sets USE_STUB_CROWD/SAFETY=false against the placeholder, as `docs/ML_HANDOVER.md` describes, and for up to 6 h after the switch to the real model. Fix: treat answers whose model_version is a stub version (`app.stubs.MODEL_VERSIONS`) as stub (warning, not cached), and flush `crowd:*`/`safety:*` in the switch and rollback steps |

### Risks

| # | Risk | Where |
|---|---|---|
| R1 | **Fixed 2026-11-15.** Unknown fare is never shown as Rs 0 or "cheapest" | `scoring/aggregate.py`, decision |
| R2 | **Fixed 2026-11-15** for locations (3 decimals in every log line); **fixed 2026-11-26** for the search text: every URL `q=` value is logged as its length only | `core/logging.py` (`PrivacyFilter`); `conversation/geocode.py` |
| R3 | **Fixed 2026-11-15.** OTP warm-up and one route-planner retry | `orchestrator/nodes.py` |
| R4 | **Fixed 2026-11-15.** Feedback needs the Bearer token, 20 calls/hour | `api/routes_feedback.py` |
| R5 | **Fixed 2026-11-16.** Voice files deleted after 24 h | `data/voice_store.py`, `app/worker.py` |
| R6 | **Fixed 2026-11-15.** Weak JWT_SECRET refused outside the local demo | `core/config.py`, `app/main.py` |
| R7 | **Open.** With DEMO_MODE=false the real OTP is written to the log in plain text (TODO until an SMS client exists) | `api/routes_auth.py:113` |
| R8 | **Fixed 2026-11-16.** Retention worker | `app/worker.py`, `app/data/retention.py` |
| R9 | **Fixed 2026-11-24.** Dockerfile, compose `api` (migrates on start) and `worker`, health checks, `ml` profile, CI | `deploy/`, `.github/workflows/ci.yml` |
| R10 | **Open.** LangGraph imports `ormsgpack`, which Smart App Control blocks; a placeholder makes import work; any future checkpointer would fail on this PC (not in Docker) | `orchestrator/_compat.py` |
| R11 | **Open.** Weather is always null and holidays/auto stands/fare rules are empty, so models see fewer features than the contracts allow | weather_client, missing loaders and data |
| R12 | **Open, partly addressed.** The blanked `.env.example` is committed, but the Gemini key is still in history (`bc89b29`) on `origin/main`, `.env` uses the same key, and it still answers: it was not rotated | Rotate in Google AI Studio and put the new key only in `.env`; optionally rewrite history |
| R13 | **Open.** The LLM parse takes ~1.4 s (600 ms budget), so text requests run past 2 s; voice adds ~2.2 s ASR (cap 5.5 s); a spoken reply after voice input often misses the 5.5 s cap | `orchestrator/timing.py`, section 12 |
| R14 | **Open, reduced.** Gemini availability: 503 overload now gets one retry and the fallback model inside the deadline; quality still drops when both fail; 1 of 5 live tests skipped today (busy) | `clients/llm_client.py` |
| R15 | **Open.** gTTS uses Google Translate's unofficial endpoint (no SLA) and pins click < 8.2 | `clients/tts_client.py`, requirements.txt |
| R16 | **Fixed 2026-11-26.** POST /v1/alerts/{id}/read (own alerts only, others 404; contract `alert_read.json`, fixture, note in tests/fixtures/README.md); worker job `purge_alerts` deletes alerts whose booking's ticket window has ended | `agents/monitoring/alerts.py`, `api/routes_alerts.py`, `data/retention.py`, `app/worker.py` |
| R17 | **Fixed 2026-11-24.** Week 4–5 work and migrations 0004–0005 committed (`8756c30` and later) and pushed; working tree clean | |
| R18 (new) | Form requests now spend most of the 2 s on the LLM explanation: planning ~0.2 s, Gemini wording ~1.3 s, total 1.42–1.80 s over 4 demo runs; one run hit the 1.8 s deadline and fell back to the template. A slower Gemini day pushes every form request to the deadline. Streaming the explanation after the ranked list (section 12 tip, "Later") would bring form requests back to ~0.2 s | `decision/explain.py`, `orchestrator/graph.py` |
| R19 (new) | `docker-compose.yml` publishes Postgres (5432, default password `travel`), Redis (6379, no password), OTP (8080) and the ML placeholder (9000) on every host interface, also in the "prod-like" `-f docker-compose.yml` mode. Fine on a laptop; not safe on a shared network or a server | `docker-compose.yml` |
| R20 (new) | The crowd key (route, stop, hour, day type) ignores direction, trip, stop_sequence and the trip's own gaps; the warm-up stores an hour-start answer with `trip_id` null. Once the real crowd model tells trips or directions apart, every request in that hour gets the first cached answer. This follows the guide's key, so it is a design limit rather than a bug | `data/model_cache.py`, `scoring/warm_cache.py` |

### Golden rules

| Rule | Status | Note |
|---|---|---|
| 1. Never depend on a trained model | Kept | Every model has a stub; all 7 tested; the ML placeholder serves the same stubs over HTTP. Language services have fallbacks too |
| 2. Deterministic routing/filter/scoring/ranking; LLM only parses and words | Kept | The LLM parses, words the explanation, translates and transcribes; its parse is validated and every hard limit checked; its explanation is used only if every number is in the facts |
| 3. contracts/ change only by a PR both approve | **Not evidenced** | Every contract change so far went straight to `main` (latest committed: the 1.4.0 bump in `8756c30`); the 1.5.0 bump (three new support schemas, version field of all 20 files) is in the working tree and should go through a PR approved by the ML and frontend people |
| 4. A failed model/API/LLM never kills a request | Kept | Model, cache, OTP retry, LLM parse (now with retry + fallback model), explanation, ASR, translation, TTS and push all fall back (tested); only "OTP down" ends in status error |
| 5. Conventions (+05:30, _m/_min/_inr, prefixes, en/hi/mr, model_version) | Kept | Times normalised to +05:30 rather than rejected. Estimate labelling now also behind the placeholder (B7 fixed) |

### Code differs from the contracts or the documents

| # | Difference | Kind |
|---|---|---|
| C1 | No sign-off record for contracts/models and contracts/agents | Process |
| C2 | Additions after Document 2: next_departures, accessibility.is_known, polyline and display fields, safety_factors, error, clarification_question, latest_safe_departure, config.privacy | Additive, optional (allowed) but not approved on record |
| C3 | Route planner returns `list[Journey]`, not `{candidates, engine, engine_version}` | Internal interface (unchanged) |
| C4 | 11 warning codes beyond the O5 list: 6 `*_fallback` plus fare_unknown, llm_explain_failed, asr_failed, translate_failed, tts_failed | Additive; documented in the frontend guide by the backend only |
| C5 | **Fixed 2026-11-15:** migration 0002 adds `included_km` and `max_fare` to fare_rules; load_fares.py still to come | Schema |
| C6 | **Fixed 2026-11-24.** Journey polyline built from OTP legGeometry (same field and encoding) | Display |
| C7 | /v1/plan responses send every field (nulls included); the frontend fixtures match | Shape in sync |
| C8 | Persisting the plan is synchronous in the route, not "asynchronously" (section 8 step 8) | Behaviour; about 10–20 ms (unchanged) |
| C9 | **Fixed 2026-11-26** for the app: `device_token_request.json` and `delete_me_response.json` (contract 1.5.0) with fixtures in tests/fixtures/api/ and notes in tests/fixtures/README.md. The internal LiveEvent body still has no contract (service-to-service, hidden from OpenAPI) | Contract (approval pending, C1) |
| C10 | Tables not in the guide's section 5: `device_tokens`, `bookings.journey`; booking fixtures' `valid_to` 09:50 to match the 60-minute rule (now committed) | Additive schema / fixture values |
| C11 | Budgets differ from section 12: the conversation parse waits up to 1.5 s (not 600 ms); ASR, translation and TTS are outside the 2 s total, capped at 5.5 s | Latency design |
| C12 | Booking `total_cost_inr` for several passengers multiplies transit fares and counts autos/cabs per vehicle; Document 2 shows only the one-person case | Rule not in the documents |
| C13 (new) | Cache warm-up runs at :50 before each peak hour, not "nightly" as in the guide (section 11 step 7 / section 12), because crowd entries live 1 h | Schedule (documented in `worker.py`) |
| C14 (new) | The nightly export carries crowd taps (D10) and route choices (D16) but **not trip ratings**, which Document 1 lists under D16 ("sliders, chosen routes, ratings"); route choices are cut to date + hour and drop request_id (privacy) | Export content vs Document 1; agree with the ML person |

---

## What still depends on teammates

| Needed from | What | Blocks |
|---|---|---|
| ML person (data) | **D1** real PMPML GTFS (then BEST and Nashik) | Routing runs on a synthetic demo feed; the OTP graph, stops, routes and headways must be rebuilt from it |
| ML person (data) | **D4** fare tables as CSV | `scripts/load_fares.py` and the fare_rules table; the fare stub uses hard-coded tariffs until then |
| ML person (data) | **D5** gazetteer (landmarks, local names, Hindi/Marathi spellings) | Place matching runs on a 46-row seed made by the backend |
| ML person (data) | **D7** holidays, festivals, events | holidays_events loader; is_holiday is always false and event_flag none for crowd, delay and lastmile |
| ML person (data) | **D11** auto stand locations and wait survey | auto_stands loader; nearest_auto_stand_m is always null |
| ML person (models) | Trained models served at /predict (replacing the `ml` placeholder), registry.json, feature_list.json per model (M2), the ~1,000 test cases per model for `compare_models.py`, confirmation of M1 and of the Mumbai/Nashik peak windows, the language evaluation set | Every `USE_STUB_*` stays true; 10.4 switch cannot run (B7, its prerequisite, is fixed) |
| ML person + frontend person | Contract sign-off: contracts/models, the 1.4.0 additions (C2), the 5 new warning codes (O5/C4), the 1.5.0 additions (alert_read, device_token_request, delete_me_response), the booking fixture change (C10), the export content (C14) | Golden rule 3, section 18 "contracts signed off" |
| Frontend person | Firebase project and service-account JSON (FCM_ENABLED, FCM_PROJECT_ID, FCM_CREDENTIALS_FILE); the app sending PUT /v1/me/device-token | Push alerts (Agent 9 step 3) |
| Frontend person / native speakers | Review of the Hindi and Marathi privacy notice; showing consent on first run | DPDP row in section 13 |
| Team (Drive) | rclone remote for the shared Drive (`gdrive:TravelAI/...`) | `push-feedback` and `sync-models` from Drive |

---

## Summary

- **Weeks 1–5 are built, committed and pushed; week 6+ is partly done.** Form, text and voice requests run end to end; since the last audit, journeys get real OTP road and track shapes, crowd/safety/weather are cached in Redis with a peak-hour warm-up, the nightly anonymised export runs, the ML hand-over tools and guide exist, the LLM retries once and switches to a fallback model on overload, and the whole stack runs in Docker with CI. 998 tests: 993 offline pass in the container (89 % coverage), 4 live pass and 1 skips (Gemini busy); ruff, format, mypy and the contract export are clean.
- **Act first:** rotate the leaked Gemini key (R12: still in Git history and still valid); empty ASR_URL/TTS_URL/TRANSLATE_URL in `.env` (B5, now also breaks the containers); commit the 2026-11-26 fixes and put the contract 1.5.0 bump through the approval of golden rule 3.
- **Fixed 2026-11-26:** B6 (warmed entries live to the end of the hour), B7 (stub-version answers are estimates and never cached; cache served only under the registry/live version; flush on every sync), R2 (place-search text logged by length only), R16 (mark read + purge after the ticket window), C9 (contracts and fixtures for device-token and DELETE /v1/me), saved `night_mode` preference used.
- **Fixed since the second audit:** R9 (Docker, CI), R17 (everything committed, migrations included), C6 (real polylines); Agent 9 step 4 (nightly export) and the Redis caching are done; R14 reduced (retry + fallback model). Partly addressed: R12 (blanked file committed, key not rotated).
- **New since the second audit:** B6 (warm-up entries expire 10 min early), B7 (placeholder answers count as real: no estimate labels, cached; stale cache after a model switch), R18 (form latency now 1.4–1.8 s because of the LLM wording), R19 (compose publishes database ports without strong passwords), R20 (coarse crowd key), C13 (warm-up schedule), C14 (trip ratings not exported).
- **Still open regardless of week:** B4, R7 (plaintext OTP outside demo mode), server-side consent record, traffic_client, app/utils/time.py, the loaders (load_fares.py, holidays, auto stands, OSM walkways), and a contract sign-off record (golden rule 3).
- **Waiting for teammates:** real data D1/D4/D5/D7/D11, trained models with registry.json and feature lists, contract sign-off, and the Firebase project (see the section above).
- **Next by plan (week 6+):** stream the explanation after the ranked list (R18), real models one at a time with `compare_models.py` (10.4), Mumbai and Nashik, the ranker.
