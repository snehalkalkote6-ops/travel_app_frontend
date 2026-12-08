# Backend Guide: AI Multimodal Travel Decision Agent

For the backend and AI agents developer. Project: Pune, Mumbai, Nashik. This guide extends Document 2 (agents, contracts, folder structure) and uses the model contracts of Document 1 exactly as written. It is the backend counterpart of the Frontend App Guide. Written 9 Nov 2026.

## 1. Responsibility and boundaries

| Person            | Owns                                                                                                                                                                                                  | Never does                                  |
|-------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------------------|
| **Backend (you)** | FastAPI app, 9 agents, LangGraph orchestrator, model client and stubs, routing engine integration, PostgreSQL and Redis, auth, demo booking, feedback storage, calls to LLM, ASR, TTS and translation | Train models or collect training data       |
| **ML person**     | Data collection, cleaning, training, Google Drive, the /predict/\* endpoints, registry.json, 06_serving_bundle, fare formula, Marathi and Hindi evaluation set                                        | Build agents or the app                     |
| **Frontend**      | The 16 screens, display of the response, local storage                                                                                                                                                | Ranking, filtering, scoring, calling models |

**Golden rules (from Documents 1 and 2)**

1.  Never depend on a trained model. Every model has a stub with the same input and output, so the whole workflow runs on day 1.

2.  Routing, filtering, scoring, ranking and the next-bus rule are plain deterministic Python. The LLM is used only to parse the request and to word the explanation.

3.  Contracts in contracts/ change only by a pull request that both you and the ML person approve. Field names never change silently; a new version (v1 to v2) keeps the old one working.

4.  A failed model, API or LLM never kills a request: use the fallback, add a warning, continue.

5.  Same conventions everywhere: ISO 8601 time with +05:30, distance_km or distance_m, \_min, \_inr, coordinates {lat, lon}, crowd Low/Medium/High with crowd_score 0 to 1, safety 0 to 1 (1 safest), probabilities 0 to 1, IDs prefixed PUN:, MUM:, NSK:, languages en, hi, mr, model_version on every model output.

## 2. System overview

**Request path:** app, then API (auth, rate limit), then the Orchestrator graph (LangGraph), then agents 2 to 7, which call clients (routing engine, model client, traffic, weather, LLM), which use the data layer (PostgreSQL with PostGIS, Redis). Agents 8 and 9 run on user taps and in the background.

| Service                                  | Port | Owner     | Purpose                                                                                                     |
|------------------------------------------|------|-----------|-------------------------------------------------------------------------------------------------------------|
| api                                      | 8000 | You       | FastAPI, orchestrator and agents                                                                            |
| postgres (PostGIS, optional TimescaleDB) | 5432 | You       | Users, requests, bookings, feedback, GTFS-derived tables, gazetteer                                         |
| redis                                    | 6379 | You       | Cache, partial parses, rate limit                                                                           |
| otp (OpenTripPlanner 2)                  | 8080 | You       | Candidate journeys from GTFS and OSM files in routing/                                                      |
| ml-serving                               | 9000 | ML person | /predict/crowd, delay, eta, safety, lastmile, fare, rank. In local development this is off and stubs answer |
| worker                                   | none | You       | Pollers, monitoring events, nightly feedback export, cache warm-up                                          |

| Layer            | Tools                                                                                        |
|------------------|----------------------------------------------------------------------------------------------|
| Language and API | Python 3.11, FastAPI, Pydantic v2, uvicorn                                                   |
| Agents           | LangGraph, LLM with JSON schema output                                                       |
| Routing          | OpenTripPlanner 2 (or a RAPTOR library) on GTFS and OSM                                      |
| Data             | PostgreSQL with PostGIS and pg_trgm, Redis, optional TimescaleDB for history                 |
| Language models  | Whisper or AI4Bharat (ASR), IndicTrans2 (translation), a TTS service, called through clients |
| Jobs             | arq or Celery with Redis                                                                     |
| Quality          | pytest, ruff, mypy, jsonschema                                                               |
| Deploy           | Docker, docker-compose, a cloud VM                                                           |

## 3. Folder structure

This is Document 2's structure; lines marked (+) are additions needed for the frontend.

travel-agent/  
README.md requirements.txt .env.example .gitignore docker-compose.yml Makefile  
contracts/  
models/ crowd, delay, eta, safety, lastmile, fare, rank (.input.json, .output.json)  
agents/ parsed_request.json, journey.json, scored_journey.json, final_response.json  
app/  
main.py  
api/  
routes_chat.py POST /v1/plan  
routes_booking.py POST /v1/book, GET /v1/bookings (+)  
routes_feedback.py POST /v1/feedback  
routes_auth.py (+) OTP login, refresh  
routes_user.py (+) /v1/me/preferences, /v1/config  
routes_places.py (+) /v1/places/suggest  
routes_voice.py (+) /v1/voice/upload  
routes_alerts.py (+) GET /v1/alerts  
routes_admin.py (+) /health, /v1/models/status  
deps.py auth, rate limit  
core/ config.py logging.py errors.py timing.py  
schemas/ request.py journey.py scoring.py response.py common.py  
agents/  
orchestrator/ graph.py state.py  
conversation/ agent.py parser.py asr.py translate.py tts.py geocode.py prompts/  
route_planner/ agent.py otp_client.py dedupe.py  
last_mile/ agent.py walking.py accessibility.py  
scoring/ agent.py aggregate.py  
next_bus_whatif/ agent.py next_bus_rule.py whatif.py peak_hours.py  
decision/ agent.py filter.py pareto.py ranker.py explain.py prompts/  
booking/ agent.py ticket.py  
monitoring/ agent.py alerts.py feedback_store.py  
clients/ model_client.py routing_client.py traffic_client.py weather_client.py llm_client.py  
stubs/ crowd_stub.py delay_stub.py eta_stub.py safety_stub.py lastmile_stub.py fare_stub.py rank_stub.py (+)  
data/ cache.py db.py gazetteer.py holidays.py (+) headways.py (+)  
utils/ time.py geo.py i18n.py sunset.py (+)  
routing/ OTP config, GTFS and OSM paths (data not in Git)  
models_cache/ copy of 06_serving_bundle when running models locally (not in Git)  
frontend/ the app (own README)  
tests/ unit/ contract/ integration/ e2e/ fixtures/  
scripts/ seed_db.py load_gtfs.py build_headways.py load_fares.py export_feedback.py run_demo.py  
docs/ deploy/

Rules: one folder per agent with a single entry function run(input) -\> output; every outside call lives in app/clients/; never delete a stub because it is also the fallback; GTFS, OSM and model files stay out of Git.

## 4. Configuration (.env.example)

| Key                                                      | Meaning                                                                                                         |
|----------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------|
| MODEL_BASE_URL                                           | ML serving URL, default http://localhost:9000                                                                   |
| USE_STUB_CROWD, DELAY, ETA, SAFETY, LASTMILE, FARE, RANK | true uses the stub. Start with all true except FARE=false (Document 2). RANK stays true until the ranker exists |
| MODEL_TIMEOUT_MS                                         | 300 per batch                                                                                                   |
| OTP_URL, REDIS_URL, DATABASE_URL                         | Services                                                                                                        |
| LLM_API_KEY, TRAFFIC_API_KEY, WEATHER_API_KEY            | Keys, never committed                                                                                           |
| ASR_URL, TTS_URL, TRANSLATE_URL                          | Language service endpoints                                                                                      |
| JWT_SECRET, DEMO_MODE, DEMO_OTP                          | Auth. DEMO_MODE=true accepts DEMO_OTP and makes every booking a demo                                            |
| DEFAULT_SLACK_MIN                                        | 15, used for the delay model when the user gave no deadline                                                     |
| CALIBRATED_P_ON_TIME                                     | false until the ML person confirms calibration; shown to the app as show_p_on_time                              |
| CROWD_WEIGHT_THRESHOLD                                   | 0.15, minimum crowd weight for a wait suggestion                                                                |
| MAX_EXTRA_WAIT_MIN                                       | 10 default                                                                                                      |
| WALK_SPEED_M_PER_MIN                                     | 80                                                                                                              |

## 5. Database design (PostgreSQL and PostGIS)

Use Alembic migrations. Create extensions postgis and pg_trgm.

| Table            | Key columns                                                                                                                                        | Purpose                                                                  |
|------------------|----------------------------------------------------------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------|
| users            | id (u\_...), phone_hash, language, created_at                                                                                                      | Account. Store only a hash of the phone number                           |
| user_preferences | user_id, weights (jsonb), max_walk_m (default 800), night_mode (auto, on, off), voice_replies                                                      | Saved defaults used by the Conversation agent                            |
| plan_requests    | request_id, user_id, input_type, language, parsed_request (jsonb), status, latency_ms, warnings (text\[\]), created_at                             | One row per plan call                                                    |
| plan_results     | request_id, response (jsonb), journeys (jsonb), expires_at                                                                                         | Lets booking find the journey. Keep 24 hours                             |
| bookings         | booking_id (b\_...), user_id, request_id, journey_id, passengers, status, is_demo (default true), total_cost_inr, qr_payload, valid_from, valid_to | Demo bookings                                                            |
| route_choices    | request_id, chosen_journey_id, rank_position, weights (jsonb), created_at                                                                          | Which route users pick. Anonymised later for the ranker (dataset D16)    |
| crowd_feedback   | id, city, route_id, stop_id, time, crowd (Empty, Seats, Standing, Packed), could_board, created_at                                                 | **No user id.** The ML person's main crowd training data (D10)           |
| trip_ratings     | booking_id, stars, created_at                                                                                                                      | Satisfaction metric                                                      |
| alerts           | id, booking_id, type, message, suggested_action, read, created_at                                                                                  | Agent 9 output                                                           |
| model_call_log   | id, request_id, model, model_version, used_stub, latency_ms, error, created_at                                                                     | Monitoring; a hypertable if TimescaleDB is used                          |
| stops            | stop_id (PUN:S_2231), city, name, name_hi, name_mr, geom, stop_type (college, it_park, station, other)                                             | From GTFS, also gives names to the frontend                              |
| routes           | route_id, city, short_name, mode, bus_type                                                                                                         | From GTFS                                                                |
| headways         | route_id, stop_id, hour, day_type, median_gap_min                                                                                                  | Precomputed from stop_times. Feeds prev_bus_gap_min and next_bus_gap_min |
| gazetteer        | id, city, name_en, name_hi, name_mr, aliases (text\[\]), kind, geom                                                                                | Landmark search (dataset D5), trigram indexed                            |
| auto_stands      | id, city, name, geom                                                                                                                               | nearest_auto_stand_m for the last-mile model (D11)                       |
| fare_rules       | city, mode, base_fare, per_km, night_pct, min_fare, effective_date                                                                                 | Input to the fare stub (D4)                                              |
| holidays_events  | date, city, kind, name, event_flag                                                                                                                 | is_holiday and event_flag (D7)                                           |

**Redis keys:** crowd:{route}:{stop}:{hour}:{daytype} (1 h), safety:{entity}:{hour} (6 h), weather:{city}:{hour} (1 h), partial:{request_id} (10 min, for clarification), journeys:{request_id} (2 h), geocode:{normalised_query} (24 h), rate:{user_id}:{minute}.

**Retention and privacy:** plan_requests 90 days; voice audio deleted after 24 hours; crowd_feedback and route_choices carry no user id; Delete my data removes all user rows.

## 6. API specification

Base path /v1. JSON everywhere except voice upload. Auth: Authorization: Bearer token. Error format: {error: {code, message}, request_id}. Rate limit: 30 plan calls per minute per user.

| Endpoint                                                         | Handler         | Notes                                                                                           |
|------------------------------------------------------------------|-----------------|-------------------------------------------------------------------------------------------------|
| GET /health, GET /v1/models/status                               | routes_admin    | Health and the live model versions from registry.json                                           |
| GET /v1/config                                                   | routes_user     | Flags (show_p_on_time, voice_enabled), app default weights, supported cities and bounding boxes |
| POST /v1/auth/otp/request, /v1/auth/otp/verify, /v1/auth/refresh | routes_auth     | Demo OTP when DEMO_MODE=true. Returns access and refresh tokens                                 |
| GET, PUT /v1/me/preferences                                      | routes_user     | weights (six keys summing to 1), max_walk_m, language, night_mode, voice_replies                |
| GET /v1/places/suggest                                           | routes_places   | q, lang, lat, lon. Gazetteer trigram search plus geocoder, returns name, lat, lon, kind         |
| POST /v1/voice/upload                                            | routes_voice    | WAV or M4A, 30 s and 5 MB at most. Returns audio_url (signed, expires in 24 h)                  |
| **POST /v1/plan**                                                | routes_chat     | The Orchestrator input and output of Document 2                                                 |
| POST /v1/book                                                    | routes_booking  | journey_id, request_id (O2), passengers, payment_mode = demo                                    |
| GET /v1/bookings, GET /v1/bookings/{id}                          | routes_booking  | History and ticket                                                                              |
| **POST /v1/feedback**                                            | routes_feedback | feedback {route_id, stop_id, time, crowd, could_board} or rating {booking_id, stars}            |
| GET /v1/alerts?booking_id=                                       | routes_alerts   | Unread alerts for a trip                                                                        |
| POST /internal/live-events                                       | routes_admin    | Worker or operator feed pushes delay events (service token only)                                |

### POST /v1/plan

1.  Validate the body with Pydantic. Take user_id from the token and ignore any user_id in the body. Reject if now differs from server time by more than 5 minutes.

2.  If a plan_requests row with the same request_id already finished, return the stored response (safe retry).

3.  Run the orchestrator (section 8).

4.  Store plan_requests and plan_results; write model_call_log rows.

5.  Return the final response: request_id, language, status (ok, clarify or error), recommendations, removed, next_bus_advice, what_if, explanation_text, audio_url, warnings, latency_ms (plus clarification_question when status is clarify).

**Input types.** text and voice go through the Conversation agent. form (open item O1) carries a ready origin, destination, depart_after and constraints, and ui_overrides.weights holds the sliders; the LLM parse is skipped and the ParsedRequest is built in code, which saves 600 ms. If the user wrote text and also moved sliders, the text is parsed and the sliders win for weights.

**Display enrichment (O3).** Before returning, add optional display fields to each leg and bus: stop_name, lat, lon, route_short_name and one polyline for the journey (from OTP). These come from the stops and routes tables and never change the contract fields.

### POST /v1/book

Load the journey from plan_results by request_id and journey_id (404 if expired). Call the Booking agent. Write bookings and route_choices. Always return is_demo = true while DEMO_MODE is on. Response is the Agent 8 output of Document 2.

### POST /v1/feedback

Validate crowd is one of Empty, Seats, Standing, Packed. Take city from the route_id prefix. Insert into crowd_feedback **without user id**. The same call may carry a rating, which goes to trip_ratings. Return {feedback_saved: true}. This endpoint and the frontend feedback screen are built in weeks 1 and 2.

## 7. Shared data objects

Define each as a Pydantic model in app/schemas/ and export the JSON schema to contracts/agents/ with make schemas: ParsedRequest, Journey, ScoredJourney, FinalResponse (the Orchestrator output). The examples in Document 2 are the fixtures. Validators: weights have exactly the six keys time, cost, safety, crowd, walk, on_time and sum to 1 (normalise if within 1e-6, otherwise reject); all times carry the +05:30 offset; city is pune, mumbai or nashik taken from the ID prefix.

Additions are optional fields only, so Documents 1 and 2 stay valid: display fields on legs (O3), metrics.safety_factors (O4), first_mile, last_mile and variants on Journey after Agent 4 (already in Document 2), and clarification_question on the response.

## 8. Orchestrator (LangGraph)

**State** (app/agents/orchestrator/state.py): request, parsed, candidates, enriched, scored, next_bus, what_if, decision, warnings, timings, deadline.

**Graph (agents 2 to 7 in order):**

1.  start: decide the path. input_type text or voice goes to the Conversation agent. input_type form builds the ParsedRequest in code.

2.  If needs_clarification is true: save the partial parse in Redis (partial:{request_id}, 10 min), return status clarify with the one question, stop. When the user answers, the same request_id arrives, the answer is merged into the saved parse.

3.  Route planner returns 10 to 30 candidates.

4.  Fork in parallel: (A) Last-mile agent and (B) transit scoring of the bus, metro and train legs (crowd and delay calls). Join.

5.  Finish scoring: fare, eta and safety for the legs that depend on the last mile, then aggregate into ScoredJourney.

6.  Next-bus and What-If agent on the top journeys.

7.  Decision and explanation agent.

8.  Enrich display fields (O3), build the response, persist asynchronously.

**Node wrapper:** every node runs with its own timeout from the latency budget (section 12), catches any exception, applies its fallback, appends a warning code, and records its time in timings. **Global deadline:** at 1.8 s the graph skips optional work (what-if, LLM wording becomes the template text) and returns what it has. A request fails (status error) only if no candidate journey could be produced at all.

## 9. Agent build steps

### Agent 1: Orchestrator

Build graph.py and state.py as above, plus timing.py for budgets and logging.py so every log line carries request_id. Return status clarify as soon as Agent 2 asks.

### Agent 2: Conversation and constraint

1.  If voice: call ASR (language_hint helps), get text and language. 2. If needed, translate to English for the parser but keep original place names. 3. Call the LLM with a JSON schema (prompts/ folder) and validate with Pydantic. 4. Resolve places: exact and trigram match in the gazetteer across name_en, name_hi, name_mr and aliases, then the geocoder, then ask a clarifying question if still ambiguous. Handle near Dagdusheth style landmarks. 5. Soft wishes become weights (for example safest and cost does not matter gives high safety, low cost; do not want to walk much gives high walk weight). Anything not stated uses the user's saved defaults, then the app defaults (and the night profile after sunset). 6. Hard limits go in constraints and are **never invented**: after the LLM answers, check that each number or time in constraints appears in the user text or came from saved defaults, otherwise drop it. min_p_on_time comes from app config and applies only when arrive_by exists. 7. Missing origin or destination sets needs_clarification with one short question. 8. Return confidence.

**Walking limit reconciliation.** The project document treats low walking as a soft wish and Document 2 lists a walking limit among the hard filters. Both hold: the soft wish only raises the walk weight; max_walk_m is hard only when the user stated a number or has a saved default; and the Last-mile agent creates an auto variant for every journey that exceeds it, so a route is almost never lost.

### Agent 3: Route planner

1.  Run OpenTripPlanner on GTFS plus OSM from routing/. 2. Query per mode set (walk, bus, metro, train, mixed) and CAR for direct cab and auto options. 3. Use depart_after and arrive_by. 4. Keep at least the next 3 departures for the best transit options (Agent 6 needs them). 5. dedupe.py removes journeys with the same ordered legs. 6. Convert OTP output to the Journey object with prefixed IDs. 7. Cap at max_results 30. Never use an LLM here.

### Agent 4: Last-mile

1.  For each journey measure the first and last leg with OSM walking routes. 2. Read accessibility tags (stairs, kerb, footway, wheelchair) from PostGIS to fill step_free and footpath_quality. 3. If walking exceeds max_walk_m, add an auto variant; keep the walk and auto variants as separate journeys. 4. Call the last-mile model for the auto leg and the fare model for its price (one batch each). 5. Fill first_mile, last_mile and variants exactly as in Document 2.

### Agent 5: Scoring

One batch call per model, never one per journey. Details are in section 10. Use the stub if a batch exceeds 300 ms. Never drop a journey because a model failed.

### Agent 6: Next-bus and What-If

1.  Next-bus: take the next 3 to 4 trips at the user's boarding stop (from OTP departures, or live positions if available). 2. Score each with crowd and delay. 3. Apply the rule in code:

IF bus1.crowd is High  
AND bus2.crowd is at least one level lower  
AND extra_wait_min \<= max_extra_wait_min (default 10)  
AND p_on_time_if_wait \>= constraints.min_p_on_time  
AND weights.crowd \>= CROWD_WEIGHT_THRESHOLD  
THEN decision = wait ELSE decision = take_now

4.  The project document also requires that hard constraints (deadline, budget) still hold after waiting; include that check with the p_on_time test. 5. If live positions are missing, use scheduled headways and set reason_code estimate_from_schedule (and warning live_bus_missing). 6. What-if: re-run scoring for offsets 0, 20, peak and after_peak (peak_hours.py holds per-city peak windows; the same models are called with a different time). 7. Compute latest_safe_departure by stepping the departure time back until p_on_time meets min_p_on_time for the deadline.

### Agent 7: Decision and explanation

1.  **Filter** hard constraints: cost, arrival time (p50 arrival not after arrive_by), walking limit, p_on_time threshold. Removed items get reason codes over_budget, too_late, over_walk_limit, low_on_time_prob. 2. **Pareto:** drop a journey if another is at least as good on time p50, cost, crowd_score, safety, walk_m and p_on_time and better on one. Pareto removals are logged but not listed in removed. 3. **Normalise** each metric to 0 to 1 across the remaining set (min-max; if all values are equal the normalised value is 0). 4. **Score:** score = w_time\*(1-time_norm) + w_cost\*(1-cost_norm) + w_safety*safety + w_crowd*(1-crowd) + w_walk\*(1-walk_norm) + w_on_time\*p_on_time. 5. **Rank** by score; later call /predict/rank and reorder (the stub returns the same order). 6. **Reasons:** codes from the numbers: cheapest, fastest, low_walk, safest, least_crowded, step_free, NNpct_on_time. 7. **Explain:** build a facts list in code, ask the LLM to write it in the user's language using only those facts, then check that every number in the text appears in the facts. If the check fails, use the deterministic template in utils/i18n.py (en, hi, mr). 8. **Nothing passes:** return the closest options (smallest constraint violation) and name the failed constraint, for example Cheapest route is Rs 120, over your Rs 100 limit.

### Agent 8: Booking (demo)

Load the journey, create booking_id, build ticket.qr_payload in the form TKT\|booking_id\|journey_id, set valid_from (about 10 minutes before departure) and valid_to (after arrival plus margin), write bookings and route_choices, return is_demo true. No payment code. Real operators or ONDC come later behind the same input and output.

### Agent 9: Monitoring and feedback

1.  Feedback: validate and write crowd_feedback rows without user id (route_id, stop_id, time, crowd, could_board). 2. Events: /internal/live-events or a poller pushes {type delay, route_id, delay_min}; find active bookings on that route, create alerts with a message and suggested_action (for example rebook). 3. Push through FCM and expose GET /v1/alerts. 4. Nightly export for the ML person (section 10.5).

## 10. Integrating the ML models

### 10.1 Model client

One class wraps every model so agents never know whether they hit a stub or a real model.

class ModelClient:  
def predict(self, model, items):  
if use_stub(model): \# USE_STUB\_\<MODEL\> flag  
out = STUBS\[model\](items)  
else:  
try:  
out = http_post(base_url + '/predict/' + model, {'items': items}, timeout_ms)  
validate(out, 'contracts/models/' + model + '.output.json')  
except Exception as e:  
log_warning(model, e)  
out = STUBS\[model\](items) \# fallback, never fail  
log_call(model, out, latency) \# model_call_log, keeps model_version  
return out

Model names: crowd, delay, eta, safety, lastmile, fare, rank. Batch everything. Timeout 300 ms per batch. A stub or fallback result adds the matching warning (crowd_is_estimate, delay_is_estimate, safety_is_estimate, fare_is_estimate); eta and last-mile stubs are shown through traffic_unavailable and the is_estimate flag on last_mile. The model_version from each output goes to ScoredJourney.model_versions and to the log.

### 10.2 What each model receives and returns

| Model (Document 1) | Called by       | One item per                                                                                                    | Input built from                                                                                                                                                                                                                                                                                                    | Output used as                                                     |
|--------------------|-----------------|-----------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|--------------------------------------------------------------------|
| crowd              | Agents 5 and 6  | Bus leg boarding stop (and each of the next 3 to 4 trips)                                                       | city, route_id, trip_id, stop_id (leg.from), stop_sequence, stops_total (leg), departure_time (leg.depart), prev_bus_gap_min and next_bus_gap_min (headways table or live positions), live_delay_min (GTFS-Realtime or 0), bus_type (routes), weather (weather_client), is_holiday and event_flag (holidays_events) | crowd_level, crowd_score = load_pct / 100, seat_chance             |
| delay              | Agents 5 and 6  | Transit leg                                                                                                     | mode, route_id, trip_id, from_stop_id, to_stop_id, scheduled_departure, scheduled_travel_min, slack_min, weather, is_holiday                                                                                                                                                                                        | delay_p50_min and delay_p90_min added to the leg time, p_on_time   |
| eta                | Agents 5 and 6  | Auto or cab leg                                                                                                 | vehicle, origin, destination, departure_time, distance_km, api_eta_min (traffic_client), weather, is_holiday                                                                                                                                                                                                        | eta_p50_min, eta_p90_min                                           |
| safety             | Agent 5         | Each boarding and alighting stop (entity_type stop) and each walk or road leg (entity_type route with polyline) | city, entity_type, entity_id or polyline, time of that leg                                                                                                                                                                                                                                                          | safety_score and factors (kept as safety_factors, O4)              |
| lastmile           | Agent 4         | Auto or cab first or last mile point                                                                            | city, point, mode, time, nearest_auto_stand_m (PostGIS distance to auto_stands), weather, is_holiday                                                                                                                                                                                                                | wait_p50_min, wait_p90_min, availability_prob into last_mile       |
| fare               | Agents 4 and 5  | Every paid leg including last mile                                                                              | city, mode, distance_km, time, from_stop_id and to_stop_id (transit), wait_min (auto or cab)                                                                                                                                                                                                                        | fare_inr summed to total_cost_inr, is_estimate to cost_is_estimate |
| rank               | Agent 7 (later) | Whole candidate list per user                                                                                   | user_id, each journey with time_min, cost_inr, crowd_score, safety_score, walk_m, p_on_time, context hour and day                                                                                                                                                                                                   | personal_score order. Stub keeps the weighted-formula order        |

Ask the ML person for each model's feature_list.json and confirm that every feature can be built; for example prev_bus_gap_min needs the headways table or live headways.

### 10.3 How leg results combine (document these choices in aggregate.py)

| Metric                | Rule                                                                                                                                                                                                                 |
|-----------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| time_min_p50          | Sum of leg times: walk = distance_m / WALK_SPEED_M_PER_MIN, waits (last-mile wait_p50), transit scheduled time plus delay_p50, road eta_p50                                                                          |
| time_min_p90          | Same sum using the p90 values (conservative)                                                                                                                                                                         |
| slack_min for delay   | arrive_by minus scheduled arrival including walking and last mile. If no arrive_by, DEFAULT_SLACK_MIN                                                                                                                |
| p_on_time             | Minimum over the transit legs. Road-only journeys use a piecewise linear curve through (p50, 0.5) and (p90, 0.9), clipped to 0.02 to 0.98                                                                            |
| total_cost_inr        | Sum of every paid leg, last mile included. cost_is_estimate is true if any fare is an estimate                                                                                                                       |
| crowd                 | The **worst transit leg** (highest crowd_score) gives crowd_level, crowd_score and seat_chance. Cab-only journeys: Low, 0, and seat_chance 1                                                                         |
| safety_score          | The **lowest** score among the stops and the walk or road segments of the journey                                                                                                                                    |
| walk_m, accessibility | Sum of walk legs; step_free only if every leg is step-free; footpath_quality is the worst leg                                                                                                                        |
| Night mode            | Active after sunset (utils/sunset.py per city) or when ui_overrides.night_mode is true. The safety model always receives the real time of day. Without user weights the night profile (higher safety weight) applies |

Metro and rail legs: the crowd model is per-bus, so until the ML person extends it (O6) the backend uses a rule table by mode and hour for those legs and marks crowd as an estimate.

### 10.4 Switching a model from stub to real (repeat per model)

1.  The ML person updates registry.json and copies the approved folder (model, metadata, metrics, feature_list, input and output schemas) to 06_serving_bundle/.

2.  Pull any contract change through a pull request both approve. Update contracts/models/ and run make test (contract tests run stub and real endpoint against the schemas).

3.  Run the same inputs through the stub and the real model (tests/fixtures plus the ML person's 1,000 test cases) and read the comparison.

4.  Check latency: 100 to 200 ms for a batch of 30 items; check that a timeout falls back to the stub.

5.  Set USE_STUB_X=false in staging for a day and watch model_call_log (error rate, stub rate, latency, model_version).

6.  Switch production only if the real model is better. Keep the stub as fallback.

7.  Roll back by setting the flag to true again.

Suggested order: fare (already real), then crowd (once feedback exists), delay, eta, lastmile, safety, rank last. Show p_on_time in the app only after the ML person confirms calibration; then set CALIBRATED_P_ON_TIME=true.

### 10.5 Feeding data back to the ML person

- scripts/export_feedback.py runs nightly: crowd_feedback rows to crowd_feedback_YYYY-MM-DD.csv with columns city, route_id, stop_id, time, crowd, could_board (no user id). rclone copies it to Drive TravelAI/01_data/raw/crowd_feedback/. The ML person maps Empty and Seats to Low, Standing to Medium and Packed to High.

- Later, route_choices (anonymised) goes to 01_data/raw/ as app usage data for the ranker (D16).

- model_call_log helps the ML person see which model versions served which requests.

- Models are never stored in Git. Download 06_serving_bundle to models_cache/ or point MODEL_BASE_URL at the ML person's serving endpoint.

## 11. Data loading scripts

Data comes from the ML person's Drive (01_data/processed and raw). Run in this order:

1.  Copy GTFS (D1) and the OSM extract (D3) into routing/. Build the OTP graph and run OTP; test one Pune query.

2.  scripts/load_gtfs.py: parse stops, routes and stop_times, prefix IDs with PUN:, MUM: or NSK:, classify stop_type, write stops and routes (with Marathi and Hindi names where known).

3.  scripts/build_headways.py: compute median gaps per route, stop, hour and day type into headways.

4.  scripts/load_fares.py: D4 CSVs (mode, base_fare, per_km, night_pct, min_fare, effective_date) into fare_rules.

5.  Load the gazetteer (D5), auto_stands (D11 survey or OSM) and holidays_events (D7).

6.  scripts/seed_db.py creates a demo user and fixtures; run_demo.py sends the example request.

7.  Nightly worker job warms Redis with crowd and safety scores per segment and hour.

Start with Pune; add Mumbai and Nashik by repeating the steps with other city prefixes. Nashik data is the thinnest, so expect more stub results there.

## 12. Latency, caching and fallbacks

| Step                                        | Target |
|---------------------------------------------|--------|
| Conversation (skipped for form and sliders) | 600 ms |
| Route planner                               | 400 ms |
| Last-mile and scoring (batched, parallel)   | 500 ms |
| Next-bus and What-if                        | 200 ms |
| Decision and explanation                    | 300 ms |

Speed tips: batch calls, cache crowd and safety per segment and hour in Redis, run last-mile and transit scoring in parallel, return the ranked list first (streaming the explanation text is a later improvement), keep OTP warm.

| Failure                                   | Behaviour                                                              |
|-------------------------------------------|------------------------------------------------------------------------|
| ML endpoint down or slow                  | Stub, warning code                                                     |
| Traffic API down                          | Scheduled or historical time, traffic_unavailable                      |
| LLM parse fails                           | One simple clarifying question, or use slider values; llm_parse_failed |
| LLM explanation fails or numbers mismatch | Template text in the user's language                                   |
| No routes pass the filters                | Closest options and the failed constraint                              |
| Live bus data missing                     | Scheduled headways, softer wording, live_bus_missing                   |
| OTP down                                  | status error with a retry message (the only fatal case)                |

## 13. Security and privacy

JWT access (15 min) and refresh tokens; rate limit in deps.py; CORS limited to the app origin; secrets only in .env; HTTPS in production. Store only phone_hash. Keep home and live locations out of logs (round to 3 decimals). Crowd feedback and route choices carry no user id. Voice files expire in 24 hours. Provide Delete my data. Follow India's DPDP Act: ask consent, state the purpose, allow deletion. Label safety, crowd, seat chance and cab or auto fares as estimates in every response. Respect traffic and map API terms on caching.

## 14. Docker and deployment

docker-compose.yml runs api, worker, postgres (PostGIS image), redis and otp; ml-serving is an optional profile (docker compose --profile ml up) that the ML person supplies. Makefile targets: run, test, lint, schemas, seed, demo. CI (deploy/): ruff, mypy, pytest unit, contract and integration, then build the image. One cloud VM is enough for the demo; keep GTFS, OSM and models on volumes, not in Git.

## 15. Testing

| Level       | What                                                                                                                                                                   |
|-------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Unit        | Filter, Pareto, normalisation and scoring formula, next-bus rule, aggregate rules, time and sunset helpers (the code that decides must be fully tested)                |
| Contract    | Every stub and every real model against contracts/models; every agent output against contracts/agents; frontend fixtures parse                                         |
| Integration | Agent chains with stub models                                                                                                                                          |
| Language    | The ML person's evaluation set of Marathi, Hindi, English and mixed queries: check origin, destination, budget, deadline                                               |
| End-to-end  | Rs 100, college by 9 AM, do not walk much, with fixed stub data: over-budget routes removed (Metro plus auto at Rs 120), Bus 125 plus walk ranked 1, latency under 2 s |
| Explanation | Every number in the text appears in the facts list                                                                                                                     |
| API         | Auth, rate limit, retry with same request_id, booking after plan expiry                                                                                                |

## 16. Step-by-step build order

| Week | Backend tasks                                                                                                                                                                                                                                                                                                                                                                                                                       | Hands over                                |
|------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------------------------------------|
| 1    | 1\) Create repo, folders, .env.example. 2) Write the Pydantic schemas and export contracts/agents. 3) Copy Document 1 contracts into contracts/models and get the ML person's sign-off. 4) Build all stubs and the model client. 5) FastAPI app, health, docker-compose with Postgres and Redis. 6) Tables and the **feedback endpoint**. 7) Minimal auth and /v1/config. 8) Publish fixture responses for the frontend mock server | Contracts and fixtures to frontend and ML |
| 2    | OTP on Pune GTFS and OSM, routing_client, Route planner and dedupe. load_gtfs and headways. Last-mile agent with walking and the fare stub. Gazetteer and /v1/places/suggest. Voice upload                                                                                                                                                                                                                                          | Real routes in the app                    |
| 3    | Scoring agent and aggregate rules, filter, Pareto, ranking formula, form-mode /v1/plan end to end on stubs, unit tests, orchestrator graph                                                                                                                                                                                                                                                                                          | Sliders to ranked results                 |
| 4    | Conversation agent in English, constraint parsing, clarification, Next-bus and What-If with the rule and peak_hours                                                                                                                                                                                                                                                                                                                 | Chat and next-bus screens                 |
| 5    | Explanation in English, Marathi and Hindi with the number check, ASR, translation and TTS, booking demo, alerts, preferences                                                                                                                                                                                                                                                                                                        | Full demo flow                            |
| 6+   | Switch stubs to real models one at a time (section 10.4), monitoring agent, Redis caching, latency tuning, Mumbai and Nashik, ranker when route_choices has data                                                                                                                                                                                                                                                                    | Real models and cities                    |

## 17. Open items to agree (all additive)

| \#  | Item                                            | Proposed answer                                                                                                                            |
|-----|-------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------|
| O1  | Form and slider requests, clarification replies | input_type form with a form object; same request_id for the answer; partial parse kept 10 minutes                                          |
| O2  | journey_id repeats across requests              | /v1/book also carries request_id                                                                                                           |
| O3  | Legs only carry stop_id                         | Optional display fields: stop_name, lat, lon, route_short_name, polyline                                                                   |
| O4  | Safety factors missing from ScoredJourney       | Optional metrics.safety_factors via a contracts pull request both approve                                                                  |
| O5  | Only crowd_is_estimate is a defined warning     | Codes: crowd_is_estimate, delay_is_estimate, safety_is_estimate, fare_is_estimate, live_bus_missing, traffic_unavailable, llm_parse_failed |
| O6  | The crowd model is per-bus                      | Backend rule for metro and train crowd until the ML person extends the contract                                                            |
| O7  | Support endpoints are not in Document 2         | Add the (+) routes in section 3                                                                                                            |
| M1  | ML response shape                               | Confirm the endpoint returns the per-item outputs as a list under items in the same order as the input                                     |
| M2  | Model features                                  | ML person shares feature_list.json per model before each switch; backend confirms it can supply every feature                              |

## 18. Checklist

- [ ] Repo, folders and .env.example created

- [ ] Contracts signed off by both people (models and agents)

- [ ] All stubs return the correct format and pass contract tests

- [ ] Model client with fallback and model_call_log

- [ ] Database migrations, seed and GTFS load working

- [ ] Orchestrator runs end to end on stubs

- [ ] Filter, Pareto and ranking covered by unit tests

- [ ] Next-bus rule and What-If outputs working

- [ ] Explanation numbers verified against facts in en, hi, mr

- [ ] Feedback endpoint live; nightly export to the ML person's Drive tested

- [ ] Auth, rate limit and demo booking working with the Demo label

- [ ] Latency under 2 seconds on the demo request

- [ ] Open items O1 to O7, M1 and M2 closed
