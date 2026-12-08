"""Agent 1: Orchestrator (LangGraph StateGraph).

Coordinates Agents 2 through 7 in sequence:
1. Conversation & Constraint Agent (Agent 2)
2. Route Planner Agent (Agent 3)
3. Last-Mile Agent (Agent 4)
4. Scoring Agent (Agent 5)
5. Next-Bus & What-If Agent (Agent 6)
6. Decision & Explanation Agent (Agent 7)

Short-circuits cleanly to status="clarify" if Agent 2 requests clarification,
catches agent failures with fallback warnings, preserves warnings across all
stages, and tracks the 2,000 ms latency budget.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph

from app.agents import (
    conversation,
    decision,
    last_mile,
    next_bus,
    route_planner,
    scoring,
)
from app.model_client import ModelClient
from app.schemas import (
    Constraints,
    ConversationInput,
    Coords,
    DecisionInput,
    DecisionOutput,
    FinalResponse,
    Journey,
    LastMileInput,
    NextBusWhatIfInput,
    NextBusWhatIfOutput,
    ParsedRequest,
    PlanRequest,
    RecommendationItem,
    RoutePlannerInput,
    ScoredJourney,
    ScoringInput,
    UserDefaults,
    Weights,
)

logger = logging.getLogger("travel_agent.orchestrator")
LATENCY_BUDGET_MS = 2000


class OrchestratorState(TypedDict, total=False):
    request: PlanRequest
    parsed_request: ParsedRequest | None
    candidates: list[Journey]
    enriched_journeys: list[Journey]
    scored_journeys: list[ScoredJourney]
    next_bus_output: NextBusWhatIfOutput | None
    decision_output: DecisionOutput | None
    warnings: list[str]
    model_versions: dict[str, str]
    status: Literal["ok", "clarify", "error"]
    clarification_question: str | None
    error_message: str | None
    start_perf: float


def _append_warnings(existing: list[str], new_items: list[str]) -> list[str]:
    merged = list(existing)
    for item in new_items:
        if item not in merged:
            merged.append(item)
    return merged


def _build_graph(client: ModelClient) -> Any:
    """Construct and compile the LangGraph StateGraph for Agents 2 -> 7."""

    def conversation_node(state: OrchestratorState) -> OrchestratorState:
        req = state["request"]
        warnings = list(state.get("warnings", []))
        try:
            conv_input = ConversationInput(
                request_id=req.request_id,
                input_type=req.input_type,
                text=req.text,
                audio_url=req.audio_url,
                language_hint=req.language_hint,
                user_location=req.user_location,
                now=req.now,
                user_defaults=req.user_defaults or UserDefaults(),
            )
            parsed, conv_warns = conversation.run_with_warnings(conv_input)
            warnings = _append_warnings(warnings, conv_warns)
            if req.ui_overrides and req.ui_overrides.weights is not None:
                parsed.weights = req.ui_overrides.weights
            if parsed.needs_clarification:
                return {
                    "parsed_request": parsed,
                    "status": "clarify",
                    "clarification_question": parsed.clarification_question,
                    "warnings": warnings,
                }
            return {
                "parsed_request": parsed,
                "status": "ok",
                "clarification_question": None,
                "warnings": warnings,
            }
        except Exception as exc:
            logger.exception("Conversation agent failed")
            warnings = _append_warnings(warnings, ["conversation_failed_clarify_fallback"])
            return {
                "parsed_request": None,
                "status": "clarify",
                "clarification_question": "Could you please share your origin and destination?",
                "warnings": warnings,
                "error_message": str(exc),
            }

    def route_after_conversation(state: OrchestratorState) -> str:
        if state.get("status") == "clarify" or state.get("parsed_request") is None:
            return END
        return "route_planner"

    def route_planner_node(state: OrchestratorState) -> OrchestratorState:
        parsed = state["parsed_request"]
        warnings = list(state.get("warnings", []))
        assert parsed is not None

        try:
            if (
                parsed.origin is None
                or parsed.origin.lat is None
                or parsed.origin.lon is None
                or parsed.destination is None
                or parsed.destination.lat is None
                or parsed.destination.lon is None
            ):
                raise ValueError("Missing resolved origin or destination coordinates")

            rp_in = RoutePlannerInput(
                origin=Coords(lat=parsed.origin.lat, lon=parsed.origin.lon),
                destination=Coords(lat=parsed.destination.lat, lon=parsed.destination.lon),
                depart_after=parsed.depart_after,
                arrive_by=parsed.constraints.arrive_by,
                modes_allowed=parsed.constraints.modes_allowed,
                max_results=30,
            )
            rp_out = route_planner.run(rp_in)
            rp_warnings = list(rp_out.warnings)
            if "routes_are_simulated" not in rp_warnings and rp_out.is_simulated:
                rp_warnings.append("routes_are_simulated")
            return {
                "candidates": rp_out.candidates,
                "warnings": _append_warnings(warnings, rp_warnings),
            }
        except Exception as exc:
            logger.exception("Route planner failed")
            return {
                "candidates": [],
                "warnings": _append_warnings(warnings, ["route_planner_failed_fallback"]),
                "error_message": str(exc),
            }

    def last_mile_node(state: OrchestratorState) -> OrchestratorState:
        candidates = state.get("candidates", [])
        parsed = state["parsed_request"]
        warnings = list(state.get("warnings", []))
        if not candidates or parsed is None:
            return {"enriched_journeys": candidates, "warnings": warnings}

        try:
            max_walk = parsed.constraints.max_walk_m if parsed.constraints.max_walk_m is not None else 800
            enriched, lm_warns = last_mile.run_with_warnings(
                LastMileInput(
                    candidates=candidates,
                    time=parsed.depart_after,
                    max_walk_m=max_walk,
                    preferences=parsed.weights,
                    modes_allowed=parsed.constraints.modes_allowed,
                    origin=Coords(lat=parsed.origin.lat, lon=parsed.origin.lon)
                    if parsed.origin and parsed.origin.lat is not None and parsed.origin.lon is not None
                    else None,
                    destination=Coords(lat=parsed.destination.lat, lon=parsed.destination.lon)
                    if parsed.destination and parsed.destination.lat is not None and parsed.destination.lon is not None
                    else None,
                ),
                model_client=client,
            )
            return {
                "enriched_journeys": enriched,
                "warnings": _append_warnings(warnings, lm_warns),
            }
        except Exception:
            logger.exception("Last-mile agent failed")
            return {
                "enriched_journeys": candidates,
                "warnings": _append_warnings(warnings, ["last_mile_failed_fallback"]),
            }

    def scoring_node(state: OrchestratorState) -> OrchestratorState:
        req = state["request"]
        parsed = state["parsed_request"]
        enriched = state.get("enriched_journeys", [])
        warnings = list(state.get("warnings", []))
        if not enriched or parsed is None:
            return {"scored_journeys": [], "model_versions": {}, "warnings": warnings}

        night_mode = bool(req.ui_overrides and req.ui_overrides.night_mode)
        try:
            scored, sc_warns = scoring.run_with_warnings(
                ScoringInput(
                    journeys=enriched,
                    constraints=parsed.constraints,
                    now=req.now,
                    night_mode=night_mode,
                ),
                model_client=client,
            )
            versions: dict[str, str] = {}
            for sj in scored:
                versions.update(sj.model_versions)
            return {
                "scored_journeys": scored,
                "model_versions": versions,
                "warnings": _append_warnings(warnings, sc_warns),
            }
        except Exception:
            logger.exception("Scoring agent failed")
            return {
                "scored_journeys": [],
                "model_versions": {},
                "warnings": _append_warnings(warnings, ["scoring_failed_fallback"]),
            }

    def next_bus_node(state: OrchestratorState) -> OrchestratorState:
        req = state["request"]
        parsed = state["parsed_request"]
        enriched = state.get("enriched_journeys", [])
        scored = state.get("scored_journeys", [])
        warnings = list(state.get("warnings", []))
        if not scored or not enriched or parsed is None:
            return {"next_bus_output": None, "warnings": warnings}

        try:
            nb_out, nb_warns = next_bus.run_with_warnings(
                NextBusWhatIfInput(
                    top_journeys=scored,
                    journeys=enriched,
                    now=req.now,
                    constraints=parsed.constraints,
                    weights=parsed.weights,
                ),
                model_client=client,
            )
            versions = dict(state.get("model_versions", {}))
            for k, v in nb_out.model_versions.items():
                versions.setdefault(k, v)
            return {
                "next_bus_output": nb_out,
                "model_versions": versions,
                "warnings": _append_warnings(warnings, nb_warns),
            }
        except Exception:
            logger.exception("Next-Bus agent failed")
            return {
                "next_bus_output": None,
                "warnings": _append_warnings(warnings, ["next_bus_failed_fallback"]),
            }

    def decision_node(state: OrchestratorState) -> OrchestratorState:
        req = state["request"]
        parsed = state["parsed_request"]
        enriched = state.get("enriched_journeys", [])
        scored = state.get("scored_journeys", [])
        nb_out = state.get("next_bus_output")
        warnings = list(state.get("warnings", []))
        lang = parsed.language if parsed is not None else (req.language_hint or "en")

        try:
            dec_in = DecisionInput(
                scored_journeys=scored,
                journeys=enriched,
                constraints=parsed.constraints if parsed is not None else Constraints(),
                weights=parsed.weights if parsed is not None else Weights(),
                what_if=nb_out.what_if if nb_out is not None else [],
                next_bus_advice=nb_out.next_bus_advice if nb_out is not None else None,
                language=lang,
                user_id=req.user_id,
            )
            dec_out, dec_warns = decision.run_with_warnings(dec_in, model_client=client)
            versions = dict(state.get("model_versions", {}))
            versions.update(dec_out.model_versions)
            return {
                "decision_output": dec_out,
                "model_versions": versions,
                "warnings": _append_warnings(warnings, dec_warns),
            }
        except Exception:
            logger.exception("Decision agent failed")
            return {
                "decision_output": DecisionOutput(
                    ranked=[],
                    removed=[],
                    explanation_text="Unable to rank routes due to an internal decision error.",
                    facts_numbers=[],
                    language=lang,
                ),
                "warnings": _append_warnings(warnings, ["decision_failed_fallback"]),
            }

    graph = StateGraph(OrchestratorState)
    graph.add_node("conversation", conversation_node)
    graph.add_node("route_planner", route_planner_node)
    graph.add_node("last_mile", last_mile_node)
    graph.add_node("scoring", scoring_node)
    graph.add_node("next_bus", next_bus_node)
    graph.add_node("decision", decision_node)

    graph.add_edge(START, "conversation")
    graph.add_conditional_edges(
        "conversation",
        route_after_conversation,
        {"route_planner": "route_planner", END: END},
    )
    graph.add_edge("route_planner", "last_mile")
    graph.add_edge("last_mile", "scoring")
    graph.add_edge("scoring", "next_bus")
    graph.add_edge("next_bus", "decision")
    graph.add_edge("decision", END)

    return graph.compile()


def run(
    payload: PlanRequest | dict,
    model_client: ModelClient | None = None,
) -> FinalResponse:
    """Agent 1 entry point: execute Agents 2 -> 7 via LangGraph StateGraph."""
    req = payload if isinstance(payload, PlanRequest) else PlanRequest.model_validate(payload)
    client = model_client or ModelClient()
    t0 = time.perf_counter()

    compiled = _build_graph(client)
    final_state: OrchestratorState = compiled.invoke(
        {
            "request": req,
            "warnings": [],
            "model_versions": {},
            "status": "ok",
            "start_perf": t0,
        }
    )

    latency_ms = max(0, round((time.perf_counter() - t0) * 1000))
    warnings = list(final_state.get("warnings", []))
    if latency_ms > LATENCY_BUDGET_MS:
        warnings = _append_warnings(warnings, ["latency_budget_exceeded"])

    parsed = final_state.get("parsed_request")
    lang = parsed.language if parsed is not None else (req.language_hint or "en")

    if final_state.get("status") == "clarify":
        clar_q = final_state.get("clarification_question") or "Please provide origin and destination."
        return FinalResponse(
            request_id=req.request_id,
            language=lang,
            status="clarify",
            clarification_question=clar_q,
            explanation_text=clar_q,
            warnings=warnings,
            model_versions=final_state.get("model_versions", {}),
            latency_ms=latency_ms,
        )

    enriched = final_state.get("enriched_journeys", [])
    scored = final_state.get("scored_journeys", [])
    nb_out = final_state.get("next_bus_output")
    dec_out = final_state.get("decision_output")

    journeys_by_id = {j.journey_id: j for j in enriched}
    scored_by_id = {sj.journey_id: sj for sj in scored}

    recommendations: list[RecommendationItem] = []
    if dec_out is not None:
        for ranked in dec_out.ranked:
            j = journeys_by_id.get(ranked.journey_id)
            sj = scored_by_id.get(ranked.journey_id)
            if j is not None and sj is not None:
                scoped_id = f"{req.request_id}_{j.journey_id}"
                scoped_journey = j.model_copy(update={"journey_id": scoped_id})
                recommendations.append(
                    RecommendationItem(
                        rank=ranked.rank,
                        score=ranked.score,
                        journey=scoped_journey,
                        metrics=sj.metrics,
                        reasons=ranked.reasons,
                    )
                )

    scoped_removed = (
        [
            r.model_copy(update={"journey_id": f"{req.request_id}_{r.journey_id}"})
            for r in dec_out.removed
        ]
        if dec_out is not None
        else []
    )

    scoped_facts = dict(dec_out.facts) if dec_out is not None else {}
    if isinstance(scoped_facts.get("journey_id"), str) and scoped_facts["journey_id"]:
        scoped_facts["journey_id"] = f"{req.request_id}_{scoped_facts['journey_id']}"

    return FinalResponse(
        request_id=req.request_id,
        language=dec_out.language if dec_out is not None else lang,
        status="ok",
        decision_status=dec_out.status if dec_out is not None else "unavailable",
        recommendations=recommendations,
        removed=scoped_removed,
        next_bus_advice=nb_out.next_bus_advice if nb_out is not None else None,
        what_if=nb_out.what_if if nb_out is not None else [],
        latest_safe_departure=nb_out.latest_safe_departure if nb_out is not None else None,
        explanation_text=dec_out.explanation_text if dec_out is not None else "",
        facts=scoped_facts,
        audio_url=None,
        warnings=warnings,
        model_versions=final_state.get("model_versions", {}),
        latency_ms=latency_ms,
    )
