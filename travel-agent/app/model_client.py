"""Unified ML model client with per-model stub switching, alignment, and fallback.

Implements Document 2 Section 6:
- Single ModelClient wraps all 7 models: crowd, delay, eta, safety, lastmile, fare, rank.
- Per-model USE_STUB_<MODEL> env flags allow switching one model at a time.
- Validates every external response against Pydantic output schemas.
- When inputs carry item_id/journey_id correlation keys, handles out-of-order,
  missing, duplicate, unexpected, or invalid individual responses without
  corrupting or discarding other journeys.
- Falls back to rule-based stubs on timeout (300 ms default), HTTP error, or
  invalid output, recording explicit warnings.
"""

from __future__ import annotations

import logging
import os
from typing import Any

import httpx
from dotenv import load_dotenv
from pydantic import BaseModel, ValidationError

from app.schemas import (
    CrowdModelOutputItem,
    DelayModelOutputItem,
    EtaModelOutputItem,
    FareModelOutputItem,
    LastMileModelOutputItem,
    RankModelOutputItem,
    SafetyModelOutputItem,
)
from app.stubs import STUBS

load_dotenv()
logger = logging.getLogger("travel_agent.model_client")

MODEL_NAMES = ("crowd", "delay", "eta", "safety", "lastmile", "fare", "rank")

OUTPUT_SCHEMAS: dict[str, type[BaseModel]] = {
    "crowd": CrowdModelOutputItem,
    "delay": DelayModelOutputItem,
    "eta": EtaModelOutputItem,
    "safety": SafetyModelOutputItem,
    "lastmile": LastMileModelOutputItem,
    "fare": FareModelOutputItem,
    "rank": RankModelOutputItem,
}


def _env_bool(name: str, default: bool = True) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _add_unique(warnings: list[str], msg: str) -> None:
    if msg not in warnings:
        warnings.append(msg)


class ModelClient:
    """Calls either local deterministic stubs or remote ML endpoints per model."""

    def __init__(
        self,
        base_url: str | None = None,
        timeout_ms: int | None = None,
        use_stub_overrides: dict[str, bool] | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.base_url = (base_url or os.getenv("MODEL_BASE_URL", "http://localhost:9000")).rstrip("/")
        self.timeout_ms = timeout_ms if timeout_ms is not None else int(os.getenv("MODEL_TIMEOUT_MS", "300"))
        self.use_stub: dict[str, bool] = {
            name: _env_bool(f"USE_STUB_{name.upper()}", default=True)
            for name in MODEL_NAMES
        }
        if use_stub_overrides:
            for key, val in use_stub_overrides.items():
                if key in self.use_stub:
                    self.use_stub[key] = val
        self._http_client = http_client

    def predict(self, model: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Run a batch prediction and return validated dictionaries."""
        outputs, _ = self.predict_with_warnings(model, items)
        return outputs

    def predict_with_warnings(
        self, model: str, items: list[dict[str, Any]]
    ) -> tuple[list[dict[str, Any]], list[str]]:
        """Run a batch prediction and also return any fallback warning strings."""
        if model not in STUBS:
            raise ValueError(f"Unknown model '{model}'. Expected one of {MODEL_NAMES}")

        if not items:
            return [], []

        if self.use_stub.get(model, True):
            return STUBS[model](items), []

        warnings: list[str] = []
        try:
            raw_outputs = self._call_remote(model, items)
        except Exception as exc:  # noqa: BLE001 — intentional fallback per Document 2 Section 6/8
            logger.warning("Model '%s' failed (%s); falling back to stub", model, exc)
            _add_unique(warnings, f"{model}_endpoint_fallback_stub")
            return STUBS[model](items), warnings

        schema_cls = OUTPUT_SCHEMAS[model]
        correlated = all(item.get("item_id") is not None for item in items)

        if not correlated:
            try:
                if len(raw_outputs) != len(items):
                    raise ValueError(
                        f"Model '{model}' returned {len(raw_outputs)} items for {len(items)} inputs"
                    )
                validated = [schema_cls.model_validate(obj).model_dump(mode="json") for obj in raw_outputs]
                return validated, warnings
            except Exception as exc:  # noqa: BLE001
                logger.warning("Model '%s' output invalid (%s); falling back to stub", model, exc)
                _add_unique(warnings, f"{model}_endpoint_fallback_stub")
                return STUBS[model](items), warnings

        # Correlated batch: align by item_id (or unique journey_id), validate each item independently
        expected_by_id: dict[str, dict[str, Any]] = {str(item["item_id"]): item for item in items}
        unique_jid_to_item_id: dict[str, str] = {}
        jid_counts: dict[str, int] = {}
        for item in items:
            jid = item.get("journey_id")
            if jid is not None:
                jid_counts[str(jid)] = jid_counts.get(str(jid), 0) + 1
                unique_jid_to_item_id[str(jid)] = str(item["item_id"])

        aligned: dict[str, dict[str, Any]] = {}
        for raw_obj in raw_outputs:
            try:
                validated_obj = schema_cls.model_validate(raw_obj).model_dump(mode="json")
            except ValidationError as exc:
                logger.warning("Invalid '%s' item skipped (%s)", model, exc)
                _add_unique(warnings, f"{model}_invalid_output_fallback_stub")
                continue

            out_id = validated_obj.get("item_id")
            out_jid = validated_obj.get("journey_id")

            if out_id is None:
                if out_jid is not None and jid_counts.get(str(out_jid), 0) == 1:
                    out_id = unique_jid_to_item_id[str(out_jid)]
                    validated_obj["item_id"] = out_id
                else:
                    _add_unique(warnings, f"{model}_missing_correlation_id_ignored")
                    continue

            out_id_str = str(out_id)
            if out_id_str not in expected_by_id:
                _add_unique(warnings, f"{model}_unexpected_id_ignored")
                continue

            if out_id_str in aligned:
                _add_unique(warnings, f"{model}_duplicate_response_ignored")
                continue

            expected_jid = expected_by_id[out_id_str].get("journey_id")
            if expected_jid is not None and out_jid is not None and str(out_jid) != str(expected_jid):
                _add_unique(warnings, f"{model}_mismatched_journey_id_fallback_stub")
                continue

            aligned[out_id_str] = validated_obj

        # Fill any missing or rejected items independently with deterministic stubs
        ordered_results: list[dict[str, Any]] = []
        for inp in items:
            iid = str(inp["item_id"])
            if iid in aligned:
                ordered_results.append(aligned[iid])
            else:
                _add_unique(warnings, f"{model}_missing_prediction_fallback_stub")
                ordered_results.append(STUBS[model]([inp])[0])

        return ordered_results, warnings

    def _call_remote(self, model: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        url = f"{self.base_url}/predict/{model}"
        timeout_sec = max(0.05, self.timeout_ms / 1000.0)
        payload = {"items": items}

        if self._http_client is not None:
            response = self._http_client.post(url, json=payload, timeout=timeout_sec)
        else:
            with httpx.Client(timeout=timeout_sec) as client:
                response = client.post(url, json=payload)

        response.raise_for_status()
        data = response.json()
        if isinstance(data, dict) and "items" in data and isinstance(data["items"], list):
            return data["items"]
        if isinstance(data, list):
            return data
        raise ValueError(f"Unexpected response structure from {url}")
