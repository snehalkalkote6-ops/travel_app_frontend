# Live Browser & Integration Verification Report

**Date:** 2026-11-29  
**Mode:** `USE_MOCK=true` on Expo Web (`http://localhost:8089`, mobile viewport `390x844`) via headless Google Chrome (Playwright).  
**Screenshots:** Saved under [docs/screenshots/](screenshots/).

> Note: Interactive `mcp_chrome_devtools` could not connect because Chrome remote debugging was not active on the host (`DevToolsActivePort` missing). Live headless Chrome (`chrome.exe`) executed the full walkthrough below against the live Expo Web bundle and caught 3 real web bugs that were fixed and re-tested.

## Fixes Applied & Re-tested During Walkthrough

1. **Hidden Tab Routing in `expo-router@58` ([src/app/(tabs)/_layout.tsx](../src/app/(tabs)/_layout.tsx)):** `href: null` set `hidden: true` in `TabsClient.js`, causing `useVisibleTabsWithRedirect` to redirect `/places`, `/results`, `/route/[journeyId]`, `/nextbus`, `/whatif`, `/booking/[journeyId]`, `/ticket/[bookingId]`, `/trip/[bookingId]`, and `/feedback/[bookingId]` back to `/plan`. Replaced with `tabBarItemStyle: { display: 'none' }` + `tabBarButton: () => null`, keeping all routes directly navigable while showing only `Plan`, `Trips`, and `Profile` tabs.
2. **MapLibre GL Web Worker ([public/maplibre-gl-worker.mjs](../public/maplibre-gl-worker.mjs), [MapView.web.tsx](../src/components/MapView.web.tsx)):** Served `maplibre-gl-worker.mjs` at `/maplibre-gl-worker.mjs` and configured `maplibregl.setWorkerUrl('/maplibre-gl-worker.mjs')`, eliminating `Worker failed to load` console errors. Also updated default `MAP_STYLE_URL` fallback to `''` so free OSM street raster tiles render when `.env` does not override `MAP_STYLE_URL`.
3. **S12 vs S13 TanStack Query Cache Collision & Offline Mode ([ticket/[bookingId].tsx](../src/app/(tabs)/ticket/[bookingId].tsx), [trip/[bookingId].tsx](../src/app/(tabs)/trip/[bookingId].tsx), [trips/index.tsx](../src/app/(tabs)/trips/index.tsx)):** Changed S12's query key to `['ticket', resolvedBookingId]` (fixing `Cannot read properties of undefined (reading 'booking_id')` when S13 overwrote `['booking', id]`) and added `networkMode: 'always'` + offline cache fallback so saved tickets and trips open while offline.
4. **S15 Nested `<button>` Hydration Warning ([trips/index.tsx](../src/app/(tabs)/trips/index.tsx)):** Replaced outer `<Pressable>` card wrapper with `<View>` so nested action buttons (`Ticket`, `Live trip`, `Rate this ride`) never sit inside another `<button>`.

## Verification Table (Every Screen & State)

| Screen / Flow | Status | Screenshot | Reason / Observed Result |
|---|---|---|---|
| **S01** Onboarding (`/onboarding`) | **PASS** | [s01-onboarding.png](screenshots/s01-onboarding.png) | Rendered 3 cards; `Next` stepped cleanly to `/language`. |
| **S02** Language (`/language`) | **PASS** | [s02-language.png](screenshots/s02-language.png) | English, हिन्दी, मराठी buttons rendered cleanly; selection advanced to `/login`. |
| **S03** Login (`/login`) | **PASS** | [s03-login.png](screenshots/s03-login.png) | `"Demo login"` badge visible; phone `9876543210` + OTP `123456` verified and routed to `/setup`. |
| **S04** Setup (`/setup`) | **PASS** | [s04-setup.png](screenshots/s04-setup.png) | 6 sliders totalled `100%`; `Cheapest` preset + `Save` navigated to `/plan`. |
| **S06** Place Picker (`/places`) | **PASS** | [s06-places.png](screenshots/s06-places.png) | Search, `Use my location`, `Pick on map` with live `maplibre-gl` OSM map of Pune + Mumbai/Nashik buttons rendered without error. |
| **S05** Plan Form (`/plan`) | **PASS** | [s05-plan-form.png](screenshots/s05-plan-form.png) | Entered `09:00`, budget `100`, max walk `800`; `Find routes` opened `/results` with first card in `131 ms`. |
| **S07** Results (English) | **PASS** | [s07-results.png](screenshots/s07-results.png) | Summary chips, yellow estimate banner, explanation card, 3 ranked cards, `Estimate` tags (`14` visible), Next-bus strip rendered. |
| **S07** Results (Hindi) | **PASS** | [s07-hindi.png](screenshots/s07-hindi.png) | Devanagari text rendered (`overflow=false`, `tofu=false`). |
| **S07** Results (Marathi) | **PASS** | [s07-marathi.png](screenshots/s07-marathi.png) | Devanagari text + localized `~Rs ४५`, `अंदाज` tags rendered (`overflow=false`, `tofu=false`). |
| **S09** Next-bus Advisor | **PASS** | [s09-nextbus.png](screenshots/s09-nextbus.png) | Opened bottom sheet with decision banner, buses list, and action buttons. |
| **S10** What-if Simulator | **PASS** | [s10-whatif.png](screenshots/s10-whatif.png) | Tabs, comparison card, and `Latest safe departure` rendered cleanly. |
| **S08** Route Detail & Map | **PASS** | [s08-route-detail.png](screenshots/s08-route-detail.png) | Re-tested after setting default `MAP_STYLE_URL=""` and expanded attribution: `maplibre-gl` renders OpenStreetMap Pune streets, `"© OpenStreetMap contributors"` attribution, stop marker, `LegTimeline`, Metrics, and `Last-mile` card with zero errors. |
| **S08** Model Transparency Sheet | **PASS** | [s08-model-transparency.png](screenshots/s08-model-transparency.png) | Opened modal showing plain-word `Learned model` / `Rule-based estimate` descriptions. |
| **S11** Booking Review | **PASS** | [s11-booking.png](screenshots/s11-booking.png) | Permanent red `"Demo only: no real payment"` banner + passenger stepper (`1` to `4`) + booking confirmed. |
| **S12** Demo QR Ticket | **PASS** | [s12-ticket.png](screenshots/s12-ticket.png) | QR code, booking ID, valid window, cost, and permanent diagonal `DEMO TICKET` watermark rendered. |
| **S13** Active Trip & Alerts | **PASS** | [s13-active-trip.png](screenshots/s13-active-trip.png) | `LegTimeline`, delay alert card, and `Find another route` (`rebook`) button rendered cleanly. |
| **S15** Trip History (`/trips`) | **PASS** | [s15-trips.png](screenshots/s15-trips.png) | Upcoming & Past groups rendered; `0` nested-`<button>` console errors. |
| **S14** Crowd Feedback | **PASS** | [s14-feedback.png](screenshots/s14-feedback.png) | Two taps (`Seats available` -> `Yes`) submitted `POST /v1/feedback` and reached Thank You screen. |
| **S16** Profile (Light & Dark/Marathi) | **PASS** | [s16-profile.png](screenshots/s16-profile.png), [s16-profile-dark-mr.png](screenshots/s16-profile-dark-mr.png) | Preferences, About disclaimer, Dark theme + Marathi layout rendered (`overflow=false`). |
| **S05** `clarify` fixture | **PASS** | [s05-clarify.png](screenshots/s05-clarify.png) | `ClarifyBubble` displayed clarification question. |
| **S05** `error` fixture | **PASS** | [s05-error.png](screenshots/s05-error.png) | Error state displayed `Retry` and `Use sliders instead`. |
| **S07** `no_route` fixture | **PASS** | [s07-no-route.png](screenshots/s07-no-route.png) | Closest route options displayed with `Raise budget` and `Edit weights`. |
| **S07** `unknown_codes` fixture | **PASS** | [s07-unknown-codes.png](screenshots/s07-unknown-codes.png) | Generic warning banner shown; unknown warning/reason codes hidden from UI. |
| **S05 / S07 / S12** Offline mode | **PASS** | [s05-offline.png](screenshots/s05-offline.png), [s12-ticket-offline.png](screenshots/s12-ticket-offline.png) | Send disabled (`aria-disabled="true"`), cached results accessible, and cached QR ticket opened while Playwright `setOffline(true)` was active. |
| Voice mic hardware record/playback | **NOT TESTED** | — | Browser headless environment lacks live mobile microphone/speaker flow; covered by mocked `expo-av` tests in `Phase5States.test.tsx`. |
| Maestro E2E (`e2e/*.yaml`) on device | **NOT TESTED** | — | `maestro` CLI is not installed on this Windows host (`flow-a-start.yaml` and `section4-full-example.yaml` YAML syntax validated). |
| Real backend (`USE_MOCK=false`) & physical phone | **NOT TESTED** | — | Real FastAPI backend and physical low-end Android/iOS handset tests remain pending backend deployment and device access. |
