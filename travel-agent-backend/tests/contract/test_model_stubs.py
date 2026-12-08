"""Every stub, on the Document 1 sample inputs, produces output that passes contracts/models.
Also checks the sample inputs themselves against the input schemas and the model_version names."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from app.clients.model_client import CONTRACTS_DIR, load_schema, validate_payload
from app.core.config import MODEL_NAMES
from app.stubs import MODEL_VERSIONS, STUBS

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "models"

EXPECTED_VERSIONS = {
    "crowd": "crowd-v0.1.0-rules",
    "delay": "delay-v0.1.0-buffer",
    "eta": "eta-v0.1.0-passthrough",
    "safety": "safety-v0.1.0-osm-weights",
    "lastmile": "lastmile-v0.1.0-rules",
    "fare": "fare-v1-rto",
    "rank": "rank-v0.1.0-passthrough",
}


def sample(model: str) -> dict[str, Any]:
    text = (FIXTURES / f"{model}.input.json").read_text(encoding="utf-8")
    data: dict[str, Any] = json.loads(text)
    return data


def test_every_model_has_both_contract_files_and_a_stub() -> None:
    for model in MODEL_NAMES:
        assert (CONTRACTS_DIR / f"{model}.input.json").exists(), model
        assert (CONTRACTS_DIR / f"{model}.output.json").exists(), model
        assert model in STUBS, model
    assert set(STUBS) == set(MODEL_NAMES)


@pytest.mark.parametrize("model", MODEL_NAMES)
@pytest.mark.parametrize("kind", ["input", "output"])
def test_contract_is_valid_json_schema(model: str, kind: str) -> None:
    schema = load_schema(model, kind)
    Draft202012Validator.check_schema(schema)
    assert schema["required"] == ["items"]
    assert schema["properties"]["items"]["type"] == "array"


@pytest.mark.parametrize("model", MODEL_NAMES)
def test_sample_input_matches_input_contract(model: str) -> None:
    validate_payload(model, "input", sample(model))


@pytest.mark.parametrize("model", MODEL_NAMES)
def test_stub_output_matches_output_contract(model: str) -> None:
    items = sample(model)["items"]
    out = STUBS[model](items)
    assert len(out) == len(items)
    validate_payload(model, "output", {"items": out})
    assert all(o["model_version"] == EXPECTED_VERSIONS[model] for o in out)


@pytest.mark.parametrize("model", MODEL_NAMES)
def test_model_version_names(model: str) -> None:
    assert MODEL_VERSIONS[model] == EXPECTED_VERSIONS[model]


@pytest.mark.parametrize("model", MODEL_NAMES)
def test_stub_is_deterministic_and_does_not_mutate_input(model: str) -> None:
    items = sample(model)["items"]
    snapshot = json.dumps(items, sort_keys=True)
    assert STUBS[model](items) == STUBS[model](items)
    assert json.dumps(items, sort_keys=True) == snapshot


def test_rank_stub_keeps_order() -> None:
    item = sample("rank")["items"][0]
    out = STUBS["rank"]([item])[0]
    assert [r["journey_id"] for r in out["ranked"]] == [j["journey_id"] for j in item["journeys"]]
    scores = [r["personal_score"] for r in out["ranked"]]
    assert scores == sorted(scores, reverse=True)


def test_output_contract_rejects_missing_model_version() -> None:
    out = STUBS["crowd"](sample("crowd")["items"])
    del out[0]["model_version"]
    with pytest.raises(ValueError, match="model_version"):
        validate_payload("crowd", "output", {"items": out})
