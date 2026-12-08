"""Decision agent: filter, Pareto, normalisation, scoring, reasons, rank model, explanation and the
nothing-passes case.

The five journeys below are also the worked example in the docs (weights of Document 2):

        label            time  cost  crowd  safety  walk  p_on_time
    A   Bus 125            46    35   0.55    0.72   470    0.88
    B   Bus 125 + auto     40    70   0.55    0.74   350    0.84
    C   Bus 110 + Bus 5    56    25   0.82    0.66   470    0.74
    D   Metro L1 + auto    38   120   0.30    0.80   100    0.95   <- over a Rs 100 budget
    E   Bus 350            50    40   0.60    0.70   500    0.85   <- A beats it everywhere
"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

import httpx
import pytest

from app.agents.decision import filter as limits
from app.agents.decision import pareto, ranker, run
from app.agents.decision.candidate import Candidate
from app.agents.decision.explain import journey_label
from app.clients.model_client import ModelClient
from app.core.config import Settings
from app.schemas.common import Constraints, Weights
from app.schemas.journey import Journey
from app.schemas.request import ParsedRequest
from app.schemas.scoring import ScoredJourney
from app.stubs import STUBS
from tests.otp_fakes import HINJEWADI, SWARGATE, dt

W = Weights(time=0.20, cost=0.25, safety=0.10, crowd=0.15, walk=0.20, on_time=0.10)


def make(jid: str, parts: list[tuple[str, str | None]], time: float, cost: float, crowd: float,
         safety: float, walk: int, p: float, *, step_free: bool = False) -> Candidate:  # fmt: skip
    """A journey of 10-minute legs from 08:00 (only labels matter) plus its metrics."""
    legs: list[dict[str, Any]] = []
    start = dt("08:00")
    for n, (mode, route) in enumerate(parts):
        leg: dict[str, Any] = {
            "leg_id": f"l{n + 1}",
            "mode": mode,
            "from": {"name": "A", "lat": 18.59, "lon": 73.74},
            "to": {"name": "B", "lat": 18.50, "lon": 73.86},
            "depart": start + timedelta(minutes=10 * n),
            "arrive": start + timedelta(minutes=10 * n + 10),
            "distance_m": 1000,
        }
        if route:
            leg.update(route_id=f"PUN:{route}", route_short_name=route)
        legs.append(leg)
    base = {"journey_id": jid, "city": "pune", "legs": legs, "transfers": 0}
    journey = Journey.model_validate({**base, "scheduled_total_min": 10 * len(parts)})
    scored = ScoredJourney.model_validate(
        {
            "journey_id": jid,
            "metrics": {
                "time_min_p50": time, "time_min_p90": time + 10, "p_on_time": p,
                "total_cost_inr": cost, "cost_is_estimate": False,
                "crowd_level": "High" if crowd >= 0.7 else "Medium" if crowd >= 0.4 else "Low",
                "crowd_score": crowd, "seat_chance": 0.5, "safety_score": safety, "walk_m": walk,
                "accessibility": {"step_free": step_free, "footpath_quality": "good"},
            },
            "model_versions": {"crowd": "crowd-v0.1.0-rules"},
        }
    )  # fmt: skip
    return Candidate(journey, scored)


A = make("A", [("bus", "125")], 46, 35, 0.55, 0.72, 470, 0.88)
B = make("B", [("bus", "125"), ("auto", None)], 40, 70, 0.55, 0.74, 350, 0.84, step_free=True)
C = make("C", [("bus", "110"), ("bus", "5")], 56, 25, 0.82, 0.66, 470, 0.74)
D = make("D", [("metro", "L1"), ("auto", None)], 38, 120, 0.30, 0.80, 100, 0.95)
E = make("E", [("bus", "350")], 50, 40, 0.60, 0.70, 500, 0.85)
ALL = [A, B, C, D, E]


def request(lang: str = "en", weights: Weights = W, **limits_: Any) -> ParsedRequest:
    if "arrive_by" in limits_ and isinstance(limits_["arrive_by"], str):
        limits_["arrive_by"] = dt(limits_["arrive_by"])
    return ParsedRequest(
        request_id="r_t", language=lang, origin=HINJEWADI, destination=SWARGATE,
        depart_after=dt("07:55"), constraints=Constraints(**limits_), weights=weights,
        confidence=1.0,
    )  # fmt: skip


def models() -> ModelClient:
    return ModelClient(
        settings=Settings(),
        use_stub={"rank": True},
        transport=httpx.MockTransport(lambda r: httpx.Response(503)),
    )


def decide(cands: list[Candidate], req: ParsedRequest, client: ModelClient | None = None) -> Any:
    return run(
        [c.scored for c in cands], [c.journey for c in cands], req, models=client or models()
    )


# --------------------------------------------------------------------------- filter


@pytest.mark.parametrize(
    ("limit", "reason", "removed"),
    [
        ({"max_cost_inr": 100}, "over_budget", ["D"]),
        ({"max_cost_inr": 35}, "over_budget", ["B", "D", "E"]),  # A at exactly 35 passes
        ({"arrive_by": "08:45"}, "too_late", ["A", "C", "E"]),  # 08:46, 08:56, 08:50
        ({"max_walk_m": 470}, "over_walk_limit", ["E"]),  # 470 is allowed
        ({"min_p_on_time": 0.85, "arrive_by": "10:00"}, "low_on_time_prob", ["B", "C"]),
    ],
)
def test_each_hard_limit(limit: dict[str, Any], reason: str, removed: list[str]) -> None:
    if isinstance(limit.get("arrive_by"), str):
        limit["arrive_by"] = dt(limit["arrive_by"])
    result = limits.apply(ALL, Constraints(**limit))
    assert result.removed == [(jid, reason) for jid in removed]
    assert {c.id for c in result.passed} == {"A", "B", "C", "D", "E"} - set(removed)


def test_no_limits_remove_nothing() -> None:
    assert limits.apply(ALL, Constraints()).failed == []


def test_on_time_target_needs_a_deadline() -> None:
    assert limits.apply(ALL, Constraints(min_p_on_time=0.9)).failed == []


def test_several_broken_limits_report_the_first_and_measure_all() -> None:
    ((cand, broken),) = limits.apply([D], Constraints(max_cost_inr=100, max_walk_m=50)).failed
    assert [v.reason for v in broken] == ["over_budget", "over_walk_limit"]
    both = Constraints(max_cost_inr=100, max_walk_m=50)
    assert limits.apply([D], both).removed == [("D", "over_budget")]
    assert broken[0].excess == pytest.approx(0.20)  # Rs 120 vs 100
    assert broken[1].excess == pytest.approx(1.0)  # 100 m vs 50
    assert limits.total_excess(broken) == pytest.approx(1.2)


def test_lateness_counts_per_hour() -> None:
    ((_, broken),) = limits.apply([C], Constraints(arrive_by=dt("08:41"))).failed
    late = broken[0]
    assert late.reason == "too_late"
    assert (late.value, late.limit) == (8 * 60 + 56, 8 * 60 + 41)  # minute of the day
    assert late.excess == pytest.approx(0.25)  # 15 minutes late


# --------------------------------------------------------------------------- Pareto


def test_a_journey_beaten_everywhere_is_dropped() -> None:
    assert pareto.dominates(A.m, E.m)
    kept, dropped = pareto.front(ALL)
    assert [c.id for c in kept] == ["A", "B", "C", "D"]
    assert dropped == [("E", "A")]


def test_trade_offs_are_never_dominated() -> None:
    # A, B, C and D each win somewhere (cheap, fast, cheapest, least walking): none is dropped
    others = [(x, y) for x in (A, B, C, D) for y in (A, B, C, D) if x is not y]
    assert not any(pareto.dominates(x.m, y.m) for x, y in others)


def test_identical_journeys_both_stay() -> None:
    twin = make("A2", [("bus", "125")], 46, 35, 0.55, 0.72, 470, 0.88)
    assert not pareto.dominates(A.m, twin.m) and not pareto.dominates(twin.m, A.m)
    assert len(pareto.front([A, twin])[0]) == 2


def test_better_on_one_and_equal_elsewhere_dominates() -> None:
    cheaper = make("A3", [("bus", "125")], 46, 30, 0.55, 0.72, 470, 0.88)
    assert pareto.dominates(cheaper.m, A.m) and not pareto.dominates(A.m, cheaper.m)


def test_pareto_drops_are_logged_not_listed(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="app.agents.decision.pareto"):
        result = decide(ALL, request())
    assert "E dominated by A" in caplog.text
    assert "E" not in [r.journey_id for r in result.removed]
    assert "E" not in [r.journey_id for r in result.ranked]
    assert result.pareto_dropped == [("E", "A")]


# --------------------------------------------------------------------------- unknown cost (R1)


def unpriced(
    jid: str, known_part: float, numbers: tuple[float, float, float, int, float]
) -> Candidate:
    """A journey whose bus fare is missing: total_cost_inr holds only the priced part."""
    time, crowd, safety, walk, p = numbers
    cand = make(jid, [("bus", "9")], time, known_part, crowd, safety, walk, p)
    cand.scored.mark_cost_unknown()
    return cand


# tempting numbers: fastest, safest, least crowded, least walking, most reliable - and "Rs 0"
U = unpriced("U", 0, (30, 0.2, 0.9, 50, 0.97))


def test_unknown_cost_fails_the_budget_only_when_the_known_part_exceeds_it() -> None:
    assert limits.apply([U], Constraints(max_cost_inr=100)).failed == []
    over = unpriced("V", 120, (30, 0.2, 0.9, 50, 0.97))  # Rs 120 of auto mile already priced
    assert limits.apply([over], Constraints(max_cost_inr=100)).removed == [("V", "over_budget")]


def test_unknown_cost_neither_dominates_nor_is_dominated() -> None:
    kept, dropped = pareto.front([A, U, E])
    assert [c.id for c in kept] == ["A", "U"]
    assert dropped == [("E", "A")]  # U beat A and E on every number but its cost is unknown


def test_unknown_cost_is_ranked_after_every_known_cost_and_is_never_cheapest() -> None:
    ranked = ranker.score_all([A, U, C], W)
    assert [s.candidate.id for s in ranked][-1] == "U"  # the best numbers of the three, still last
    # the same numbers with a known Rs 0 fare win outright: the unknown cost is what demotes it
    priced = make("K", [("bus", "9")], 30, 0, 0.2, 0.9, 50, 0.97)
    assert [s.candidate.id for s in ranker.score_all([A, priced, C], W)][0] == "K"
    assert ranked[-1].norms["cost"] == 1.0  # no cost credit
    codes = ranker.reasons(ranked, has_deadline=False)
    assert "cheapest" in codes["C"] and "cheapest" not in codes["U"]
    assert "fastest" in codes["U"]  # its other numbers are real


def test_unknown_cost_is_explained_as_not_known_not_as_rs_0() -> None:
    result = decide([U], request())
    assert result.explanation_text.startswith("Best: Bus 9. fare not known, about 30 min")
    facts = {f.key: f.value for f in result.facts}
    assert facts["best.cost_inr"] is None
    assert decide([U], request(lang="mr")).explanation_text.startswith(
        "सर्वोत्तम पर्याय: बस 9. भाडे माहीत नाही"
    )


# --------------------------------------------------------------------------- normalise and score


def test_min_max_normalisation() -> None:
    assert ranker.normalise([46, 40, 56]) == [0.375, 0.0, 1.0]
    assert ranker.normalise([7, 7, 7]) == [0.0, 0.0, 0.0]  # all equal -> 0
    assert ranker.normalise([42]) == [0.0]
    assert ranker.normalise([]) == []


def test_worked_example_scores() -> None:
    scored = {s.candidate.id: s for s in ranker.score_all([A, B, C], W)}
    # A: .20*(1-.375) + .25*(1-10/45) + .10*.72 + .15*(1-.55) + .20*(1-1) + .10*.88 = 0.5469
    assert scored["A"].score == pytest.approx(0.5469, abs=1e-4)
    # B: .20*1 + .25*0 + .10*.74 + .15*.45 + .20*1 + .10*.84 = 0.6255
    assert scored["B"].score == pytest.approx(0.6255, abs=1e-4)
    # C: .20*0 + .25*1 + .10*.66 + .15*.18 + .20*0 + .10*.74 = 0.4170
    assert scored["C"].score == pytest.approx(0.4170, abs=1e-4)
    assert [s.candidate.id for s in ranker.score_all([A, B, C], W)] == ["B", "A", "C"]
    assert scored["A"].norms == {"time": 0.375, "cost": 0.2222, "walk": 1.0}


def test_weights_change_the_winner() -> None:
    money_first = Weights(time=0.05, cost=0.75, safety=0.05, crowd=0.05, walk=0.05, on_time=0.05)
    assert ranker.score_all([A, B, C], money_first)[0].candidate.id == "C"


def test_identical_values_score_on_the_raw_metrics_only() -> None:
    twins = [make("X", [("bus", "1")], 40, 30, 0.2, 0.9, 100, 0.9),
             make("Y", [("bus", "2")], 40, 30, 0.6, 0.9, 100, 0.9)]  # fmt: skip
    x, y = ranker.score_all(twins, W)
    # time, cost and walk all equal -> norm 0 -> full weight; only crowd separates them
    assert x.candidate.id == "X"
    assert x.score - y.score == pytest.approx(0.15 * 0.4)


def test_ties_go_to_the_faster_then_cheaper_journey() -> None:
    p = make("P", [("bus", "1")], 40, 30, 0.5, 0.5, 100, 0.5)
    q = make("Q", [("bus", "2")], 40, 30, 0.5, 0.5, 100, 0.5)
    assert [s.candidate.id for s in ranker.score_all([q, p], W)] == ["P", "Q"]  # then by id


# --------------------------------------------------------------------------- reasons


def test_reason_codes_from_the_numbers() -> None:
    ranked = ranker.score_all([A, B, C], W)
    codes = ranker.reasons(ranked, has_deadline=True)
    assert codes["B"] == ["fastest", "low_walk", "safest", "least_crowded", "step_free",
                          "84pct_on_time"]  # fmt: skip
    assert codes["A"] == ["least_crowded", "88pct_on_time"]  # tied least crowded with B
    assert codes["C"] == ["cheapest", "74pct_on_time"]


def test_no_comparative_codes_when_everyone_is_equal_or_without_deadline() -> None:
    p = make("P", [("bus", "1")], 40, 30, 0.5, 0.5, 100, 0.5)
    q = make("Q", [("bus", "2")], 40, 30, 0.5, 0.5, 100, 0.5)
    assert ranker.reasons(ranker.score_all([p, q], W), has_deadline=False) == {"P": [], "Q": []}


# --------------------------------------------------------------------------- the whole agent


def test_full_run_ranks_removes_and_explains() -> None:
    client = models()
    result = decide(ALL, request(max_cost_inr=100, arrive_by="09:00"), client)
    assert [(r.rank, r.journey_id) for r in result.ranked] == [(1, "B"), (2, "A"), (3, "C")]
    assert [r.score for r in result.ranked] == [0.6255, 0.5469, 0.417]
    assert [(r.journey_id, r.reason) for r in result.removed] == [("D", "over_budget")]
    assert result.nothing_passed is False
    assert result.rank_model_version == "rank-v0.1.0-passthrough"
    assert [c.model for c in client.calls] == ["rank"]  # one call for the whole list
    assert result.explanation_text == (
        "Best: Bus 125 + auto. Rs 70, about 40 min, 350 m of walking in total. "
        "84% chance to arrive by 09:00. "
        "Metro L1 + auto was removed: Rs 120 is over your Rs 100 limit."
    )
    facts = {f.key: f.value for f in result.facts}
    assert facts["best.cost_inr"] == 70 and facts["removed.value"] == "Rs 120"


def test_the_rank_model_may_reorder(monkeypatch: pytest.MonkeyPatch) -> None:
    def reverse(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        js = items[0]["journeys"][::-1]
        return [{"ranked": [{"journey_id": j["journey_id"], "personal_score": 0.5} for j in js],
                 "model_version": "rank-test"}]  # fmt: skip

    monkeypatch.setitem(STUBS, "rank", reverse)
    result = decide([A, B, C], request())
    assert [r.journey_id for r in result.ranked] == ["C", "A", "B"]
    assert result.rank_model_version == "rank-test"


def test_a_bad_rank_answer_keeps_the_formula_order(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(STUBS, "rank", lambda items: [{"ranked": [{"journey_id": "zzz",
                        "personal_score": 1}], "model_version": "x"}])  # fmt: skip
    result = decide([A, B, C], request())
    assert [r.journey_id for r in result.ranked] == ["B", "A", "C"]
    assert result.rank_model_version is None


@pytest.mark.parametrize(
    ("lang", "text"),
    [
        ("hi", "सबसे अच्छा विकल्प: बस 125 + ऑटो। ₹70, लगभग 40 मिनट, कुल 350 मीटर पैदल। "
               "09:00 तक पहुँचने की संभावना 84%। "
               "मेट्रो L1 + ऑटो हटाया गया: ₹120 आपकी ₹100 की सीमा से ज़्यादा है।"),
        ("mr", "सर्वोत्तम पर्याय: बस 125 + रिक्षा. ₹70, सुमारे 40 मिनिटे, एकूण 350 मीटर चालणे. "
               "09:00 पर्यंत पोहोचण्याची शक्यता 84%. "
               "मेट्रो L1 + रिक्षा वगळला: ₹120 तुमच्या ₹100 मर्यादेपेक्षा जास्त आहे."),
    ],
)  # fmt: skip
def test_explanation_in_hindi_and_marathi(lang: str, text: str) -> None:
    result = decide(ALL, request(lang, max_cost_inr=100, arrive_by="09:00"))
    assert result.explanation_text == text
    assert result.language == lang


def test_labels() -> None:
    assert journey_label(C.journey, "en") == "Bus 110 + Bus 5"
    walk_only = make("W", [("walk", None)], 90, 0, 0, 0.6, 7000, 0.98)
    assert journey_label(walk_only.journey, "en") == "Walk"
    assert journey_label(walk_only.journey, "mr") == "चालत"


# --------------------------------------------------------------------------- nothing passes


def test_nothing_passes_one_impossible_limit_is_named() -> None:
    result = decide(ALL, request(max_cost_inr=20))
    assert result.nothing_passed
    # closest = smallest relative overspend: C (25 vs 20: 0.25), A (0.75), E (1.0)
    assert [r.journey_id for r in result.ranked] == ["C", "A", "E"]
    assert [(r.journey_id, r.reason) for r in result.removed] == [("B", "over_budget"),
                                                                ("D", "over_budget")]  # fmt: skip
    assert result.notice == "Cheapest route is Rs 25, over your Rs 20 limit."
    assert result.explanation_text == (
        "No route meets all your limits. Cheapest route is Rs 25, over your Rs 20 limit. "
        "Closest option: Bus 110 + Bus 5. Rs 25, about 56 min, 470 m of walking in total."
    )


def test_nothing_passes_earliest_arrival_is_named() -> None:
    result = decide(ALL, request(arrive_by="08:30"))
    assert result.notice == "Earliest arrival is 08:38, after your 08:30 deadline."
    assert result.ranked[0].journey_id == "D"  # 8 minutes late is the smallest miss


def test_nothing_passes_because_of_a_combination() -> None:
    # Rs 30 alone: C passes. 400 m alone: B and D pass. Together: nobody.
    result = decide(ALL, request(max_cost_inr=30, max_walk_m=400))
    assert result.nothing_passed
    assert result.ranked[0].journey_id == "C"  # only 70 m over the walking limit (0.175)
    assert result.notice == (
        "Closest option: Bus 110 + Bus 5: 470 m of walking is over your 400 m limit."
    )


def test_nothing_passes_in_marathi() -> None:
    result = decide(ALL, request("mr", max_cost_inr=20))
    assert result.notice == "सर्वात स्वस्त मार्ग ₹25 चा आहे, तुमच्या ₹20 मर्यादेपेक्षा जास्त."


def test_no_journeys_at_all() -> None:
    result = decide([], request("hi"))
    assert result.ranked == [] and result.removed == []
    assert result.explanation_text == "इस यात्रा के लिए कोई रास्ता नहीं मिला।"
