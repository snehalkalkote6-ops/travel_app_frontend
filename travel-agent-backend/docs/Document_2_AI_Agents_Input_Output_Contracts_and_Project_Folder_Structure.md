# Document 2: AI Agents, Input/Output Contracts and Project Folder Structure

For the AI agents person. Project: AI Multimodal Travel Decision Agent (Pune, Mumbai, Nashik)

## 1. Your responsibility

You own the app backend and the agent workflow: understanding the user, generating routes, calling the ML models, filtering, ranking, simulating, explaining and booking. You do **not** train models. The ML person delivers each model behind a fixed endpoint (see Document 1), and you call it through a **model client** that can switch between a **stub** (rule-based, built by you or the ML person) and the real model.

**Golden rule:** you never depend on a trained model being ready. Every model call has a stub with the same input and output, so you can build and test the whole workflow on day 1.

## 2. Shared conventions (same as the ML document)

| Item           | Rule                                                                      |
|----------------|---------------------------------------------------------------------------|
| Time           | ISO 8601 with timezone, e.g. 2026-11-10T08:45:00+05:30                    |
| Distance       | distance_km or distance_m                                                 |
| Duration       | minutes, \_min suffix                                                     |
| Money          | rupees, \_inr suffix                                                      |
| Coordinates    | {"lat": 18.52, "lon": 73.85}                                              |
| Crowd          | "Low", "Medium", "High" plus crowd_score 0 to 1 (0 empty, 1 packed)       |
| Safety         | 0 to 1, 1 is safest                                                       |
| Probabilities  | 0 to 1                                                                    |
| IDs            | GTFS IDs prefixed by city: PUN:, MUM:, NSK:                               |
| Language codes | en, hi, mr                                                                |
| Versions       | every model output has model_version; keep it and pass it to the response |

## 3. Workflow overview

User (text/voice)  
\|  
v  
\[1 Orchestrator\] ---\> \[2 Conversation & Constraint agent\]  
\| -\> ParsedRequest (origin, destination, constraints, weights)  
v  
\[3 Route Planner agent\] -\> candidate Journeys (10-30)  
\|  
v  
\[4 Last-Mile agent\] -\> door-to-door legs, walking, auto fare, wait, accessibility  
\|  
v  
\[5 Scoring agent\] -\> time, p_on_time, cost, crowd, seat chance, safety (calls ML models)  
\|  
v  
\[6 Next-Bus & What-If agent\] -\> next 3-4 buses, leave now / +20 / peak / after-peak  
\|  
v  
\[7 Decision & Explanation agent\] -\> filter, Pareto, rank, explain in user's language  
\|  
v  
Response to app ---\> \[8 Booking agent\] (on tap) ---\> \[9 Monitoring agent\] (alerts, feedback taps)

Keep routing, filtering, scoring and ranking as **plain deterministic Python code**. Use the LLM only in the Conversation agent (parsing) and the Explanation step (wording).

## 4. Shared data objects

Define each as a Pydantic model in app/schemas/ and export a JSON schema to contracts/agents/.

### ParsedRequest

{  
"request_id": "r_8f21",  
"language": "en",  
"origin": {"name": "Hinjewadi Phase 1", "lat": 18.5913, "lon": 73.7389},  
"destination": {"name": "COEP", "lat": 18.5293, "lon": 73.8568},  
"depart_after": "2026-11-10T07:40:00+05:30",  
"constraints": {  
"max_cost_inr": 100,  
"arrive_by": "2026-11-10T09:00:00+05:30",  
"max_walk_m": 500,  
"min_p_on_time": 0.7,  
"modes_allowed": \["bus", "metro", "train", "auto", "cab"\]  
},  
"weights": {"time": 0.20, "cost": 0.25, "safety": 0.10, "crowd": 0.15, "walk": 0.20, "on_time": 0.10},  
"needs_clarification": false,  
"clarification_question": null,  
"confidence": 0.9  
}

Weights always sum to 1. Anything not stated by the user uses the user's saved defaults or the app defaults.

### Journey (from the route planner)

{  
"journey_id": "j_001",  
"city": "pune",  
"legs": \[  
{"leg_id": "l1", "mode": "walk", "from": {"name": "Origin", "lat": 18.5913, "lon": 73.7389},  
"to": {"stop_id": "PUN:S_2231"}, "depart": "2026-11-10T08:00:00+05:30",  
"arrive": "2026-11-10T08:05:00+05:30", "distance_m": 350},  
{"leg_id": "l2", "mode": "bus", "route_id": "PUN:125", "trip_id": "PUN:125_0810_01",  
"from": {"stop_id": "PUN:S_2231"}, "to": {"stop_id": "PUN:S_3302"},  
"depart": "2026-11-10T08:10:00+05:30", "arrive": "2026-11-10T08:48:00+05:30",  
"distance_m": 15200, "stop_sequence": 12, "stops_total": 30}  
\],  
"transfers": 0,  
"scheduled_total_min": 48  
}

mode is one of walk, bus, metro, train, auto, cab.

### ScoredJourney (after scoring)

{  
"journey_id": "j_001",  
"metrics": {  
"time_min_p50": 46, "time_min_p90": 58,  
"p_on_time": 0.88,  
"total_cost_inr": 35, "cost_is_estimate": false,  
"crowd_level": "Medium", "crowd_score": 0.55, "seat_chance": 0.4,  
"safety_score": 0.72,  
"walk_m": 350,  
"accessibility": {"step_free": true, "footpath_quality": "good"}  
},  
"model_versions": {"crowd": "crowd-v0.1.0-rules", "delay": "delay-v0.1.0-buffer",  
"safety": "safety-v0.1.0-osm-weights", "fare": "fare-v1-rto"}  
}

## 5. Agent specifications (input and output)

### Agent 1: Orchestrator

**Job:** receives the app request, runs agents 2 to 7 in order (using a LangGraph state graph), handles errors and time limits, and returns the final response.

**Input (from the app):**

{  
"request_id": "r_8f21",  
"user_id": "u_102",  
"input_type": "text",  
"text": "I have Rs 100, need to reach college by 9 AM, and don't want to walk much",  
"audio_url": null,  
"language_hint": "en",  
"user_location": {"lat": 18.5913, "lon": 73.7389},  
"now": "2026-11-10T07:40:00+05:30",  
"ui_overrides": {"weights": null, "night_mode": false}  
}

**Output (to the app):**

{  
"request_id": "r_8f21",  
"language": "en",  
"status": "ok",  
"recommendations": \[ {"rank": 1, "score": 0.81, "journey": {}, "metrics": {}, "reasons": \[\]} \],  
"removed": \[ {"journey_id": "j_007", "reason": "over_budget"} \],  
"next_bus_advice": {},  
"what_if": \[\],  
"explanation_text": "Best: Bus 125 + 300 m walk...",  
"audio_url": null,  
"warnings": \["crowd_is_estimate"\],  
"latency_ms": 1680  
}

**Rules:** total time budget 2 seconds (see section 8). If an agent fails, continue with a fallback and add a string to warnings. If the Conversation agent returns needs_clarification = true, return status = "clarify" with the question and stop.

### Agent 2: Conversation and constraint agent

**Job:** turns text or voice in English, Hindi, Marathi or mixed language into a ParsedRequest.

**Input:**

{  
"request_id": "r_8f21",  
"input_type": "voice",  
"text": null,  
"audio_url": "https://.../r_8f21.wav",  
"language_hint": "mr",  
"user_location": {"lat": 18.5913, "lon": 73.7389},  
"now": "2026-11-10T07:40:00+05:30",  
"user_defaults": {"weights": {}, "max_walk_m": 800}  
}

**Output:** a ParsedRequest (section 4).

**Steps inside:**

1.  If voice, call ASR to get text and language.

2.  If needed, translate to English for the parser, but keep the original place names.

3.  Call the LLM with a JSON schema to extract origin, destination, times, hard constraints and soft preferences.

4.  Resolve place names to coordinates using the gazetteer and geocoder (handle "near Dagdusheth" style landmarks).

5.  Convert soft preferences to weights, for example "safest, don't care about cost" sets safety high and cost low. "Don't want to walk much" sets walk weight high and max_walk_m low (ask once if unclear).

6.  If origin or destination is missing, set needs_clarification and ask **one** short question.

**Rules:** hard limits (budget, deadline) go in constraints, soft wishes go in weights. Never invent a limit the user did not state. Return the parse confidence.

### Agent 3: Route planner agent

**Job:** gets candidate journeys from the routing engine.

**Input:**

{  
"origin": {"lat": 18.5913, "lon": 73.7389},  
"destination": {"lat": 18.5293, "lon": 73.8568},  
"depart_after": "2026-11-10T07:40:00+05:30",  
"arrive_by": "2026-11-10T09:00:00+05:30",  
"modes_allowed": \["bus", "metro", "train", "auto", "cab"\],  
"max_results": 30  
}

**Output:** { "candidates": \[Journey, ...\], "engine": "otp", "engine_version": "..." }

**Rules:** include walk-only, bus, metro, train, mixed and direct cab or auto options. Remove duplicates. Return at least the next 3 departures for the best transit options (the Next-bus agent needs them). Use OpenTripPlanner or RAPTOR on GTFS and OSM, not an LLM.

### Agent 4: Last-mile agent

**Job:** completes the door-to-door journey and compares walking against auto for the first and last leg.

**Input:** { "candidates": \[Journey\], "time": "...", "preferences": {weights} }

**Output:** each Journey enriched with:

{  
"journey_id": "j_001",  
"first_mile": {"mode": "walk", "distance_m": 350, "duration_min": 5, "cost_inr": 0,  
"wait_p50_min": 0, "accessibility": {"step_free": true, "footpath_quality": "good"}},  
"last_mile": {"mode": "auto", "distance_m": 1100, "duration_min": 6, "cost_inr": 35,  
"wait_p50_min": 6, "availability_prob": 0.78, "is_estimate": true},  
"variants": \["walk_last_mile", "auto_last_mile"\]  
}

**Calls:** Last-mile model (/predict/lastmile), Fare (/predict/fare), OSM walking routes and accessibility tags. If walking over max_walk_m is needed, create an auto variant. Keep both variants as separate journeys so the ranking can choose.

### Agent 5: Scoring agent

**Job:** attaches all metrics to each journey by calling the ML models in batch.

**Input:** { "journeys": \[Journey with last-mile\], "constraints": {...}, "now": "..." }

**Output:** list of ScoredJourney (section 4).

**Calls (one batch call per model, not one per journey):**

| Metric                                | Model call                                                          | Notes                                                                                                                     |
|---------------------------------------|---------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------|
| crowd_level, crowd_score, seat_chance | /predict/crowd for each transit leg                                 | crowd_score = load_pct / 100. Journey crowd is the worst leg, or the leg-time-weighted average (pick one and document it) |
| time_min_p50/p90, p_on_time           | /predict/delay for transit legs, /predict/eta for cab and auto legs | Sum leg times, add walking and waiting. p_on_time uses the slack to the deadline                                          |
| total_cost_inr                        | /predict/fare for every paid leg                                    | Include last-mile                                                                                                         |
| safety_score                          | /predict/safety for the route polyline and each stop                | Use the lowest segment or a time-weighted average (document it). Apply night mode when time is after sunset               |

**Rules:** set cost_is_estimate = true if any fare is estimated. Use the stub if the model times out (limit 300 ms per batch). Never drop a journey because a model failed.

### Agent 6: Next-bus and What-If agent

**Job:** (a) compare the next 3 to 4 buses at the user's stop and decide take-now or wait, (b) compare leave now, +20 minutes, peak and after-peak.

**Input:**

{  
"top_journeys": \[ScoredJourney\],  
"now": "2026-11-10T07:40:00+05:30",  
"constraints": {"arrive_by": "2026-11-10T09:00:00+05:30", "max_cost_inr": 100},  
"weights": {},  
"max_extra_wait_min": 10,  
"offsets": \[0, 20, "peak", "after_peak"\]  
}

**Output:**

{  
"next_bus_advice": {  
"decision": "wait",  
"extra_wait_min": 6,  
"reason_code": "next_bus_less_crowded",  
"buses": \[  
{"trip_id": "PUN:125_0810_01", "arrives_in_min": 3, "crowd_level": "High", "seat_chance": 0.05},  
{"trip_id": "PUN:125_0819_01", "arrives_in_min": 9, "crowd_level": "Medium", "seat_chance": 0.6}  
\],  
"p_on_time_if_wait": 0.9  
},  
"what_if": \[  
{"label": "Leave now", "depart": "2026-11-10T07:40:00+05:30", "time_min": 46, "cost_inr": 35, "crowd_level": "Medium", "p_on_time": 0.88},  
{"label": "Leave +20 min", "depart": "2026-11-10T08:00:00+05:30", "time_min": 55, "cost_inr": 35, "crowd_level": "High", "p_on_time": 0.61}  
\],  
"latest_safe_departure": "2026-11-10T08:10:00+05:30"  
}

**Decision rule (code, not LLM):**

IF bus1.crowd == High  
AND bus2.crowd is at least one level lower  
AND extra_wait \<= max_extra_wait_min  
AND p_on_time_if_wait \>= constraints.min_p_on_time  
AND weights.crowd \>= weights threshold (user cares about comfort)  
-\> decision = "wait"  
ELSE decision = "take_now"

If live bus positions are missing, use scheduled headways and set reason_code = "estimate_from_schedule" so the explanation uses softer wording.

### Agent 7: Decision and explanation agent

**Job:** applies hard constraints, removes dominated routes, ranks by the user's weights, and explains.

**Input:** { "scored_journeys": \[...\], "constraints": {...}, "weights": {...}, "what_if": ..., "next_bus_advice": ..., "language": "mr" }

**Output:**

{  
"ranked": \[ {"rank": 1, "journey_id": "j_001", "score": 0.81, "reasons": \["cheapest", "low_walk", "88pct_on_time"\]} \],  
"removed": \[ {"journey_id": "j_007", "reason": "over_budget"}, {"journey_id": "j_011", "reason": "low_on_time_prob"} \],  
"explanation_text": "Best: Bus 125 + 300 m walk. Rs 35, 42 min...",  
"language": "mr"  
}

**Steps:**

1.  **Filter** hard constraints: cost, arrival time, walking limit, p_on_time threshold.

2.  **Pareto filter:** remove a journey if another is at least as good on every criterion and better on one.

3.  **Normalise** each metric to 0 to 1 across the remaining set.

4.  **Score:** score = w_time\*(1-time_norm) + w_cost\*(1-cost_norm) + w_safety\*safety + w_crowd\*(1-crowd) + w_walk\*(1-walk_norm) + w_on_time\*p_on_time

5.  **Rank** (later, ask the personalisation ranker to reorder).

6.  **Explain:** build a facts list from the numbers (code), then let the LLM write it in the user's language using **only those facts**. Check that every number in the text matches the facts before sending.

If nothing passes the filters, return the closest options and say which constraint failed ("Cheapest route is Rs 120, over your Rs 100 limit").

### Agent 8: Booking agent (demo)

**Input:** { "user_id": "u_102", "journey_id": "j_001", "passengers": 1, "payment_mode": "demo" }

**Output:**

{  
"booking_id": "b_5531",  
"status": "confirmed",  
"is_demo": true,  
"ticket": {"qr_payload": "TKT\|b_5531\|j_001", "valid_from": "2026-11-10T07:50:00+05:30", "valid_to": "2026-11-10T10:00:00+05:30"},  
"total_cost_inr": 35  
}

No real payment. Always show "Demo ticket" in the app. Real operator integration is a later phase behind the same input and output.

### Agent 9 (optional): Monitoring and feedback agent

**Input:** { "booking_id": "b_5531", "live_events": \[{"type": "delay", "route_id": "PUN:125", "delay_min": 12}\] } or { "feedback": {"route_id": "PUN:125", "stop_id": "PUN:S_2231", "time": "...", "crowd": "Standing", "could_board": true} }

**Output:** { "alerts": \[{"type": "delay", "message": "...", "suggested_action": "rebook"}\], "feedback_saved": true }

**Rules:** write feedback rows to the database in the format the ML person needs (route_id, stop_id, time, crowd, could_board), anonymised. This feed is the ML person's main crowd training data, so build the feedback tap early.

## 6. Calling the ML models (model client)

One class wraps every model so agents never know whether they hit a stub or a real model.

\# app/clients/model_client.py (outline)  
class ModelClient:  
def \_\_init\_\_(self, base_url, use_stub=True, timeout_ms=300): ...  
def predict(self, model: str, items: list\[dict\]) -\> list\[dict\]:  
if self.use_stub:  
return STUBS\[model\](items)  
try:  
return http_post(f"{self.base_url}/predict/{model}", {"items": items}, self.timeout_ms)  
except Exception:  
return STUBS\[model\](items) \# fallback + log warning

- Model names: crowd, delay, eta, safety, lastmile, fare, rank.

- Config flag per model in .env, for example USE_STUB_CROWD=true, so you switch one model at a time.

- Validate every response against the JSON schema in contracts/models/. If it fails, use the stub and log it.

## 7. Folder structure

travel-agent/  
├── README.md  
├── requirements.txt (or pyproject.toml)  
├── .env.example keys and flags, never commit the real .env  
├── .gitignore  
├── docker-compose.yml api + redis + postgres + routing engine  
├── Makefile make run / test / lint  
│  
├── contracts/ SHARED with the ML person, both approve changes  
│ ├── models/ crowd.input.json, crowd.output.json, delay.\*, eta.\*, safety.\*, lastmile.\*, fare.\*, rank.\*  
│ └── agents/ parsed_request.json, journey.json, scored_journey.json, final_response.json  
│  
├── app/  
│ ├── main.py FastAPI entry point  
│ ├── api/  
│ │ ├── routes_chat.py POST /v1/plan  
│ │ ├── routes_booking.py POST /v1/book  
│ │ ├── routes_feedback.py POST /v1/feedback (crowd taps, ratings)  
│ │ └── deps.py auth, rate limit, dependencies  
│ ├── core/  
│ │ ├── config.py reads .env  
│ │ ├── logging.py request_id logging  
│ │ ├── errors.py error types and fallbacks  
│ │ └── timing.py latency budget helpers  
│ ├── schemas/ Pydantic models = the shared data objects  
│ │ ├── request.py journey.py scoring.py response.py common.py  
│ ├── agents/  
│ │ ├── orchestrator/ graph.py (LangGraph), state.py  
│ │ ├── conversation/ agent.py, parser.py, asr.py, translate.py, tts.py, geocode.py, prompts/  
│ │ ├── route_planner/ agent.py, otp_client.py, dedupe.py  
│ │ ├── last_mile/ agent.py, walking.py, accessibility.py  
│ │ ├── scoring/ agent.py, aggregate.py (how leg metrics combine)  
│ │ ├── next_bus_whatif/ agent.py, next_bus_rule.py, whatif.py, peak_hours.py  
│ │ ├── decision/ agent.py, filter.py, pareto.py, ranker.py, explain.py, prompts/  
│ │ ├── booking/ agent.py, ticket.py  
│ │ └── monitoring/ agent.py, alerts.py, feedback_store.py  
│ ├── clients/  
│ │ ├── model_client.py calls ML endpoints, falls back to stubs  
│ │ ├── routing_client.py OpenTripPlanner / RAPTOR  
│ │ ├── traffic_client.py traffic API  
│ │ ├── weather_client.py  
│ │ └── llm_client.py  
│ ├── stubs/ rule-based model replacements, same I/O as real models  
│ │ ├── crowd_stub.py delay_stub.py eta_stub.py safety_stub.py lastmile_stub.py fare_stub.py  
│ ├── data/  
│ │ ├── cache.py Redis helpers  
│ │ ├── db.py Postgres/PostGIS access  
│ │ └── gazetteer.py landmark and local name lookup  
│ └── utils/ time.py, geo.py, i18n.py (en/hi/mr strings)  
│  
├── routing/ OpenTripPlanner config, GTFS and OSM paths (data not in Git)  
├── frontend/ mobile app or PWA (own README) — or a separate repo  
├── tests/  
│ ├── unit/ filter, pareto, ranker, next-bus rule, time helpers  
│ ├── contract/ stubs and real models both pass the JSON schemas  
│ ├── integration/ agent chains with stub models  
│ ├── e2e/ full request tests  
│ └── fixtures/ sample requests, Marathi/Hindi/English queries, sample journeys  
├── scripts/ seed_db.py, load_gtfs.py, run_demo.py  
├── docs/ architecture, API docs, this guide  
└── deploy/ Dockerfiles, CI config, environment notes

### What goes where

| Folder               | Rule                                                                                           |
|----------------------|------------------------------------------------------------------------------------------------|
| contracts/           | The only place where input and output formats are defined. Changes need both people to approve |
| app/schemas/         | Pydantic classes generated from or checked against contracts/                                  |
| app/agents/\<name\>/ | One folder per agent. Each has an agent.py with a single entry function run(input) -\> output  |
| app/clients/         | All outside calls live here, so agents are easy to test                                        |
| app/stubs/           | Rule-based stand-ins. Delete none, because they are also the fallback                          |
| tests/contract/      | Fails the build if a stub or model breaks a schema                                             |

Keep large data (GTFS, OSM, models) **out of Git**. The ML person puts models in Google Drive 06_serving_bundle/. Download them to a local models_cache/ folder or point MODEL_BASE_URL at the ML person's serving endpoint.

## 8. Configuration, errors and latency

**.env.example:**

MODEL_BASE_URL=http://localhost:9000  
USE_STUB_CROWD=true  
USE_STUB_DELAY=true  
USE_STUB_ETA=true  
USE_STUB_SAFETY=true  
USE_STUB_LASTMILE=true  
USE_STUB_FARE=false  
OTP_URL=http://localhost:8080  
REDIS_URL=redis://localhost:6379  
DATABASE_URL=postgresql://user:pass@localhost:5432/travel  
LLM_API_KEY=...  
TRAFFIC_API_KEY=...  
WEATHER_API_KEY=...

**Latency budget (about 2 seconds):**

| Step                                                      | Target |
|-----------------------------------------------------------|--------|
| Conversation (LLM parse, skip when the user used sliders) | 600 ms |
| Route planner                                             | 400 ms |
| Last-mile and scoring (batched model calls)               | 500 ms |
| Next-bus and What-If                                      | 200 ms |
| Decision and explanation                                  | 300 ms |

Speed tips: batch model calls, cache crowd and safety scores per segment and hour in Redis, run last-mile and scoring calls in parallel, and show the ranked list first and stream the explanation text afterwards.

**Fallback table:**

| Failure                    | Behaviour                                             |
|----------------------------|-------------------------------------------------------|
| ML endpoint down or slow   | Use stub, add warning                                 |
| Traffic API down           | Use scheduled or historical time, mark as estimate    |
| LLM parse fails            | Ask a simple clarifying question or use slider values |
| No routes pass the filters | Show closest options and name the failed constraint   |
| Live bus data missing      | Use scheduled headways, soften wording                |

## 9. Testing

- **Unit tests** for the filter, Pareto, ranking formula, next-bus rule and time helpers (the code that decides must be fully tested).

- **Contract tests** that run every stub and every model through the JSON schemas.

- **Language tests** with the ML person's evaluation set of Marathi, Hindi, English and mixed queries, checking the extracted origin, destination, budget and deadline.

- **End-to-end test** for the example "Rs 100, reach college by 9 AM, don't want to walk much" with fixed stub data, checking that over-budget routes are removed and the best route matches the expected one.

- **Explanation test:** every number in the text must appear in the facts list.

## 10. Working order for the agents person

| Week | Tasks                                                                                                                                                            |
|------|------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| 1    | Create the repo and folders, define schemas and contracts/, build all stubs and the model client, set up FastAPI and Docker. Agree contracts with the ML person. |
| 2    | Route planner on Pune GTFS and OSM (OpenTripPlanner). Last-mile agent with walking distance and fare stub.                                                       |
| 3    | Scoring agent, filter, Pareto, ranking formula, slider-based ranking end to end with stubs.                                                                      |
| 4    | Conversation agent (English first), constraint parsing, Next-bus and What-If agents with the rule.                                                               |
| 5    | Decision explanation in English, Marathi and Hindi, feedback tap endpoint, booking demo.                                                                         |
| 6+   | Switch stubs to real models one at a time as the ML person delivers, add monitoring, caching and latency tuning, then Mumbai and Nashik.                         |

## 11. Working with the ML person

- Change a contract only through a pull request in contracts/ that both approve.

- Ask for the feature list each model needs and make sure the route planner and last-mile agent can supply it (for example prev_bus_gap_min needs live or scheduled headways).

- Build the crowd feedback tap and the /v1/feedback endpoint in week 1 to 2, because it is the ML person's key training data.

- Before switching a model from stub to real, run the same test inputs through both and compare. Switch only if the real model is better.

- Use the ML person's registry.json to see which model versions are live and show model_version in logs.

## 12. Checklist

- [ ] Repo, folders and .env.example created

- [ ] Contracts signed off by both people

- [ ] All stubs return the correct format and pass contract tests

- [ ] Model client with fallback to stubs

- [ ] Orchestrator graph runs end to end on stubs

- [ ] Filter, Pareto and ranking covered by unit tests

- [ ] Next-bus rule and What-If outputs working

- [ ] Explanation numbers verified against facts

- [ ] Feedback endpoint live and storing in the agreed format

- [ ] Latency under 2 seconds on the demo request
