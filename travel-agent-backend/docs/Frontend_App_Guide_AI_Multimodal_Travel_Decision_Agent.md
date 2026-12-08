# Frontend App Guide: AI Multimodal Travel Decision Agent

For the frontend developer. Project: Pune, Mumbai, Nashik. Matches Document 1 (ML models), Document 2 (AI agents and backend) and the Backend Guide. Written 9 Nov 2026.

## 1. Your responsibility

You own the mobile app (or PWA): every screen, every input, and the honest display of what the backend returns. You do **not** train models, run agents, rank routes or call ML endpoints. You talk only to the backend API under /v1/. The backend runs the 9 agents and 6 ML models and returns one response object (the Orchestrator output in Document 2); your job is to show every field of it correctly.

**Golden rules**

1.  **Mock first.** Build against a mock API from the JSON examples in contracts/agents/ on day 1. Never wait for the backend or the models.

2.  **Display only.** No ranking, filtering, fare or score calculation in the app. One exception: normalise the six slider weights so they sum to 1 before sending.

3.  **Label every estimate.** Crowd, seat chance, safety, auto fare and on-time chance are estimates (the project risk list requires this).

4.  **Field names exactly as in the contracts.** Ignore unknown fields. Show a generic notice for unknown warning codes.

5.  **Same units everywhere:** time ISO 8601 with +05:30, money in rupees (\_inr), distance in metres or km, durations in minutes (\_min), crowd Low/Medium/High, safety 0 to 1 (1 is safest), probabilities 0 to 1, IDs prefixed PUN:, MUM:, NSK:, languages en, hi, mr.

## 2. Technology decisions

| Layer        | Choice                                                   | Note                                                                             |
|--------------|----------------------------------------------------------|----------------------------------------------------------------------------------|
| App          | React Native (Expo) with TypeScript                      | Flutter is equally fine; the screens below stay the same. A PWA works for a demo |
| Navigation   | expo-router                                              | One file per screen, deep-linkable                                               |
| Server state | TanStack Query                                           | Caching, retry, loading states                                                   |
| App state    | Zustand                                                  | Current request, weights, language, selected journey                             |
| Maps         | MapLibre with OSM tiles                                  | Routes, stops, pins                                                              |
| i18n         | i18next, files en.json, hi.json, mr.json                 | Noto Sans Devanagari font for hi and mr                                          |
| Voice        | expo-av recording (WAV, 16 kHz, mono) and audio playback | Upload then send audio_url                                                       |
| Storage      | SecureStore for tokens, MMKV for cache and tickets       | Tickets must open offline                                                        |
| Types        | json-schema-to-typescript from contracts/agents/\*.json  | Keeps the app in sync with Pydantic                                              |
| Mock         | MSW or json-server using tests/fixtures                  | Same files the backend uses                                                      |
| Push         | Firebase Cloud Messaging                                 | Delay alerts and feedback reminder                                               |
| Tests        | Jest, React Native Testing Library, Maestro              | End-to-end flows                                                                 |

## 3. App map: 16 screens in 5 flows

| ID                           | Screen                                   | Route                   | Main backend call                      |
|------------------------------|------------------------------------------|-------------------------|----------------------------------------|
| **Flow A: Start**            |                                          |                         |                                        |
| S01                          | Splash and onboarding (3 cards)          | /onboarding             | GET /v1/config                         |
| S02                          | Language selection                       | /language               | none (stored locally)                  |
| S03                          | Login (phone and OTP, demo OTP)          | /login                  | POST /v1/auth/otp/request, /verify     |
| S04                          | Preferences setup                        | /setup                  | PUT /v1/me/preferences                 |
| **Flow B: Plan**             |                                          |                         |                                        |
| S05                          | Home / Plan (chat, voice, form, sliders) | /plan                   | POST /v1/plan                          |
| S06                          | Place picker (search and map pin)        | /places                 | GET /v1/places/suggest                 |
| **Flow C: Decide**           |                                          |                         |                                        |
| S07                          | Results (ranked list)                    | /results                | data from /v1/plan                     |
| S08                          | Route detail                             | /route/\[journeyId\]    | data from /v1/plan                     |
| S09                          | Next-bus advisor                         | /nextbus                | data from /v1/plan                     |
| S10                          | What-if simulator                        | /whatif                 | data, or POST /v1/plan with a new time |
| **Flow D: Book and travel**  |                                          |                         |                                        |
| S11                          | Booking review and demo payment          | /booking/\[journeyId\]  | POST /v1/book                          |
| S12                          | Ticket (QR, demo)                        | /ticket/\[bookingId\]   | GET /v1/bookings/{id}                  |
| S13                          | Active trip and alerts                   | /trip/\[bookingId\]     | GET /v1/alerts                         |
| **Flow E: Learn and manage** |                                          |                         |                                        |
| S14                          | Crowd feedback tap and rating            | /feedback/\[bookingId\] | POST /v1/feedback                      |
| S15                          | Trip history                             | /trips                  | GET /v1/bookings                       |
| S16                          | Profile and settings                     | /profile                | GET/PUT /v1/me/preferences             |

**Shared components (not screens):** WeightsSheet (6 sliders and presets), ConstraintChips (budget, deadline, max walk), ClarifyBubble, WarningsBanner, EmptyOrErrorState, PermissionDialogs (location, microphone, notifications).

**Navigation.** Auth stack (S01 to S04) shown once. After login, three bottom tabs: **Plan** (S05, S06, S07 to S11), **Trips** (S15, S12, S13, S14), **Profile** (S16). S09 and S10 open as bottom sheets over S07 or S08 on phones but keep their own routes so they can be deep-linked and tested.

## 4. Complete workflow (example: Rs 100, college by 9 AM, don't walk much)

| Step | What the user does                                                | Screen     | API call                                    | Agents and models behind it                                                                                                                                                                                                                                         | What the app shows                                                   |
|------|-------------------------------------------------------------------|------------|---------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------|
| 1    | First launch: reads cards, picks language, logs in, sets defaults | S01 to S04 | /v1/config, /v1/auth/\*, /v1/me/preferences | none                                                                                                                                                                                                                                                                | Saved defaults (weights, max walk)                                   |
| 2    | Opens Plan, allows location                                       | S05        | none                                        | none                                                                                                                                                                                                                                                                | GPS origin, city detected (pune, mumbai, nashik)                     |
| 3    | Gives the request by typing, speaking or the form                 | S05, S06   | /v1/voice/upload (voice only)               | none yet                                                                                                                                                                                                                                                            | Request preview chips                                                |
| 4    | Taps Send                                                         | S05        | POST /v1/plan                               | Orchestrator starts (agent 1)                                                                                                                                                                                                                                       | Loading with stages: Understanding, Finding routes, Scoring, Ranking |
| 5    | Waits about 2 s                                                   | S05        | same call                                   | Agent 2 parses (LLM, ASR, translation, geocoder). Agent 3 routes (OpenTripPlanner). Agent 4 last-mile (last-mile model, fare, OSM). Agent 5 scores (crowd, delay, eta, safety, fare models). Agent 6 next-bus and what-if. Agent 7 filters, Pareto, ranks, explains | Nothing until the response arrives                                   |
| 6a   | If something is missing                                           | S05        | response status = clarify                   | Agent 2 asks one question                                                                                                                                                                                                                                           | ClarifyBubble; the user answers; app resends                         |
| 6b   | Normal case                                                       | S07        | response status = ok                        | All agents done                                                                                                                                                                                                                                                     | Ranked cards, explanation, warnings                                  |
| 7    | Opens the best route                                              | S08        | none                                        | none                                                                                                                                                                                                                                                                | Legs timeline, map, full metrics, last-mile card                     |
| 8    | Checks the bus advice                                             | S09        | none                                        | Agent 6 rule (code) with crowd and delay models                                                                                                                                                                                                                     | Next 3 to 4 buses and Wait or Take now                               |
| 9    | Compares departure times                                          | S10        | optional POST /v1/plan                      | Agent 6 re-runs scoring                                                                                                                                                                                                                                             | Leave now, +20, peak, after-peak, latest safe departure              |
| 10   | Taps Book                                                         | S11, S12   | POST /v1/book                               | Agent 8 (demo)                                                                                                                                                                                                                                                      | Demo ticket with QR                                                  |
| 11   | Travels                                                           | S13        | GET /v1/alerts                              | Agent 9 monitoring                                                                                                                                                                                                                                                  | Live leg, delay alerts, Rebook suggestion                            |
| 12   | After the trip taps how full the bus was                          | S14        | POST /v1/feedback                           | Agent 9 stores feedback                                                                                                                                                                                                                                             | Thank you. This is the ML person's crowd training data               |

## 5. Screen specifications

### S01 Splash and onboarding

Three cards: (1) Compare every mode on money, time, safety and crowd, (2) Know when to leave and whether to wait for the next bus, (3) Speak in Marathi, Hindi or English. Buttons: Next, Skip. Calls GET /v1/config once (feature flags, app default weights, supported cities).

### S02 Language

Three large buttons: English, हिन्दी, मराठी. Stored as language and sent as language_hint with every plan call. Can be changed later in S16.

### S03 Login

Phone number then 6-digit OTP. In demo mode the backend accepts a fixed OTP and the screen shows a small label: Demo login. Result: access token and refresh token in SecureStore. The app never sends user_id; the backend reads it from the token.

### S04 Preferences setup

Six sliders with presets (section 8), max walk in metres (default 800 as in the Conversation agent user_defaults), night mode (Auto, On, Off), and the location, microphone and notification permissions. Saved with PUT /v1/me/preferences. These become the saved defaults that the backend uses when the user does not state a preference.

### S05 Home / Plan (the hub)

Three input modes in one screen, switched by tabs: **Chat** (text box with example prompts in all three languages), **Voice** (hold to talk, waveform, transcript echo), **Form** (From, To, Depart, Arrive by, Budget, Max walk).

- Top: origin chip (My location) and destination chip, each opens S06.

- Chips below show parsed constraints once known: Budget Rs 100, Arrive by 9:00, Walk under 500 m. Chips are tappable to edit (ConstraintChips).

- Weights button opens WeightsSheet.

- Night mode toggle (shown automatically after sunset).

- Send button builds the request (section 7) with a new request_id.

- A banner Rate your last ride appears if a finished trip has no feedback (opens S14).

- States: idle, recording, loading (stage text), clarify, error.

- **Clarify:** when status is clarify, show clarification_question as a chat bubble. The answer goes back as text with the same request_id.

### S06 Place picker

Search box with suggestions from the gazetteer (handles Dagdusheth style landmarks, Marathi, Hindi and English names, transliterations), a Use my location row, a Pick on map row, and recent places. Returns {name, lat, lon}.

### S07 Results

- Header: summary chips (Rs 100 limit, by 9:00, low walking), language switch, WeightsSheet button.

- **Explanation card** at top: explanation_text, plus a speaker button if audio_url exists.

- **Ranked journey cards** (recommendations, in rank order). Each card shows: rank and score, mode strip (walk, bus 125, auto icons with durations), time p50 (for example 46 min), cost (with ~ when cost_is_estimate), crowd badge (icon and text, never colour only) with est. tag, seat chance, walk in metres, safety label with est. tag, on-time chance, and reason chips from reasons.

- Bottom tabs on the same screen: **Ranked**, **Removed** (removed list with the reason in plain words, for example Over budget), **What-if** (opens S10).

- Top card shows a Wait or Take now strip when next_bus_advice exists (opens S09).

- WarningsBanner at the top of the list.

- **No-route state:** if nothing passed the filters the status is still ok but recommendations hold the closest options; show the explanation text that names the failed constraint, for example Cheapest route is Rs 120, over your Rs 100 limit, with buttons Raise budget and Edit weights.

### S08 Route detail

Map with polyline and stops, then a leg timeline (walk, bus with route short name and stops count, auto, and so on) with depart and arrive times. Sections: Metrics (time p50 and p90, cost breakdown, crowd, safety, accessibility such as step-free), **Last-mile card** (walk or auto, distance, wait, auto availability probability, estimate tag), **How we estimated this** (model_versions turned into plain words, section 6), and buttons Book, Compare variants (walk last mile vs auto last mile).

### S09 Next-bus advisor

List of the next 3 to 4 buses from next_bus_advice.buses: arrives in X min, crowd badge, seat chance. A decision banner: **Wait N more minutes** or **Take this bus**, with the reason from reason_code and p_on_time_if_wait. Buttons: Take this bus, Wait for next. If reason_code is estimate_from_schedule use softer wording and a Schedule based tag.

### S10 What-if simulator

Tabs: Leave now, Leave +20 min, Peak, After peak (from what_if). Each shows depart time, time_min, cost_inr, crowd_level, p_on_time. A line at the bottom: Latest safe departure 8:10 AM (latest_safe_departure). Tapping Use this time calls POST /v1/plan again as a form request with the new depart_after and opens a fresh S07.

### S11 Booking review and demo payment

Journey summary, passengers (1 to 4), total cost. Payment mode fixed to demo with a permanent red Demo only: no real payment label. Button Confirm demo booking.

### S12 Ticket

QR code from ticket.qr_payload, booking_id, valid_from and valid_to, total cost, and a diagonal **Demo ticket** watermark that cannot be hidden. Stored locally so it opens offline.

### S13 Active trip and alerts

Leg timeline with the current leg highlighted by time. Alert cards from GET /v1/alerts (type, message, suggested_action). If suggested_action is rebook, a button Find another route re-plans from the current location. Polls every 30 s while open; push notification when closed.

### S14 Crowd feedback tap

One card per bus leg of the trip. Four large buttons: **Empty, Seats available, Standing, Packed**. Then Could you board? Yes or No. Optional 1 to 5 trip rating. Sends route_id, stop_id, time, crowd, could_board. Must work in two taps. Build this screen early because the ML person's crowd model trains on it.

### S15 Trip history

List of bookings (upcoming, past) with status, route summary and a Rate this ride button where feedback is missing. Tap opens S12 or S14.

### S16 Profile and settings

Language, saved weights, max walk, night mode, voice replies on or off, units, notification settings, Log out, Delete my data, About (shows that safety, crowd and fare values are estimates and that tickets are demo).

## 6. How every screen element maps to agents and models

| UI element               | Response field                           | Agent          | ML model or rule                                    | Fallback label in app                                                                                                                   |
|--------------------------|------------------------------------------|----------------|-----------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------|
| Time (46 min, up to 58)  | metrics.time_min_p50, time_min_p90       | 5 Scoring      | delay (transit), eta (auto, cab), last-mile wait    | Estimate if warning delay_is_estimate                                                                                                   |
| On-time chance 88%       | metrics.p_on_time                        | 5 Scoring      | delay                                               | Hidden until the calibration flag is on; show Leave by 8:10 instead (from latest_safe_departure)                                        |
| Cost Rs 35               | metrics.total_cost_inr, cost_is_estimate | 4 and 5        | fare formula (RTO tariffs)                          | Show ~Rs 35 when cost_is_estimate is true                                                                                               |
| Crowd badge, seat chance | crowd_level, crowd_score, seat_chance    | 5 Scoring      | crowd                                               | Estimate tag when warning crowd_is_estimate                                                                                             |
| Safety label             | safety_score (0 to 1)                    | 5 Scoring      | safety                                              | Always Estimate tag. Factors shown if safety_factors is present (open item O4)                                                          |
| Walk distance            | metrics.walk_m                           | 4 Last-mile    | none (OSM)                                          | none                                                                                                                                    |
| Accessibility            | metrics.accessibility                    | 4 Last-mile    | none (OSM tags)                                     | Unknown if missing                                                                                                                      |
| Last-mile card           | journey.first_mile, last_mile            | 4 Last-mile    | last-mile, fare                                     | Estimate when is_estimate is true                                                                                                       |
| Next-bus banner          | next_bus_advice                          | 6 Next-bus     | crowd, delay and the code rule                      | Schedule based if estimate_from_schedule                                                                                                |
| What-if tabs             | what_if, latest_safe_departure           | 6 What-if      | crowd, delay, eta, fare re-run                      | none                                                                                                                                    |
| Rank, score              | recommendations\[\].rank, score          | 7 Decision     | weighted formula; ranker model later (no UI change) | none                                                                                                                                    |
| Reason chips             | reasons                                  | 7 Decision     | code                                                | Unknown reason shows nothing                                                                                                            |
| Removed tab              | removed\[\].reason                       | 7 Decision     | filter and Pareto                                   | Unknown reason shows Not suitable                                                                                                       |
| Explanation text, audio  | explanation_text, audio_url              | 7 Decision     | LLM and TTS                                         | Text only if audio_url is null                                                                                                          |
| Clarify bubble           | status, clarification_question           | 2 Conversation | LLM, ASR, translation                               | none                                                                                                                                    |
| Ticket                   | ticket, is_demo                          | 8 Booking      | none                                                | Always Demo                                                                                                                             |
| Alerts                   | alerts                                   | 9 Monitoring   | none                                                | none                                                                                                                                    |
| Model transparency sheet | metrics.model_versions                   | all            | all                                                 | Version containing rules, buffer, passthrough or osm-weights is shown as Rule-based estimate; containing lgbm is shown as Learned model |

**Reason codes the card must translate** (en, hi, mr strings in i18n): cheapest, fastest, low_walk, safest, least_crowded, step_free, and the pattern NNpct_on_time (for example 88pct_on_time shows 88% on time). **Removed codes:** over_budget, too_late, over_walk_limit, low_on_time_prob. Unknown codes fall back to a generic string.

## 7. API contract used by the app

Base URL from .env (API_BASE_URL). Header Authorization: Bearer token. All bodies are JSON except voice upload.

| Endpoint                                               | Purpose                                                                              |
|--------------------------------------------------------|--------------------------------------------------------------------------------------|
| GET /v1/config                                         | Feature flags (show_p_on_time, voice_enabled), app default weights, supported cities |
| POST /v1/auth/otp/request, /v1/auth/otp/verify         | Demo login, returns tokens                                                           |
| GET, PUT /v1/me/preferences                            | Saved weights, max_walk_m, language, night mode                                      |
| GET /v1/places/suggest?q=&lang=&lat=&lon=              | Place suggestions                                                                    |
| POST /v1/voice/upload                                  | Multipart audio, returns audio_url                                                   |
| **POST /v1/plan**                                      | Main call (Orchestrator input and output, Document 2)                                |
| POST /v1/book, GET /v1/bookings, GET /v1/bookings/{id} | Demo booking and tickets                                                             |
| **POST /v1/feedback**                                  | Crowd tap and trip rating                                                            |
| GET /v1/alerts?booking_id=                             | Delay alerts                                                                         |

**POST /v1/plan request fields (Orchestrator input):** request_id (create on the device as r\_ plus 8 random characters, so a retry is safe), input_type (text, voice or form), text, audio_url, language_hint, user_location {lat, lon}, now (device time with +05:30), ui_overrides {weights, night_mode}. For input_type form (open item O1) add form: origin, destination, depart_after and constraints (max_cost_inr, arrive_by, max_walk_m, min_p_on_time, modes_allowed). Weights keys are exactly time, cost, safety, crowd, walk, on_time and must sum to 1.

**Response fields to read:** request_id, language, status (ok or clarify or error), recommendations\[\] {rank, score, journey, metrics, reasons}, removed\[\], next_bus_advice, what_if\[\], explanation_text, audio_url, warnings\[\], latency_ms. For clarify also clarification_question.

**Feedback request:** feedback {route_id, stop_id, time, crowd (Empty, Seats, Standing or Packed), could_board}, plus optional rating {booking_id, stars}. The app never sends a name or phone number in feedback.

**Booking request:** journey_id, request_id (open item O2), passengers, payment_mode = demo. Response: booking_id, status, is_demo, ticket {qr_payload, valid_from, valid_to}, total_cost_inr.

### Slider presets (starting values; the backend owns the final app defaults)

| Preset           | time | cost | safety | crowd | walk | on_time |
|------------------|------|------|--------|-------|------|---------|
| Cheapest         | 0.15 | 0.40 | 0.10   | 0.10  | 0.15 | 0.10    |
| Fastest          | 0.40 | 0.10 | 0.05   | 0.10  | 0.10 | 0.25    |
| Most comfortable | 0.15 | 0.10 | 0.10   | 0.35  | 0.20 | 0.10    |
| Safest           | 0.10 | 0.10 | 0.40   | 0.15  | 0.10 | 0.15    |

If the user moves one slider, scale the others so the total stays 1. If the user typed or spoke their preference, send no weights and let the Conversation agent set them; if sliders are used, send them in ui_overrides.weights and the backend skips the LLM parse.

## 8. Warnings, errors and empty states

| Situation                                                                                 | App behaviour                                                                  |
|-------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------|
| warnings has crowd_is_estimate, delay_is_estimate, safety_is_estimate or fare_is_estimate | Yellow banner: Some values are estimates. Estimate tag on the matching element |
| warnings has live_bus_missing                                                             | Schedule based tag on next-bus advice                                          |
| warnings has traffic_unavailable                                                          | Tag Estimate on auto and cab times                                             |
| warnings has llm_parse_failed                                                             | Banner: We could not fully understand. Please check the chips                  |
| warnings has llm_explain_failed                                                           | Nothing visible: explanation_text is the plain template text in the user's language. Debug log only |
| warnings has asr_failed                                                                   | Comes with status clarify: show the question in ClarifyBubble and switch to the text tab. No banner |
| warnings has translate_failed                                                             | Nothing visible (the request was parsed in Hindi or Marathi directly). Debug log only |
| warnings has tts_failed                                                                   | No speaker button this time (audio_url is null); small note "Voice reply unavailable" |
| Unknown warning code                                                                      | Generic banner, code written to the debug log only                             |
| status = clarify                                                                          | ClarifyBubble in S05, one question only                                        |
| status = error or HTTP 5xx or no answer in 6 s                                            | Error state with Retry (same request_id) and Use sliders instead               |
| 401                                                                                       | Silent token refresh, else back to S03                                         |
| 429                                                                                       | Please wait a moment message                                                   |
| No internet                                                                               | Show last results and tickets from cache, disable Send                         |
| Origin outside the three cities                                                           | Message: We cover Pune, Mumbai and Nashik                                      |
| Microphone denied                                                                         | Voice tab disabled with a link to settings                                     |

Do not hide a result because a model failed. The backend always returns a result with a fallback and a warning.

## 9. Language and voice

- Every string lives in i18n files (en, hi, mr). Number and time formats follow the language. Keep place names as returned.

- The backend writes explanation_text in the user's language; the app only shows it.

- Voice flow: record WAV, POST /v1/voice/upload, receive audio_url, then POST /v1/plan with input_type voice and the language_hint. Show a transcript echo when the response provides one so the user can correct it by text.

- Play audio_url with a speaker button; never autoplay.

- Test with the ML person's evaluation set of Marathi, Hindi, English and mixed queries.

## 10. Folder structure

travel-app/ containing:

- README.md, package.json, app.json, .env.example (API_BASE_URL, MAP_STYLE_URL, SENTRY_DSN)

- src/app/ with (auth)/onboarding.tsx, language.tsx, login.tsx, setup.tsx and (tabs)/plan/index.tsx, places.tsx, results.tsx, route/\[journeyId\].tsx, nextbus.tsx, whatif.tsx, booking/\[journeyId\].tsx, trips/index.tsx, ticket/\[bookingId\].tsx, trip/\[bookingId\].tsx, feedback/\[bookingId\].tsx, profile.tsx

- src/components/ with JourneyCard, LegTimeline, CrowdBadge, SafetyChip, EstimateTag, WeightsSheet, ConstraintChips, ClarifyBubble, WarningsBanner, MapView, VoiceButton, QrTicket

- src/api/ with client.ts (fetch, auth, retry), plan.ts, booking.ts, feedback.ts, places.ts, auth.ts, voice.ts

- src/types/ generated from contracts/agents/

- src/store/ with plan.ts, prefs.ts, session.ts

- src/i18n/ with en.json, hi.json, mr.json and reason code strings

- src/utils/ with time.ts, format.ts, weights.ts (normalise), model_labels.ts (model version to plain words)

- mocks/ with handlers and fixtures copied from the backend tests/fixtures

- e2e/ Maestro flows

## 11. Step-by-step build plan (aligned with the backend weeks)

| Week | Frontend tasks                                                                                                                                        | Needs from backend                                   |
|------|-------------------------------------------------------------------------------------------------------------------------------------------------------|------------------------------------------------------|
| 1    | Create the app, theme, i18n skeleton, navigation, API client, mock server with fixtures. Generate TypeScript types from the contracts. Build S01, S02 | contracts/agents/\*.json and fixtures                |
| 2    | S03, S04, S05 (form mode), S06. Build **S14 feedback tap** and its API call early                                                                     | /v1/config, auth, places, /v1/feedback live          |
| 3    | S07, S08 with sliders and WeightsSheet, real /v1/plan in form mode with stub models                                                                   | Scoring, filter, Pareto, ranking working             |
| 4    | Chat and voice tabs, ClarifyBubble, S09, S10, WarningsBanner                                                                                          | Conversation agent (English), next-bus and what-if   |
| 5    | Marathi and Hindi UI and explanation, audio playback, S11, S12, S13, S15, S16                                                                         | Explanation in three languages, booking demo, alerts |
| 6+   | Model transparency sheet, night mode polish, accessibility pass, performance, push notifications, offline tickets. Add Mumbai and Nashik map defaults | Real models switched in one at a time                |

## 12. Testing

- Unit: weights normalisation, time and money formatting, reason code mapping, model version labels.

- Component: JourneyCard with each crowd level, with and without estimate flags, long Marathi text.

- Contract: every fixture response parses against the generated types.

- End-to-end (Maestro): the full example in section 4 using the mock server, then once against the real backend with stub models.

- Manual: low-end Android phone, slow network, large font size, screen reader, airplane mode with a saved ticket.

- Performance: first result visible within 2.5 s on the demo request; list scrolls at 60 fps with 30 cards.

## 13. Open items to agree with the backend (all additive, none break Document 1 or 2)

| \#  | Item                                                             | Proposed answer                                                                                                                                          |
|-----|------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------|
| O1  | The slider and form path, and clarification replies              | Add input_type form with a form object; a clarification answer reuses the same request_id and the backend keeps the partial ParsedRequest for 10 minutes |
| O2  | journey_id j_001 repeats across requests                         | Booking request also carries request_id                                                                                                                  |
| O3  | Legs only carry stop_id, but the map needs names and coordinates | Backend adds optional display fields to legs and buses: stop_name, lat, lon, route_short_name, polyline                                                  |
| O4  | The safety model returns factors, the ScoredJourney has none     | Add optional metrics.safety_factors through a contracts pull request approved by both                                                                    |
| O5  | Only crowd_is_estimate is listed as a warning                    | Agree the code list in section 8                                                                                                                         |
| O6  | The crowd model is per-bus                                       | Metro and train crowd comes from a backend rule until the ML person extends the contract                                                                 |
| O7  | Support endpoints are not in Document 2                          | Backend adds /v1/config, auth, preferences, places, voice upload, bookings list, alerts                                                                  |

## 14. Checklist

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
