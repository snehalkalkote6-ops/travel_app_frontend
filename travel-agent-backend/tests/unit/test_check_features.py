"""scripts/check_features.py (open item M2): which features the backend can and cannot build."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import check_features as cf  # noqa: E402

CONTRACTS = ROOT / "contracts" / "models"
CROWD_FEATURES = [
    "prev_bus_gap_min",  # sent
    "weather.rain_mm",  # sent (nested)
    "rain_mm",  # sent (leaf name of weather.rain_mm)
    "hour",  # derived from departure_time
    "Day of Week",  # derived (any spelling)
    "bus_type_standard",  # derived: one-hot of bus_type
    "stop_position",  # derived: stop_sequence / stops_total
    "stop_popularity",  # ML side, by stop_id
    "stop_type",  # backend has it (stops.stop_type), the contract does not carry it
    "recent_delay_min",  # backend cannot build it
    "mystery_signal",  # unknown
]


def make_bundle(root: Path, model: str, features: object, *, version: str = "v0.2.0",
                schemas: bool = True) -> Path:  # fmt: skip
    folder = root / model / version
    folder.mkdir(parents=True)
    (folder / "feature_list.json").write_text(json.dumps(features), encoding="utf-8")
    if schemas:
        shutil.copy(CONTRACTS / f"{model}.input.json", folder / "input_schema.json")
        shutil.copy(CONTRACTS / f"{model}.output.json", folder / "output_schema.json")
    return folder


def groups(report: cf.FeatureReport) -> dict[str, list[str]]:
    return {g: [f.name for f in report.group(g)] for g in cf.GROUPS}


def test_every_crowd_feature_lands_in_the_right_group(tmp_path: Path) -> None:
    folder = make_bundle(tmp_path, "crowd", CROWD_FEATURES)
    report = cf.check("crowd", folder / "feature_list.json", folder)
    assert groups(report) == {
        "sent": ["prev_bus_gap_min", "weather.rain_mm", "rain_mm"],
        "derived": ["hour", "Day of Week", "bus_type_standard", "stop_position"],
        "ml_side": ["stop_popularity"],
        "contract_change": ["stop_type"],
        "missing": ["recent_delay_min", "mystery_signal"],
    }
    how = {f.name: f.how for f in report.features}
    assert how["weather.rain_mm"] == "input field weather.rain_mm"
    assert how["hour"] == "from departure_time"
    assert how["bus_type_standard"] == "one-hot of bus_type"
    assert "stops.stop_type" in how["stop_type"]
    assert "live-feed history" in how["recent_delay_min"]
    assert "unknown to the backend" in how["mystery_signal"]
    assert not report.ok

    text = cf.render(report)
    assert "Backend CANNOT build these (2):" in text
    assert "Backend HAS the data, but the contract does not carry it" in text
    assert "NOT OK" in text


def test_a_fully_buildable_list_is_ok(tmp_path: Path) -> None:
    features = ["prev_bus_gap_min", "next_bus_gap_min", "hour", "is_weekend", "is_holiday",
                "event_flag_festival", "temp", "stop_frac"]  # fmt: skip
    folder = make_bundle(tmp_path, "crowd", features)
    report = cf.check("crowd", folder / "feature_list.json", folder)
    assert report.ok, cf.render(report)
    assert groups(report)["missing"] == [] and groups(report)["contract_change"] == []
    assert report.schema_notes == [
        "input_schema.json: same as contracts/models/crowd.input.json",
        "output_schema.json: same as contracts/models/crowd.output.json",
    ]
    assert "OK: the backend can supply every feature." in cf.render(report)


def test_a_field_sent_to_one_model_is_a_contract_change_for_another() -> None:
    assert cf.classify("crowd", "bus_type").group == "sent"
    assert cf.classify("delay", "bus_type").group == "contract_change"
    assert cf.classify("lastmile", "nearest_auto_stand_m").group == "sent"
    assert cf.classify("rank", "walk_m").group == "sent"  # journeys[].walk_m
    assert cf.classify("eta", "origin.lat").group == "sent"
    assert cf.classify("eta", "api_speed_kmph").group == "derived"
    assert cf.classify("safety", "lighting").group == "ml_side"


def test_a_changed_schema_in_the_bundle_is_not_ok(tmp_path: Path) -> None:
    folder = make_bundle(tmp_path, "delay", ["slack_min", "hour"])
    schema = json.loads((folder / "input_schema.json").read_text(encoding="utf-8"))
    schema["properties"]["items"]["items"]["properties"]["route_type"] = {"type": "string"}
    schema["version"] = "1.1.0"
    (folder / "input_schema.json").write_text(json.dumps(schema), encoding="utf-8")
    report = cf.check("delay", folder / "feature_list.json", folder)
    assert all(f.group in cf.OK_GROUPS for f in report.features)
    assert not report.ok
    assert report.schema_notes[0].startswith("DIFFERENT input_schema.json: version 1.1.0")


def test_missing_schema_files_are_noted(tmp_path: Path) -> None:
    folder = make_bundle(tmp_path, "eta", ["api_eta_min"], schemas=False)
    report = cf.check("eta", folder / "feature_list.json", folder)
    assert report.ok  # a note, not a failure
    assert report.schema_notes[0].startswith("input_schema.json: not in the folder")


@pytest.mark.parametrize(
    "content",
    [
        ["a", "b"],
        {"features": ["a", "b"]},
        [{"name": "a"}, {"name": "b"}],
        {"feature_names": ["a", "b"]},
    ],
)
def test_feature_list_formats(tmp_path: Path, content: object) -> None:
    path = tmp_path / "feature_list.json"
    path.write_text(json.dumps(content), encoding="utf-8")
    assert cf.read_feature_list(path) == ["a", "b"]


def test_a_bad_feature_list_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "feature_list.json"
    path.write_text(json.dumps({"model": "crowd"}), encoding="utf-8")
    with pytest.raises(ValueError, match="list of feature names"):
        cf.read_feature_list(path)


def test_the_registry_version_folder_is_found(tmp_path: Path) -> None:
    make_bundle(tmp_path, "crowd", ["hour"], version="v0.1.0")
    make_bundle(tmp_path, "crowd", ["hour"], version="v0.10.0")
    current = make_bundle(tmp_path, "crowd", ["hour"], version="v0.2.0")
    # no registry: the newest version folder (0.10 is newer than 0.2)
    assert cf.find_model_dir(tmp_path, "crowd") == tmp_path / "crowd" / "v0.10.0"
    (tmp_path / "registry.json").write_text(
        json.dumps({"crowd": {"current": "v0.2.0-lgbm", "previous": "v0.1.0-rules"}}),
        encoding="utf-8",
    )
    assert cf.find_model_dir(tmp_path, "crowd") == current
    assert cf.find_model_dir(tmp_path, "delay") is None


def test_files_directly_in_the_model_folder(tmp_path: Path) -> None:
    (tmp_path / "eta").mkdir()
    (tmp_path / "eta" / "feature_list.json").write_text('["hour"]', encoding="utf-8")
    assert cf.find_model_dir(tmp_path, "eta") == tmp_path / "eta"


def test_main_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    make_bundle(tmp_path, "crowd", ["hour", "prev_bus_gap_min"])
    assert cf.main(["crowd", "--root", str(tmp_path)]) == 0
    make_bundle(tmp_path, "delay", ["slack_min", "recent_route_delay"])
    assert cf.main(["--all", "--root", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "Model crowd" in out and "Model delay" in out and "recent_route_delay" in out
    assert cf.main(["eta", "--root", str(tmp_path)]) == 2
    assert cf.main(["--all", "--root", str(tmp_path / "nothing")]) == 2
    single = tmp_path / "fl.json"
    single.write_text('["api_eta_min", "hour"]', encoding="utf-8")
    assert cf.main(["eta", "--file", str(single)]) == 0


def test_json_saved_with_a_bom_by_windows_tools_is_read(tmp_path: Path) -> None:
    folder = make_bundle(tmp_path, "crowd", [])
    bom = "﻿"
    (folder / "feature_list.json").write_text(bom + '["hour"]', encoding="utf-8")
    registry = bom + json.dumps({"crowd": {"current": "v0.2.0-lgbm", "previous": None}})
    (tmp_path / "registry.json").write_text(registry, encoding="utf-8")
    assert cf.find_model_dir(tmp_path, "crowd") == folder
    assert cf.read_feature_list(folder / "feature_list.json") == ["hour"]
