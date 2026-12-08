# Document 1: AI/ML Models, Data Collection and Google Drive Guide

For the AI/ML person. Project: AI Multimodal Travel Decision Agent (Pune, Mumbai, Nashik)

## 1. Your responsibility

You own everything about data and models: collecting data, cleaning it, training models, saving data and models to Google Drive, and delivering each model so the AI agents person can call it. You do **not** build the agents. The agents person calls your models through the fixed input/output contracts in section 3, so you never wait for each other.

**Golden rule:** never change an input or output field name without agreeing it with the agents person. If you must change it, bump the version (v1 to v2) and keep the old one working.

## 2. Shared conventions

| Item          | Rule                                                                                               |
|---------------|----------------------------------------------------------------------------------------------------|
| Time          | ISO 8601 with timezone, e.g. 2026-11-10T08:45:00+05:30                                             |
| Distance      | kilometres (distance_km) or metres (distance_m), always in the field name                          |
| Duration      | minutes (\_min suffix)                                                                             |
| Money         | Indian rupees (\_inr suffix)                                                                       |
| Coordinates   | {"lat": 18.52, "lon": 73.85} (WGS84)                                                               |
| Crowd level   | "Low", "Medium", "High" plus load_pct 0 to 100                                                     |
| Safety score  | 0 to 1, where 1 is safest                                                                          |
| Probabilities | 0 to 1                                                                                             |
| IDs           | use the GTFS stop_id, route_id, trip_id exactly as in the feed, prefixed by city: PUN:, MUM:, NSK: |
| Versions      | every output carries model_version, e.g. crowd-v0.1.0-rules or crowd-v0.2.0-lgbm                   |
| Cities        | city is one of pune, mumbai, nashik                                                                |

Start every model as a **rule-based version** (the stub) with the same contract, then replace the inside with the trained model. The agents person never notices.

## 3. Model contracts (input and output)

Every model is exposed as a function and as an HTTP endpoint. Every endpoint accepts a list under items so many routes can be scored in one call (faster).

### Model 1: Per-bus crowd model

**Purpose:** predict how crowded each upcoming bus will be at the user's boarding stop, and the chance of getting a seat.

**Endpoint:** POST /predict/crowd

**Input (per item):**

{  
"city": "pune",  
"route_id": "PUN:125",  
"trip_id": "PUN:125_0845_01",  
"stop_id": "PUN:S_2231",  
"stop_sequence": 12,  
"stops_total": 30,  
"departure_time": "2026-11-10T08:45:00+05:30",  
"prev_bus_gap_min": 18,  
"next_bus_gap_min": 4,  
"live_delay_min": 3,  
"bus_type": "standard",  
"weather": {"rain_mm": 0.0, "temp_c": 27},  
"is_holiday": false,  
"event_flag": "none"  
}

**Output (per item):**

{  
"crowd_level": "High",  
"load_pct": 92,  
"seat_chance": 0.05,  
"confidence": 0.71,  
"model_version": "crowd-v0.1.0-rules"  
}

| Field          | Meaning                                                                                                                                         |
|----------------|-------------------------------------------------------------------------------------------------------------------------------------------------|
| Algorithm      | Rules first (peak hour x gap before bus x stop popularity), then LightGBM classifier (Low/Medium/High) and a regressor for load_pct             |
| Training label | Crowd-feedback taps (Empty, Seats, Standing, Packed mapped to Low/Medium/High)                                                                  |
| Key features   | prev_bus_gap_min, next_bus_gap_min, hour, day of week, holiday, stop type (college, IT park, station), stop_sequence / stops_total, rain, event |
| Metrics        | Accuracy, macro F1, confusion matrix, MAE on load_pct                                                                                           |
| Saved as       | crowd/vX.Y.Z/model.txt (LightGBM booster) plus metadata                                                                                         |

### Model 2: Transit delay model

**Purpose:** predict delay for a bus, metro or train, and the probability of arriving on time given a deadline slack.

**Endpoint:** POST /predict/delay

**Input (per item):**

{  
"city": "pune",  
"mode": "bus",  
"route_id": "PUN:125",  
"trip_id": "PUN:125_0845_01",  
"from_stop_id": "PUN:S_2231",  
"to_stop_id": "PUN:S_3302",  
"scheduled_departure": "2026-11-10T08:45:00+05:30",  
"scheduled_travel_min": 38,  
"slack_min": 10,  
"weather": {"rain_mm": 2.5, "temp_c": 25},  
"is_holiday": false  
}

**Output (per item):**

{  
"delay_p50_min": 4,  
"delay_p90_min": 11,  
"p_on_time": 0.82,  
"model_version": "delay-v0.1.0-buffer"  
}

| Field          | Meaning                                                                                            |
|----------------|----------------------------------------------------------------------------------------------------|
| slack_min      | Minutes of spare time before the user's deadline. p_on_time is the chance delay is less than slack |
| Algorithm      | Rule: fixed buffer per mode and hour. Then LightGBM quantile regression (p50, p90)                 |
| Training label | Actual minus scheduled time from live-feed history                                                 |
| Key features   | hour, day, route, stop distance, weather, holiday, recent delays on the route                      |
| Metrics        | MAE, pinball loss, and calibration (does 80% mean about 80% on time?)                              |
| Note           | Show p_on_time in the app only after calibration is checked                                        |

### Model 3: Road ETA correction model

**Purpose:** correct the traffic API's travel time estimate for cabs and autos.

**Endpoint:** POST /predict/eta

**Input (per item):**

{  
"city": "pune",  
"vehicle": "auto",  
"origin": {"lat": 18.5913, "lon": 73.7389},  
"destination": {"lat": 18.5018, "lon": 73.8636},  
"departure_time": "2026-11-10T08:45:00+05:30",  
"distance_km": 17.4,  
"api_eta_min": 41,  
"weather": {"rain_mm": 0.0, "temp_c": 27},  
"is_holiday": false  
}

**Output (per item):**

{  
"eta_p50_min": 46,  
"eta_p90_min": 61,  
"model_version": "eta-v0.1.0-passthrough"  
}

| Field          | Meaning                                                                                                           |
|----------------|-------------------------------------------------------------------------------------------------------------------|
| Algorithm      | Stub returns api_eta_min with a fixed peak-hour multiplier. Then LightGBM predicts the ratio of actual to API ETA |
| Training label | Real trip durations (your logs, sample trips) vs API estimate                                                     |
| Metrics        | MAE, MAPE, p90 coverage                                                                                           |

### Model 4: Safety model

**Purpose:** time-conditioned safety score for a road segment, stop or whole route (powers night mode).

**Endpoint:** POST /predict/safety

**Input (per item):**

{  
"city": "pune",  
"entity_type": "stop",  
"entity_id": "PUN:S_2231",  
"polyline": null,  
"time": "2026-11-10T22:30:00+05:30"  
}

For entity_type = "route", pass polyline (list of lat/lon points) and set entity_id to null.

**Output (per item):**

{  
"safety_score": 0.64,  
"factors": {"lighting": 0.7, "activity": 0.5, "police_distance": 0.8, "user_reports": 0.6},  
"model_version": "safety-v0.1.0-osm-weights"  
}

| Field          | Meaning                                                                                                                                                                |
|----------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Algorithm      | Stub: weighted sum of OSM features (street lights, police station distance, hospitals, shops open at night, footpath) with a night multiplier. Later gradient boosting |
| Training label | User reports, safety surveys, incident proxies. There is no standard label, so document your assumptions                                                               |
| Metrics        | Correlation with survey ratings, rank agreement with local experts                                                                                                     |
| Note           | Always an estimate. The agents person shows the factors so users see why                                                                                               |

### Model 5: Last-mile availability model

**Purpose:** wait time and chance of getting an auto or cab at a given point.

**Endpoint:** POST /predict/lastmile

**Input (per item):**

{  
"city": "pune",  
"point": {"lat": 18.5290, "lon": 73.8740},  
"mode": "auto",  
"time": "2026-11-10T08:55:00+05:30",  
"nearest_auto_stand_m": 120,  
"weather": {"rain_mm": 0.0, "temp_c": 27},  
"is_holiday": false  
}

**Output (per item):**

{  
"wait_p50_min": 6,  
"wait_p90_min": 14,  
"availability_prob": 0.78,  
"model_version": "lastmile-v0.1.0-rules"  
}

| Field          | Meaning                                                                          |
|----------------|----------------------------------------------------------------------------------|
| Algorithm      | Stub: lookup by area type (station, market, residential) and hour. Then LightGBM |
| Training label | Field survey waits, app trip logs                                                |
| Metrics        | MAE on wait, calibration of availability_prob                                    |

### Model 6: Personalisation ranker (later phase)

**Endpoint:** POST /predict/rank

**Input:** user_id, list of candidate journeys each with time_min, cost_inr, crowd_score, safety_score, walk_m, p_on_time, and context (hour, day).

**Output:** list of {journey_id, personal_score} ordered best first, plus model_version.

**Algorithm:** contextual bandit or learning-to-rank trained on which route users actually picked. Do not start this until you have real usage data. Until then it returns the same order as the weighted formula.

### Fare calculator (formula, not trained)

**Endpoint:** POST /predict/fare

**Input:** { "city", "mode": "bus\|metro\|train\|auto\|cab", "distance_km", "time", "from_stop_id", "to_stop_id", "wait_min" }

**Output:** { "fare_inr": 38, "breakdown": {"base": 25, "distance": 13, "night_surcharge": 0}, "is_estimate": true, "model_version": "fare-v1-rto" }

Built from RTO tariff cards, bus fare stages, the metro fare matrix and rail fare tables. Cab surge is only an estimate, so set is_estimate to true.

### Pre-trained models (no training, listed so you know the interfaces)

| Model                      | Input                          | Output                     | Used by                             |
|----------------------------|--------------------------------|----------------------------|-------------------------------------|
| ASR (Whisper or AI4Bharat) | audio file, language_hint      | text, language, confidence | Conversation agent                  |
| Translation (IndicTrans2)  | text, source_lang, target_lang | translated_text            | Conversation and explanation agents |
| TTS                        | text, language                 | audio file                 | Conversation agent                  |
| LLM (structured output)    | user text, schema              | JSON constraints           | Conversation agent                  |

These are called directly by the agents person. You only help if a model needs light fine-tuning on Marathi or code-mixed text.

## 4. Delivery rules for the agents person

1.  **Stub first:** within week 1, give the agents person a working endpoint for every model that returns rule-based output in the correct format.

2.  **One file per version:** each trained model has a folder with the model file, metadata.json, metrics.json, feature_list.json, input_schema.json, output_schema.json.

3.  **Compare before swapping:** before replacing a stub, run both on the same 1,000 test cases and share a short comparison (error before and after).

4.  **Fallback:** if a trained model fails or times out, the endpoint falls back to the rules version and sets model_version to the rules name.

5.  **Latency:** each call must return within 100 to 200 ms for a batch of 30 items.

## 5. Data collection list

Priority: **P1** = needed for the MVP, **P2** = needed to train Phase 2 models, **P3** = later.

| \#  | Dataset                                                                           | Source                                                    | Format           | Needed by                  | Priority |
|-----|-----------------------------------------------------------------------------------|-----------------------------------------------------------|------------------|----------------------------|----------|
| D1  | Bus GTFS (routes, stops, trips, stop_times) for PMPML, BEST, Nashik               | Operator sites, Transitland, data.gov.in                  | GTFS zip, CSV    | Routing, all models        | P1       |
| D2  | Metro and suburban rail timetables and stations                                   | Maha-Metro, MMRDA/MMOPL, Indian Railways (NTES)           | PDF, HTML, CSV   | Routing, delay             | P1       |
| D3  | OpenStreetMap extract for Pune, Mumbai, Nashik                                    | Geofabrik, BBBike, Overpass                               | PBF, GeoJSON     | Routing, safety, last-mile | P1       |
| D4  | Fare tables: bus stages, metro matrix, rail, RTO auto and taxi tariffs            | Operator sites, RTO                                       | PDF to CSV       | Fare formula               | P1       |
| D5  | Place gazetteer: landmarks, local names, transliterations                         | OSM plus manual sheet                                     | CSV              | Geocoding, NLU             | P1       |
| D6  | Weather history and forecast                                                      | Open-Meteo (free), IMD, OpenWeather                       | JSON, CSV        | Crowd, delay, ETA          | P2       |
| D7  | Holidays, festivals, events, exam dates                                           | Government calendars, manual sheet                        | CSV              | Crowd, delay               | P2       |
| D8  | Live bus positions (GTFS-Realtime or tracking pages)                              | Operator feeds if available                               | Protobuf, JSON   | Delay, crowd gaps          | P2       |
| D9  | Road traffic travel times on key corridors (collected by you every 15 min)        | TomTom, HERE or Mapbox API (check terms)                  | JSON to CSV      | ETA                        | P2       |
| D10 | Crowd feedback taps and surveys                                                   | Your app, Google Form                                     | CSV              | Crowd                      | P2       |
| D11 | Auto and cab wait-time field survey, auto stand locations                         | Field survey, OSM                                         | CSV              | Last-mile                  | P2       |
| D12 | Safety signals: street lights, police stations, hospitals, night shops, footpaths | OSM                                                       | GeoJSON          | Safety                     | P2       |
| D13 | Crime and incident statistics, safety audits, user reports                        | NCRB, city police, surveys                                | CSV              | Safety                     | P3       |
| D14 | Accessibility: stairs, lifts, wheelchair tags                                     | OSM, station pages                                        | GeoJSON, CSV     | Last-mile                  | P3       |
| D15 | Language data: Marathi, Hindi, code-mixed travel queries, voice samples           | AI4Bharat, Mozilla Common Voice, your own written queries | JSON, CSV, audio | NLU, ASR tests             | P3       |
| D16 | App usage logs: sliders, chosen routes, ratings                                   | Your app                                                  | JSON, CSV        | Ranker                     | P3       |

**Always check:** licence and terms of use for every source (especially traffic APIs and operator data), and whether data may be stored and used for training. Record the licence in 01_data/LICENCES.md.

## 6. How to download each dataset (steps)

Create every download as a small script in 04_notebooks/data_download/ so it can be repeated. Save raw files untouched and never edit them.

### D1: Bus GTFS

1.  Open Transitland (transit.land) and search for PMPML, BEST and Nashik city bus. If a feed exists, download the latest GTFS zip (an API key may be needed).

2.  If not found, check the operator website and data.gov.in for open data.

3.  If no feed exists, email the operator to request a GTFS or timetable data, and as a fallback build GTFS yourself from published stop lists and timetables.

4.  Save the zip as 01_data/raw/gtfs/pmpml_2026-11-09.zip. Unzip into 01_data/interim/gtfs/pmpml/.

5.  Validate it (stops, routes, stop_times not empty; no missing coordinates) and note problems in 01_data/raw/gtfs/README.md.

### D2: Metro and rail

1.  Download Pune Metro and Mumbai Metro line timetables and fare charts from their official sites.

2.  For Mumbai suburban rail and Indian Railways, use the official timetable pages (NTES). There is no guaranteed public API, so collect timetables manually or check terms before scraping.

3.  Convert to CSV with columns: line, station, sequence, departure_time, day_type.

4.  Save to 01_data/raw/railways/ and cleaned CSVs to 01_data/processed/.

### D3: OpenStreetMap

1.  Open download.geofabrik.de, go to Asia, India, and pick the zone that contains Maharashtra (check the page, likely the Western Zone). Download the .osm.pbf.

2.  Clip to each city with Osmium: osmium extract -b 73.70,18.40,74.05,18.70 india-zone.osm.pbf -o pune.osm.pbf (adjust the bounding box; repeat for Mumbai and Nashik).

3.  As an alternative for a quick start, use BBBike (extract.bbbike.org) to request a city extract.

4.  For safety and accessibility features, extract tags with Overpass Turbo or osmium tags-filter: highway=street_lamp, amenity=police, amenity=hospital, shop, lit=yes, footway, kerb, wheelchair.

5.  Save to 01_data/raw/osm/.

### D4: Fares

1.  Download fare cards from PMPML/BEST, metro sites and Indian Railways. Get the current RTO auto and taxi tariff notices for each city.

2.  Type them into CSVs: mode, base_fare, per_km, night_pct, min_fare, effective_date.

3.  Save to 01_data/raw/fares/ and note the source URL and date in each file.

### D6: Weather

1.  Use the Open-Meteo historical weather API (no key needed for light use) with each city's latitude and longitude, hourly precipitation, temperature_2m.

2.  Save one CSV per city per month to 01_data/raw/weather/.

3.  Schedule a daily job that appends the last 24 hours.

### D8 and D9: Live feeds and traffic (collected over time)

1.  Choose 10 to 20 important corridors per city (e.g. Hinjewadi to Swargate).

2.  Write a script that every 15 minutes calls the traffic API for each corridor and appends one row: timestamp, corridor_id, api_eta_min, distance_km.

3.  Run the same style of poller for live bus positions if an operator feed exists: timestamp, vehicle_id, route_id, lat, lon.

4.  Run it on an always-on machine (cheap cloud VM, spare PC) because Google Colab stops when you close it. Upload the daily file to Drive (see section 7).

5.  You need at least 4 to 6 weeks to train usable delay and ETA models, so **start this on day 1**.

### D10: Crowd feedback and surveys

1.  Create a Google Form or an in-app tap with: route_id, stop_id, time, crowd (Empty / Seats available / Standing / Packed), could_board (yes/no).

2.  Ask college and office groups to fill it after each trip for two weeks.

3.  Export responses as CSV to 01_data/raw/crowd_feedback/ every week.

4.  Map Empty/Seats to Low, Standing to Medium, Packed to High in the cleaning step.

### D11: Auto and cab wait survey

1.  Pick 30 to 50 spots (stations, markets, colleges, residential areas) per city.

2.  Volunteers record: lat, lon, time, vehicle, wait_min, got_ride(yes/no) at different hours.

3.  Save to 01_data/raw/lastmile_survey/.

### D15: Language data

1.  From AI4Bharat (GitHub and Hugging Face), download Marathi and Hindi resources needed for IndicTrans2 and NLU testing.

2.  From Common Voice (commonvoice.mozilla.org), download the Marathi and Hindi sets for ASR testing.

3.  Write 300 to 500 travel queries yourself in Marathi, Hindi, English and mixed text, with the correct extracted fields (origin, destination, budget, deadline). This is your **evaluation set** for the conversation agent.

4.  Save to 01_data/raw/language/.

## 7. Google Drive: folder structure and how to save data and models

### Folder structure

TravelAI/  
├── 00_docs/ contracts, data dictionary, licence notes  
├── 01_data/  
│ ├── raw/ untouched downloads  
│ │ ├── gtfs/ osm/ railways/ fares/ weather/  
│ │ ├── traffic/ live_feed/ crowd_feedback/  
│ │ ├── lastmile_survey/ safety/ language/  
│ ├── interim/ unzipped and parsed files  
│ ├── processed/ cleaned tables ready for features  
│ └── LICENCES.md  
├── 02_features/ feature tables per model (parquet)  
├── 03_models/  
│ ├── crowd/ v0.1.0/ v0.2.0/ ...  
│ ├── delay/  
│ ├── eta/  
│ ├── safety/  
│ ├── lastmile/  
│ ├── ranker/  
│ └── registry.json which version is current for each model  
├── 04_notebooks/  
│ ├── data_download/ one script per dataset  
│ ├── cleaning/  
│ └── training/ one notebook per model  
├── 05_logs/ poller logs, training logs  
└── 06_serving_bundle/ latest approved models + schemas for the agents person

Share 06_serving_bundle/ and 00_docs/ with the agents person (view access). Keep 01_data/raw/ editable only by you.

### Mount Drive in Google Colab

from google.colab import drive  
drive.mount('/content/drive')  
BASE = '/content/drive/MyDrive/TravelAI'

### Save and load data

import pandas as pd  
\# save cleaned data (parquet keeps types and is small)  
df.to_parquet(f'{BASE}/01_data/processed/crowd_training_2026-11-09.parquet')  
\# load later  
df = pd.read_parquet(f'{BASE}/01_data/processed/crowd_training_2026-11-09.parquet')

Name every data file \<name\>\_\<YYYY-MM-DD\>.\<ext\>. Never overwrite a file in raw/.

### Save a trained model (LightGBM example)

import json, os, datetime  
version = 'v0.2.0'  
out = f'{BASE}/03_models/crowd/{version}'  
os.makedirs(out, exist_ok=True)  
  
model.booster\_.save_model(f'{out}/model.txt') \# the model itself  
json.dump(feature_list, open(f'{out}/feature_list.json', 'w'))  
json.dump(metrics, open(f'{out}/metrics.json', 'w'))  
json.dump({  
'model_name': 'crowd',  
'version': version,  
'trained_on': 'crowd_training_2026-11-09.parquet',  
'train_date': str(datetime.date.today()),  
'algorithm': 'LightGBM classifier',  
'notes': 'first model using feedback taps'  
}, open(f'{out}/metadata.json', 'w'))

For scikit-learn models use joblib.dump(model, f'{out}/model.joblib'). Also copy input_schema.json and output_schema.json from 00_docs/ into each model folder.

### Load a model back

import lightgbm as lgb  
booster = lgb.Booster(model_file=f'{BASE}/03_models/crowd/v0.2.0/model.txt')

### Registry file (which version is live)

03_models/registry.json:

{  
"crowd": {"current": "v0.1.0-rules", "previous": null},  
"delay": {"current": "v0.1.0-buffer", "previous": null},  
"eta": {"current": "v0.1.0-passthrough", "previous": null},  
"safety": {"current": "v0.1.0-osm-weights", "previous": null},  
"lastmile":{"current": "v0.1.0-rules", "previous": null}  
}

When you approve a new model, update current, move the old value to previous, and copy the approved folder into 06_serving_bundle/.

### Saving data from an always-on collector (not Colab)

1.  Install rclone on the collector machine and connect it to your Google Drive (rclone config).

2.  Each night run rclone copy /data/traffic gdrive:TravelAI/01_data/raw/traffic.

3.  Schedule with cron so it needs no manual step.

### Drive habits that prevent disasters

- Keep a second copy of 01_data/processed/ and 03_models/ (download a zip monthly).

- Do not rename or move folders after the agents person has started using the paths.

- Never put API keys in notebooks. Keep them in a .env file outside Drive or in Colab Secrets.

- Keep personal user data (app logs) out of shared folders and anonymise it.

## 8. Working order for the ML person

| Week   | Tasks                                                                                                                                                                     |
|--------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| 1      | Set up Drive folders. Write all rule-based stubs and endpoints with the contracts above. Start the traffic poller, live feed poller and weather job. Download D1, D3, D4. |
| 2      | Download D2, D5, D6, D7. Build the fare calculator. Prepare the crowd feedback form and start collecting.                                                                 |
| 3 to 4 | Clean data, build feature tables, run the field surveys (D10, D11).                                                                                                       |
| 5 to 6 | Train the crowd model on feedback (or simulated data if feedback is thin). Train the delay and ETA baselines once 4 weeks of data exist.                                  |
| 7+     | Compare each trained model against its stub, swap in the better one, update registry.json, and hand over to the agents person. Start safety data (D12, D13) for Phase 3.  |

**If data is too thin:** generate simulated data from the rules (clearly labelled is_simulated = true) so the pipeline and notebooks work, and replace it with real data as it arrives. Never present a model trained on simulated data as accurate.

## 9. Checklist

- [ ] Contracts agreed with the agents person

- [ ] Stub endpoints for all models working

- [ ] Drive folders created and shared

- [ ] D1, D3, D4 downloaded and validated

- [ ] Pollers running and uploading nightly

- [ ] Crowd feedback form live

- [ ] Licences recorded

- [ ] First trained model compared against its stub

- [ ] registry.json and 06_serving_bundle/ updated after each approval
