# Project Progress

Single source of truth: [docs/FRONTEND_GUIDE.md](docs/FRONTEND_GUIDE.md). Build phases: [docs/PLAN.md](docs/PLAN.md).

## Screens (S01 to S16)

- [ ] **S01** — Splash and onboarding (`/onboarding`)
- [ ] **S02** — Language selection (`/language`)
- [ ] **S03** — Login (`/login`)
- [ ] **S04** — Preferences setup (`/setup`)
- [ ] **S05** — Home / Plan (`/plan`)
- [ ] **S06** — Place picker (`/places`)
- [ ] **S07** — Results (`/results`)
- [ ] **S08** — Route detail (`/route/[journeyId]`)
- [ ] **S09** — Next-bus advisor (`/nextbus`)
- [ ] **S10** — What-if simulator (`/whatif`)
- [ ] **S11** — Booking review and demo payment (`/booking/[journeyId]`)
- [ ] **S12** — Ticket (`/ticket/[bookingId]`)
- [ ] **S13** — Active trip and alerts (`/trip/[bookingId]`)
- [ ] **S14** — Crowd feedback tap and rating (`/feedback/[bookingId]`)
- [ ] **S15** — Trip history (`/trips`)
- [ ] **S16** — Profile and settings (`/profile`)

## Shared Components (Sections 3 & 10)

- [ ] `JourneyCard` (Section 10)
- [ ] `LegTimeline` (Section 10)
- [ ] `CrowdBadge` (Section 10)
- [ ] `SafetyChip` (Section 10)
- [ ] `EstimateTag` (Section 10)
- [ ] `WeightsSheet` (Sections 3 & 10)
- [ ] `ConstraintChips` (Sections 3 & 10)
- [ ] `ClarifyBubble` (Sections 3 & 10)
- [ ] `WarningsBanner` (Sections 3 & 10)
- [ ] `EmptyOrErrorState` (Section 3)
- [ ] `PermissionDialogs` (Section 3)
- [ ] `MapView` (Section 10)
- [ ] `VoiceButton` (Section 10)
- [ ] `QrTicket` (Section 10)

## Section 14 Checklist

- [ ] App created, mock server and generated types working
- [ ] All 16 screens built with loading, empty and error states
- [ ] Three languages complete, Devanagari fonts checked
- [ ] Sliders normalise to 1 and presets work
- [ ] Every estimate carries a visible Estimate tag
- [ ] Demo ticket watermark cannot be hidden
- [ ] Feedback tap works in two taps and reaches /v1/feedback
- [ ] Voice record, upload and playback work
- [ ] Full example runs end to end on stub models
- [ ] Open items O1 to O7 agreed and closed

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

