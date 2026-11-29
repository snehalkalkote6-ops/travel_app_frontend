# End-to-End (Maestro) & Flow Verification Notes

## Flows

1. **Flow A: Start (`S01` -> `S02` -> `S03` -> `S04` -> `(tabs)/plan`)** — [flow-a-start.yaml](flow-a-start.yaml)
2. **Section 4 Full Rs 100 Example (`S01` -> `S05` -> `S07` -> `S09`/`S10` -> `S08` -> `S11` -> `S12` -> `S13` -> `S15` -> `S14`)** — [section4-full-example.yaml](section4-full-example.yaml)

## Preconditions

- Start with `USE_MOCK=true` (default in `.env.example`) so every endpoint serves fixtures from `mocks/fixtures/`.
- For real-backend verification with stub models: set `USE_MOCK=false` and `API_BASE_URL` in `.env`, rebuild/restart the dev client, then run `section4-full-example.yaml`.
- Replace `appId: com.travelapp.frontend` in the YAML files if your EAS / standalone build uses another Android/iOS package identifier.

## Running Commands

- Web: `npx expo start --web`
- Phone (Expo Go): `npx expo start` and scan the QR code
- Maestro (on an attached Android emulator or iOS simulator build):
  ```bash
  maestro test e2e/flow-a-start.yaml
  maestro test e2e/section4-full-example.yaml
  ```
