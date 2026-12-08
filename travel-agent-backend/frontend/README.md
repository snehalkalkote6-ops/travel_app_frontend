# Frontend

The mobile app / PWA lives in its own repository and has its own README. It talks to this backend only through /v1/.

Example JSON for every endpoint (for a mock server) and notes on what changed:
[tests/fixtures/README.md](../tests/fixtures/README.md); the JSON Schemas are in
[contracts/agents/](../contracts/agents/) (version 1.5.0 added `POST /v1/alerts/{id}/read`,
`PUT /v1/me/device-token` and `DELETE /v1/me`).
