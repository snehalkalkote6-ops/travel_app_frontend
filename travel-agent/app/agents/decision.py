"""Agent 7: Decision and Explanation Agent.

Applies deterministic hard-constraint filtering (budget, deadline, max walk,
min on-time probability, allowed transport modes), Pareto-dominance pruning,
min-max metric normalization (handling missing/equal values cleanly), exact
Document 2 weighted scoring with deterministic tie-breaking, optional rank
model integration with safe fallback, structured fact construction,
multilingual explanations (en, hi, mr), and an optional LLM explanation adapter
with strict number-to-facts verification.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
from datetime import timedelta
from typing import Any

import httpx

from app.model_client import ModelClient
from app.sample_data import ensure_ist
from app.schemas import (
    Constraints,
    DecisionInput,
    DecisionOutput,
    Journey,
    LanguageCode,
    LLMExplanationOutput,
    NextBusAdvice,
    RankedJourneySummary,
    RemovedJourney,
    ScoredJourney,
    Weights,
)
from app.stubs import predict_rank_stub

logger = logging.getLogger("travel_agent.decision")


def _add_warning(warnings: list[str], msg: str) -> None:
    if msg not in warnings:
        warnings.append(msg)


def _is_finite(val: float | None) -> bool:
    return val is not None and isinstance(val, int | float) and math.isfinite(float(val))


# ---------------------------------------------------------------------------
# 1. Hard Constraint Filtering (Task 2)
# ---------------------------------------------------------------------------


def _journey_modes_allowed(journey: Journey | None, constraints: Constraints) -> bool:
    if journey is None or not journey.legs:
        return True
    allowed = set(constraints.modes_allowed)
    if allowed == {"walk"}:
        return all(leg.mode == "walk" for leg in journey.legs)
    # Walk legs are permitted as access/egress on transit journeys; all non-walk legs must be allowed
    return all(leg.mode == "walk" or leg.mode in allowed for leg in journey.legs)


def filter_hard_constraints(
    scored_journeys: list[ScoredJourney],
    journeys_by_id: dict[str, Journey],
    constraints: Constraints,
) -> tuple[list[ScoredJourney], list[RemovedJourney], list[tuple[ScoredJourney, list[str]]]]:
    """Enforce budget, arrive_by deadline, max_walk_m, min_p_on_time, and modes_allowed."""
    passed: list[ScoredJourney] = []
    removed: list[RemovedJourney] = []
    failures: list[tuple[ScoredJourney, list[str]]] = []

    arrive_by_ist = ensure_ist(constraints.arrive_by) if constraints.arrive_by is not None else None

    for sj in scored_journeys:
        reasons: list[str] = []
        m = sj.metrics
        j = journeys_by_id.get(sj.journey_id)

        if not (
            _is_finite(m.time_min_p50)
            and _is_finite(m.total_cost_inr)
            and _is_finite(m.p_on_time)
            and _is_finite(m.safety_score)
            and _is_finite(m.crowd_score)
        ):
            reasons.append("invalid_or_missing_metrics")

        if not _journey_modes_allowed(j, constraints):
            reasons.append("mode_not_allowed")

        if constraints.max_cost_inr is not None and _is_finite(m.total_cost_inr) and m.total_cost_inr > constraints.max_cost_inr:
            reasons.append("over_budget")

        if arrive_by_ist is not None:
            if j is None or not j.legs:
                reasons.append("missing_departure_for_deadline")
            else:
                est_arrival = ensure_ist(j.legs[0].depart) + timedelta(minutes=m.time_min_p50)
                if est_arrival > arrive_by_ist:
                    reasons.append("late_arrival")

        if constraints.max_walk_m is not None and m.walk_m > constraints.max_walk_m:
            reasons.append("exceeds_max_walk")

        if constraints.min_p_on_time is not None and _is_finite(m.p_on_time) and m.p_on_time < constraints.min_p_on_time:
            reasons.append("low_on_time_prob")

        if reasons:
            removed.append(RemovedJourney(journey_id=sj.journey_id, reason=reasons[0]))
            failures.append((sj, reasons))
        else:
            passed.append(sj)

    return passed, removed, failures


# ---------------------------------------------------------------------------
# 2. Pareto Filtering (Task 3)
# ---------------------------------------------------------------------------


def _expected_delay_for(sj: ScoredJourney, journeys_by_id: dict[str, Journey] | None) -> float | None:
    if not journeys_by_id:
        return None
    j = journeys_by_id.get(sj.journey_id)
    if j is None or j.scheduled_total_min <= 0:
        return None
    return round(max(0.0, sj.metrics.time_min_p50 - j.scheduled_total_min), 2)


def _dominates(
    a: ScoredJourney,
    b: ScoredJourney,
    extra_metrics_by_id: dict[str, dict[str, float | None]] | None = None,
) -> bool:
    """Return True iff A is at least as good as B on all available criteria and strictly better on >= 1.

    Missing metrics (None or non-finite) are excluded from pairwise comparison rather
    than treated as 0 so unavailable predictions never unfairly dominate a journey.
    """
    ma, mb = a.metrics, b.metrics
    # (val_a, val_b, higher_is_better)
    pairs: list[tuple[float | None, float | None, bool]] = [
        (ma.time_min_p50, mb.time_min_p50, False),
        (ma.total_cost_inr, mb.total_cost_inr, False),
        (float(ma.walk_m), float(mb.walk_m), False),
        (ma.crowd_score, mb.crowd_score, False),
        (ma.safety_score, mb.safety_score, True),
        (ma.p_on_time, mb.p_on_time, True),
    ]
    if extra_metrics_by_id is not None:
        ea = extra_metrics_by_id.get(a.journey_id, {})
        eb = extra_metrics_by_id.get(b.journey_id, {})
        for key, higher_better in (("expected_delay_min", False),):
            if key in ea or key in eb:
                pairs.append((ea.get(key), eb.get(key), higher_better))

    comparable_count = 0
    strictly_better = False
    for va, vb, higher_better in pairs:
        if not (_is_finite(va) and _is_finite(vb)):
            continue
        comparable_count += 1
        fa, fb = float(va), float(vb)  # type: ignore[arg-type]
        if higher_better:
            if fa < fb:
                return False
            if fa > fb:
                strictly_better = True
        else:
            if fa > fb:
                return False
            if fa < fb:
                strictly_better = True

    return comparable_count > 0 and strictly_better


def pareto_filter(
    candidates: list[ScoredJourney],
    journeys_by_id: dict[str, Journey] | None = None,
    extra_metrics_by_id: dict[str, dict[str, float | None]] | None = None,
) -> tuple[list[ScoredJourney], list[RemovedJourney]]:
    """Remove journeys dominated by another journey in the candidate set."""
    if extra_metrics_by_id is None and journeys_by_id is not None:
        extra_metrics_by_id = {
            sj.journey_id: {"expected_delay_min": _expected_delay_for(sj, journeys_by_id)}
            for sj in candidates
        }

    kept: list[ScoredJourney] = []
    dominated: list[RemovedJourney] = []

    for idx, cand in enumerate(candidates):
        is_dom = any(
            idx != other_idx and _dominates(other, cand, extra_metrics_by_id=extra_metrics_by_id)
            for other_idx, other in enumerate(candidates)
        )
        if is_dom:
            dominated.append(RemovedJourney(journey_id=cand.journey_id, reason="pareto_dominated"))
        else:
            kept.append(cand)
    return kept, dominated


# ---------------------------------------------------------------------------
# 3. Metric Normalization & Weighted Scoring (Tasks 4 & 5)
# ---------------------------------------------------------------------------


def normalize_metric_values(
    values: list[float | None],
    higher_is_better: bool = False,
) -> list[float | None]:
    """Normalize available finite values to [0, 1] where 1.0 is best, preserving None."""
    valid = [float(v) for v in values if _is_finite(v)]
    if not valid:
        return [None for _ in values]

    lo, hi = min(valid), max(valid)
    span = hi - lo
    normalized: list[float | None] = []
    for v in values:
        if not _is_finite(v):
            normalized.append(None)
            continue
        fv = float(v)  # type: ignore[arg-type]
        if span < 1e-9:
            normalized.append(1.0)
        else:
            unit = (fv - lo) / span
            score_unit = unit if higher_is_better else (1.0 - unit)
            normalized.append(max(0.0, min(1.0, score_unit)))
    return normalized


def compute_weighted_scores_with_contributions(
    candidates: list[ScoredJourney],
    weights: Weights,
    override_metrics: dict[str, dict[str, float | None]] | None = None,
) -> list[tuple[ScoredJourney, float, dict[str, float]]]:
    """Compute Document 2 weighted scores with safe missing-metric renormalization and tie-breaking.

    Document 2 Formula (when all 6 criteria are available, weights sum to 1.0):
    score = w_time*(1-time_norm) + w_cost*(1-cost_norm) + w_safety*safety
          + w_crowd*(1-crowd) + w_walk*(1-walk_norm) + w_on_time*p_on_time
    """
    if not candidates:
        return []

    def _get_val(sj: ScoredJourney, field: str, fallback: float) -> float | None:
        if override_metrics and sj.journey_id in override_metrics and field in override_metrics[sj.journey_id]:
            return override_metrics[sj.journey_id][field]
        return fallback

    raw_times = [_get_val(sj, "time_min_p50", sj.metrics.time_min_p50) for sj in candidates]
    raw_costs = [_get_val(sj, "total_cost_inr", sj.metrics.total_cost_inr) for sj in candidates]
    raw_walks = [_get_val(sj, "walk_m", float(sj.metrics.walk_m)) for sj in candidates]
    raw_safety = [_get_val(sj, "safety_score", sj.metrics.safety_score) for sj in candidates]
    raw_crowd = [_get_val(sj, "crowd_score", sj.metrics.crowd_score) for sj in candidates]
    raw_ontime = [_get_val(sj, "p_on_time", sj.metrics.p_on_time) for sj in candidates]

    time_good = normalize_metric_values(raw_times, higher_is_better=False)
    cost_good = normalize_metric_values(raw_costs, higher_is_better=False)
    walk_good = normalize_metric_values(raw_walks, higher_is_better=False)

    results: list[tuple[ScoredJourney, float, dict[str, float]]] = []
    for idx, sj in enumerate(candidates):
        s_val = raw_safety[idx]
        c_val = raw_crowd[idx]
        o_val = raw_ontime[idx]

        criteria_terms: list[tuple[str, float, float | None]] = [
            ("time", weights.time, time_good[idx]),
            ("cost", weights.cost, cost_good[idx]),
            (
                "safety",
                weights.safety,
                max(0.0, min(1.0, float(s_val))) if _is_finite(s_val) else None,
            ),
            (
                "crowd",
                weights.crowd,
                max(0.0, min(1.0, 1.0 - float(c_val))) if _is_finite(c_val) else None,
            ),
            ("walk", weights.walk, walk_good[idx]),
            (
                "on_time",
                weights.on_time,
                max(0.0, min(1.0, float(o_val))) if _is_finite(o_val) else None,
            ),
        ]

        active_weight_sum = sum(w for _name, w, val in criteria_terms if val is not None)
        contributions: dict[str, float] = {}
        total_score = 0.0
        if active_weight_sum > 0:
            for name, w, val in criteria_terms:
                if val is None:
                    continue
                eff_w = w / active_weight_sum
                contrib = eff_w * val
                contributions[name] = round(contrib, 4)
                total_score += contrib

        results.append((sj, round(max(0.0, min(1.0, total_score)), 4), contributions))

    # Deterministic tie-breaking: score desc, time asc, cost asc, walk asc, p_on_time desc, journey_id asc
    results.sort(
        key=lambda item: (
            -item[1],
            item[0].metrics.time_min_p50,
            item[0].metrics.total_cost_inr,
            item[0].metrics.walk_m,
            -item[0].metrics.p_on_time,
            item[0].journey_id,
        )
    )
    return results


def compute_weighted_scores(
    candidates: list[ScoredJourney],
    weights: Weights,
) -> list[tuple[ScoredJourney, float]]:
    """Compute exact Document 2 weighted score across remaining candidates."""
    return [(sj, sc) for sj, sc, _contrib in compute_weighted_scores_with_contributions(candidates, weights)]


# ---------------------------------------------------------------------------
# 4. Structured Facts, Explanations & Optional LLM Adapter (Tasks 7 & 8)
# ---------------------------------------------------------------------------


def _build_reason_tags(sj: ScoredJourney, pool: list[ScoredJourney]) -> list[str]:
    tags: list[str] = []
    m = sj.metrics
    min_cost = min(item.metrics.total_cost_inr for item in pool)
    min_time = min(item.metrics.time_min_p50 for item in pool)
    min_walk = min(item.metrics.walk_m for item in pool)
    if m.total_cost_inr <= min_cost + 1e-6:
        tags.append("cheapest")
    if m.time_min_p50 <= min_time + 1e-6:
        tags.append("fastest")
    if m.walk_m <= 400 or m.walk_m <= min_walk:
        tags.append("low_walk")
    if m.safety_score >= 0.80:
        tags.append("high_safety")
    tags.append(f"{round(m.p_on_time * 100)}pct_on_time")
    return tags


def _route_label(journey: Journey | None) -> str:
    if journey is None or not journey.legs:
        return "Route"
    transit = [leg for leg in journey.legs if leg.mode in ("bus", "metro", "train")]
    if transit:
        parts = []
        for leg in transit:
            rid = (leg.route_id or leg.mode).split(":")[-1]
            parts.append(f"{leg.mode.title()} {rid}")
        return " + ".join(parts)
    return journey.legs[0].mode.title()


def _format_num(val: float) -> str:
    if abs(val - round(val)) < 1e-6:
        return str(round(val))
    return f"{val:.1f}".rstrip("0").rstrip(".")


def extract_numbers(text: str) -> list[str]:
    return re.findall(r"\d+(?:\.\d+)?", text)


def verify_explanation_numbers(text: str, facts_numbers: list[str]) -> bool:
    """Check that every numeric token in explanation_text exists in facts_numbers."""
    allowed = set(facts_numbers)
    for num in extract_numbers(text):
        if num not in allowed:
            return False
    return True


def build_recommendation_facts(
    top_sj: ScoredJourney,
    top_journey: Journey | None,
    pool: list[ScoredJourney],
    constraints: Constraints,
    weights: Weights,
    next_bus_advice: NextBusAdvice | None,
    reasons: list[str],
) -> tuple[dict[str, Any], list[str]]:
    """Construct verified facts dict & exact numeric tokens from actual journey/model data."""
    m = top_sj.metrics
    route_str = _route_label(top_journey)
    modes = sorted({leg.mode for leg in top_journey.legs}) if (top_journey and top_journey.legs) else []

    scheduled_depart = top_journey.legs[0].depart.isoformat() if (top_journey and top_journey.legs) else None
    expected_arrival = (
        (ensure_ist(top_journey.legs[0].depart) + timedelta(minutes=m.time_min_p50)).isoformat()
        if (top_journey and top_journey.legs)
        else None
    )
    expected_delay_min = (
        round(max(0.0, m.time_min_p50 - top_journey.scheduled_total_min), 1)
        if (top_journey and top_journey.scheduled_total_min > 0)
        else None
    )

    weight_map = weights.model_dump()
    top_pref = max(weight_map, key=lambda k: weight_map[k])

    trade_offs: list[str] = []
    if len(pool) > 1:
        others = [sj for sj in pool if sj.journey_id != top_sj.journey_id]
        fastest_other = min(others, key=lambda s: s.metrics.time_min_p50)
        cheapest_other = min(others, key=lambda s: s.metrics.total_cost_inr)
        if m.total_cost_inr < fastest_other.metrics.total_cost_inr and m.time_min_p50 > fastest_other.metrics.time_min_p50:
            save_rs = _format_num(fastest_other.metrics.total_cost_inr - m.total_cost_inr)
            extra_min = _format_num(round(m.time_min_p50 - fastest_other.metrics.time_min_p50))
            trade_offs.append(f"Saves Rs {save_rs} vs fastest option (+{extra_min} min)")
        elif m.time_min_p50 < cheapest_other.metrics.time_min_p50 and m.total_cost_inr > cheapest_other.metrics.total_cost_inr:
            save_min = _format_num(round(cheapest_other.metrics.time_min_p50 - m.time_min_p50))
            extra_rs = _format_num(m.total_cost_inr - cheapest_other.metrics.total_cost_inr)
            trade_offs.append(f"Saves {save_min} min vs cheapest option (+Rs {extra_rs})")

    facts: dict[str, Any] = {
        "journey_id": top_sj.journey_id,
        "route": route_str,
        "modes": modes,
        "time_min_p50": round(m.time_min_p50),
        "total_cost_inr": m.total_cost_inr,
        "cost_is_estimate": m.cost_is_estimate,
        "walk_m": m.walk_m,
        "scheduled_depart": scheduled_depart,
        "expected_arrival": expected_arrival,
        "crowd_level": m.crowd_level,
        "crowd_score": m.crowd_score,
        "expected_delay_min": expected_delay_min,
        "safety_score": m.safety_score,
        "p_on_time": m.p_on_time,
        "p_on_time_pct": round(m.p_on_time * 100),
        "accessibility_status": m.accessibility.accessibility_status,
        "step_free": m.accessibility.step_free,
        "is_simulated": top_journey.is_simulated if top_journey is not None else True,
        "model_versions": dict(top_sj.model_versions),
        "reasons": reasons,
        "user_top_preference": top_pref,
        "trade_offs": trade_offs,
    }

    cost_s = _format_num(m.total_cost_inr)
    time_s = _format_num(round(m.time_min_p50))
    walk_s = str(m.walk_m)
    ontime_pct_s = str(round(m.p_on_time * 100))

    facts_numbers: list[str] = [cost_s, time_s, walk_s, ontime_pct_s]
    facts_numbers.extend(extract_numbers(route_str))
    facts_numbers.append(_format_num(m.safety_score))
    if expected_delay_min is not None:
        facts_numbers.append(_format_num(expected_delay_min))
    if constraints.max_cost_inr is not None:
        facts_numbers.append(_format_num(constraints.max_cost_inr))
    if constraints.max_walk_m is not None:
        facts_numbers.append(str(constraints.max_walk_m))
    if next_bus_advice is not None:
        facts_numbers.append(_format_num(next_bus_advice.extra_wait_min))
    for note in trade_offs:
        facts_numbers.extend(extract_numbers(note))

    return facts, list(dict.fromkeys(facts_numbers))


class LLMExplainClient:
    """Optional LLM explanation adapter strictly constrained by verified facts."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout_ms: int = 800,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.api_key = (api_key if api_key is not None else os.getenv("LLM_API_KEY", "")).strip()
        self.base_url = (base_url or os.getenv("LLM_BASE_URL", "https://api.openai.com/v1")).rstrip("/")
        self.model = model or os.getenv("LLM_MODEL", "gpt-4o-mini")
        self.timeout_ms = timeout_ms
        self._http_client = http_client

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key) or self._http_client is not None

    def generate(
        self,
        facts: dict[str, Any],
        facts_numbers: list[str],
        language: LanguageCode,
    ) -> tuple[str | None, list[str]]:
        if not self.is_configured:
            return None, []

        schema = LLMExplanationOutput.model_json_schema()
        system_prompt = (
            "Write a short travel recommendation explanation in the requested language using ONLY the "
            "provided verified facts. Never invent or modify any numbers, never claim simulated data is live, "
            "and respond strictly as JSON matching the schema."
        )
        payload = {
            "model": self.model,
            "temperature": 0,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "travel_explanation", "schema": schema},
            },
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps({"language": language, "facts": facts})},
            ],
        }
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        url = f"{self.base_url}/chat/completions"
        timeout_sec = max(0.1, self.timeout_ms / 1000.0)

        try:
            if self._http_client is not None:
                resp = self._http_client.post(url, json=payload, headers=headers, timeout=timeout_sec)
            else:
                with httpx.Client(timeout=timeout_sec) as client:
                    resp = client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            body = resp.json()
            if "choices" in body:
                content = body["choices"][0]["message"]["content"]
                raw_json = json.loads(content) if isinstance(content, str) else content
            else:
                raw_json = body

            parsed = LLMExplanationOutput.model_validate(raw_json)
            if not verify_explanation_numbers(parsed.explanation_text, facts_numbers):
                raise ValueError("LLM explanation included unverified numeric values")
            return parsed.explanation_text.strip(), []
        except Exception as exc:  # noqa: BLE001
            logger.warning("LLM explanation failed (%s); falling back to deterministic explanation", exc)
            return None, ["llm_explanation_fallback_deterministic"]


def _build_deterministic_explanation(
    top_sj: ScoredJourney,
    top_journey: Journey | None,
    constraints: Constraints,
    next_bus_advice: NextBusAdvice | None,
    language: LanguageCode,
    no_routes_passed: bool,
    facts: dict[str, Any],
    facts_numbers: list[str],
) -> str:
    m = top_sj.metrics
    route_str = str(facts["route"])
    cost_s = _format_num(m.total_cost_inr)
    time_s = _format_num(round(m.time_min_p50))
    walk_s = str(m.walk_m)
    ontime_pct_s = str(round(m.p_on_time * 100))

    est_tag = {"en": " (est.)", "hi": " (अनुमानित)", "mr": " (अंदाजे)"}[language] if m.cost_is_estimate else ""
    sim_tag = (
        {"en": " [Simulated]", "hi": " [अनुमानित डेटा]", "mr": " [अंदाजे डेटा]"}[language]
        if facts.get("is_simulated")
        else ""
    )

    if no_routes_passed:
        if constraints.max_cost_inr is not None and m.total_cost_inr > constraints.max_cost_inr:
            max_c = _format_num(constraints.max_cost_inr)
            limit_note_en = f"Cheapest route is Rs {cost_s}, over your Rs {max_c} limit. "
            limit_note_hi = f"सबसे सस्ता विकल्प Rs {cost_s} का है, जो Rs {max_c} की सीमा से अधिक है। "
            limit_note_mr = f"सर्वात स्वस्त पर्याय Rs {cost_s} आहे, जो Rs {max_c} मर्यादेपेक्षा जास्त आहे. "
        elif constraints.max_walk_m is not None and m.walk_m > constraints.max_walk_m:
            limit_note_en = f"Closest route needs {walk_s} m walk, over your {constraints.max_walk_m} m limit. "
            limit_note_hi = f"सबसे नज़दीकी विकल्प में {walk_s} m पैदल है, जो {constraints.max_walk_m} m सीमा से अधिक है। "
            limit_note_mr = f"सर्वात जवळच्या पर्यायात {walk_s} m चालणे आहे, जे {constraints.max_walk_m} m मर्यादेपेक्षा जास्त आहे. "
        else:
            limit_note_en = "No route met all constraints (deadline/mode/reliability); showing closest option. "
            limit_note_hi = "कोई मार्ग सभी शर्तों में नहीं आया; सबसे नज़दीकी विकल्प: "
            limit_note_mr = "कोणताही मार्ग सर्व अटींमध्ये बसला नाही; सर्वात जवळचा पर्याय: "
    else:
        limit_note_en = ""
        limit_note_hi = ""
        limit_note_mr = ""

    wait_note = ""
    if next_bus_advice and next_bus_advice.decision == "wait":
        wait_s = _format_num(next_bus_advice.extra_wait_min)
        softer = next_bus_advice.reason_code == "estimate_from_schedule"
        if language == "hi":
            wait_note = (
                f" अनुसूची के अनुसार {wait_s} min रुकने पर अगली बस कम भीड़ वाली हो सकती है।"
                if softer
                else f" {wait_s} min रुककर अगली बस लें क्योंकि वह कम भीड़ वाली है।"
            )
        elif language == "mr":
            wait_note = (
                f" वेळापत्रकानुसार {wait_s} min थांबल्यास पुढची बस कमी गर्दीची असू शकते."
                if softer
                else f" {wait_s} min थांबून पुढची बस घ्या, ती कमी गर्दीची आहे."
            )
        else:
            wait_note = (
                f" Based on schedule estimates, waiting {wait_s} min for the next bus may be less crowded."
                if softer
                else f" Wait {wait_s} min for the next bus for lower crowd."
            )

    trade_off_note = ""
    if language == "en" and facts.get("trade_offs"):
        trade_off_note = f" ({facts['trade_offs'][0]}.)"

    if language == "hi":
        text = (
            f"{limit_note_hi}सर्वश्रेष्ठ विकल्प: {route_str} + {walk_s} m पैदल। "
            f"किराया Rs {cost_s}{est_tag}, समय {time_s} min, समय पर पहुँचने की संभावना {ontime_pct_s}%।{wait_note}{sim_tag}"
        )
    elif language == "mr":
        text = (
            f"{limit_note_mr}सर्वोत्तम पर्याय: {route_str} + {walk_s} m चालणे. "
            f"भाडे Rs {cost_s}{est_tag}, वेळ {time_s} min, वेळेवर पोहोचण्याची शक्यता {ontime_pct_s}%.{wait_note}{sim_tag}"
        )
    else:
        text = (
            f"{limit_note_en}Best: {route_str} + {walk_s} m walk. "
            f"Rs {cost_s}{est_tag}, {time_s} min, {ontime_pct_s}% on-time.{trade_off_note}{wait_note}{sim_tag}"
        )

    if not verify_explanation_numbers(text, facts_numbers):
        text = f"Best: {route_str}, Rs {cost_s}, {time_s} min, {walk_s} m walk, {ontime_pct_s}% on-time."

    return text


# ---------------------------------------------------------------------------
# 5. Agent 7 Entry Points
# ---------------------------------------------------------------------------


def run_with_warnings(
    payload: DecisionInput | dict,
    model_client: ModelClient | None = None,
    llm_explain_client: LLMExplainClient | None = None,
) -> tuple[DecisionOutput, list[str]]:
    """Run Agent 7: filter, Pareto prune, normalize, score, optional rank model, and explain."""
    req = payload if isinstance(payload, DecisionInput) else DecisionInput.model_validate(payload)
    client = model_client or ModelClient()
    llm_explainer = llm_explain_client or LLMExplainClient()
    warnings: list[str] = []

    if not req.scored_journeys:
        empty_msg = {
            "en": "No routes were available for this trip.",
            "hi": "इस यात्रा के लिए कोई मार्ग उपलब्ध नहीं है।",
            "mr": "या प्रवासासाठी कोणतेही मार्ग उपलब्ध नाहीत.",
        }[req.language]
        return (
            DecisionOutput(
                ranked=[],
                removed=[],
                explanation_text=empty_msg,
                facts_numbers=[],
                facts={},
                language=req.language,
                status="unavailable",
                model_versions={},
            ),
            warnings,
        )

    journeys_by_id = {j.journey_id: j for j in req.journeys}
    passed, removed, failures = filter_hard_constraints(
        req.scored_journeys,
        journeys_by_id=journeys_by_id,
        constraints=req.constraints,
    )

    no_routes_passed = False
    out_status = "ok"
    if passed:
        pareto_kept, pareto_removed = pareto_filter(passed, journeys_by_id=journeys_by_id)
        removed.extend(pareto_removed)
        pool = pareto_kept or passed
    else:
        no_routes_passed = True
        _add_warning(warnings, "no_routes_passed_filters")
        if not req.allow_closest_fallback:
            out_status = "unavailable"
            msg = {
                "en": "No routes met all constraints for this trip.",
                "hi": "कोई भी मार्ग सभी शर्तों को पूरा नहीं कर सका।",
                "mr": "कोणताही मार्ग सर्व अटी पूर्ण करू शकला नाही.",
            }[req.language]
            return (
                DecisionOutput(
                    ranked=[],
                    removed=removed,
                    explanation_text=msg,
                    facts_numbers=[],
                    facts={"failed_constraints": [r for _sj, rs in failures for r in rs]},
                    language=req.language,
                    status="unavailable",
                    model_versions={},
                ),
                warnings,
            )
        out_status = "no_feasible_routes"
        failures_sorted = sorted(
            failures,
            key=lambda item: (
                len(item[1]),
                item[0].metrics.total_cost_inr,
                item[0].metrics.time_min_p50,
                item[0].journey_id,
            ),
        )
        pool = [sj for sj, _reasons in failures_sorted[:3]]

    scored_triples = compute_weighted_scores_with_contributions(pool, req.weights)
    base_score_map = {sj.journey_id: sc for sj, sc, _c in scored_triples}
    contrib_map = {sj.journey_id: contrib for sj, _sc, contrib in scored_triples}

    # Optional personalized rank model reordering (only over constraint-passing pool)
    rank_inputs: list[dict[str, Any]] = []
    seen_rank_ids: set[str] = set()
    for sj, base_score, _contrib in scored_triples:
        if sj.journey_id in seen_rank_ids:
            continue
        seen_rank_ids.add(sj.journey_id)
        rank_inputs.append(
            {
                "item_id": sj.journey_id,
                "journey_id": sj.journey_id,
                "user_id": req.user_id,
                "base_score": base_score,
                "metrics": sj.metrics.model_dump(mode="json"),
                "weights": req.weights.model_dump(),
            }
        )

    rank_versions: dict[str, str] = {}
    try:
        rank_preds, rank_warns = client.predict_with_warnings("rank", rank_inputs)
        for w in rank_warns:
            _add_warning(warnings, w)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Rank model raised unexpectedly (%s); using deterministic scores", exc)
        _add_warning(warnings, "rank_endpoint_fallback_stub")
        rank_preds = predict_rank_stub(rank_inputs)

    rank_score_map: dict[str, float] = {}
    for item in rank_preds:
        jid = str(item.get("journey_id", ""))
        if jid not in base_score_map:
            _add_warning(warnings, "rank_unexpected_id_ignored")
            continue
        if jid in rank_score_map:
            _add_warning(warnings, "rank_duplicate_response_ignored")
            continue
        ps = item.get("personalized_score")
        if _is_finite(ps) and 0.0 <= float(ps) <= 1.0:
            rank_score_map[jid] = float(ps)
            if "model_version" in item:
                rank_versions["rank"] = str(item["model_version"])
        else:
            _add_warning(warnings, "rank_invalid_score_fallback")

    if len(rank_score_map) < len(base_score_map):
        _add_warning(warnings, "rank_missing_journey_fallback")

    final_pairs = sorted(
        [(sj, rank_score_map.get(sj.journey_id, base_score_map[sj.journey_id])) for sj, _sc, _c in scored_triples],
        key=lambda pair: (
            -pair[1],
            -base_score_map[pair[0].journey_id],
            pair[0].metrics.time_min_p50,
            pair[0].metrics.total_cost_inr,
            pair[0].metrics.walk_m,
            pair[0].journey_id,
        ),
    )

    ranked_summaries: list[RankedJourneySummary] = []
    for idx, (sj, final_score) in enumerate(final_pairs, start=1):
        ranked_summaries.append(
            RankedJourneySummary(
                rank=idx,
                journey_id=sj.journey_id,
                score=round(final_score, 4),
                reasons=_build_reason_tags(sj, pool),
                contributions=contrib_map.get(sj.journey_id, {}),
            )
        )

    top_sj = final_pairs[0][0]
    top_journey = journeys_by_id.get(top_sj.journey_id)
    facts, facts_numbers = build_recommendation_facts(
        top_sj=top_sj,
        top_journey=top_journey,
        pool=pool,
        constraints=req.constraints,
        weights=req.weights,
        next_bus_advice=req.next_bus_advice,
        reasons=ranked_summaries[0].reasons,
    )

    llm_text, llm_warns = llm_explainer.generate(
        facts=facts,
        facts_numbers=facts_numbers,
        language=req.language,
    )
    for w in llm_warns:
        _add_warning(warnings, w)

    explanation_text = llm_text or _build_deterministic_explanation(
        top_sj=top_sj,
        top_journey=top_journey,
        constraints=req.constraints,
        next_bus_advice=req.next_bus_advice,
        language=req.language,
        no_routes_passed=no_routes_passed,
        facts=facts,
        facts_numbers=facts_numbers,
    )

    return (
        DecisionOutput(
            ranked=ranked_summaries,
            removed=removed,
            explanation_text=explanation_text,
            facts_numbers=facts_numbers,
            facts=facts,
            language=req.language,
            status=out_status,  # type: ignore[arg-type]
            model_versions=rank_versions,
        ),
        warnings,
    )


def run(
    payload: DecisionInput | dict,
    model_client: ModelClient | None = None,
    llm_explain_client: LLMExplainClient | None = None,
) -> DecisionOutput:
    """Agent 7 single entry point returning DecisionOutput."""
    out, _ = run_with_warnings(
        payload,
        model_client=model_client,
        llm_explain_client=llm_explain_client,
    )
    return out
