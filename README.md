# Travel Decision Agent (Frontend)

Frontend-only mobile + web app built with Expo (React Native + TypeScript) and `expo-router`, following [docs/FRONTEND_GUIDE.md](docs/FRONTEND_GUIDE.md).

## Prerequisites

- Node.js 20+ and npm
- Expo Go app on Android/iOS (for phone testing) or a modern browser (for web)

## Install

```bash
npm install
cp .env.example .env
```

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
| `POST /v1/feedback` | S14 | `{ "booking_id": "b_pun_003", "legs": [{ "route_id": "PUN:route_125", "stop_id": "PUN:stop_swargate_01", "observed_crowd": "Seats", "boarded": true }], "stars": 4 }` | `{ "status": "ok", "feedback_id": "fb_pun_001", "message": "Thank you for your crowd report." }` |

---

### 4. How Open Items O1–O7 Are Implemented (Frontend Assumptions)

- **O1 — Form/slider path & clarifications:** Form submits send `input_type: "form"` with `form: { origin, destination, depart_after, constraints }`. Chat/voice submits omit `ui_overrides.weights` unless the user edited the sliders. When `status: "clarify"`, the app shows `clarification_question` via `ClarifyBubble` and sends the reply with the **exact same `request_id`**, assuming the backend holds the partial `ParsedRequest` for 10 minutes. Also supports optional `parsed_constraints` in `PlanResponse` to render constraint chips directly after natural-language queries.
- **O2 — Repeating `journey_id` (`j_001`):** `POST /v1/book` always sends both `journey_id` and `request_id` so bookings remain unambiguous even when `journey_id` repeats across plans.
- **O3 — Map display metadata on legs/buses:** The frontend reads optional `stop_name`, `from_stop_name`, `to_stop_name`, `lat`, `lon`, `route_short_name`, and `polyline` on legs and buses. If missing, S08/S09 degrade gracefully (falling back to `stop_id` labels and hiding missing map pins without errors).
- **O4 — `metrics.safety_factors`:** `SafetyChip` checks optional `metrics.safety_factors?: string[]` and renders human-readable strings underneath the `"Safety <score> · Estimate"` badge when present.
- **O5 — Full warning code set:** `WarningsBanner` handles `crowd_is_estimate`, `delay_is_estimate`, `fare_is_estimate`, `live_bus_missing` (`Schedule based`), `traffic_unavailable` (`Estimate` on auto/cab legs), and `llm_parse_failed`; any unrecognised code displays a generic banner and logs the code only to debug logs (`console.debug`).
- **O6 — Metro/train crowd values:** The app renders `crowd_level` (`Low`, `Medium`, `High`) uniformly with icon + text across all transit modes and assumes backend rules supply crowd for metro/train until learned models extend the contract.
- **O7 — Support endpoints beyond Document 2:** The app relies on `/v1/config`, `/v1/auth/*`, `/v1/me/preferences`, `/v1/places/suggest`, `/v1/voice/upload`, `/v1/bookings`, `/v1/bookings/{id}`, and `/v1/alerts` with the shapes in Section 3 above.


