# End-to-End (Maestro) & Flow Verification Notes

## Flow A: Start (`S01` -> `S02` -> `S03` -> `S04` -> `(tabs)/plan`)

Flow definition: [flow-a-start.yaml](flow-a-start.yaml)

### Preconditions

- Run with `USE_MOCK=true` (default in `.env.example`) so `GET /v1/config`, `POST /v1/auth/otp/request`, `POST /v1/auth/otp/verify`, and `PUT /v1/me/preferences` return fixtures from `mocks/fixtures/`.
- Replace `appId` in `flow-a-start.yaml` with your Expo / EAS bundle identifier when running in a standalone/dev build, or run via Expo Go deep-link.

### What Flow A Verifies

1. **S01 (`/onboarding`)**: `GET /v1/config` runs once; 3 onboarding cards step through via `Next` (or `Skip` jumps straight to `/language`).
2. **S02 (`/language`)**: Selecting `English`, `हिन्दी`, or `मराठी` switches `i18next` live (with `NotoSansDevanagari` font) and stores the language locally for future `language_hint` payloads.
3. **S03 (`/login`)**: Shows `"Demo login"` badge, validates 10-digit phone and 6-digit OTP, stores `access_token` + `refresh_token` in `SecureStore` (or `storage` on web), and never sends `user_id`.
4. **S04 (`/setup`)**:
   - Six sliders (`time`, `cost`, `safety`, `crowd`, `walk`, `on_time`) always sum to `100%` via `src/utils/weights.ts`.
   - Four presets (`Cheapest`, `Fastest`, `Most comfortable`, `Safest`) update sliders immediately.
   - Max walk defaults to `800 m`, Night mode supports `Auto`/`On`/`Off`, and `PermissionDialogs` prompts before requesting Location, Microphone, and Notification permissions.
   - Saving calls `PUT /v1/me/preferences`, marks onboarding complete, and replaces navigation to the bottom tabs (`Plan`, `Trips`, `Profile`).
5. **One-time Auth stack**: Re-opening `/` after completing S04 redirects straight to `/plan` instead of `/onboarding`.

### Running on Web / Phone Today

- Web: `npx expo start --web`
- Phone: `npx expo start` and scan the QR code in Expo Go
- Automated Maestro run (once an Android emulator or iOS simulator build is attached):
  ```bash
  maestro test e2e/flow-a-start.yaml
  ```

