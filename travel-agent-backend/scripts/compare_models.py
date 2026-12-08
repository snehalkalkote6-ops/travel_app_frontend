"""Stub vs real model on the same test cases (Backend Guide 10.4 steps 3 and 4; Document 1 s. 4).

    python scripts/compare_models.py crowd cases.json
    python scripts/compare_models.py delay cases.csv --url http://127.0.0.1:9000 --json report.json

What it does, for one model:
1. Loads the test cases (the ML person's 1,000 cases) and checks every input against
   contracts/models/<model>.input.json.
2. Runs the in-process stub ("before") and the real endpoint POST <url>/predict/<model> ("after")
   on the same inputs, in batches of 30, and checks every real answer against the output contract.
3. Prints the Document 1 metrics for that model, stub vs real, on the cases both answered.
4. Latency: one warm-up call, then --runs calls of one batch of 30 items. Document 1 asks for
   100-200 ms per batch of 30; the check passes when the p90 is at most 200 ms (faster is fine).
5. Fallback: the backend's own ModelClient (MODEL_TIMEOUT_MS from .env) against the endpoint,
   (a) as is: the real answer must be accepted (contract, one output per input, same order);
   (b) behind a transport that holds every request longer than MODEL_TIMEOUT_MS: the answer
       must come from the stub (model_version = the stub's, warning code set) within the limit.

Exit code 0 when the contract, latency and fallback checks pass. Whether the real model is
BETTER is your decision from the table (switch only if it is, section 10.4 step 6).

Test case file formats (one case = one model input plus its true outcome):
- JSON: a list of cases, or {"cases": [...]}. Each case is {"input": {...}, "expected": {...}}
  or the input fields themselves with an "expected" object inside.
- JSON Lines (.jsonl): one such case per line.
- CSV: one column per input field; nested fields with dots (weather.rain_mm, origin.lat), lists
  and objects as JSON text (polyline, journeys); outcome columns start with "expected."
  (expected.crowd_level). Cell values are converted using the input contract's types.

Expected fields per model (EXPECTED below): crowd crowd_level (Low/Medium/High, or the raw tap
Empty/Seats/Standing/Packed) and optional load_pct; delay delay_min (actual minus scheduled);
eta eta_min (real trip duration); safety rating (survey, 0-1); lastmile wait_min and optional
got_vehicle (true/false); fare fare_inr; rank chosen_journey_id.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402

from app.clients.model_client import (  # noqa: E402
    STUB_WARNING,
    ContractError,
    ModelClient,
    load_schema,
    validate_payload,
)
from app.core.config import MODEL_NAMES, Settings, get_settings  # noqa: E402
from app.stubs import MODEL_VERSIONS, STUBS  # noqa: E402

Item = dict[str, Any]
BATCH = 30
LATENCY_LIMIT_MS = 200.0  # Document 1 section 4 rule 5: 100-200 ms for a batch of 30
CROWD_LEVELS = ("Low", "Medium", "High")
TAP_TO_LEVEL = {"Empty": "Low", "Seats": "Low", "Standing": "Medium", "Packed": "High"}

# true outcome fields per model: (required, optional)
EXPECTED: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "crowd": (("crowd_level",), ("load_pct",)),
    "delay": (("delay_min",), ()),
    "eta": (("eta_min",), ()),
    "safety": (("rating",), ()),
    "lastmile": (("wait_min",), ("got_vehicle",)),
    "fare": (("fare_inr",), ()),
    "rank": (("chosen_journey_id",), ()),
}

# metric name -> True when lower is better
LOWER_IS_BETTER: dict[str, bool] = {
    "accuracy": False,
    "macro_f1": False,
    "load_pct_mae": True,
    "mae_p50": True,
    "pinball_p50": True,
    "pinball_p90": True,
    "p_on_time_brier": True,
    "p_on_time_ece": True,
    "mape_pct": True,
    "p90_coverage": False,
    "p90_coverage_gap": True,
    "pearson": False,
    "spearman": False,
    "availability_brier": True,
    "availability_ece": True,
    "mae": True,
    "top1_accuracy": False,
    "mrr": False,
}
INFO_ONLY = {"p90_coverage"}  # shown, but the gap to 0.90 is what is judged


class CaseError(ValueError):
    """The test case file cannot be used."""


@dataclass
class Case:
    input: Item
    expected: Item


@dataclass
class Check:
    name: str
    ok: bool
    detail: str


@dataclass
class Report:
    model: str
    url: str
    cases: int
    compared: int
    real_failed: int
    stub_version: str
    real_version: str | None
    metrics: dict[str, dict[str, float | None]] = field(default_factory=dict)
    confusion: dict[str, list[list[int]]] = field(default_factory=dict)
    latency_ms: dict[str, float] = field(default_factory=dict)
    checks: list[Check] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.checks)


# --------------------------------------------------------------------------- loading cases


def load_cases(path: Path, model: str) -> list[Case]:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        cases = _cases_from_csv(path, model)
    elif suffix == ".jsonl":
        lines = path.read_text(encoding="utf-8-sig").splitlines()
        cases = [_case_from_obj(json.loads(line)) for line in lines if line.strip()]
    elif suffix == ".json":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        raw = data.get("cases") if isinstance(data, dict) else data
        if not isinstance(raw, list):
            raise CaseError(f"{path}: expected a list of cases or {{'cases': [...]}}")
        cases = [_case_from_obj(obj) for obj in raw]
    else:
        raise CaseError(f"{path}: use .json, .jsonl or .csv")
    if not cases:
        raise CaseError(f"{path}: no test cases")
    _check_cases(cases, model)
    return cases


def _case_from_obj(obj: Any) -> Case:
    if not isinstance(obj, dict):
        raise CaseError(f"a case must be an object, got {type(obj).__name__}")
    if "input" in obj:
        return Case(dict(obj["input"]), dict(obj.get("expected") or {}))
    rest = dict(obj)
    expected = rest.pop("expected", None) or {}
    return Case(rest, dict(expected))


def _check_cases(cases: list[Case], model: str) -> None:
    required, _ = EXPECTED[model]
    for n, case in enumerate(cases):
        missing = [k for k in required if case.expected.get(k) in (None, "")]
        if missing:
            raise CaseError(f"case {n}: expected value(s) missing: {missing}")
    for start in range(0, len(cases), 500):
        chunk = [c.input for c in cases[start : start + 500]]
        try:
            validate_payload(model, "input", {"items": chunk})
        except ContractError as exc:
            raise CaseError(f"cases {start}-{start + len(chunk) - 1}: {exc}") from exc


_MISSING = object()


def _cases_from_csv(path: Path, model: str) -> list[Case]:
    item_schema = load_schema(model, "input")["properties"]["items"]["items"]
    with path.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    cases = []
    for row in rows:
        item: Item = {}
        expected: Item = {}
        for column, cell in row.items():
            if column is None:
                continue
            column = column.strip()
            if column.startswith("expected."):
                value = _guess(cell)
                if value is not _MISSING:
                    expected[column.removeprefix("expected.")] = value
                continue
            parts = column.split(".")
            value = _coerce(cell, _schema_at(item_schema, parts))
            if value is not _MISSING:
                _set_path(item, parts, value)
            elif len(parts) > 1:
                _ensure_objects(item, parts[:-1])  # an all-empty object: _tidy makes it null
        cases.append(Case(_tidy(item, item_schema), expected))
    return cases


def _schema_at(schema: dict[str, Any] | None, parts: Sequence[str]) -> dict[str, Any] | None:
    for part in parts:
        if schema is None:
            return None
        schema = (schema.get("properties") or {}).get(part)
    return schema


def _types(schema: dict[str, Any] | None) -> list[str]:
    if schema is None:
        return []
    t = schema.get("type", [])
    return [t] if isinstance(t, str) else list(t)


def _coerce(cell: str | None, schema: dict[str, Any] | None) -> Any:
    """A CSV cell as the type the input contract wants (unknown column: best guess)."""
    types = _types(schema)
    if not types:
        return _guess(cell)
    text = (cell or "").strip()
    if text == "":
        return None if "null" in types else _MISSING
    if text.lower() == "null" and "null" in types:
        return None
    if "boolean" in types and text.lower() in ("true", "false", "1", "0", "yes", "no"):
        return text.lower() in ("true", "1", "yes")
    if "integer" in types:
        try:
            return int(text)
        except ValueError:
            pass
    if "number" in types:
        try:
            return float(text)
        except ValueError:
            pass
    if ("array" in types or "object" in types) and text[:1] in "[{":
        return json.loads(text)
    return text


def _guess(cell: str | None) -> Any:
    text = (cell or "").strip()
    if text == "":
        return _MISSING
    if text.lower() in ("true", "false"):
        return text.lower() == "true"
    try:
        return json.loads(text) if text[:1] in "[{" else float(text) if _numeric(text) else text
    except json.JSONDecodeError:
        return text


def _numeric(text: str) -> bool:
    try:
        float(text)
    except ValueError:
        return False
    return True


def _set_path(item: Item, parts: Sequence[str], value: Any) -> None:
    node = item
    for part in parts[:-1]:
        child = node.get(part)
        if not isinstance(child, dict):
            child = {}
            node[part] = child
        node = child
    node[parts[-1]] = value


def _ensure_objects(item: Item, parts: Sequence[str]) -> None:
    node = item
    for part in parts:
        child = node.get(part)
        if not isinstance(child, dict):
            child = {}
            node[part] = child
        node = child


def _tidy(item: Item, schema: dict[str, Any]) -> Item:
    """A nested object whose cells were all empty becomes null (if allowed) or is left out."""
    for key, value in list(item.items()):
        if isinstance(value, dict) and all(v is None for v in value.values()):
            if "null" in _types((schema.get("properties") or {}).get(key)):
                item[key] = None
            else:
                del item[key]
    return item


# --------------------------------------------------------------------------- running


def run_stub(model: str, inputs: list[Item], batch: int = BATCH) -> list[Item]:
    out: list[Item] = []
    for start in range(0, len(inputs), batch):
        out.extend(STUBS[model](inputs[start : start + batch]))
    return out


def post_batch(http: httpx.Client, model: str, items: list[Item]) -> list[Item]:
    response = http.post(f"/predict/{model}", json={"items": items})
    response.raise_for_status()
    payload = response.json()
    validate_payload(model, "output", payload)
    out: list[Item] = payload["items"]
    if len(out) != len(items):
        raise ContractError(f"{model}: expected {len(items)} outputs, got {len(out)}")
    return out


def run_real(
    http: httpx.Client, model: str, inputs: list[Item], batch: int = BATCH
) -> tuple[list[Item | None], list[str]]:
    """Real answers in input order (None where a batch failed) and the errors."""
    out: list[Item | None] = []
    errors: list[str] = []
    for start in range(0, len(inputs), batch):
        chunk = inputs[start : start + batch]
        try:
            out.extend(post_batch(http, model, chunk))
        except Exception as exc:  # noqa: BLE001 - every failure is reported, not raised
            errors.append(f"items {start}-{start + len(chunk) - 1}: {type(exc).__name__}: {exc}")
            out.extend([None] * len(chunk))
    return out, errors


def measure_latency(
    http: httpx.Client, model: str, inputs: list[Item], runs: int, batch: int = BATCH
) -> dict[str, float]:
    """Round trip of one batch of `batch` items (repeated inputs if fewer cases)."""
    items = [inputs[n % len(inputs)] for n in range(batch)]
    post_batch(http, model, items)  # warm-up: connection set-up, lazy model loading
    times = []
    for _ in range(runs):
        started = time.perf_counter()
        post_batch(http, model, items)
        times.append((time.perf_counter() - started) * 1000)
    times.sort()
    return {
        "batch": float(batch),
        "runs": float(runs),
        "p50_ms": round(statistics.median(times), 1),
        "p90_ms": round(times[min(len(times) - 1, math.ceil(0.9 * len(times)) - 1)], 1),
        "max_ms": round(times[-1], 1),
    }


class SlowTransport(httpx.BaseTransport):
    """Holds every request `delay_s` before sending it: a server slower than the time limit."""

    def __init__(self, inner: httpx.BaseTransport, delay_s: float) -> None:
        self.inner = inner
        self.delay_s = delay_s

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        time.sleep(self.delay_s)
        return self.inner.handle_request(request)

    def close(self) -> None:
        self.inner.close()


def check_fallback(
    model: str,
    url: str,
    inputs: list[Item],
    settings: Settings,
    transport: Callable[[], httpx.BaseTransport],
) -> list[Check]:
    items = [inputs[n % len(inputs)] for n in range(min(BATCH, max(len(inputs), 1)))]
    limit = settings.model_timeout_ms
    checks: list[Check] = []

    with ModelClient(
        settings=settings, base_url=url, use_stub={model: False}, transport=transport()
    ) as client:
        result = client.predict(model, items, cache="bypass")
    checks.append(
        Check(
            "backend accepts the real answer",
            not result.used_stub,
            f"ModelClient with MODEL_TIMEOUT_MS={limit}: "
            + (
                f"real answer, {result.model_version}, {result.latency_ms} ms"
                if not result.used_stub
                else f"fell back to the stub: {result.error}"
            ),
        )
    )

    slow = SlowTransport(transport(), delay_s=limit / 1000.0 + 0.3)
    with ModelClient(
        settings=settings, base_url=url, use_stub={model: False}, transport=slow
    ) as client:
        started = time.perf_counter()
        result = client.predict(model, items, cache="bypass")
        took_ms = (time.perf_counter() - started) * 1000
    fell_back = (
        result.used_stub
        and result.model_version == MODEL_VERSIONS[model]
        and result.warning == STUB_WARNING[model]
        and len(result.items) == len(items)
        and took_ms <= limit + 150
    )
    checks.append(
        Check(
            "timeout falls back to the stub",
            fell_back,
            f"server held {slow.delay_s * 1000:.0f} ms > MODEL_TIMEOUT_MS={limit}: "
            f"used_stub={result.used_stub}, model_version={result.model_version}, "
            f"warning={result.warning}, answered in {took_ms:.0f} ms ({result.error})",
        )
    )
    return checks


# --------------------------------------------------------------------------- metrics


def _mean(values: Sequence[float]) -> float | None:
    return round(statistics.fmean(values), 4) if values else None


def pinball(q: float, actual: float, predicted: float) -> float:
    diff = actual - predicted
    return max(q * diff, (q - 1) * diff)


def brier(probs: Sequence[float], outcomes: Sequence[bool]) -> float | None:
    return _mean([(p - float(o)) ** 2 for p, o in zip(probs, outcomes, strict=True)])


def ece(probs: Sequence[float], outcomes: Sequence[bool], bins: int = 10) -> float | None:
    """Expected calibration error: does "80%" mean about 80% on time?"""
    if not probs:
        return None
    total = 0.0
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        members = [
            (p, o)
            for p, o in zip(probs, outcomes, strict=True)
            if lo <= p < hi or (b == bins - 1 and p == 1.0)
        ]
        if members:
            gap = statistics.fmean(p for p, _ in members) - statistics.fmean(
                float(o) for _, o in members
            )
            total += len(members) / len(probs) * abs(gap)
    return round(total, 4)


def pearson(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    if len(xs) < 2 or len(set(xs)) < 2 or len(set(ys)) < 2:
        return None
    return round(statistics.correlation(xs, ys), 4)


def _ranks(values: Sequence[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1  # ties share the mean rank
        i = j + 1
    return ranks


def spearman(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    return pearson(_ranks(xs), _ranks(ys))


def confusion(actual: Sequence[str], predicted: Sequence[str]) -> list[list[int]]:
    """Rows = true level, columns = predicted level (Low, Medium, High)."""
    index = {level: n for n, level in enumerate(CROWD_LEVELS)}
    matrix = [[0] * len(CROWD_LEVELS) for _ in CROWD_LEVELS]
    for a, p in zip(actual, predicted, strict=True):
        if a in index and p in index:
            matrix[index[a]][index[p]] += 1
    return matrix


def macro_f1(matrix: list[list[int]]) -> float | None:
    scores = []
    for k in range(len(matrix)):
        tp = matrix[k][k]
        fp = sum(matrix[r][k] for r in range(len(matrix))) - tp
        fn = sum(matrix[k]) - tp
        if tp + fp + fn == 0:
            continue  # the class never occurs and is never predicted
        scores.append(2 * tp / (2 * tp + fp + fn))
    return round(statistics.fmean(scores), 4) if scores else None


def _level(value: Any) -> str:
    text = str(value).strip()
    return TAP_TO_LEVEL.get(text, text.capitalize())


def compute_metrics(
    model: str, inputs: list[Item], outputs: list[Item], expected: list[Item]
) -> tuple[dict[str, float | None], list[list[int]] | None]:
    """Document 1 metrics for one side (stub or real); the matrix only for crowd."""
    m: dict[str, float | None] = {}
    if model == "crowd":
        actual = [_level(e["crowd_level"]) for e in expected]
        predicted = [str(o["crowd_level"]) for o in outputs]
        matrix = confusion(actual, predicted)
        m["accuracy"] = _mean([float(a == p) for a, p in zip(actual, predicted, strict=True)])
        m["macro_f1"] = macro_f1(matrix)
        pairs = [
            (float(e["load_pct"]), float(o["load_pct"]))
            for e, o in zip(expected, outputs, strict=True)
            if e.get("load_pct") not in (None, "")
        ]
        m["load_pct_mae"] = _mean([abs(a - p) for a, p in pairs])
        return m, matrix
    if model == "delay":
        y = [float(e["delay_min"]) for e in expected]
        p50 = [float(o["delay_p50_min"]) for o in outputs]
        p90 = [float(o["delay_p90_min"]) for o in outputs]
        on_time = [d <= float(i.get("slack_min", 0)) for d, i in zip(y, inputs, strict=True)]
        prob = [float(o["p_on_time"]) for o in outputs]
        m["mae_p50"] = _mean([abs(a - b) for a, b in zip(y, p50, strict=True)])
        m["pinball_p50"] = _mean([pinball(0.5, a, b) for a, b in zip(y, p50, strict=True)])
        m["pinball_p90"] = _mean([pinball(0.9, a, b) for a, b in zip(y, p90, strict=True)])
        m["p_on_time_brier"] = brier(prob, on_time)
        m["p_on_time_ece"] = ece(prob, on_time)
        return m, None
    if model in ("eta", "lastmile"):
        key, out50, out90 = (
            ("eta_min", "eta_p50_min", "eta_p90_min")
            if model == "eta"
            else ("wait_min", "wait_p50_min", "wait_p90_min")
        )
        y = [float(e[key]) for e in expected]
        p50 = [float(o[out50]) for o in outputs]
        p90 = [float(o[out90]) for o in outputs]
        m["mae_p50"] = _mean([abs(a - b) for a, b in zip(y, p50, strict=True)])
        m["mape_pct"] = _mean([abs(a - b) / a * 100 for a, b in zip(y, p50, strict=True) if a > 0])
        coverage = _mean([float(a <= b) for a, b in zip(y, p90, strict=True)])
        m["p90_coverage"] = coverage
        m["p90_coverage_gap"] = round(abs(coverage - 0.9), 4) if coverage is not None else None
        if model == "lastmile":
            known = [
                (float(o["availability_prob"]), bool(e["got_vehicle"]))
                for e, o in zip(expected, outputs, strict=True)
                if isinstance(e.get("got_vehicle"), bool)
            ]
            m["availability_brier"] = brier([p for p, _ in known], [g for _, g in known])
            m["availability_ece"] = ece([p for p, _ in known], [g for _, g in known])
        return m, None
    if model == "safety":
        ratings = [float(e["rating"]) for e in expected]
        scores = [float(o["safety_score"]) for o in outputs]
        m["pearson"] = pearson(scores, ratings)
        m["spearman"] = spearman(scores, ratings)
        return m, None
    if model == "fare":
        y = [float(e["fare_inr"]) for e in expected]
        p = [float(o["fare_inr"]) for o in outputs]
        m["mae"] = _mean([abs(a - b) for a, b in zip(y, p, strict=True)])
        m["mape_pct"] = _mean([abs(a - b) / a * 100 for a, b in zip(y, p, strict=True) if a > 0])
        return m, None
    if model == "rank":
        hits, reciprocal = [], []
        for e, o in zip(expected, outputs, strict=True):
            order = [r["journey_id"] for r in o["ranked"]]
            chosen = str(e["chosen_journey_id"])
            hits.append(float(bool(order) and order[0] == chosen))
            reciprocal.append(1.0 / (order.index(chosen) + 1) if chosen in order else 0.0)
        m["top1_accuracy"] = _mean(hits)
        m["mrr"] = _mean(reciprocal)
        return m, None
    raise ValueError(f"no metrics for model {model!r}")


# --------------------------------------------------------------------------- compare


def compare(
    model: str,
    cases: list[Case],
    url: str,
    *,
    settings: Settings | None = None,
    runs: int = 10,
    transport: Callable[[], httpx.BaseTransport] | None = None,
) -> Report:
    """Everything above for one model. `transport` builds the HTTP transport (tests: a fake)."""
    cfg = settings or get_settings()
    make = transport or (lambda: httpx.HTTPTransport())
    inputs = [c.input for c in cases]
    expected = [c.expected for c in cases]

    stub_out = run_stub(model, inputs)
    with httpx.Client(base_url=url.rstrip("/"), timeout=30.0, transport=make()) as http:
        real_out, errors = run_real(http, model, inputs)
        latency: dict[str, float] = {}
        try:
            latency = measure_latency(http, model, inputs, runs)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"latency run: {type(exc).__name__}: {exc}")

    both = [n for n, out in enumerate(real_out) if out is not None]
    real_answers = [out for out in real_out if out is not None]
    report = Report(
        model=model,
        url=url,
        cases=len(cases),
        compared=len(both),
        real_failed=len(cases) - len(both),
        stub_version=MODEL_VERSIONS[model],
        real_version=str(real_answers[0].get("model_version")) if real_answers else None,
        latency_ms=latency,
        errors=errors,
    )
    if both:
        sides = {
            "stub": [stub_out[n] for n in both],
            "real": [out for out in real_out if out is not None],
        }
        for side, outs in sides.items():
            values, matrix = compute_metrics(
                model, [inputs[n] for n in both], outs, [expected[n] for n in both]
            )
            for name, value in values.items():
                report.metrics.setdefault(name, {})[side] = value
            if matrix is not None:
                report.confusion[side] = matrix

    report.checks.append(
        Check(
            "real answers follow the contract",
            report.real_failed == 0,
            f"{report.compared}/{report.cases} answered and valid"
            + (f"; first error: {errors[0]}" if errors else ""),
        )
    )
    if latency:
        report.checks.append(
            Check(
                f"latency of a batch of {BATCH}",
                latency["p90_ms"] <= LATENCY_LIMIT_MS,
                f"p50 {latency['p50_ms']} ms, p90 {latency['p90_ms']} ms, max "
                f"{latency['max_ms']} ms over {int(latency['runs'])} runs "
                f"(target 100-200 ms; p90 must be <= {LATENCY_LIMIT_MS:.0f} ms)",
            )
        )
    else:
        report.checks.append(Check(f"latency of a batch of {BATCH}", False, "not measured"))
    report.checks.extend(check_fallback(model, url, inputs, cfg, make))
    return report


def verdict(metric: str, stub: float | None, real: float | None) -> str:
    if metric in INFO_ONLY or stub is None or real is None:
        return ""
    if math.isclose(stub, real, abs_tol=1e-9):
        return "same"
    better = real < stub if LOWER_IS_BETTER.get(metric, True) else real > stub
    return "real better" if better else "stub better"


def render(report: Report) -> str:
    lines = [
        f"Model {report.model}: stub {report.stub_version} (before) vs real "
        f"{report.real_version or '-'} (after) at {report.url}",
        f"Cases: {report.cases}, compared on {report.compared}"
        + (f" ({report.real_failed} without a valid real answer)" if report.real_failed else ""),
        "",
        f"{'metric':<20} {'stub':>10} {'real':>10}  {'':<12} direction",
    ]
    real_wins = judged = 0
    for name, sides in report.metrics.items():
        stub, real = sides.get("stub"), sides.get("real")
        v = verdict(name, stub, real)
        if v:
            judged += 1
            real_wins += v == "real better"
        direction = (
            "info (target 0.90)"
            if name in INFO_ONLY
            else "lower is better"
            if LOWER_IS_BETTER.get(name, True)
            else "higher is better"
        )
        lines.append(f"{name:<20} {_fmt(stub):>10} {_fmt(real):>10}  {v:<12} {direction}")
    for side, matrix in report.confusion.items():
        lines += ["", f"confusion matrix ({side}), rows = true, columns = predicted:"]
        lines.append(f"{'':<8}" + "".join(f"{level:>8}" for level in CROWD_LEVELS))
        for level, row in zip(CROWD_LEVELS, matrix, strict=True):
            lines.append(f"{level:<8}" + "".join(f"{n:>8}" for n in row))
    lines += ["", "Checks:"]
    for check in report.checks:
        lines.append(f"  [{'PASS' if check.ok else 'FAIL'}] {check.name}: {check.detail}")
    for error in report.errors[1:6]:
        lines.append(f"         also: {error}")
    lines += [
        "",
        f"Real model better on {real_wins} of {judged} metrics. "
        + ("All checks passed." if report.ok else "Some checks FAILED (see above)."),
        "Switch only if the real model is better (Backend Guide 10.4 step 6).",
    ]
    return "\n".join(lines)


def _fmt(value: float | None) -> str:
    return "-" if value is None else f"{value:.4g}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("model", choices=MODEL_NAMES)
    parser.add_argument("cases", type=Path, help="test cases: .json, .jsonl or .csv")
    parser.add_argument("--url", help="ML server (default MODEL_BASE_URL)")
    parser.add_argument("--runs", type=int, default=10, help="timed batches (default 10)")
    parser.add_argument("--json", type=Path, help="also write the report here")
    args = parser.parse_args(argv)

    settings = get_settings()
    try:
        cases = load_cases(args.cases, args.model)
    except (CaseError, OSError, json.JSONDecodeError) as exc:
        print(f"cannot use the test cases: {exc}", file=sys.stderr)
        return 2
    report = compare(
        args.model, cases, args.url or settings.model_base_url, settings=settings, runs=args.runs
    )
    print(render(report))
    if args.json:
        data = asdict(report) | {"ok": report.ok}
        args.json.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
