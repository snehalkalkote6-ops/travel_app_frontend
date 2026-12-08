# Integration guide

For a teammate who connects the frontend, the ML models or real data to this backend.

| Also read | For |
|---|---|
| [README.md](../README.md) | Docker details, local Windows setup, CI |
| [ML_HANDOVER.md](ML_HANDOVER.md) | Model contracts, switching a model on, rollback, data export |
| [tests/fixtures/README.md](../tests/fixtures/README.md) | Example JSON for every app endpoint, with notes for the app |
| [STATUS.md](STATUS.md) | What is built, what is missing, known bugs and risks |

## 1. What the backend does

It plans a trip in Pune and ranks the options. A user types, speaks (English, Hindi, Marathi) or
fills in a form: "Rs 100, reach college by 9 AM, don't walk much". The backend then:

1. reads the request (an LLM, Gemini, parses text and voice; the form path skips this),
2. asks OpenTripPlanner (OTP) for routes: bus, metro, train, walk, auto, cab,
3. adds the first and last mile, crowd, delay, travel time, safety and fare,
4. advises on the next bus and on leaving later,
5. removes options that break a limit, ranks the rest, and explains the choice,
6. offers a demo booking, delay alerts and crowd feedback.

It is FastAPI with 9 agents under a LangGraph orchestrator, plus PostgreSQL/PostGIS, Redis, OTP
and a background worker. Filtering, scoring and ranking are plain Python. The LLM only parses the
request, words the explanation, translates and transcribes. Every model has a rule-based stub, so
nothing depends on a trained model. If a model, an API or the LLM fails, the request continues
with a fallback and a warning code. The one fatal dependency is OTP: without routes (OTP down, no
route found, or outside the service area) the request ends in an error.

## 2. Set up on Windows with Docker

### You need

- Windows with [Docker Desktop](https://www.docker.com/products/docker-desktop/) running, Git and
  PowerShell. Nothing else: Python runs inside the containers.
- Enough free memory: OpenTripPlanner alone uses about 3 GB.

### Ask the backend owner (privately)

Send secrets through a private channel. Never put them in Git, an issue or a pull request.

| What | When you need it |
|---|---|
| Access to the GitHub repository | Always |
| `pune.osm.pbf` (the Pune map extract, not in Git, about 25 MB) | First setup. You can also cut your own: [Document 1](Document_1_AI_ML_Models_Data_Collection_and_Google_Drive_Guide.md), dataset D3 |
| Access to the team's Google Drive folder | Real data, model bundles, feedback export |
| `INTERNAL_SERVICE_TOKEN` | Only to send delay events to a backend someone else runs |
| `JWT_SECRET`, `PHONE_HASH_SALT` | Only if you share a server or database. The defaults work locally |
| Firebase project ID and service-account JSON | Only for push alerts (see [known limits](#9-known-limits)) |

**Do not ask for a Gemini key.** Create your own in
[Google AI Studio](https://aistudio.google.com/apikey) and put it only in your `.env`. Do not use
any key you find in the repository or its history.

### First-time setup

Run from PowerShell.

```powershell
git clone git@github.com:Shreyash12-dev/travel-agent.git   # or the HTTPS URL
cd travel-agent
Copy-Item .env.example .env
```

1. Open `.env` and set `LLM_API_KEY=<your Gemini key>`. Everything else can stay. Without a key
   the app still runs: text parsing falls back to a very simple reading, the explanation is a
   template, and voice asks the user to type.
2. Copy `pune.osm.pbf` into `routing/`.
3. Build the demo timetable and the OTP graph. This is needed once, **before** the first start
   (it builds the backend image too, and takes a few minutes):

   ```powershell
   docker compose run --rm --no-deps api python scripts/make_demo_gtfs.py
   docker compose run --rm --no-deps otp --build --save
   ```

4. Start the stack, load the demo data and send a test request:

   ```powershell
   .\tasks.ps1 up        # = docker compose up -d --build --wait: api, worker, postgres, redis, otp
   .\tasks.ps1 dseed     # demo user, Pune places, demo timetable, headways
   .\tasks.ps1 ddemo     # "Rs 100, college by 9 AM" against your API
   ```

5. Open **http://localhost:8000/docs** (interactive API documentation).

| Address | What |
|---|---|
| http://localhost:8000/docs | API, try requests here |
| http://localhost:8000/health | 200 when Postgres and Redis answer |
| http://localhost:8000/v1/models/status | Which models are stubs |
| http://localhost:8080 | OpenTripPlanner |

### Every day

```powershell
.\tasks.ps1 up                 # start; also run it after any .env change or git pull
.\tasks.ps1 logs api           # follow a service's log (api, worker, otp, ...)
.\tasks.ps1 down               # stop; the database is kept
```

Code in `app/` reloads by itself. After changing worker code: `docker compose restart worker`.

## 3. Run the tests

Start the stack and run `dseed` once first.

```powershell
.\tasks.ps1 dtest                    # all offline tests in the api container, with coverage
.\tasks.ps1 dtest tests/unit -x      # extra arguments go to pytest
.\tasks.ps1 dlint                    # ruff, format, mypy, contracts up to date
```

- Tests run on the default settings, whatever your `.env` says. Only the Postgres, Redis and OTP
  addresses come from your machine.
- They use the same database and Redis as your local API, so test rows appear there.
- `dtest` never calls the internet. The live tests call the real Gemini and gTTS with your key:
  `docker compose exec api python -m pytest -m live -rs`. A skip there means Google was busy.

## 4. Main endpoints

The app uses `/health` and `/v1/...`. Schemas for the app are in
[contracts/agents/](../contracts/agents/), for the ML models in
[contracts/models/](../contracts/models/). Fixtures are in
[tests/fixtures/api/](../tests/fixtures/api/). "Bearer" means
`Authorization: Bearer <access_token>`.

| Endpoint | Auth | Fixtures | Schema (`contracts/agents/`) |
|---|---|---|---|
| `GET /health`, `GET /v1/models/status` | none | see `/docs` | |
| `GET /v1/config` | none | [config](../tests/fixtures/api/config.json) | `config` |
| `POST /v1/auth/otp/request`, `/otp/verify`, `/refresh` | none | see `/docs` | |
| `POST /v1/plan` | Bearer | requests: [text](../tests/fixtures/api/plan_request_text.json), [form](../tests/fixtures/api/plan_request_form.json), [voice](../tests/fixtures/api/plan_request_voice.json); responses: [ok](../tests/fixtures/api/plan_response_ok.json), [clarify](../tests/fixtures/api/plan_response_clarify.json), [error](../tests/fixtures/api/plan_response_error.json) | `plan_request`, `final_response` |
| `GET /v1/places/suggest?q=` | Bearer | [places_suggest](../tests/fixtures/api/places_suggest.json) | `places_suggest` |
| `POST /v1/voice/upload` (multipart field `file`) | Bearer | [voice_upload](../tests/fixtures/api/voice_upload.json) | `voice_upload` |
| `GET /v1/voice/files/{file}` (open the signed `audio_url` as given) | signed URL | | none |
| `POST /v1/book` | Bearer | [request](../tests/fixtures/api/book_request.json), [response](../tests/fixtures/api/book_response.json) | `booking_request`, `booking_response` |
| `GET /v1/bookings`, `GET /v1/bookings/{id}` | Bearer | [list](../tests/fixtures/api/bookings_list.json), [detail](../tests/fixtures/api/booking_detail.json) | `bookings_list`, `booking_response` |
| `POST /v1/feedback` | Bearer | [request](../tests/fixtures/api/feedback_request.json), [response](../tests/fixtures/api/feedback_response.json) | `feedback_request`, `feedback_response` |
| `GET /v1/alerts?booking_id=` | Bearer | [alerts](../tests/fixtures/api/alerts.json) | `alerts` |
| `POST /v1/alerts/{id}/read` | Bearer | [alert_read](../tests/fixtures/api/alert_read.json) | `alert_read` |
| `GET`, `PUT /v1/me/preferences` | Bearer | [response](../tests/fixtures/api/preferences.json), [update](../tests/fixtures/api/preferences_update.json) | `preferences`, `preferences_update` |
| `PUT /v1/me/device-token` (answers 204) | Bearer | [device_token_request](../tests/fixtures/api/device_token_request.json) | `device_token_request` |
| `DELETE /v1/me` (delete my data) | Bearer | [delete_me_response](../tests/fixtures/api/delete_me_response.json) | `delete_me_response` |
| `POST /internal/live-events` (not for the app, not in `/docs`) | `X-Service-Token` | | none |
| Any 4xx / 5xx | | [error_response](../tests/fixtures/api/error_response.json) | `error_response` |

## 5. Connect the frontend

### API_BASE_URL

Set the app's `API_BASE_URL` to the machine that runs the backend.

| App runs on | `API_BASE_URL` |
|---|---|
| Browser on the same PC | `http://localhost:8000` |
| Android emulator on the same PC | `http://10.0.2.2:8000` |
| Phone or another laptop on the same Wi-Fi | `http://<backend PC's LAN IP>:8000` (`ipconfig`, IPv4 address) |

- For a phone, allow port 8000 (only that port) in Windows Firewall, on a network you trust.
- Mobile platforms block plain `http://` by default. Allow it in development builds only.
- A web app needs its origin in `CORS_ORIGINS` in `.env` (then `.\tasks.ps1 up`). Native apps do
  not need CORS.

### Auth flow

1. `GET /v1/config` at start-up (no token): feature switches (`voice_enabled`, `show_p_on_time`,
   `demo_mode`), default weights, cities, rate limit and the privacy notice.
2. `POST /v1/auth/otp/request` with `{"phone": "+919999999999"}`.
3. `POST /v1/auth/otp/verify` with `{"phone": "...", "otp": "123456"}` (optional `language`:
   `en`, `hi`, `mr`). It returns `access_token`, `refresh_token`, `expires_in` and `user`.
4. Send the access token on every other call. It lasts 15 minutes.
5. On `401`, call `POST /v1/auth/refresh` with `{"refresh_token": "..."}` once, then retry. Each
   refresh token works **once**: save the new pair, and do not run two refreshes at the same time.
   If refresh also answers `401`, show the login screen. Refresh tokens last 30 days.

With `DEMO_MODE=true`, OTP `123456` logs in any phone number. There is no SMS provider yet.

Try it:

```powershell
$base  = "http://localhost:8000"
$login = Invoke-RestMethod -Method Post "$base/v1/auth/otp/verify" -ContentType "application/json" `
  -Body '{"phone":"+919999999999","otp":"123456"}'
$headers = @{ Authorization = "Bearer $($login.access_token)" }
Invoke-RestMethod "$base/v1/me/preferences" -Headers $headers
```

### Planning a trip

- **Update the dates before posting a fixture.** `now` must be within 5 minutes of the server
  clock (`400 clock_skew`). Also move `depart_after` and `arrive_by` to a coming day.
- Make a new `request_id` for each trip. Resend the same one to retry: after `status: ok` you get
  the stored answer; after `clarify` or `error` it runs again. Another user's ID gives `409`.
- `status: ok`: show `recommendations` in rank order.
- `status: clarify`: show `clarification_question`; send the answer as text with the same
  `request_id`.
- `status: error`: `error.code` is `routing_unavailable`, `no_route`, `outside_service_area` or
  `internal_error`. Show Retry.
- A field that is `null` and a missing field mean the same.
- Use a client timeout of at least 6 s (voice requests can take up to 5.5 s).

Details of every response field:
[tests/fixtures/README.md](../tests/fixtures/README.md).

### Warning codes

`warnings[]` can come with a successful plan. Send unknown codes to the debug log.

| Code | Meaning | What the app shows |
|---|---|---|
| `crowd_is_estimate`, `delay_is_estimate`, `safety_is_estimate`, `fare_is_estimate` | Rule-based value, not a trained model | An "Estimate" label |
| `traffic_unavailable` | Scheduled travel time used (always set today) | Schedule-based wording |
| `live_bus_missing` | No live bus position; timetable used | "Schedule based" |
| `fare_unknown` | A leg has no price | "Fare not known" instead of that total |
| `llm_parse_failed` | The text was read without the LLM | Ask the user to check the trip |
| `llm_explain_failed` | `explanation_text` is the plain template | Nothing extra |
| `asr_failed` | Voice note not understood (comes with `clarify`) | Ask to type |
| `translate_failed` | Hindi or Marathi parsed untranslated | Nothing |
| `tts_failed` | Voice reply wanted but there is no `audio_url` | Text only |
| `last_mile_fallback`, `transit_scoring_fallback`, `scoring_fallback`, `next_bus_fallback`, `decision_fallback`, `display_fallback` | A step failed or timed out and used its fallback | A generic banner |

Auto and cab estimates are also flagged on the data itself (`cost_is_estimate`,
`last_mile.is_estimate`).

### HTTP errors

Every error body is `{"error": {"code", "message"}, "request_id"}`. Quote the `request_id` when
you report a problem; it is in the server log.

| Status | `error.code` |
|---|---|
| 400 | `clock_skew`, `bad_request` |
| 401 | `unauthorized` |
| 403 | `voice_disabled` |
| 404 | `not_found`, `plan_expired` |
| 409 | `conflict` |
| 410 | `journey_departed`, `expired` (voice link) |
| 413 / 415 | `payload_too_large`, `unsupported_media_type` |
| 422 | `validation_error`, `audio_too_long` |
| 429 | `rate_limited` (30 plans per minute, 20 feedback calls per hour, 5 OTP requests per hour) |
| 500 | `internal_error` |
| 503 | `booking_unavailable` (demo mode off), `not_configured` (internal route switched off) |

### Testing delay alerts

Set `INTERNAL_SERVICE_TOKEN` in `.env` to any long random value and run `.\tasks.ps1 up`. Book a
trip that is active **now**: the ticket window runs from 10 minutes before departure to 60 minutes
after arrival. Then report a delay on one of its routes (under 3 min: no alert; from 10 min the
alert suggests rebooking):

```powershell
Invoke-RestMethod -Method Post "http://localhost:8000/internal/live-events" `
  -Headers @{ "X-Service-Token" = "<your token>" } -ContentType "application/json" `
  -Body '{"type":"delay","route_id":"PUN:125","delay_min":12}'
```

## 6. Plug in ML models

Read [ML_HANDOVER.md](ML_HANDOVER.md). It has the endpoint rules, the bundle layout, the
switch and rollback steps and the test-case format. In short:

- Serve `POST /predict/<model>` as defined in `contracts/models/` (`{"items": [...]}` in and out,
  same order, `model_version` on every output), plus `GET /health`. The whole call must finish
  within 300 ms, or the backend uses its stub.
- Models: `crowd`, `delay`, `eta`, `safety`, `lastmile`, `fare`, `rank`.
- `.\tasks.ps1 up --profile ml` starts a placeholder on port 9000 that serves the stubs. To use a
  server on your PC instead, set `DOCKER_MODEL_BASE_URL=http://host.docker.internal:9000`.
- Switch one model on with `USE_STUB_<MODEL>=false` in `.env`, run `.\tasks.ps1 up`, and check
  `/v1/models/status`.

Checking a delivered model, with Docker only. Put the test cases in `exports/`: it is ignored by
Git and visible inside the container.

```powershell
.\tasks.ps1 sync-models "G:\My Drive\TravelAI\06_serving_bundle"     # copy into models_cache/
docker compose --profile ml restart ml-serving                       # if you serve from compose
docker compose exec api python scripts/check_features.py --all        # can the backend send every feature?
docker compose exec api python scripts/compare_models.py crowd exports/crowd_cases.json --json exports/crowd_report.json
```

`compare_models.py` compares your endpoint with the stub on the same cases and checks the
contract, the speed (a batch of 30 within 200 ms at p90) and the fallback. It exits 0 when those
pass; whether the model is better is a team decision.

`sync-models` runs on Windows. Its last step (`check_features`) and the `.\tasks.ps1 compare` and
`check-features` shortcuts need the [local Windows setup](../README.md#local-windows-setup); the
`docker compose exec` commands above do not. If the api container is not running during a sync,
run `.\tasks.ps1 flush-model-cache` afterwards.

## 7. Plug in real data

Data files never go into Git.

### Timetable (GTFS)

The current timetable is **synthetic demo data**. To use the real feed:

1. Copy the zip into `routing/`.
2. In `routing/build-config.json`, point `transitFeeds` → `source` at it. Keep `feedId` `PUN`.
   This file is committed, so the change goes through a pull request.
3. Rebuild the routing graph:

   ```powershell
   docker compose stop otp
   docker compose run --rm --no-deps otp --build --save
   docker compose up -d otp
   ```

4. Load stops, routes and headways (the same zip, with the stack running):

   ```powershell
   docker compose exec api python -m scripts.load_gtfs routing/<feed>.zip pune
   docker compose exec api python -m scripts.build_headways routing/<feed>.zip pune
   ```

`load_gtfs` adds and updates rows; it does not remove the demo stops and routes
(`build_headways` does replace the city's headways). For a clean database, run `docker compose down -v` (**deletes all your local data**), then `.\tasks.ps1 up`,
the two commands in step 4, and `.\tasks.ps1 dseed` (it keeps the loaded timetable).

The tests and CI are run against the demo data. If a test fails only after you load real data,
check for that first.

### Places (gazetteer)

A CSV with the columns `city, name_en, name_hi, name_mr, aliases, kind, lat, lon` (aliases
separated by `|`). Rows outside the city are skipped and reported.

```powershell
docker compose exec api python -m scripts.load_gazetteer exports/gazetteer_pune.csv
```

### Not loadable yet

These need a loader (or a client) written in the backend. Agree on the file format with the
backend owner first.

| Data | Effect today |
|---|---|
| Fare tables (D4) | The fare stub uses built-in tariffs |
| Holidays and events (D7) | `is_holiday` is always false |
| Auto stands (D11) | Distance to the nearest stand is never sent to the model |
| OSM walkway accessibility | Every walk is "unknown", so never marked step-free |
| Traffic and weather feeds | No traffic client; weather is always empty |

## 8. Team rules

- **Branch and pull request.** Branch from `main`, push the branch, open a pull request. Do not
  push to `main`.
- **CI must be green** before merging: ruff, format, mypy, contracts, migrations and seed, tests,
  image build. Run `.\tasks.ps1 dlint` and `.\tasks.ps1 dtest` before you push.
- **`contracts/` changes need both approvals:** the backend owner and the ML person, in a pull
  request. Tell the frontend person about any change to what the app sees. Never rename or remove
  a field silently; bump the version.
  - `contracts/agents/` is generated. Change the Pydantic model in `app/schemas/`, raise
    `CONTRACT_VERSION` in `scripts/export_schemas.py`, run
    `docker compose exec api python scripts/export_schemas.py`, and update the fixtures.
- **Never commit** `.env`, keys, service-account files, GTFS, OSM, graph or model files.
- **Never delete a stub.** It is also the fallback.
- Filtering, scoring, ranking and the next-bus rule stay plain, tested Python, not LLM output.
- A test that calls a real outside service is marked `@pytest.mark.live`.

## 9. Known limits

From [STATUS.md](STATUS.md) (audit of 2026-11-24, fixes noted to 2026-11-26).

**Data and coverage**

- Routing uses an invented demo bus feed for Pune. Places come from a 46-row seed list.
- Mumbai and Nashik have only city boundaries and assumed peak hours; no routing data.
- See [not loadable yet](#not-loadable-yet) for fares, holidays, auto stands, walkways, traffic
  and weather.

**Models and results**

- No trained model has been delivered; results are rule-based estimates. `p_on_time` is hidden
  until it is confirmed as calibrated.
- "Leave later" options move the same journey in time without asking OTP again.
- The crowd cache key ignores direction and trip, which will matter for a real crowd model.
- The nightly export has crowd taps and route choices, not trip ratings.

**Speed and outside services**

- Form requests take about 1.4–1.8 s, mostly waiting for the LLM wording. Text requests take
  longer than 2 s; voice can take up to 5.5 s.
- Gemini can be busy; the app then falls back. Speech output uses gTTS, an unofficial service.

**App features**

- Booking is a demo: no payment and no real operator.
- No SMS provider. With `DEMO_MODE=false` the OTP is written to the server log in plain text.
- Push alerts are off until the Firebase project exists. In Docker the service-account file also
  needs a volume mount, which `docker-compose.yml` does not have yet.
- Consent is not recorded on the server; the Hindi and Marathi privacy text needs review.

**Deployment and process**

- There is no production deployment or HTTPS. Compose publishes Postgres, Redis, OTP and the ML
  placeholder with weak or no passwords: **do not run it on a shared network or a public server.**
- Contract approvals have not been recorded yet.

## 10. Troubleshooting

Start with `docker compose ps` (is everything healthy?) and `.\tasks.ps1 logs api`.

### 401: token expired

Messages include `token expired`, `invalid token` and `refresh token revoked or unknown`.

- Access token older than 15 minutes: refresh it ([auth flow](#auth-flow)). In `/docs`, log in
  again and paste the new token under **Authorize**.
- `revoked or unknown`: that refresh token was already used. Log in again.
- Also log in again after a `JWT_SECRET` change, a database or Redis reset, or "delete my data".

### 429 on OTP: "too many OTP requests"

The limit is 5 requests per phone number per hour.

- In demo mode you can skip the request and call `/v1/auth/otp/verify` with `123456` directly.
- Or use another phone number, or wait an hour.
- On your own machine you can clear the counters:

  ```powershell
  docker compose exec -T redis redis-cli --scan --pattern "otp_req:*" |
    ForEach-Object { docker compose exec -T redis redis-cli del $_ }
  ```

`too many wrong attempts`: request a new OTP, which resets the count. In demo mode, just use
`123456`.

### Port 8000 is already in use

```powershell
Get-NetTCPConnection -LocalPort 8000 -State Listen |
  ForEach-Object { Get-Process -Id $_.OwningProcess }
```

- A `python` process: usually an API started on Windows (`.\tasks.ps1 run`). Stop it.
- `com.docker.backend` or `wslrelay`: a container holds the port. Find it with `docker ps` and
  stop that container; do not end the Docker process.
- To run the API on Windows instead of Docker: `docker compose stop api` first.

The same check works for 5432 (often a locally installed PostgreSQL), 6379, 8080 and 9000.

### Docker is not running

An error mentioning `dockerDesktopLinuxEngine` or "cannot connect to the Docker daemon": start
Docker Desktop, wait until it says it is running, check with `docker info`, then run the command
again.

### `up` fails or times out on `otp`

Check `.\tasks.ps1 logs otp`.

- `routing/graph.obj` is missing: do steps 2 and 3 of the [first-time setup](#first-time-setup).
- The graph cannot be loaded after an image update: a graph only works with the OTP build that
  wrote it. Rebuild it.
- Out of memory: close other programs or give Docker more memory.

### PowerShell will not run `tasks.ps1`

"Running scripts is disabled on this system":

```powershell
powershell -ExecutionPolicy Bypass -File .\tasks.ps1 up
```

### Windows Smart App Control blocks a program or library

Typical message: "An Application Control policy has blocked this file" (often as
`DLL load failed`).

- Use Docker: the containers are Linux and are not affected.
- In a local venv, run tools as modules (`python -m pytest`, `python -m pip`), not as `.exe`
  files, do not use `--cov`, and follow the
  [Windows note in the README](../README.md#windows-note-smart-app-control). Do not upgrade the
  Windows `asyncpg` pin in `requirements.txt`.

### Voice is disabled (`403 voice_disabled`)

1. Set `VOICE_ENABLED=true` in `.env`.
2. Run `.\tasks.ps1 up`, and check that `/v1/config` says `voice_enabled: true`.

Also: speech recognition needs your `LLM_API_KEY` (or your own `ASR_URL`), otherwise the result is
`asr_failed`. Uploads must be WAV or M4A, at most 30 s and 5 MB. A spoken reply also needs
`voice_replies: true` in the user's preferences.

### Other problems

| Symptom | Fix |
|---|---|
| A `.env` change has no effect | Run `.\tasks.ps1 up`. `docker compose restart` does not re-read `.env` |
| A service on your PC is unreachable from the API | Inside Docker `localhost` is the container. Use `http://host.docker.internal:<port>` |
| `400 clock_skew` | `now` is old (a fixture date) or the device clock is wrong |
| `outside_service_area` or `no_route`, or no bus options | Stay inside Pune. The demo data has only 5 bus routes, running from about 06:00 to 22:00 |
| `refusing to start: JWT_SECRET ...` | Outside local demo mode, set a random secret of 32+ characters |
