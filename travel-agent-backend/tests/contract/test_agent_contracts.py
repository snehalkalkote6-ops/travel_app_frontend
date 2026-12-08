"""Contract tests: the exported JSON schemas in contracts/agents/ are current, and the Document 2
fixtures validate against them with a plain JSON Schema validator (what the ML person will use)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from app.schemas import CONTRACT_MODELS

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from export_schemas import OUT_DIR, render  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"


@pytest.mark.parametrize("name", sorted(CONTRACT_MODELS))
def test_exported_schema_is_current(name: str) -> None:
    path = OUT_DIR / f"{name}.json"
    assert path.exists(), f"missing {path}; run python scripts/export_schemas.py"
    assert path.read_text(encoding="utf-8") == render(name), (
        f"{path.name} is stale; run python scripts/export_schemas.py"
    )


@pytest.mark.parametrize("name", sorted(CONTRACT_MODELS))
def test_schema_is_valid_draft_2020_12(name: str) -> None:
    schema = json.loads((OUT_DIR / f"{name}.json").read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)


@pytest.mark.parametrize("name", sorted(CONTRACT_MODELS))
def test_fixture_validates_against_exported_schema(name: str) -> None:
    schema = json.loads((OUT_DIR / f"{name}.json").read_text(encoding="utf-8"))
    fixture = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    errors = sorted(Draft202012Validator(schema).iter_errors(fixture), key=lambda e: list(e.path))
    assert not errors, "\n".join(f"{list(e.path)}: {e.message}" for e in errors)


@pytest.mark.parametrize("name", sorted(CONTRACT_MODELS))
def test_pydantic_dump_validates_against_exported_schema(name: str) -> None:
    """What the backend serialises must also pass the schema the ML person validates with."""
    schema = json.loads((OUT_DIR / f"{name}.json").read_text(encoding="utf-8"))
    fixture = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    dumped = CONTRACT_MODELS[name].model_validate(fixture).model_dump(mode="json", by_alias=True)
    Draft202012Validator(schema).validate(dumped)
