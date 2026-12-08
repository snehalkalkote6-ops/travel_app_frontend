# Frontend Build Plan

Mapped to Section 11 of [FRONTEND_GUIDE.md](./FRONTEND_GUIDE.md) (single source of truth). Target stack: React Native (Expo) + TypeScript, `expo-router`, TanStack Query, Zustand, MapLibre (OSM tiles), `i18next` (`en`, `hi`, `mr`), `expo-av`, SecureStore + MMKV, `json-schema-to-typescript`, MSW / `json-server`, Firebase Cloud Messaging, Jest / React Native Testing Library / Maestro.

---

## Phase 1 — Week 1: Foundation, Contracts, Mocks & Start Flow (S01, S02)

**Goal:** Bootstrap the project, generate TypeScript types from backend JSON schemas, stand up the mock API from fixtures, configure navigation/theme/i18n skeletons, and ship the initial launch screens.

**Backend dependency:** `contracts/agents/*.json` and `tests/fixtures`

### Screens
- **S01 — Splash and onboarding** (`/onboarding`): 3 onboarding cards, `Next` and `Skip` buttons, single `GET /v1/config` fetch (feature flags, app default weights, supported cities).
- **S02 — Language selection** (`/language`): Three large buttons (`English`, `हिन्दी`, `मराठी`), persisted locally as `language` and sent as `language_hint` on `/v1/plan`.

### Components & Infrastructure
- Theme & typography configuration (including `Noto Sans Devanagari` for `hi` and `mr`)
- `expo-router` navigation skeleton: `(auth)` stack (S01–S04) and `(tabs)` shell (`Plan`, `Trips`, `Profile`)
- `EmptyOrErrorState` (initial loading/error UI for config fetch and offline/retry fallback)
- API client (`fetch`, bearer token header, retry/timeout foundation)
- Mock server (MSW or `json-server`) seeded from backend `tests/fixtures`
- Contract type generation (`json-schema-to-typescript` from `contracts/agents/*.json`)

### Files
- `README.md`
- `package.json`
- `app.json`
- `.env.example` (`API_BASE_URL`, `MAP_STYLE_URL`, `SENTRY_DSN`)
- `src/app/_layout.tsx`
- `src/app/(auth)/_layout.tsx`
- `src/app/(auth)/onboarding.tsx` (S01)
- `src/app/(auth)/language.tsx` (S02)
- `src/app/(tabs)/_layout.tsx`
- `src/api/client.ts`
- `src/types/` (generated TypeScript types from `contracts/agents/*.json`)
- `src/i18n/en.json`, `src/i18n/hi.json`, `src/i18n/mr.json` (skeleton + S01/S02 strings)
- `src/store/session.ts`, `src/store/prefs.ts`
- `src/components/EmptyOrErrorState.tsx`
- `mocks/handlers.*`, `mocks/fixtures/`

---

## Phase 2 — Week 2: Auth, Preferences, Form Plan, Place Picker & Early Feedback (S03, S04, S05 Form, S06, S14)

**Goal:** Complete the onboarding/auth flow, build the form-based trip planner with place search, and ship S14 early so crowd training data collection works end-to-end.

**Backend dependency:** `/v1/config`, `/v1/auth/*`, `/v1/me/preferences`, `/v1/places/suggest`, and `/v1/feedback` live

### Screens
- **S03 — Login** (`/login`): Phone number + 6-digit OTP (with `"Demo login"` label for fixed demo OTP), stores access & refresh tokens in `SecureStore`.
- **S04 — Preferences setup** (`/setup`): 6 sliders with presets, max walk in metres (default `800`), night mode (`Auto`, `On`, `Off`), location/microphone/notification permissions, `PUT /v1/me/preferences`.
- **S05 — Home / Plan (Form mode)** (`/plan`): Origin (`My location`) & destination chips opening S06, Form tab (`From`, `To`, `Depart`, `Arrive by`, `Budget`, `Max walk`), `ConstraintChips`, `WeightsSheet` trigger, automatic after-sunset night mode toggle, `Rate your last ride` banner (opens S14), `r_` + 8-char `request_id` generation.
- **S06 — Place picker** (`/places`): Gazetteer search via `GET /v1/places/suggest` (Marathi, Hindi, English, transliterations), `Use my location` row, `Pick on map` row, recent places; returns `{name, lat, lon}`.
- **S14 — Crowd feedback tap and rating** (`/feedback/[bookingId]`): One card per bus leg, 4 large buttons (`Empty`, `Seats available`, `Standing`, `Packed`), `Could you board?` (`Yes`/`No`), optional 1–5 rating, two-tap completion, `POST /v1/feedback` (no name or phone sent).

### Components
- `PermissionDialogs` (location, microphone, notifications)
- `WeightsSheet` (6 sliders: `time`, `cost`, `safety`, `crowd`, `walk`, `on_time`; presets: `Cheapest`, `Fastest`, `Most comfortable`, `Safest`; live normalisation to sum to `1`)
- `ConstraintChips` (tappable chips for budget, deadline, max walk)
- `MapView` (MapLibre + OSM tiles, initial map-pin picker for S06)
- `CrowdBadge` (icon + text crowd display, never colour-only)

### Files
- `src/app/(auth)/login.tsx` (S03)
- `src/app/(auth)/setup.tsx` (S04)
- `src/app/(tabs)/plan/index.tsx` (S05 — form mode)
- `src/app/(tabs)/places.tsx` (S06)
- `src/app/(tabs)/feedback/[bookingId].tsx` (S14)
- `src/api/auth.ts`
- `src/api/places.ts`
- `src/api/feedback.ts`
- `src/components/PermissionDialogs.tsx`
- `src/components/WeightsSheet.tsx`
- `src/components/ConstraintChips.tsx`
- `src/components/MapView.tsx`
- `src/components/CrowdBadge.tsx`
- `src/store/plan.ts`
- `src/utils/weights.ts` (normalisation logic)
- `src/utils/time.ts` (ISO 8601 `+05:30` helpers)

---

## Phase 3 — Week 3: Results, Route Detail & Real Form-Mode Planning (S07, S08)

**Goal:** Connect `POST /v1/plan` in form mode against stub models and build the ranked results list and full route detail view with honest estimate tags.

**Backend dependency:** Scoring, filter, Pareto, and ranking working on `/v1/plan` (stub models)

### Screens
- **S07 — Results** (`/results`): Summary constraint chips, language switcher, `WeightsSheet` button, top explanation card (`explanation_text`), ranked `JourneyCard` list (`recommendations[]`), sub-tabs (`Ranked`, `Removed` with plain-word `removed[].reason`, `What-if` entry), top-card `Wait` / `Take now` strip when `next_bus_advice` exists, no-route closest-options state with `Raise budget` and `Edit weights` actions.
- **S08 — Route detail** (`/route/[journeyId]`): Route `MapView` (polyline + stops), `LegTimeline`, Metrics section (`time_min_p50`, `time_min_p90`, cost breakdown, crowd, safety, accessibility), `Last-mile card` (`first_mile`/`last_mile` walk/auto, distance, wait, auto availability probability, estimate tag), `Book` button, `Compare variants` (`walk` vs `auto` last mile).

### Components
- `JourneyCard` (rank, score, mode strip, `time_min_p50`, cost with `~` when `cost_is_estimate`, `CrowdBadge` + `EstimateTag`, `seat_chance`, `walk_m`, `SafetyChip`, `p_on_time` or `Leave by` fallback per `show_p_on_time` flag, translated `reasons` chips)
- `LegTimeline` (walk, bus with `route_short_name` and stops count, auto, depart/arrive times)
- `SafetyChip` (`safety_score` 0–1 with always-visible `EstimateTag`; optional `safety_factors` per O4)
- `EstimateTag` (consistent visible `Estimate` / `Schedule based` indicator)
- `EmptyOrErrorState` (expanded for S07 no-route state, 6 s timeout, 5xx Retry with same `request_id` / `Use sliders instead`, 429, outside-3-cities notice, offline cache view)

### Files
- `src/app/(tabs)/results.tsx` (S07)
- `src/app/(tabs)/route/[journeyId].tsx` (S08)
- `src/api/plan.ts` (`POST /v1/plan`)
- `src/components/JourneyCard.tsx`
- `src/components/LegTimeline.tsx`
- `src/components/SafetyChip.tsx`
- `src/components/EstimateTag.tsx`
- `src/utils/format.ts` (`*_inr`, `*_min`, metres/km, reason/removed code mapping)

---

## Phase 4 — Week 4: Chat, Voice, Clarification, Next-Bus & What-If (S05 Chat/Voice, S09, S10)

**Goal:** Enable natural-language text and voice planning, multi-turn clarification, live warnings, next-bus advice, and departure-time simulation.

**Backend dependency:** Conversation agent (English), `/v1/voice/upload`, next-bus advisor, and what-if simulator

### Screens
- **S05 — Home / Plan (Chat & Voice tabs)** (`/plan`): Chat input with example prompts in `en`, `hi`, `mr`; Voice hold-to-talk with waveform and transcript echo; loading stage labels (`Understanding`, `Finding routes`, `Scoring`, `Ranking`); `clarify` state using `ClarifyBubble` and resending answer with same `request_id`; microphone-denied disabled Voice tab with settings link.
- **S09 — Next-bus advisor** (`/nextbus`): Bottom sheet over S07/S08 on phones (own deep-linkable route), next 3–4 buses (`arrives in X min`, `CrowdBadge`, `seat_chance`), decision banner (`Wait N more minutes` / `Take this bus` from `reason_code` & `p_on_time_if_wait`), `Take this bus` / `Wait for next` buttons, softer wording + `Schedule based` tag when `estimate_from_schedule` / `live_bus_missing`.
- **S10 — What-if simulator** (`/whatif`): Bottom sheet over S07/S08 on phones (own deep-linkable route), tabs (`Leave now`, `Leave +20 min`, `Peak`, `After peak` from `what_if`), `latest_safe_departure` footer, `Use this time` calls `POST /v1/plan` as a form request with new `depart_after` and opens a fresh S07.

### Components
- `ClarifyBubble` (single question from `clarification_question`, replies with same `request_id`)
- `WarningsBanner` (yellow estimate banner, `live_bus_missing`, `traffic_unavailable`, `llm_parse_failed`, generic banner for unknown codes with debug logging only)
- `VoiceButton` (hold-to-talk `expo-av` WAV 16 kHz mono recording, upload trigger, waveform)

### Files
- `src/app/(tabs)/nextbus.tsx` (S09)
- `src/app/(tabs)/whatif.tsx` (S10)
- Updates to `src/app/(tabs)/plan/index.tsx`, `src/app/(tabs)/results.tsx`, `src/app/(tabs)/route/[journeyId].tsx`
- `src/api/voice.ts` (`POST /v1/voice/upload`)
- `src/components/ClarifyBubble.tsx`
- `src/components/WarningsBanner.tsx`
- `src/components/VoiceButton.tsx`

---

## Phase 5 — Week 5: Full Multilingual UI, Audio Playback, Booking, Trips & Profile (S11, S12, S13, S15, S16)

**Goal:** Complete Marathi and Hindi UI and audio playback, plus the entire Book & Travel and Trip Management flows.

**Backend dependency:** Explanation in `en`/`hi`/`mr` + TTS `audio_url`, demo booking, and alerts endpoints

### Screens
- **S11 — Booking review and demo payment** (`/booking/[journeyId]`): Journey summary, passenger selector (`1` to `4`), total cost, fixed `demo` payment mode with permanent non-hideable red `"Demo only: no real payment"` label, `Confirm demo booking` calling `POST /v1/book` (carrying `journey_id`, `request_id`, `passengers`, `payment_mode = demo`).
- **S12 — Ticket** (`/ticket/[bookingId]`): QR code from `ticket.qr_payload`, `booking_id`, `valid_from` / `valid_to`, `total_cost_inr`, non-hideable diagonal `"Demo ticket"` watermark, persisted in MMKV for offline viewing.
- **S13 — Active trip and alerts** (`/trip/[bookingId]`): Leg timeline highlighting current leg by time, alert cards from `GET /v1/alerts` (30 s polling while open), `Find another route` button when `suggested_action` is `rebook`.
- **S15 — Trip history** (`/trips`): Upcoming and past bookings from `GET /v1/bookings`, status, route summary, `Rate this ride` button when feedback is missing, opens S12 or S14.
- **S16 — Profile and settings** (`/profile`): Language, saved weights, max walk, night mode, voice replies toggle, units, notification settings, `Log out`, `Delete my data`, `About` (states safety/crowd/fare are estimates and tickets are demo).

### Components & Features
- `QrTicket` (QR rendering + non-hideable `"Demo ticket"` watermark)
- `expo-av` speaker-button playback for `audio_url` on S07 (never autoplay; hidden/text-only if `audio_url` is `null`)
- Complete `en.json`, `hi.json`, `mr.json` translations (reason codes, removed codes, UI labels, example prompts, number/time formatting)

### Files
- `src/app/(tabs)/booking/[journeyId].tsx` (S11)
- `src/app/(tabs)/ticket/[bookingId].tsx` (S12)
- `src/app/(tabs)/trip/[bookingId].tsx` (S13)
- `src/app/(tabs)/trips/index.tsx` (S15)
- `src/app/(tabs)/profile.tsx` (S16)
- `src/api/booking.ts` (`POST /v1/book`, `GET /v1/bookings`, `GET /v1/bookings/{id}`, `GET /v1/alerts`)
- `src/components/QrTicket.tsx`
- `src/i18n/en.json`, `src/i18n/hi.json`, `src/i18n/mr.json` (completed)

---

## Phase 6 — Week 6+: Model Transparency, Polish, Notifications, Multi-City Maps & E2E

**Goal:** Surface model transparency, complete accessibility/performance/night-mode polish, enable push notifications and offline tickets, add Mumbai & Nashik map defaults, and verify everything against real models and Maestro E2E.

**Backend dependency:** Real ML models switched in one at a time

### Scope & Features
- **S08 — "How we estimated this" sheet:** Maps `metrics.model_versions` via `model_labels.ts` (`rules`/`buffer`/`passthrough`/`osm-weights` -> `"Rule-based estimate"`; `lgbm` -> `"Learned model"`).
- **Multi-city map defaults:** Add Mumbai (`MUM:`) and Nashik (`NSK:`) map defaults alongside Pune (`PUN:`) in `MapView` / S06 / S08.
- **Push notifications:** Firebase Cloud Messaging integration for delay alerts (S13) and feedback reminders (S14).
- **Night mode polish:** Automatic after-sunset trigger + `Auto`/`On`/`Off` consistency across S04, S05, S16.
- **Offline tickets:** Verify MMKV ticket persistence and S12/S15 rendering in airplane mode.
- **Accessibility & performance pass:** Devanagari font rendering (`hi`, `mr`), screen reader labels, large font sizes, non-colour-only badges, first result <= 2.5 s, 60 fps scrolling with 30 `JourneyCard` items, low-end Android & slow-network checks.
- **Automated testing:**
  - Unit tests: `weights.ts`, `time.ts`, `format.ts`, `model_labels.ts`, reason-code mapping
  - Component tests: `JourneyCard` across all crowd levels, with/without estimate flags, long Marathi text
  - Contract tests: every fixture parses against generated `src/types/`
  - E2E (Maestro): Section 4 workflow against mock server, then against real backend with stub models, plus ML evaluation query set (`en`, `hi`, `mr`, mixed)

### Files
- `src/utils/model_labels.ts`
- `e2e/` (Maestro flow specs)
- Unit, component, and contract test files (`__tests__/` or `tests/`)
- Updates across `src/components/`, `src/app/`, and notification/offline configuration

