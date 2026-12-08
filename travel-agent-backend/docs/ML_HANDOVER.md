# ML hand-over: running the backend with your models

For the ML person. It covers how to run the backend with your model server, the rules your
endpoints must follow, how a model goes from stub to real (and back), and the data the backend
sends you. Details: Document 1 (your guide) and Backend Guide sections 10.4 and 10.5.

## 1. Run the backend with Docker and your model

You need Docker Desktop and a copy of this repository. Copy `.env.example` to `.env` (the default
values work for a local run).

```powershell
.\tasks.ps1 up --profile ml        # api :8000, worker, postgres, redis, otp, ml-serving :9000
.\tasks.ps1 dseed                  # demo data (first time only)
.\tasks.ps1 ddemo                  # one trip plan end to end
```

`ml-serving` on port 9000 is a placeholder. It answers every `/predict/<model>` with the
backend's rule-based stubs, under the stubs' own `model_version`, so the backend still labels
those answers as estimates (`crowd_is_estimate`, ...) and does not cache them. There are two ways to put your server in its place:

- **Your server on your own machine (simplest).** Start it on port 9000. In `.env`, set
  `DOCKER_MODEL_BASE_URL=http://host.docker.internal:9000`. Then run `.\tasks.ps1 up`
  without `--profile ml`.
- **Your server as a container.** In `docker-compose.yml`, replace the `build`/`image`/`command`
  of the `ml-serving` service with your image. Keep port 9000 and the same routes. The service
  mounts `./models_cache` read-only at `/app/models_cache`, so it can load the synced bundle
  (section 4).

The backend calls the address in `MODEL_BASE_URL`. Docker sets it from `DOCKER_MODEL_BASE_URL`,
which defaults to `http://ml-serving:9000`. It calls a model only when that model's flag in
`.env` is `false`:

```
USE_STUB_CROWD=false     # crowd now goes to your server; every other model stays on its stub
```

After any `.env` change, run `.\tasks.ps1 up` again. To see what the backend is using, open
`GET http://localhost:8000/v1/models/status`. For each model it lists stub or remote, the
model_version, and the `registry.json` version.

## 2. The contracts you must keep

The JSON schemas are in `contracts/models/<model>.input.json` and `.output.json`. The model
names are `crowd`, `delay`, `eta`, `safety`, `lastmile`, `fare` and `rank`.

| Rule | Detail |
|---|---|
| Route | `POST /predict/<model>` with body `{"items": [...]}` |
| Answer | `{"items": [...]}`, one output per input, **in the same order** (open item M1) |
| Version | every output carries `model_version`, e.g. `crowd-v0.2.0-lgbm` |
| Speed | a batch of 30 items answers in 100–200 ms |
| Time limit | the backend waits `MODEL_TIMEOUT_MS` (300 ms) for the **whole** call, then uses its stub |
| Your fallback | if your trained model fails, answer with your rules version and set `model_version` to the rules name. The backend treats an answer whose `model_version` is one of its stub versions (`crowd-v0.1.0-rules`, `safety-v0.1.0-osm-weights`, ...; `GET /v1/models/status` lists them as `stub_version`) as an estimate: it adds the `*_is_estimate` warning and never caches it |
| Health | `GET /health` answers 200 (Docker checks it) |
| Changes | never rename or remove a field. A change is a pull request on `contracts/` that both of us approve, with a version bump |

The backend checks every answer against the output schema. A wrong field, a wrong number of
items, an HTTP error or a slow answer makes it use its stub for that batch, add a warning code
(`crowd_is_estimate`, `delay_is_estimate`, ...) and carry on. A user never sees an error caused
by a model. After a connection failure, the backend leaves your server alone for 30 s.

## 3. Deliver a model

The deliverable is the Document 1 section 7 layout. Put the approved version in
`TravelAI/06_serving_bundle/`:

```
06_serving_bundle/
  registry.json                 {"crowd": {"current": "v0.2.0-lgbm", "previous": "v0.1.0-rules"}, ...}
  crowd/v0.2.0/                 (or crowd/ directly)
    model.txt                   the model file
    metadata.json  metrics.json  feature_list.json  input_schema.json  output_schema.json
```

`feature_list.json` is a JSON list of feature names. The backend uses it to confirm it can
supply every feature (open item M2).

## 4. Switching a model from stub to real (Backend Guide 10.4)

Repeat for each model. The order is fare (already real), crowd, delay, eta, lastmile, safety,
and rank last.

| Step | Who | What to run / do |
|---|---|---|
| 1. Approve | you | Update `registry.json` (the new version is `current`, the old one is `previous`). Copy the approved folder into `06_serving_bundle/`. |
| 2. Copy | backend | `.\tasks.ps1 sync-models "G:\My Drive\TravelAI\06_serving_bundle"` (or the rclone remote `gdrive:TravelAI/06_serving_bundle`). This copies the bundle to `models_cache/`, prints the `registry.json` versions and runs the feature check. Then restart your server: `docker compose --profile ml restart ml-serving`. |
| 2a. Flush the cache | backend | `sync-models` does it for you: it deletes the cached crowd and safety answers in Redis (`crowd:*`, `safety:*`), so no answer of the old version is served. If it prints "the model cache was not flushed" (Redis was down), run `.\tasks.ps1 flush-model-cache` once Redis is up. |
| 2b. Features | both | `python scripts/check_features.py crowd`. Each feature is reported as **sent**, **derived**, **ml_side**, **contract_change** or **missing**. Agree on anything in the last two groups first. It also checks that `input_schema.json` and `output_schema.json` match `contracts/models/`. |
| 2c. Contracts | both | If the contract has to change: a pull request on `contracts/models/`, then `.\tasks.ps1 dtest` (the contract tests run the stubs and the endpoint against the schemas). |
| 3. Compare | both | `python scripts/compare_models.py crowd crowd_cases_1000.json` with your 1,000 test cases (format in section 8). It prints your Document 1 metrics for the stub and your model on the same inputs. |
| 4. Speed and fallback | backend | The same command times one batch of 30, 10 times (p90 must be at most 200 ms). It also checks that a server slower than `MODEL_TIMEOUT_MS` makes the backend use the stub. The exit code is 0 when the contract, latency and fallback checks pass. |
| 5. Staging | backend | Set `USE_STUB_CROWD=false` on staging for a day. Watch `model_call_log`: error rate, stub rate, latency and model_version (query below). |
| 6. Production | both | Switch only if your model is better. The stub stays as the fallback. |

```sql
-- step 5: one day of calls for one model
select model_version, used_stub, count(*), round(avg(latency_ms)) as avg_ms,
       count(*) filter (where error is not null) as errors
from model_call_log
where model = 'crowd' and created_at > now() - interval '1 day'
group by 1, 2;
```

## 5. Rollback

- **Back to the stub (instant):** set `USE_STUB_<MODEL>=true` in `.env` (for example
  `USE_STUB_CROWD=true`), then run `.\tasks.ps1 up`. Nothing else changes.
- **Back to the previous model files:** `.\tasks.ps1 sync-models models_cache\.previous`.
  Every sync keeps the old copy in `models_cache\.previous`. Then restart `ml-serving`.
  Like every sync, this flushes `crowd:*` and `safety:*` in Redis (or run
  `.\tasks.ps1 flush-model-cache` by hand).

How the cache stays honest across a switch or a rollback: an answer is cached only when its
`model_version` is not one of the backend's stub versions, and a cached answer is served only
when its `model_version` equals the `current` version in `models_cache/registry.json` (when
there is no `registry.json`: the version your server last answered with; a restarted backend
serves nothing from the cache until your server has answered once). The flush is the second
safety net and frees the memory.

## 6. p_on_time calibration

The app hides `p_on_time` until you confirm it is calibrated: when you say "80%", trips arrive on
time about 80% of the time. `compare_models.py delay ...` reports `p_on_time_brier` and
`p_on_time_ece` (expected calibration error; lower is better, 0 is perfect). Send the backend
person your calibration result. When both of you agree it is calibrated, the backend sets
`CALIBRATED_P_ON_TIME=true` in `.env`. `GET /v1/config` then answers `show_p_on_time: true`
and the app starts showing it.

## 7. Data the backend exports for you (Backend Guide 10.5)

Every night at 00:30 IST the worker writes the previous day's rows to `exports/feedback/`. "The
previous day" means the day the backend received them.

| File | Columns | Dataset |
|---|---|---|
| `crowd_feedback_YYYY-MM-DD.csv` | city, route_id, stop_id, time, crowd, could_board | D10 |
| `route_choices_YYYY-MM-DD.csv` | date, hour, day_of_week (0 = Monday), city, rank_position, modes, w_time, w_cost, w_safety, w_crowd, w_walk, w_on_time | D16 (ranker) |

- `crowd` is the raw tap. Map Empty and Seats to Low, Standing to Medium, and Packed to High.
- Neither file contains a user id, request id, booking id or phone number. Route choices are cut
  to date and hour. The tests check this.
- A day without rows still produces a file with the header only, so an empty file means "no
  feedback that day", not "the job did not run".
- Other days, by hand: `python scripts/export_feedback.py --days 7` (or `--date 2026-11-23`). In
  Docker: `docker compose exec api python scripts/export_feedback.py --days 7`.

Copying to Drive with rclone, on the machine that runs Docker (set up once with `rclone config`
and a remote named `gdrive`):

```
rclone copy exports/feedback gdrive:TravelAI/01_data/raw/crowd_feedback --include "crowd_feedback_*.csv" --ignore-existing
rclone copy exports/feedback gdrive:TravelAI/01_data/raw/app_usage      --include "route_choices_*.csv"  --ignore-existing
```

`.\tasks.ps1 push-feedback` runs both commands. `--ignore-existing` keeps the rule "never
overwrite a file in raw/". `app_usage/` is a new folder under `01_data/raw/` for D16. To run it
every night after the export, use Windows Task Scheduler:

```
schtasks /Create /TN "TravelAI push feedback" /SC DAILY /ST 01:00 /TR "powershell -File C:\projects\travel-agent\tasks.ps1 push-feedback"
```

`model_call_log` (which model version answered which request) stays in the backend database.
Ask for an extract when you need one.

## 8. Test case file for compare_models.py

Each case is a model input plus what really happened. You can use any of these formats:

- **JSON:** a list of `{"input": {...}, "expected": {...}}` (or `{"cases": [...]}`).
- **JSON Lines (`.jsonl`):** one case per line.
- **CSV:** one column per input field. Nested fields use dots (`weather.rain_mm`, `origin.lat`).
  Lists and objects go in as JSON text (`polyline`, `journeys`). Outcome columns start with
  `expected.`

| Model | expected fields | Metrics printed (stub vs real) |
|---|---|---|
| crowd | `crowd_level` (Low/Medium/High or the raw tap), optional `load_pct` | accuracy, macro F1, confusion matrix, MAE on load_pct |
| delay | `delay_min` (actual minus scheduled) | MAE, pinball loss p50 and p90, p_on_time Brier and ECE |
| eta | `eta_min` (real trip duration) | MAE, MAPE, p90 coverage |
| safety | `rating` (survey, 0–1) | Pearson and Spearman correlation |
| lastmile | `wait_min`, optional `got_vehicle` | MAE, MAPE, p90 coverage, availability Brier and ECE |
| fare | `fare_inr` | MAE, MAPE |
| rank | `chosen_journey_id` | top-1 accuracy, mean reciprocal rank |

Example: `python scripts/compare_models.py delay delay_cases.csv --url http://127.0.0.1:9000 --json report.json`.
