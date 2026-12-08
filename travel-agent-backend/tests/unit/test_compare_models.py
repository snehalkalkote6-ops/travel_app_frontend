"""scripts/compare_models.py against fake ML endpoints (httpx.MockTransport; no server, no network).

The fakes: a "good" model that answers the true outcome, a slow one (latency check), one that
breaks the output contract, and one that never answers in time (timeout -> stub fallback).
"""

from __future__ import annotations

import copy
import csv
import json
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.core.config import Settings
from app.stubs import MODEL_VERSIONS, STUBS

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import compare_models as cm  # noqa: E402

URL = "http://fake-ml:9000"
SETTINGS = Settings(_env_file=None, model_timeout_ms=150)
CROWD_BASE = json.loads((ROOT / "tests/fixtures/models/crowd.input.json").read_text("utf-8"))
DELAY_BASE = json.loads((ROOT / "tests/fixtures/models/delay.input.json").read_text("utf-8"))
LEVELS = ("Low", "Medium", "High")
TAPS = ("Empty", "Seats", "Standing", "Packed")


def crowd_cases(n: int = 40) -> list[cm.Case]:
    """n crowd inputs (unique trip_id) whose true level the stub often gets wrong."""
    base = CROWD_BASE["items"][0]
    cases = []
    for k in range(n):
        item = copy.deepcopy(base)
        item["trip_id"] = f"PUN:125_T{k:03d}"
        item["departure_time"] = f"2026-11-10T{6 + k % 16:02d}:15:00+05:30"
        item["prev_bus_gap_min"] = 4 + (k * 7) % 25
        cases.append(cm.Case(item, {"crowd_level": TAPS[k % 4], "load_pct": (k * 13) % 100}))
    return cases


def delay_cases(n: int = 35) -> list[cm.Case]:
    base = DELAY_BASE["items"][0]
    cases = []
    for k in range(n):
        item = copy.deepcopy(base)
        item["trip_id"] = f"PUN:125_D{k:03d}"
        item["slack_min"] = 5 + k % 10
        cases.append(cm.Case(item, {"delay_min": (k * 3) % 17}))
    return cases


class FakeML:
    """POST /predict/<model>: the stub's answer, then `tweak` per item (the "trained" model)."""

    def __init__(
        self,
        tweak: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]] | None = None,
        delay_s: float = 0.0,
        version: str = "crowd-v0.2.0-lgbm",
    ) -> None:
        self.tweak = tweak
        self.delay_s = delay_s
        self.version = version
        self.calls = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        if self.delay_s:
            time.sleep(self.delay_s)
        model = request.url.path.rsplit("/", 1)[-1]
        items = json.loads(request.content)["items"]
        out = STUBS[model](items)
        if self.tweak is not None:
            out = [self.tweak(i, o) for i, o in zip(items, out, strict=True)]
        for o in out:
            o["model_version"] = self.version
        return httpx.Response(200, json={"items": out})

    def transport(self) -> Callable[[], httpx.BaseTransport]:
        return lambda: httpx.MockTransport(self)


def truth_by_trip(cases: list[cm.Case]) -> dict[str, dict[str, Any]]:
    return {c.input["trip_id"]: c.expected for c in cases}


# --------------------------------------------------------------------------- whole comparison


def test_a_better_real_crowd_model_wins_and_every_check_passes() -> None:
    cases = crowd_cases()
    truth = truth_by_trip(cases)

    def oracle(item: dict[str, Any], out: dict[str, Any]) -> dict[str, Any]:
        expected = truth[item["trip_id"]]
        out["crowd_level"] = cm.TAP_TO_LEVEL[expected["crowd_level"]]
        out["load_pct"] = expected["load_pct"]
        return out

    fake = FakeML(oracle)
    report = cm.compare("crowd", cases, URL, settings=SETTINGS, runs=5, transport=fake.transport())

    assert report.ok, cm.render(report)
    assert (report.cases, report.compared, report.real_failed) == (40, 40, 0)
    assert report.stub_version == MODEL_VERSIONS["crowd"]
    assert report.real_version == "crowd-v0.2.0-lgbm"
    assert report.metrics["accuracy"]["real"] == 1.0
    assert report.metrics["macro_f1"]["real"] == 1.0
    assert report.metrics["load_pct_mae"]["real"] == 0.0
    assert report.metrics["accuracy"]["stub"] is not None
    assert report.metrics["accuracy"]["stub"] < 1.0
    assert sum(map(sum, report.confusion["real"])) == 40
    assert report.latency_ms["batch"] == 30 and report.latency_ms["runs"] == 5
    names = [c.name for c in report.checks]
    assert names == [
        "real answers follow the contract",
        "latency of a batch of 30",
        "backend accepts the real answer",
        "timeout falls back to the stub",
    ]

    text = cm.render(report)
    assert "accuracy" in text and "real better" in text and "All checks passed." in text
    assert "confusion matrix (real)" in text


def test_delay_metrics_cover_mae_pinball_and_calibration() -> None:
    cases = delay_cases()
    truth = truth_by_trip(cases)

    def exact(item: dict[str, Any], out: dict[str, Any]) -> dict[str, Any]:
        d = truth[item["trip_id"]]["delay_min"]
        out.update(delay_p50_min=d, delay_p90_min=d,
                   p_on_time=1.0 if d <= item["slack_min"] else 0.0)  # fmt: skip
        return out

    fake = FakeML(exact, version="delay-v0.2.0-lgbm")
    report = cm.compare("delay", cases, URL, settings=SETTINGS, runs=3, transport=fake.transport())
    assert report.ok, cm.render(report)
    m = report.metrics
    assert set(m) == {"mae_p50", "pinball_p50", "pinball_p90", "p_on_time_brier", "p_on_time_ece"}
    assert m["mae_p50"]["real"] == 0.0 and m["p_on_time_brier"]["real"] == 0.0
    assert m["mae_p50"]["stub"] is not None and m["mae_p50"]["stub"] > 0
    assert cm.verdict("mae_p50", m["mae_p50"]["stub"], m["mae_p50"]["real"]) == "real better"


def test_a_slow_endpoint_fails_the_latency_check() -> None:
    fake = FakeML(delay_s=0.21)
    cases = crowd_cases(30)
    report = cm.compare("crowd", cases, URL, settings=SETTINGS, runs=2, transport=fake.transport())
    latency = next(c for c in report.checks if c.name.startswith("latency"))
    assert not latency.ok and report.latency_ms["p90_ms"] > 200
    assert not report.ok
    # too slow for MODEL_TIMEOUT_MS as well: the backend falls back, and says so
    accepts = next(c for c in report.checks if c.name == "backend accepts the real answer")
    assert not accepts.ok and "fell back to the stub" in accepts.detail


def test_an_off_contract_endpoint_is_reported_and_the_backend_falls_back() -> None:
    def broken(item: dict[str, Any], out: dict[str, Any]) -> dict[str, Any]:
        out["crowd_level"] = "Very High"  # not Low / Medium / High
        return out

    fake = FakeML(broken)
    report = cm.compare("crowd", crowd_cases(31), URL, settings=SETTINGS, runs=1,
                        transport=fake.transport())  # fmt: skip
    assert report.compared == 0 and report.real_failed == 31
    assert report.metrics == {}
    checks = {c.name: c for c in report.checks}
    assert not checks["real answers follow the contract"].ok
    assert "contract violated" in checks["real answers follow the contract"].detail
    assert not checks["backend accepts the real answer"].ok
    assert checks["timeout falls back to the stub"].ok
    assert "Some checks FAILED" in cm.render(report)


def test_timeout_check_uses_the_real_time_limit_and_gets_the_stub() -> None:
    fake = FakeML()
    checks = cm.check_fallback("delay", URL, [c.input for c in delay_cases(5)], SETTINGS,
                               fake.transport())  # fmt: skip
    accepts, timeout = checks
    assert accepts.ok and "real answer" in accepts.detail
    assert timeout.ok, timeout.detail
    assert "MODEL_TIMEOUT_MS=150" in timeout.detail
    assert f"model_version={MODEL_VERSIONS['delay']}" in timeout.detail
    assert "warning=delay_is_estimate" in timeout.detail


def test_an_unreachable_endpoint_fails_but_does_not_crash() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    report = cm.compare("crowd", crowd_cases(3), URL, settings=SETTINGS, runs=1,
                        transport=lambda: httpx.MockTransport(refuse))  # fmt: skip
    assert report.real_failed == 3 and not report.ok
    assert any("latency run" in e for e in report.errors)
    assert next(c for c in report.checks if c.name == "timeout falls back to the stub").ok


# --------------------------------------------------------------------------- test case files


def test_json_cases_in_both_shapes(tmp_path: Path) -> None:
    item = CROWD_BASE["items"][0]
    path = tmp_path / "cases.json"
    path.write_text(json.dumps({"cases": [
        {"input": item, "expected": {"crowd_level": "High"}},
        {**item, "expected": {"crowd_level": "Packed", "load_pct": 95}},
    ]}), encoding="utf-8")  # fmt: skip
    cases = cm.load_cases(path, "crowd")
    assert [c.input for c in cases] == [item, item]
    assert cases[1].expected == {"crowd_level": "Packed", "load_pct": 95}


def test_jsonl_cases(tmp_path: Path) -> None:
    item = DELAY_BASE["items"][0]
    path = tmp_path / "cases.jsonl"
    path.write_text("\n".join(json.dumps({"input": item, "expected": {"delay_min": d}})
                              for d in (1, 9)) + "\n", encoding="utf-8")  # fmt: skip
    assert [c.expected["delay_min"] for c in cm.load_cases(path, "delay")] == [1, 9]


def test_csv_cases_are_converted_with_the_contract_types(tmp_path: Path) -> None:
    path = tmp_path / "cases.csv"
    path.write_text(
        "city,route_id,trip_id,stop_id,stop_sequence,stops_total,departure_time,"
        "prev_bus_gap_min,next_bus_gap_min,live_delay_min,bus_type,weather.rain_mm,"
        "weather.temp_c,is_holiday,event_flag,expected.crowd_level,expected.load_pct\n"
        "pune,PUN:125,PUN:125_0845_01,PUN:S_2231,12,30,2026-11-10T08:45:00+05:30,"
        "18,4,3,standard,2.5,27,false,none,Packed,92\n"
        "pune,PUN:125,PUN:125_1330_02,PUN:S_2231,12,30,2026-11-10T13:30:00+05:30,"
        "8,10,0,standard,,,true,,Low,\n",
        encoding="utf-8",
    )
    first, second = cm.load_cases(path, "crowd")
    assert first.input["stop_sequence"] == 12 and isinstance(first.input["stop_sequence"], int)
    assert first.input["weather"] == {"rain_mm": 2.5, "temp_c": 27.0}
    assert first.input["is_holiday"] is False and first.input["route_id"] == "PUN:125"
    assert first.expected == {"crowd_level": "Packed", "load_pct": 92.0}
    assert second.input["weather"] is None  # every weather cell empty, and weather is nullable
    assert second.input["is_holiday"] is True and second.input["event_flag"] is None
    assert second.expected == {"crowd_level": "Low"}


def test_csv_nested_lists_as_json_text(tmp_path: Path) -> None:
    path = tmp_path / "rank.csv"
    journeys = [{"journey_id": "j_001", "time_min": 40, "cost_inr": 30, "crowd_score": 0.8,
                 "safety_score": 0.7, "walk_m": 300, "p_on_time": 0.8}]  # fmt: skip
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["user_id", "journeys", "context.hour", "context.day",
                         "expected.chosen_journey_id"])  # fmt: skip
        writer.writerow(["", json.dumps(journeys), "8", "1", "j_001"])
    (case,) = cm.load_cases(path, "rank")
    assert case.input == {"user_id": None, "journeys": journeys, "context": {"hour": 8, "day": 1}}


def test_bad_cases_are_refused(tmp_path: Path) -> None:
    item = CROWD_BASE["items"][0]
    path = tmp_path / "cases.json"
    path.write_text(json.dumps([{"input": item, "expected": {}}]), encoding="utf-8")
    with pytest.raises(cm.CaseError, match="expected value"):
        cm.load_cases(path, "crowd")
    bad = [{"input": {**item, "stop_sequence": "x"}, "expected": {"crowd_level": "High"}}]
    path.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(cm.CaseError, match="contract violated"):
        cm.load_cases(path, "crowd")
    (tmp_path / "cases.txt").write_text("x", encoding="utf-8")
    with pytest.raises(cm.CaseError, match="use .json"):
        cm.load_cases(tmp_path / "cases.txt", "crowd")


def test_main_exits_2_on_unusable_cases(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "empty.json"
    path.write_text("[]", encoding="utf-8")
    assert cm.main(["crowd", str(path)]) == 2
    assert "no test cases" in capsys.readouterr().err


# --------------------------------------------------------------------------- metrics


def test_pinball_loss() -> None:
    assert cm.pinball(0.9, actual=10, predicted=8) == pytest.approx(1.8)  # under-predicted
    assert cm.pinball(0.9, actual=8, predicted=10) == pytest.approx(0.2)  # over-predicted


def test_calibration_metrics() -> None:
    assert cm.brier([1.0, 0.0], [True, False]) == 0.0
    assert cm.ece([0.8] * 10, [True] * 8 + [False] * 2) == pytest.approx(0.0)
    assert cm.ece([0.8] * 10, [True] * 5 + [False] * 5) == pytest.approx(0.3)
    assert cm.ece([], []) is None


def test_confusion_and_macro_f1() -> None:
    matrix = cm.confusion(["Low", "Low", "High", "Medium"], ["Low", "High", "High", "Medium"])
    assert matrix == [[1, 0, 1], [0, 1, 0], [0, 0, 1]]
    assert cm.macro_f1(matrix) == pytest.approx((2 / 3 + 1 + 2 / 3) / 3, abs=1e-4)


def test_rank_correlations() -> None:
    assert cm.spearman([1, 2, 3, 4], [10, 20, 30, 400]) == 1.0
    assert cm.pearson([1, 2, 3], [3, 2, 1]) == -1.0
    assert cm.pearson([1, 1, 1], [1, 2, 3]) is None  # no variation, no correlation


def test_rank_metrics_top1_and_mrr() -> None:
    outputs = [
        {
            "ranked": [
                {"journey_id": "a", "personal_score": 1},
                {"journey_id": "b", "personal_score": 0},
            ],
            "model_version": "x",
        }
    ] * 2
    expected = [{"chosen_journey_id": "a"}, {"chosen_journey_id": "b"}]
    metrics, _ = cm.compute_metrics("rank", [{}, {}], outputs, expected)  # fmt: skip
    assert metrics == {"top1_accuracy": 0.5, "mrr": 0.75}


def test_verdict_direction() -> None:
    assert cm.verdict("mae_p50", 3.0, 2.0) == "real better"
    assert cm.verdict("accuracy", 0.7, 0.6) == "stub better"
    assert cm.verdict("accuracy", 0.7, 0.7) == "same"
    assert cm.verdict("p90_coverage", 0.5, 0.9) == ""  # info only
    assert cm.verdict("mae_p50", None, 1.0) == ""
