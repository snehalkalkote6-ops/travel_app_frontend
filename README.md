# Quick start
Frontend for our Travel Decision Agent project is on GitHub:
https://github.com/YOUR-USERNAME/travel-decision-agent-frontend

To run it:
1. Install Node.js (version 20 or newer) from nodejs.org, and Git.
2. Open a terminal and run:
   git clone https://github.com/YOUR-USERNAME/travel-decision-agent-frontend.git
   cd travel-decision-agent-frontend
   npm install
   copy .env.example .env      (Mac/Linux: cp .env.example .env)
   npx expo start --web
3. The app opens in your browser. Login with any phone number and any 6-digit OTP (demo, e.g. 123456).
On a phone: install Expo Go, run "npx expo start" instead, and scan the QR code (phone and PC on the same Wi-Fi).

It runs on mock data, so no backend is needed yet. Backend developer: read the "HANDOVER" section in README.md.
# Travel Decision Agent (Frontend)

Frontend-only mobile + web app built with Expo (React Native + TypeScript) and `expo-router`, following [docs/FRONTEND_GUIDE.md](docs/FRONTEND_GUIDE.md).

## Prerequisites

- Node.js 20+ and npm
- Expo Go app on Android/iOS (for phone testing) or a modern browser (for web)

## Install

```bash
npm install
# macOS / Linux:
cp .env.example .env
# Windows (Command Prompt / PowerShell):
copy .env.example .env
```

`npm install` runs the `postinstall` script (`scripts/copy-maplibre-worker.mjs`), which copies the pinned `maplibre-gl` (`6.20.0`) Web Worker into `public/maplibre-gl-worker.mjs` for Expo Web.

## Generate Types from Contracts

Place the backend team's JSON Schema files in `contracts/agents/*.json` (placeholder schemas are currently provided) and run:

```bash
npm run gen:types
```

This generates TypeScript types in `src/types/`.

## Run the App

### Mock mode (default)

`.env.example` sets `USE_MOCK=true`, which routes API requests through `mocks/handlers.ts` using the JSON fixtures in `mocks/fixtures/`.

- **Web:**
  ```bash
  npx expo start --web
  ```
- **Phone (Expo Go):**
  ```bash
  npx expo start
  ```
  Scan the QR code with Expo Go.

### Switching between Mock and Real Backend

1. Copy `.env.example` to `.env` (if you haven't already).
2. Set `USE_MOCK=false` and `API_BASE_URL=https://your-backend-host` in `.env`.
3. Restart Expo (`npx expo start -c`).

`app.config.ts` reads `API_BASE_URL`, `MAP_STYLE_URL`, `SENTRY_DSN`, and `USE_MOCK` from the environment and exposes them via `src/config/env.ts`.

## Tests & Typecheck

```bash
npm run gen:types
npm run typecheck
npm test
```

## Project Docs

- [docs/FRONTEND_GUIDE.md](docs/FRONTEND_GUIDE.md) — Single source of truth
- [docs/PLAN.md](docs/PLAN.md) — Phase-by-phase build plan
- [PROGRESS.md](PROGRESS.md) — Screen, component, checklist, and open-item tracker
- [contracts/README.md](contracts/README.md) — Placeholder contracts notice
- [e2e/README.md](e2e/README.md) — Maestro E2E flows (Flow A & full Section 4 walkthrough)

---

## HANDOVER (For the Backend Developer)

### 1. Switching from Mock to the Real Backend

By default, `.env.example` sets `USE_MOCK=true`, which intercepts API calls in [src/api/client.ts](src/api/client.ts) and serves JSON fixtures from `mocks/fixtures/` via `mocks/handlers.ts`.

To point the app at your live FastAPI / backend server:

1. Copy `.env.example` to `.env` (if not already created):
   ```bash
   cp .env.example .env
   ```
2. Edit `.env`:
   ```env
   USE_MOCK=false
   API_BASE_URL=https://your-api-host.example.com
   MAP_STYLE_URL=https://your-maplibre-style.json
   SENTRY_DSN=
   ```
3. Restart Expo clearing Metro's cache so `app.config.ts` reloads `.env`:
   ```bash
   npx expo start -c
   ```

> **FCM Push Notes:** Remote push notification setup lives in [src/utils/pushNotifications.ts](src/utils/pushNotifications.ts) with `TODO(FCM-KEYS)` markers in [app.config.ts](app.config.ts) and `.env.example`. When ready for background delay alerts and post-trip feedback reminders on Android/iOS, provide `google-services.json`, set `EAS_PROJECT_ID`, and add a push-token registration endpoint (e.g. `POST /v1/me/push-token`).

---

### 2. Replacing Contracts & Regenerating TypeScript Types

All JSON Schema placeholders currently live in `contracts/agents/*.json`:
- `contracts/agents/config.json`
- `contracts/agents/auth.json`
- `contracts/agents/preferences.json`
- `contracts/agents/places.json`
- `contracts/agents/voice.json`
- `contracts/agents/plan.json`
- `contracts/agents/booking.json`
- `contracts/agents/feedback.json`

When the real backend contracts repository is ready:

1. Overwrite `contracts/agents/*.json` with the real schemas.
2. Regenerate `src/types/*.ts` and run static checks & fixture validation:
   ```bash
   npm run gen:types
   npm run typecheck
   npm test
   ```
3. Copy updated backend `tests/fixtures/*.json` into `mocks/fixtures/` so `src/__tests__/fixtures.contract.test.ts` stays in sync.

---

### 3. Endpoints Called by the App (with Example Requests & Responses)

Every authenticated endpoint sends `Authorization: Bearer <access_token>`. On HTTP `401`, [src/api/client.ts](src/api/client.ts) silently calls `POST /v1/auth/refresh` once and retries; on failure it clears tokens and redirects to `/login` (`S03`). The app **never** sends `user_id` — identity comes strictly from the bearer token.

| Method & Path | Screen(s) | Example Request | Example Response |
|---|---|---|---|
| `GET /v1/config` | S01 | *(no auth)* | `{ "feature_flags": { "show_p_on_time": true, "voice_enabled": true }, "default_weights": { "time": 0.25, "cost": 0.20, "safety": 0.15, "crowd": 0.15, "walk": 0.10, "on_time": 0.15 }, "supported_cities": ["pune", "mumbai", "nashik"] }` |
| `POST /v1/auth/otp/request` | S03 | `{ "phone": "9876543210" }` | `{ "request_sent": true, "expires_in_sec": 300, "is_demo": true }` |
| `POST /v1/auth/otp/verify` | S03 | `{ "phone": "9876543210", "otp": "123456" }` | `{ "access_token": "demo_access_token_v1", "refresh_token": "demo_refresh_token_v1", "token_type": "bearer", "expires_in_sec": 3600 }` |
| `POST /v1/auth/refresh` | API Client | `{ "refresh_token": "demo_refresh_token_v1" }` | `{ "access_token": "...", "refresh_token": "...", "token_type": "bearer", "expires_in_sec": 3600 }` |
| `GET /v1/me/preferences` | S04, S16 | *(Bearer token)* | `{ "weights": { "time": 0.25, "cost": 0.20, "safety": 0.15, "crowd": 0.15, "walk": 0.10, "on_time": 0.15 }, "max_walk_m": 800, "language": "en", "night_mode": "auto" }` |
| `PUT /v1/me/preferences` | S02, S04, S16 | `{ "weights": { ... }, "max_walk_m": 800, "language": "mr", "night_mode": "auto" }` | Echoes saved `Preferences` JSON |
| `GET /v1/places/suggest?q=&lang=&lat=&lon=` | S06 | `?q=dadar&lang=en&lat=18.5204&lon=73.8567` | `{ "suggestions": [{ "place_id": "MUM:place_dadar", "name": "दादर (Dadar)", "city": "mumbai", "lat": 19.0178, "lon": 72.8478 }] }` |
| `POST /v1/voice/upload` | S05 | `multipart/form-data` (`file`: 16 kHz mono WAV) | `{ "audio_url": "https://.../sample.wav", "duration_sec": 3.2 }` |
| `POST /v1/plan` *(Form)* | S05, S07, S13 | `{ "request_id": "r_ab12cd34", "input_type": "form", "form": { "origin": { "name": "Swargate", "lat": 18.5018, "lon": 73.8636 }, "destination": { "name": "COEP", "lat": 18.5293, "lon": 73.8565 }, "depart_after": null, "constraints": { "max_cost_inr": 100, "arrive_by": "2026-11-26T09:00:00+05:30", "max_walk_m": 800 } }, "language_hint": "en", "user_location": { "lat": 18.5018, "lon": 73.8636 }, "now": "2026-11-26T08:02:00+05:30", "ui_overrides": { "weights": { ... }, "night_mode": "auto" } }` | `{ "request_id": "r_ab12cd34", "language": "en", "status": "ok", "recommendations": [...], "removed": [...], "next_bus_advice": { ... }, "what_if": [...], "latest_safe_departure": "...", "explanation_text": "...", "audio_url": null, "warnings": ["crowd_is_estimate"], "latency_ms": 420 }` |
| `POST /v1/plan` *(Text / Voice)* | S05 | `{ "request_id": "r_ab12cd34", "input_type": "text", "text": "COEP under Rs 100 by 9 AM", "language_hint": "mr", "user_location": { "lat": 18.5204, "lon": 73.8567 }, "now": "...", "ui_overrides": { "night_mode": "auto" } }` *(or `"input_type": "voice", "audio_url": "..."`; `weights` omitted unless sliders moved)* | `PlanResponse` (`status: "ok" \| "clarify" \| "error"`, optional `clarification_question`, optional `transcript`, optional `parsed_constraints`) |
| `POST /v1/book` | S11 | `{ "journey_id": "j_001", "request_id": "r_ab12cd34", "passengers": 2, "payment_mode": "demo" }` | `{ "booking_id": "b_pun_001", "status": "confirmed", "is_demo": true, "ticket": { "qr_payload": "DEMO:...", "valid_from": "...", "valid_to": "..." }, "total_cost_inr": 90 }` |
| `GET /v1/bookings` | S05, S15 | *(Bearer token)* | `{ "bookings": [{ "booking_id": "b_pun_001", "status": "upcoming", "is_demo": true, "passengers": 1, "route_summary": "...", "depart_time": "...", "total_cost_inr": 45, "has_feedback": false, "ticket": { ... } }] }` |
| `GET /v1/bookings/{booking_id}` | S12, S13, S14 | *(Bearer token)* | `BookingDetail` including `legs: [{ mode, route_id, route_short_name, stop_id, stop_name, depart_time, arrive_time }]` |
| `GET /v1/alerts?booking_id={id}` | S13 | `?booking_id=b_pun_001` *(polled every 30 s while open)* | `{ "booking_id": "b_pun_001", "alerts": [{ "alert_id": "al_001", "type": "delay", "message": "Bus 125 is delayed by 12 minutes.", "suggested_action": "rebook", "created_at": "2026-11-26T08:06:00+05:30" }] }` |
| `POST /v1/feedback` | S14 | `{ "feedback": { "route_id": "PUN:route_125", "stop_id": "PUN:stop_swargate_01", "time": "2026-11-26T08:15:00+05:30", "crowd": "Seats", "could_board": true }, "rating": { "booking_id": "b_pun_003", "stars": 4 } }` *(multi-leg trips send one request per bus leg; `rating` optional; never sends name/phone)* | `{ "status": "ok", "feedback_id": "fb_pun_001", "message": "Thank you for your crowd report." }` |

### Core App Rules & Demo Values

- **Demo OTP value:** In `USE_MOCK=true` mode, any 6-digit OTP works and the login hint on S03 displays **`123456`** (with `mocks/fixtures/auth_otp_verify.json` returning demo bearer + refresh tokens). When running against the real backend in demo login mode, the backend's `POST /v1/auth/otp/verify` **must accept the fixed OTP `123456`**.
- **Weights-sum-to-1 rule:** The six preference keys (`time`, `cost`, `safety`, `crowd`, `walk`, `on_time`) are normalised client-side in [src/utils/weights.ts](src/utils/weights.ts) (`normaliseWeights` / `adjustWeight`) so they always sum to `1.0` (`100%`). When submitting `POST /v1/plan` via `text` or `voice`, `ui_overrides.weights` is **omitted** unless the user changed the sliders (`slidersModified === true`); for `input_type: "form"` and Results re-ranking, normalised weights are always included.
- **Which fields are estimates (visible `Estimate` / `Schedule based` tags):**
  - `metrics.safety_score` (and `metrics.safety_factors`): **always** shows an `Estimate` tag.
  - `metrics.seat_chance` and `metrics.p_on_time`: show `Estimate` tags on `JourneyCard`.
  - `metrics.total_cost_inr`: prefixed with `~Rs` when `cost_is_estimate: true`, plus `Estimate` tag when `cost_is_estimate` is `true` or `warnings` contains `fare_is_estimate`.
  - `metrics.crowd_level`: shows `Estimate` tag when `warnings` contains `crowd_is_estimate`.
  - `metrics.time_min_p50` / `metrics.time_min_p90`: show `Estimate` tag when `warnings` contains `delay_is_estimate`.
  - `leg.duration_min` on `auto` / `cab` legs: shows `Estimate` tag when `warnings` contains `traffic_unavailable`.
  - `journey.first_mile` / `journey.last_mile`: shows `Estimate` tag when `is_estimate: true`.
  - `next_bus_advice`: shows `Schedule based` tag when `warnings` contains `live_bus_missing` or `reason_code === "estimate_from_schedule"`.

---

### 4. How Open Items O1–O7 Are Implemented (Frontend Assumptions)

- **O1 — Form/slider path & clarifications:** Form submits send `input_type: "form"` with `form: { origin, destination, depart_after, constraints }`. Chat/voice submits omit `ui_overrides.weights` unless the user edited the sliders. When `status: "clarify"`, the app shows `clarification_question` via `ClarifyBubble` and sends the reply with the **exact same `request_id`**, assuming the backend holds the partial `ParsedRequest` for 10 minutes. Also supports optional `parsed_constraints` in `PlanResponse` to render constraint chips directly after natural-language queries.
- **O2 — Repeating `journey_id` (`j_001`):** `POST /v1/book` always sends both `journey_id` and `request_id` so bookings remain unambiguous even when `journey_id` repeats across plans.
- **O3 — Map display metadata on legs/buses:** The frontend reads optional `stop_name`, `from_stop_name`, `to_stop_name`, `lat`, `lon`, `route_short_name`, and `polyline` on legs and buses. If missing, S08/S09 degrade gracefully (falling back to `stop_id` labels and hiding missing map pins without errors).
- **O4 — `metrics.safety_factors`:** `SafetyChip` checks optional `metrics.safety_factors?: string[]` and renders human-readable strings underneath the `"Safety <score> · Estimate"` badge when present.
- **O5 — Full warning code set:** `WarningsBanner` handles `crowd_is_estimate`, `delay_is_estimate`, `fare_is_estimate`, `live_bus_missing` (`Schedule based`), `traffic_unavailable` (`Estimate` on auto/cab legs), and `llm_parse_failed`; any unrecognised code displays a generic banner and logs the code only to debug logs (`console.debug`).
- **O6 — Metro/train crowd values:** The app renders `crowd_level` (`Low`, `Medium`, `High`) uniformly with icon + text across all transit modes and assumes backend rules supply crowd for metro/train until learned models extend the contract.
- **O7 — Support endpoints beyond Document 2:** The app relies on `/v1/config`, `/v1/auth/*`, `/v1/me/preferences`, `/v1/places/suggest`, `/v1/voice/upload`, `/v1/bookings`, `/v1/bookings/{id}`, and `/v1/alerts` with the shapes in Section 3 above.

---

### 5. Additions beyond the guide (need backend sign-off)

1. **`POST /v1/auth/refresh`**: Called automatically once on HTTP `401` by [src/api/client.ts](src/api/client.ts) (`{ "refresh_token": "..." }` returning new `access_token` + `refresh_token`) before failing back to S03 `/login`.
2. **`POST /v1/me/push-token` (planned)**: Noted in [src/utils/pushNotifications.ts](src/utils/pushNotifications.ts) (`TODO(FCM-KEYS)`); not called yet by the app, but needed if the backend will send remote FCM push alerts when the app is closed.
3. **Unauthenticated `GET /v1/config`**: Called on **S01** (`skipAuth: true` in [src/api/config.ts](src/api/config.ts)) before the user signs in on S03, so feature flags, default weights, and supported cities load during onboarding.
4. **Log out and Delete my data behaviour (local-only today)**:
   - **Log out** (`ProfileScreen` -> `useSessionStore.clearSession()`): removes `auth.access_token`, `auth.refresh_token` (`SecureStore` on native / `localStorage` on web), and `auth.onboarding_complete`, retains cached tickets/preferences, and routes to `/login`. Does **not** call a backend logout/revoke endpoint.
   - **Delete my data** (`ProfileScreen` -> `deleteAllLocalData()` in [src/utils/localData.ts](src/utils/localData.ts)): removes local `tickets.by_id`, `tickets.list`, `plan.last_response`, `places.recent`, `user.preferences`, `user.settings.local`, plus auth tokens/onboarding flag, clears React Query cache, resets language to `'en'`, and routes to `/onboarding`. Currently local-only — does **not** call a backend account-deletion endpoint unless one is agreed and added.
5. **Extra fields on `/v1/bookings` and `/v1/bookings/{booking_id}`** (`BookingDetail` in [contracts/agents/booking.json](contracts/agents/booking.json)): `passengers?: number`, `route_summary: string`, `depart_time: string`, `has_feedback: boolean`, and `legs?: [{ mode, route_id?, route_short_name?, stop_id?, stop_name?, depart_time, arrive_time }]` used by S12, S13, S14, and S15.
6. **Extra fields on `GET /v1/places/suggest`** (`PlaceSuggestion` in [contracts/agents/places.json](contracts/agents/places.json)): expects `{ suggestions: [{ place_id, name, city, lat, lon }] }`.
7. **Extra fields on `POST /v1/plan` response** (`PlanResponse` in [contracts/agents/plan.json](contracts/agents/plan.json)): optional `transcript?: string | null` (for Voice transcript echo on S05) and optional `parsed_constraints?: { max_cost_inr?: number, arrive_by?: string, max_walk_m?: number, depart_after?: string } | null` (to render `ConstraintChips` directly after chat/voice queries).
8. **`metrics.safety_factors` type** ([contracts/agents/plan.json](contracts/agents/plan.json)): optional `string[]` (e.g. `["street_lighting", "main_road"]`) displayed under `SafetyChip` when returned.

### 6. Native Map Swap (`@maplibre/maplibre-react-native`)

On **web**, [src/components/MapView.web.tsx](src/components/MapView.web.tsx) renders a live `maplibre-gl` map (`6.20.0`, defaulting to OpenStreetMap raster tiles with `"© OpenStreetMap contributors"` attribution when `MAP_STYLE_URL` is empty, and decoding optional `polyline` + `markers` from O3). Default OSM raster tiles are for **demo use only** — configure a proper production tile provider in `MAP_STYLE_URL` before shipping to production. On **native (Expo Go)**, [src/components/MapView.tsx](src/components/MapView.tsx) provides a fallback with Pune/Mumbai/Nashik default centres under the exact same `MapViewProps` interface.

To enable native MapLibre vector/raster maps on Android/iOS:
1. Switch from Expo Go to a custom EAS development build (`npx expo install @maplibre/maplibre-react-native` and configure its config plugin).
2. Replace the body of [src/components/MapView.tsx](src/components/MapView.tsx) with `MapLibreGL.MapView`, `ShapeSource`/`LineLayer` for `polyline`, and `PointAnnotation` for `markers`, keeping `MapCoordinate` and `MapViewProps` unchanged.

---

## Known limitations

- **Native map in Expo Go:** Expo Go uses the [MapView.tsx](src/components/MapView.tsx) fallback placeholder (`maplibre-gl` renders on web via [MapView.web.tsx](src/components/MapView.web.tsx)); `@maplibre/maplibre-react-native` requires a custom EAS development build.
- **Remote push notifications in Expo Go:** Expo Go does not support remote FCM/APNs push notifications; [pushNotifications.ts](src/utils/pushNotifications.ts) cleanly no-ops when `Constants.executionEnvironment === 'storeClient'` (or on web). Remote push alerts require a custom EAS development/standalone build with `google-services.json` / `GoogleService-Info.plist` (`TODO(FCM-KEYS)`).
- **Voice & microphone tested with mocks only:** Voice recording and `audio_url` playback use `expo-audio` (lazily loaded in [audio.ts](src/utils/audio.ts) so missing native `ExpoAudio` falls back to a friendly disabled state instead of crashing) and are verified in Jest with mocked `expo-audio` and `USE_MOCK=true`; physical device microphone recording and audio playback against a live server remain untested.
- **No live run against the real backend yet:** All flows were verified against local `mocks/fixtures/*.json` (`USE_MOCK=true`); real backend integration awaits live endpoints and real `contracts/agents/*.json`.
- **No physical low-end phone testing yet:** Screen reader (TalkBack/VoiceOver), system large font scaling, low-end Android memory/scroll performance, and airplane mode on a real handset have not been manually tested on physical hardware.
- **Open items `O1` to `O7` & additions awaiting backend sign-off:** See Sections 4 and 5 above for frontend assumptions pending backend confirmation.



