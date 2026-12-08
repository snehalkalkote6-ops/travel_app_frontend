# Fixtures

Example JSON for every endpoint the app calls, plus the shared agent objects. Use `api/` to build the
frontend mock server; every file validates against its Pydantic model (tests/contract/test_fixtures.py)
and against the JSON Schema of the same name in `contracts/agents/`.

All times are ISO 8601 with `+05:30`. Every GTFS id starts with the city prefix `PUN:`, `MUM:` or
`NSK:`. Money is rupees (`_inr`), distances metres (`_m`), durations minutes (`_min`), probabilities
and scores 0 to 1. Crowd is `Low`, `Medium`, `High` plus `crowd_score`; safety 1 is safest.

## The worked example

Every `plan_*` file tells the same story from the guides: at 08:05 the user is at Hinjewadi Phase 1
with Rs 100, must reach COEP by 09:00 and does not want to walk much.

| Journey | What it is | Outcome |
|---------|-----------|---------|
| j_001 | Walk 350 m, Bus 125, walk 120 m. Rs 35, 46 min, 88 % on time | **Rank 1** |
| j_002 | Same bus to Shivajinagar, auto for the last 1.1 km. Rs 70 (estimate) | Rank 2 |
| j_003 | Bus 110 + Bus 5 with one transfer. Rs 25, 56 min, packed | Rank 3 |
| j_007 | Metro + auto, Rs 120 | removed: `over_budget` |
| j_011 | Bus 350 via Baner, 55 % on time | removed: `low_on_time_prob` |
| j_004 | Bus 125 at 08:30, arrives 09:12 | removed: `too_late` |

## api/ — one file per endpoint

| Endpoint | Direction | Fixture | Schema (contracts/agents) |
|----------|-----------|---------|---------------------------|
| POST /v1/plan | request, typed text | `api/plan_request_text.json` | `plan_request.json` |
| POST /v1/plan | request, sliders/form (O1) | `api/plan_request_form.json` | `plan_request.json` |
| POST /v1/plan | request, voice | `api/plan_request_voice.json` | `plan_request.json` |
| POST /v1/plan | response `status: ok` | `api/plan_response_ok.json` | `final_response.json` |
| POST /v1/plan | response `status: clarify` | `api/plan_response_clarify.json` | `final_response.json` |
| POST /v1/plan | response `status: error` | `api/plan_response_error.json` | `final_response.json` |
| POST /v1/book | request | `api/book_request.json` | `booking_request.json` |
| POST /v1/book | response | `api/book_response.json` | `booking_response.json` |
| GET /v1/bookings/{id} | response (adds `journey`) | `api/booking_detail.json` | `booking_response.json` |
| GET /v1/bookings | response | `api/bookings_list.json` | `bookings_list.json` |
| POST /v1/feedback | request | `api/feedback_request.json` | `feedback_request.json` |
| POST /v1/feedback | response | `api/feedback_response.json` | `feedback_response.json` |
| GET /v1/config | response | `api/config.json` | `config.json` |
| GET /v1/me/preferences | response | `api/preferences.json` | `preferences.json` |
| PUT /v1/me/preferences | request (partial) | `api/preferences_update.json` | `preferences_update.json` |
| GET /v1/places/suggest | response | `api/places_suggest.json` | `places_suggest.json` |
| GET /v1/alerts?booking_id= | response | `api/alerts.json` | `alerts.json` |
| POST /v1/alerts/{id}/read | response (no request body) | `api/alert_read.json` | `alert_read.json` |
| PUT /v1/me/device-token | request (answers 204, no body) | `api/device_token_request.json` | `device_token_request.json` |
| DELETE /v1/me | response ("Delete my data") | `api/delete_me_response.json` | `delete_me_response.json` |
| any endpoint, HTTP 4xx/5xx | error body | `api/error_response.json` | `error_response.json` |

Auth responses (`/v1/auth/otp/request`, `/v1/auth/otp/verify`, `/v1/auth/refresh`) are small and
documented by the live OpenAPI page at `/docs`; with `DEMO_MODE=true` the OTP `123456` logs in any
phone number.

**Alerts can be marked read** (since 2026-11-26, contract 1.5.0). When the user has seen an
alert (opened the trip screen banner, tapped the push), send `POST /v1/alerts/{id}/read` with the
Bearer token and no body. It answers the alert with `read: true` (`alert_read.json`), and the
alert no longer appears in `GET /v1/alerts`. Sending it twice is fine (same answer). An alert of
another user's booking, or an id that does not exist, answers `404 not_found`. Alerts are
deleted by the server once the booking's ticket window (`valid_to`) has ended, so do not keep
alert ids beyond the trip. A read alert can come back as a new alert (new id) if the same delay
is reported again later.

**Night mode** (since 2026-11-26): `ui_overrides.night_mode: true` turns the night profile on for
that request. `false` (or leaving it out) means "no override": the saved preference from
`PUT /v1/me/preferences` decides, so `on` always uses the night profile, `off` never does, and
`auto` uses it after sunset. Night mode only changes the default weights; sliders or saved weights
still win.

**PUT /v1/me/device-token** (push alerts): send `{"token": "<FCM registration token>"}` after
login and whenever Firebase gives the phone a new token. One device per user: the latest token
wins. Answers `204` with no body.

**DELETE /v1/me** ("Delete my data", DPDP): answers `{"deleted": true, "removed": {...}}` with
a count per kind. Show a confirmation, not the numbers. After it, every token of that user
answers `401`: go back to the login screen.

**POST /v1/feedback needs the Bearer token** (since 2026-11-15; `401` without it) and allows
20 calls per hour per user (`429` with `error.code` `rate_limited`, the `error_response.json`
shape). The body is unchanged (`feedback_request.json`) and the tap is still stored without any
user id; the token only stops spam.

## What to read in `plan_response_ok.json`

- `recommendations[]` in rank order: `rank`, `score`, `journey`, `metrics`, `reasons`, and
  `model_versions` (turn into plain words for the "How we estimated this" section).
- Display fields (open item O3), all optional and never used for logic: `stop_name`, `lat`, `lon`
  on every `from`/`to`, `route_short_name` on transit legs, one encoded `polyline` per journey.
- `metrics.safety_factors` (open item O4): lighting, activity, police_distance, user_reports.
- `metrics.cost_is_estimate`: show `~Rs 70`. `last_mile.is_estimate`: Estimate tag on the card.
- `removed[]` reasons: `over_budget`, `too_late`, `over_walk_limit`, `low_on_time_prob`; anything
  else shows "Not suitable".
- `reasons[]` codes: `cheapest`, `fastest`, `low_walk`, `safest`, `least_crowded`, `step_free` and
  the pattern `NNpct_on_time`.
- `journey.next_departures` (optional, added after Document 2): up to 3 later buses on the same
  legs, `{trip_id, depart, arrive}`; `depart` is when that bus leaves the boarding stop, `arrive`
  is arrival at the destination. Empty or absent for walk, auto and cab journeys.
- `next_bus_advice`: `arrives_in_min` counts from the request's `now`; `reason_code`
  `estimate_from_schedule` means softer wording and a Schedule based tag.
- `what_if[]` has four tabs; `latest_safe_departure` is the line under them.
- `warnings[]`: `crowd_is_estimate`, `delay_is_estimate`, `safety_is_estimate`, `fare_is_estimate`,
  `live_bus_missing`, `traffic_unavailable`, `llm_parse_failed`, and `fare_unknown` (a fare could
  not be priced at all: that journey's `total_cost_inr` holds only its priced legs and
  `cost_is_estimate` is true; show "fare not known" rather than the number), and
  `llm_explain_failed` (`explanation_text` is the plain template text; show nothing extra),
  `asr_failed` (with status clarify: the voice note was not understood, ask to type),
  `translate_failed` (show nothing) and `tts_failed` (voice replies on, but no `audio_url`).
  Unknown codes go to the debug log.
- `status: clarify` carries `clarification_question`; resend the answer as text with the same
  `request_id`. `status: error` carries `error.code` and `error.message`; show Retry with the same
  `request_id`.

## Exact shape of the /v1/plan responses (updated 2026-11-15, when the endpoint went live)

The three `plan_response_*.json` files are now byte-for-byte the shape the real endpoint sends
(a test keeps it that way):

- **Every field is present; unused ones are `null`.** `error` and `clarification_question` appear
  in every response (null unless the status needs them); on walk legs `route_id`, `trip_id`,
  `stop_id`, `stop_sequence`, `stops_total`, `route_short_name` are `null`, and so on. Treat
  `null` and "missing" the same.
- Whole numbers of minutes and rupees come as `45.0`, `0.0` (JSON numbers either way).
- New optional fields, already in the contract: `accessibility.is_known` (false = no map data for
  that walk, so `step_free` is a cautious default) and, on walk miles, `availability_prob: null`
  and `is_estimate: false`.
- Warning codes can also be `last_mile_fallback`, `transit_scoring_fallback`, `scoring_fallback`,
  `next_bus_fallback`, `decision_fallback`, `display_fallback` (a step used its fallback): show
  the generic banner.
- Retry rules: the same `request_id` after `status: ok` returns the stored answer (nothing is
  recomputed); after `error` or `clarify` the request runs again. Another user's `request_id`
  gives HTTP 409 `conflict`; a device clock more than 5 minutes off gives HTTP 400
  `clock_skew`.

## Other folders

- `parsed_request.json`, `journey.json`, `journey_with_last_mile.json`, `scored_journey.json`,
  `final_response.json`, `plan_request.json`: the Document 2 examples, used by the backend's own
  schema tests.
- `models/`: sample input batches for the seven ML models (`/predict/*`), used by the stub contract
  tests and shared with the ML person.
