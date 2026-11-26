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

