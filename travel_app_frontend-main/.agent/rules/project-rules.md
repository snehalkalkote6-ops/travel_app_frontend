# Project Rules

`docs/FRONTEND_GUIDE.md` is the single source of truth for this frontend-only app.

1. **Read the guide before every task.** Re-read the relevant section(s) of `docs/FRONTEND_GUIDE.md` before starting any implementation or modification task.
2. **Display only.** Never rank, filter, or calculate fares or scores in the app. The only allowed calculation is normalising the six slider weights (`time`, `cost`, `safety`, `crowd`, `walk`, `on_time`) so they sum to `1` before sending.
3. **Label every estimate.** Every estimate (crowd, seat chance, safety, auto fare, on-time chance) must display a visible Estimate tag following Sections 6 and 8 (including `~` on estimated costs when `cost_is_estimate` is true, always showing an Estimate tag on safety, showing `Schedule based` when `estimate_from_schedule` or `live_bus_missing` applies, and showing the yellow banner + Estimate tag for `crowd_is_estimate`, `delay_is_estimate`, `safety_is_estimate`, `fare_is_estimate`, and `traffic_unavailable`).
4. **Exact contract field names and safe fallbacks.** Use field names exactly as defined in the backend contracts (`contracts/agents/*.json`). Ignore unknown fields. Unknown warning codes must show a generic banner and write the code only to the debug log. Unknown reason codes follow Section 6 (`reasons` chips vs `removed[].reason` fallback).
5. **Strict unit and format consistency.** Use ISO 8601 timestamps with `+05:30`, rupees in `*_inr`, durations in `*_min`, distances in metres or km, crowd values `Low` / `Medium` / `High`, safety `0` to `1` (`1` is safest), probabilities `0` to `1`, city-prefixed IDs `PUN:`, `MUM:`, `NSK:`, and language codes `en`, `hi`, `mr`.
6. **No hard-coded user-facing strings.** Every UI string must live in `src/i18n/en.json`, `src/i18n/hi.json`, and `src/i18n/mr.json`. Keep place names and backend-returned `explanation_text` as returned.
7. **Immutable demo markers.** The diagonal **Demo ticket** watermark (S12) and the red **"Demo only: no real payment"** label (S11) must always be visible and never be hideable or configurable off.
8. **Update progress after every task.** After finishing any task, update `PROGRESS.md` and add a short note under the `## Decisions` heading if you made a choice.

