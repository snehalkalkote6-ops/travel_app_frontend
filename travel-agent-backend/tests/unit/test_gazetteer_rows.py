"""Gazetteer CSV rows and the seed file: parsing, normalisation, language fallback."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from app.data.gazetteer import GazetteerHit, normalise, parse_row

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from load_gazetteer import read_csv  # noqa: E402

SEED = ROOT / "data" / "gazetteer_pune_seed.csv"


def test_parse_row_cleans_names_and_splits_aliases() -> None:
    row = parse_row(
        {"city": "Pune", "name_en": "  Swargate ", "name_hi": "स्वारगेट", "name_mr": "",
         "aliases": "Swargate ST stand| Swargate depot ||Swargate ST stand", "kind": "Station",
         "lat": "18.5018", "lon": "73.8636"}
    )  # fmt: skip
    assert row == {
        "city": "pune",
        "name_en": "Swargate",
        "name_hi": "स्वारगेट",
        "name_mr": None,
        "aliases": ["Swargate ST stand", "Swargate depot"],
        "kind": "station",
        "lat": 18.5018,
        "lon": 73.8636,
    }


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"name_en": ""}, "missing name_en"),
        ({"city": "delhi"}, "delhi"),
        ({"lat": "north"}, "could not convert"),
        ({"lat": "95"}, "bad coordinates"),
    ],
)
def test_parse_row_rejects_bad_rows(change: dict[str, str], message: str) -> None:
    good = {"city": "pune", "name_en": "X", "kind": "area", "lat": "18.5", "lon": "73.8"}
    with pytest.raises(ValueError, match=message):
        parse_row({**good, **change})


def test_normalise_folds_case_spaces_and_unicode_forms() -> None:
    assert normalise("  Swargate   ST  Stand ") == "swargate st stand"
    decomposed = "क़"  # KA + NUKTA, the decomposed form of QA (U+0958)
    assert normalise(decomposed) == normalise("क़".encode().decode())  # NFC on both sides


def test_name_follows_the_language_with_english_fallback() -> None:
    hit = GazetteerHit(1, "pune", "Baner", "बानेर", None, "area", 18.5, 73.8, True, 1.0, None)
    assert hit.name("en") == "Baner"
    assert hit.name("hi") == "बानेर"
    assert hit.name("mr") == "Baner"  # no Marathi name: English


def test_seed_file_is_complete_and_marked_as_seed() -> None:
    assert SEED.read_text(encoding="utf-8").startswith("# SEED DATA")
    records, problems = read_csv(SEED)
    assert problems == []
    assert len(records) >= 40
    assert all(r["city"] == "pune" and r["name_hi"] and r["name_mr"] for r in records)
    names = {r["name_en"] for r in records}
    must_have = {
        "Hinjewadi Phase 1",
        "Hinjewadi Phase 2",
        "Hinjewadi Phase 3",
        "Swargate",
        "Pune Railway Station",
        "COEP",
        "Shaniwar Wada",
        "Pune Airport",
        "Kharadi",
    }
    assert must_have <= names, must_have - names
    swargate = next(r for r in records if r["name_en"] == "Swargate")
    assert "Swargate ST stand" in swargate["aliases"]
