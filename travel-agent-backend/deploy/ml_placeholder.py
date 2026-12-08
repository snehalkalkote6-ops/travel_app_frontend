"""Placeholder ML server for `docker compose --profile ml up` (port 9000).

It answers POST /predict/<model> with the backend's rule-based stubs, in exactly the wire format
of Document 1 / contracts/models: {"items": [...]} in, {"items": [...]} out, one output per
input, each with model_version. So the whole HTTP path (MODEL_BASE_URL, timeouts, contract
validation, the Redis cache) can be tried before any model is trained.

The ML person replaces this service with the real one (same port, same routes). Until then, set
USE_STUB_<MODEL>=false in .env to send that model's calls here instead of the in-process stub.

    python -m uvicorn deploy.ml_placeholder:app --port 9000     (also runs without Docker)
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from app.stubs import MODEL_VERSIONS, STUBS

app = FastAPI(
    title="ML serving placeholder",
    description="Rule-based stubs behind the real /predict/<model> contract. Not a trained model.",
)


class Batch(BaseModel):
    items: list[dict[str, Any]]


@app.get("/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "placeholder": True, "models": MODEL_VERSIONS}


@app.post("/predict/{model}")
def predict(model: str, batch: Batch) -> dict[str, list[dict[str, Any]]]:
    stub = STUBS.get(model)
    if stub is None:
        known = ", ".join(sorted(STUBS))
        raise HTTPException(status_code=404, detail=f"unknown model {model!r}; known: {known}")
    try:
        return {"items": stub(batch.items)}
    except (KeyError, TypeError, ValueError) as exc:  # an item that does not follow the contract
        raise HTTPException(
            status_code=422, detail=f"{model}: item does not match contracts/models: {exc!r}"
        ) from exc
