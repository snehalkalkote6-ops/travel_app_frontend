# Project Progress

Single source of truth: [docs/FRONTEND_GUIDE.md](docs/FRONTEND_GUIDE.md). Build phases: [docs/PLAN.md](docs/PLAN.md). Browser verification log: [docs/VERIFICATION.md](docs/VERIFICATION.md).

## Screens (S01 to S16)

- [x] **S01** — Splash and onboarding (`/onboarding`) — Evidence: [docs/VERIFICATION.md](docs/VERIFICATION.md) (`s01-onboarding.png`)
- [x] **S02** — Language selection (`/language`) — Evidence: [docs/VERIFICATION.md](docs/VERIFICATION.md) (`s02-language.png`)
- [x] **S03** — Login (`/login`) — Evidence: [docs/VERIFICATION.md](docs/VERIFICATION.md) (`s03-login.png`)
- [x] **S04** — Preferences setup (`/setup`) — Evidence: [docs/VERIFICATION.md](docs/VERIFICATION.md) (`s04-setup.png`), `WeightsSheet.test.tsx`
- [x] **S05** — Home / Plan (`/plan`) — Evidence: [docs/VERIFICATION.md](docs/VERIFICATION.md) (`s05-plan-form.png`, `s05-clarify.png`, `s05-error.png`, `s05-offline.png`), `Phase5States.test.tsx`, `Phase7Final.test.tsx`
- [x] **S06** — Place picker (`/places`) — Evidence: [docs/VERIFICATION.md](docs/VERIFICATION.md) (`s06-places.png`), `Phase7Final.test.tsx`
- [x] **S07** — Results (`/results`) — Evidence: [docs/VERIFICATION.md](docs/VERIFICATION.md) (`s07-results.png`, `s07-hindi.png`, `s07-marathi.png`, `s07-no-route.png`, `s07-unknown-codes.png`), `ResultsFixtures.test.tsx`, `EstimateAndPerf.test.tsx`
- [x] **S08** — Route detail (`/route/[journeyId]`) — Evidence: [docs/VERIFICATION.md](docs/VERIFICATION.md) (`s08-route-detail.png`, `s08-model-transparency.png`), `EstimateAndPerf.test.tsx`, `Phase7Final.test.tsx`
- [x] **S09** — Next-bus advisor (`/nextbus`) — Evidence: [docs/VERIFICATION.md](docs/VERIFICATION.md) (`s09-nextbus.png`), `Phase5States.test.tsx`, `EstimateAndPerf.test.tsx`
- [x] **S10** — What-if simulator (`/whatif`) — Evidence: [docs/VERIFICATION.md](docs/VERIFICATION.md) (`s10-whatif.png`), `Phase5States.test.tsx`, `EstimateAndPerf.test.tsx`
- [x] **S11** — Booking review and demo payment (`/booking/[journeyId]`) — Evidence: [docs/VERIFICATION.md](docs/VERIFICATION.md) (`s11-booking.png`), `Phase6Flows.test.tsx`
- [x] **S12** — Ticket (`/ticket/[bookingId]`) — Evidence: [docs/VERIFICATION.md](docs/VERIFICATION.md) (`s12-ticket.png`, `s12-ticket-offline.png`), `Phase6Flows.test.tsx`
- [x] **S13** — Active trip and alerts (`/trip/[bookingId]`) — Evidence: [docs/VERIFICATION.md](docs/VERIFICATION.md) (`s13-active-trip.png`), `Phase6Flows.test.tsx`
- [x] **S14** — Crowd feedback tap and rating (`/feedback/[bookingId]`) — Evidence: [docs/VERIFICATION.md](docs/VERIFICATION.md) (`s14-feedback.png`), `feedbackPayload.test.ts`
- [x] **S15** — Trip history (`/trips`) — Evidence: [docs/VERIFICATION.md](docs/VERIFICATION.md) (`s15-trips.png`), `Phase6Flows.test.tsx`
- [x] **S16** — Profile and settings (`/profile`) — Evidence: [docs/VERIFICATION.md](docs/VERIFICATION.md) (`s16-profile.png`, `s16-profile-dark-mr.png`), `Phase6Flows.test.tsx`

## Shared Components (Sections 3 & 10)

- [x] `JourneyCard` (Section 10) — `JourneyCard.test.tsx`, `EstimateAndPerf.test.tsx`, [docs/VERIFICATION.md](docs/VERIFICATION.md)
- [x] `LegTimeline` (Section 10) — `Phase6Flows.test.tsx`, `EstimateAndPerf.test.tsx`, [docs/VERIFICATION.md](docs/VERIFICATION.md)
- [x] `CrowdBadge` (Section 10) — `JourneyCard.test.tsx`, `Phase7Final.test.tsx`, `EstimateAndPerf.test.tsx`
- [x] `SafetyChip` (Section 10) — `JourneyCard.test.tsx`, `Phase7Final.test.tsx`, `EstimateAndPerf.test.tsx`
- [x] `EstimateTag` (Section 10) — `JourneyCard.test.tsx`, `ResultsFixtures.test.tsx`, `EstimateAndPerf.test.tsx`
- [x] `WeightsSheet` (Sections 3 & 10) — `WeightsSheet.test.tsx`
- [x] `ConstraintChips` (Sections 3 & 10) — `Phase5States.test.tsx`, [docs/VERIFICATION.md](docs/VERIFICATION.md)
- [x] `ClarifyBubble` (Sections 3 & 10) — `Phase5States.test.tsx`, [docs/VERIFICATION.md](docs/VERIFICATION.md)
- [x] `WarningsBanner` (Sections 3 & 10) — `ResultsFixtures.test.tsx`, `Phase5States.test.tsx`, [docs/VERIFICATION.md](docs/VERIFICATION.md)
- [x] `EmptyOrErrorState` (Section 3) — `Phase5States.test.tsx`, [docs/VERIFICATION.md](docs/VERIFICATION.md)
- [x] `PermissionDialogs` (Section 3) — `Phase6Flows.test.tsx` (render on Profile), `WeightsSheet.test.tsx` / Setup flow
- [ ] `MapView` (Section 10) — *Web uses real `maplibre-gl` ([MapView.web.tsx](src/components/MapView.web.tsx), verified in [docs/VERIFICATION.md](docs/VERIFICATION.md) `s06-places.png` & `s08-route-detail.png`); native Expo Go keeps placeholder fallback until `@maplibre/maplibre-react-native` custom dev build.*
- [x] `VoiceButton` (Section 10) — `Phase5States.test.tsx` (mocked `expo-audio`)
- [x] `QrTicket` (Section 10) — `Phase6Flows.test.tsx`, [docs/VERIFICATION.md](docs/VERIFICATION.md) (`s12-ticket.png`, `s12-ticket-offline.png`)

## Section 14 Checklist

- [x] App created, mock server and generated types working — *Verified by `npm run gen:types`, `tsc --noEmit`, `src/__tests__/fixtures.contract.test.ts`, and `src/api/__tests__/client.test.ts`.*
- [x] All 16 screens built with loading, empty and error states — *All S01–S16 walkthrough states verified in live Chrome ([docs/VERIFICATION.md](docs/VERIFICATION.md)) and Jest (`Phase5States`, `Phase6Flows`, `Phase7Final`, `ResultsFixtures`).*
- [x] Three languages complete, Devanagari fonts checked — *Verified in live Chrome Hindi & Marathi views (`s07-hindi.png`, `s07-marathi.png`, `s16-profile-dark-mr.png`: `overflow=false`, `tofu=false`) and `JourneyCard.test.tsx` / `Phase6Flows.test.tsx`.*
- [x] Sliders normalise to 1 and presets work — *Verified in `src/utils/__tests__/weights.test.ts` and `src/components/__tests__/WeightsSheet.test.tsx`.*
- [x] Every estimate carries a visible Estimate tag — *Verified across S07, S08 (including last-mile auto card), S09 (`Schedule based`), S10 in `EstimateAndPerf.test.tsx`, `JourneyCard.test.tsx`, and `ResultsFixtures.test.tsx`.*
- [x] Demo ticket watermark cannot be hidden — *Unconditional diagonal watermark baked into [QrTicket.tsx](src/components/QrTicket.tsx); verified in `Phase6Flows.test.tsx` and [docs/VERIFICATION.md](docs/VERIFICATION.md) (`s12-ticket.png`).*
- [x] Feedback tap works in two taps and reaches /v1/feedback — *Verified in `feedbackPayload.test.ts` (single & multi-leg) and live browser S14 (`s14-feedback.png`).*
- [ ] Voice record, upload and playback work — *Uses `expo-audio` via [audio.ts](src/utils/audio.ts) (tested in Jest with mocked `expo-audio` and `USE_MOCK=true` in `Phase5States.test.tsx`); physical device microphone capture and live audio playback against a real server are not yet tested.*
- [ ] Full example runs end to end on stub models — *Verified end-to-end against local `USE_MOCK=true` fixtures in Chrome ([docs/VERIFICATION.md](docs/VERIFICATION.md)) and Jest, and scripted in [e2e/section4-full-example.yaml](e2e/section4-full-example.yaml); live backend with stub models and Maestro CLI run remain unexecuted.*
- [ ] Open items O1 to O7 agreed and closed — *Frontend assumptions and additions beyond the guide documented in [README.md](README.md); awaiting backend sign-off.*

## Open Items (O1 to O7)

- [ ] **O1** — Slider and form path, and clarification replies (`input_type: form` with `form` object; clarification reply reuses `request_id`, partial `ParsedRequest` retained 10 min)
- [ ] **O2** — `journey_id` (`j_001`) repeats across requests (booking request also carries `request_id`)
- [ ] **O3** — Legs only carry `stop_id`, map needs names and coordinates (backend adds optional `stop_name`, `lat`, `lon`, `route_short_name`, `polyline` to legs and buses)
- [ ] **O4** — Safety model returns factors, `ScoredJourney` has none (add optional `metrics.safety_factors` via approved contracts PR)
- [ ] **O5** — Only `crowd_is_estimate` listed as a warning (agree full warning code list in section 8)
- [ ] **O6** — Crowd model is per-bus (metro and train crowd from backend rule until ML extends contract)
- [ ] **O7** — Support endpoints not in Document 2 (backend adds `/v1/config`, auth, preferences, places, voice upload, bookings list, alerts)

## Decisions

- Planning setup: Created `docs/PLAN.md`, `PROGRESS.md`, and `.agent/rules/project-rules.md` strictly from `docs/FRONTEND_GUIDE.md` before writing any app code.
- Phase 1 mock & adapter setup: Used `USE_MOCK` adapter in `src/api/client.ts` + `mocks/handlers.ts`, `src/utils/storage.ts` over AsyncStorage/`localStorage` (swappable with MMKV), and `MapView.tsx` fallback (replaced on web by `MapView.web.tsx` using `maplibre-gl` in the final pass).
- Phase 2–4 core flows: Implemented Flow A (`S01`–`S04`), Form Plan (`S05`, `S06`), Results & Route Detail (`S07`, `S08`), and two-tap crowd feedback (`S14`).
- Phase 5–6 completion: Added Chat/Voice tabs, `ClarifyBubble`, `NextBusSheet` (`S09`), `WhatIfSheet` (`S10`), demo booking & non-hideable QR ticket (`S11`, `S12`), 30 s alerts polling & active-leg timeline (`S13`), Trip history (`S15`), Profile & local data wipe (`S16`), and offline cache (`src/utils/ticketCache.ts`).
- Final completion pass: Added real `maplibre-gl` web map (`MapView.web.tsx` + `public/maplibre-gl-worker.mjs`), fixed `expo-router@58` `href: null` redirect bug in `(tabs)/_layout.tsx`, isolated `['ticket', id]` vs `['booking', id]` React Query keys and added `networkMode: 'always'` for offline S12/S13/S15, fixed S15 nested `<button>` hydration error, added multi-leg per-leg `POST /v1/feedback` support, audited Estimate tags + 30-card `FlatList` benchmark (`mocks/fixtures/plan_30_cards.json`), ran live Chrome walkthrough saving 23 screenshots under `docs/screenshots/`, and documented known limitations & handover in `README.md`.
- Expo Go Android crash fix: Removed `expo-av` and migrated mic permissions, 16 kHz mono WAV recording, and `audio_url` playback to `expo-audio` via lazy `try/catch` helpers (`src/utils/audio.ts`) with a friendly disabled state if native `ExpoAudio` is unavailable; guarded `src/utils/pushNotifications.ts` and `src/components/PermissionDialogs.tsx` against top-level `expo-notifications` evaluation and Expo Go (`Constants.executionEnvironment === 'storeClient'`) / web no-op; aligned Expo SDK 58 dependencies (`npx expo install --fix` + `expo-asset`) so `expo install --check` and `expo-doctor` pass 20/20 checks.
