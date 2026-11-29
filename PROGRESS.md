# Project Progress

Single source of truth: [docs/FRONTEND_GUIDE.md](docs/FRONTEND_GUIDE.md). Build phases: [docs/PLAN.md](docs/PLAN.md).

## Screens (S01 to S16)

- [x] **S01** — Splash and onboarding (`/onboarding`)
- [x] **S02** — Language selection (`/language`)
- [x] **S03** — Login (`/login`)
- [x] **S04** — Preferences setup (`/setup`)
- [x] **S05** — Home / Plan (`/plan`)
- [x] **S06** — Place picker (`/places`)
- [x] **S07** — Results (`/results`)
- [x] **S08** — Route detail (`/route/[journeyId]`)
- [x] **S09** — Next-bus advisor (`/nextbus`)
- [x] **S10** — What-if simulator (`/whatif`)
- [x] **S11** — Booking review and demo payment (`/booking/[journeyId]`)
- [x] **S12** — Ticket (`/ticket/[bookingId]`)
- [x] **S13** — Active trip and alerts (`/trip/[bookingId]`)
- [x] **S14** — Crowd feedback tap and rating (`/feedback/[bookingId]`)
- [x] **S15** — Trip history (`/trips`)
- [x] **S16** — Profile and settings (`/profile`)

## Shared Components (Sections 3 & 10)

- [x] `JourneyCard` (Section 10)
- [x] `LegTimeline` (Section 10)
- [x] `CrowdBadge` (Section 10)
- [x] `SafetyChip` (Section 10)
- [x] `EstimateTag` (Section 10)
- [x] `WeightsSheet` (Sections 3 & 10)
- [x] `ConstraintChips` (Sections 3 & 10)
- [x] `ClarifyBubble` (Sections 3 & 10)
- [x] `WarningsBanner` (Sections 3 & 10)
- [x] `EmptyOrErrorState` (Section 3)
- [x] `PermissionDialogs` (Section 3)
- [ ] `MapView` (Section 10) — *Expo Go/Web fallback adapter with Pune, Mumbai, Nashik default centres works; native `@maplibre/maplibre-react-native` swap deferred to custom dev build*
- [x] `VoiceButton` (Section 10)
- [x] `QrTicket` (Section 10)

## Section 14 Checklist

- [x] App created, mock server and generated types working — *Verified via `npm run gen:types`, `tsc --noEmit`, and `src/__tests__/fixtures.contract.test.ts`.*
- [x] All 16 screens built with loading, empty and error states — *All S01–S16 routes implemented, unit/component tested, and verified HTTP 200 on Expo Web.*
- [x] Three languages complete, Devanagari fonts checked — *`en.json`, `hi.json`, `mr.json` complete with `NotoSansDevanagari` typography & Marathi card/ticket tests; manual physical-device visual check still recommended.*
- [x] Sliders normalise to 1 and presets work — *Verified in `weights.test.ts` and `WeightsSheet.test.tsx`.*
- [x] Every estimate carries a visible Estimate tag — *Verified in `JourneyCard.test.tsx` and `ResultsFixtures.test.tsx`.*
- [x] Demo ticket watermark cannot be hidden — *Unconditional diagonal watermark baked into `QrTicket`, verified in `Phase6Flows.test.tsx`.*
- [x] Feedback tap works in two taps and reaches /v1/feedback — *Verified in `feedbackPayload.test.ts` and two-tap S14 tests.*
- [ ] Voice record, upload and playback work — *Tested in Jest with mocked `expo-av` + `USE_MOCK=true` (`Phase5States.test.tsx`); not yet tested on physical device mic/speaker against a live upload server.*
- [ ] Full example runs end to end on stub models — *Tested against local `USE_MOCK=true` fixtures in Jest (`Phase5States`/`Phase6Flows`/`Phase7Final`) and scripted in `e2e/section4-full-example.yaml`; not yet run against the real backend with stub models or Maestro on a device.*
- [ ] Open items O1 to O7 agreed and closed — *Frontend assumptions documented in `README.md` Handover; awaiting backend team sign-off.*

## Open Items (O1 to O7)

- [ ] **O1** — Slider and form path, and clarification replies (`input_type: form` with `form` object; clarification reply reuses `request_id`, partial `ParsedRequest` retained 10 min)
- [ ] **O2** — `journey_id` (`j_001`) repeats across requests (booking request also carries `request_id`)
- [ ] **O3** — Legs only carry `stop_id`, map needs names and coordinates (backend adds optional `stop_name`, `lat`, `lon`, `route_short_name`, `polyline` to legs and buses)
- [ ] **O4** — Safety model returns factors, `ScoredJourney` has none (add optional `metrics.safety_factors` via approved contracts PR)
- [ ] **O5** — Only `crowd_is_estimate` listed as a warning (agree full warning code list in section 8)
- [ ] **O6** — Crowd model is per-bus (metro and train crowd from backend rule until ML extends contract)
- [ ] **O7** — Support endpoints not in Document 2 (backend adds `/v1/config`, auth, preferences, places, voice upload, bookings list, alerts)

## Decisions

- Planning setup: Created `docs/PLAN.md`, `PROGRESS.md`, and `.agent/rules/project-rules.md` strictly from `docs/FRONTEND_GUIDE.md` before writing any app code. All implementation items remain unchecked until built and verified.
- Phase 1 mock layer (`USE_MOCK` adapter instead of MSW): Used a `USE_MOCK` adapter in `src/api/client.ts` calling `mocks/handlers.ts` (serving `mocks/fixtures/*.json`) instead of MSW, because MSW's Service Worker only works on web origins and `msw/native` requires extra React Native/Metro polyfills incompatible with zero-config Expo Go. Switching to the real backend only requires changing `USE_MOCK=false` and `API_BASE_URL` in `.env`.
- Phase 1 Expo Go adapters: Implemented `src/utils/storage.ts` over AsyncStorage / `localStorage` (swappable with MMKV later) and `src/components/MapView.tsx` as a web/Expo Go fallback placeholder (swappable with native MapLibre later).
- Phase 1 tooling choices: Configured `app.json` `web.output: "single"` for frontend-only SPA web serving, used `i18next@^27.2.9` + `react-i18next@^18.0.3` for `typescript@~6.0.3` compatibility in Expo SDK 58, and placed placeholder JSON schemas in `contracts/agents/*.json` until backend schemas arrive.
- Phase 2 Flow A & shared slider/permission choices: Extracted `WeightsSlidersPanel` inside `src/components/WeightsSheet.tsx` so S04 and `WeightsSheet` share the exact same 6-slider/4-preset logic (`adjustWeight`, `normaliseWeights`, `WEIGHT_PRESETS` from `src/utils/weights.ts`) plus accessible `-`/`+` step buttons alongside `@react-native-community/slider`. Persisted `auth.onboarding_complete` via `src/utils/storage.ts` so `(auth)` is skipped after S04 completes, and wrapped `Notifications` / `Notification` checks in `PermissionDialogs` for web compatibility. Added `jest.setup.ts` for AsyncStorage mocking in component tests.
- Phase 3 Form Plan, Places & Early Feedback choices: Kept `S05` unchecked until Chat and Voice tabs are implemented in Phase 4, while completing Form mode, `ConstraintChips`, `S06`, and two-tap `S14` feedback. Extracted pure payload builders (`src/utils/planRequest.ts` and `src/utils/feedbackPayload.ts`) and city bounding-box geofence (`src/utils/cities.ts`) for unit and Ajv schema testing. Added a completed unrated booking (`b_pun_003`) to `mocks/fixtures/bookings_list.json` so the S05 "Rate your last ride" banner appears against mock data. Added direct From/To address text inputs on S05 Form, expanded `places_suggest.json` to 15 Pune/Mumbai/Nashik stops, added `"Use <typed address>"` in S06, and used `router.navigate('/plan')` so S06 returns reliably to S05 inside `(tabs)`.
- Phase 4 Results & Route Detail choices: Implemented `EstimateTag`, `CrowdBadge` (icon + text + Estimate tag), `SafetyChip` (always Estimate tag + optional `safety_factors`), `WarningsBanner` (generic banner + `console.debug` for unknown codes), `LegTimeline`, `JourneyCard`, `S07`, and `S08`. Changing weights in `WeightsSheet` on S07 dispatches a fresh `POST /v1/plan` with `ui_overrides.weights` instead of re-ranking locally. `S08` degrades gracefully when optional O3 fields (`stop_name`, `lat`, `lon`, `route_short_name`, `polyline`) are absent, and `Compare variants` compares walk-last-mile vs auto-last-mile recommendations in the current response.
- Phases 0–4 Audit fixes: Wired `authFailed` redirect to `/login` (`S03`) in `(tabs)/_layout.tsx` when silent 401 refresh fails; added web offline detection in `S05` disabling `Send` and linking to cached results; updated `mocks/handlers.ts` so `Raise budget` >= 120 resolves `plan_no_route` to `plan_ok`; added `walk_m` and `p_on_time`/`Leave by` metrics to `S08`; replaced deprecated RN `SafeAreaView` with `react-native-safe-area-context`. Live Chrome browser walkthrough remains `NOT TESTED` (Chrome DevTools remote debugging unavailable on host).
- Phase 5 Chat, Voice, Clarify, S09 & S10 choices: Added optional `parsed_constraints` to `contracts/agents/plan.json` (regenerated `src/types/plan.ts`) so Chat/Voice responses populate `ConstraintChips` directly on S05. Implemented `buildTextPlanRequest` and `buildVoicePlanRequest` omitting `ui_overrides.weights` unless `slidersModified` is true (per Section 7). Added a mock sample voice button in `USE_MOCK` mode alongside `VoiceButton` (WAV 16 kHz mono via `expo-av`) so desktop browsers without a mic can still exercise `/v1/voice/upload` -> `/v1/plan` -> transcript echo. Implemented `NextBusSheet` and `WhatIfSheet` as reusable panels rendered both on `/nextbus` & `/whatif` and as bottom sheets over `S07` & `S08`.
- Phase 6 Booking, Ticket, Active Trip, Trips, Profile & i18n choices: Implemented `src/utils/ticketCache.ts` (`tickets.by_id` and `tickets.list` via `src/utils/storage.ts`) so S12 and S15 open offline when `/v1/bookings` is unreachable. Baked an unconditional non-hideable diagonal `"Demo ticket"` watermark directly into `QrTicket` and a permanent red `"Demo only: no real payment"` banner into S11 (never computing fares client-side). Extended `LegTimeline` with `highlightCurrentByTime` for S13, added 30 s `GET /v1/alerts` polling while focused plus `expo-notifications` registration and `"Find another route"` re-planning on `suggested_action: "rebook"`. Kept local-only S16 toggles (`voiceReplies`, `units`, `notificationsEnabled`) under `user.settings.local` so `PUT /v1/me/preferences` continues to match the backend `Preferences` schema, and left `MapView` unchecked for native MapLibre integration in a custom dev build.
- Phase 7 Final polish & handover choices: Added `ModelTransparencySheet` (`model_versions` in plain language opened from S08), themed `MapView` for night mode, added Pune/Mumbai/Nashik default map centres in `src/utils/cities.ts` & `MapView.tsx`, added screen-reader labels + non-colour symbols on `SafetyChip` / `CrowdBadge` + `React.memo` on `JourneyCard`, implemented FCM push setup in `src/utils/pushNotifications.ts` with `TODO(FCM-KEYS)` notes, added `e2e/section4-full-example.yaml`, wrote backend handover docs in `README.md`, and audited Section 14 checklist items honestly for live-backend/device vs mock coverage.

