"""Final state -> FinalResponse (Document 2, Agent 1 output; the /v1/plan response).

- status clarify: the parse asked a question (or there is no parse at all).
- status error: no candidate journey at all (OTP down, no route, outside the service area).
- status ok: everything else, also when steps fell back (their warning codes say so) and when
  nothing passed the filters (the closest options are ranked).

next_bus_advice gets route_short_name per bus here (O3 display field): the display node, which
looks the names up, runs after Agent 6.
"""

from __future__ import annotations

from app.agents.orchestrator.nodes import door_to_door, language_of
from app.agents.orchestrator.state import OrchestratorState
from app.schemas.journey import Journey
from app.schemas.response import ErrorBody, FinalResponse, NextBusAdvice, Recommendation
from app.utils.i18n import t


def with_route_names(advice: NextBusAdvice | None, journeys: list[Journey]) -> NextBusAdvice | None:
    """Copy the boarding leg's route_short_name onto every bus of the advice that lacks one."""
    if advice is None:
        return None
    names: dict[str, str] = {}
    for journey in journeys:
        board = next((leg for leg in journey.legs if leg.trip_id), None)
        if board is None or not board.route_short_name:
            continue
        for trip_id in [board.trip_id, *(nd.trip_id for nd in journey.next_departures)]:
            if trip_id:
                names.setdefault(trip_id, board.route_short_name)
    buses = [
        bus if bus.route_short_name or bus.trip_id not in names
        else bus.model_copy(update={"route_short_name": names[bus.trip_id]})
        for bus in advice.buses
    ]  # fmt: skip
    return advice.model_copy(update={"buses": buses})


def build_response(state: OrchestratorState, latency_ms: int) -> FinalResponse:
    request, parsed = state["request"], state["parsed"]
    lang = language_of(state)
    common = {
        "request_id": request.request_id,
        "language": lang,
        "warnings": list(state["warnings"]),
        "latency_ms": latency_ms,
    }

    if parsed is None or parsed.needs_clarification:
        question = parsed.clarification_question if parsed is not None else None
        return FinalResponse(
            status="clarify",
            clarification_question=question or t(lang, "clarify.check_form"),
            **common,
        )

    if state["error"] is not None or not state["candidates"]:
        error = state["error"] or ErrorBody(
            code="routing_unavailable", message=t(lang, "error.routing_unavailable")
        )
        return FinalResponse(status="error", error=error, **common)

    journeys = {j.journey_id: j for j in door_to_door(state)}
    scored = {s.journey_id: s for s in state["scored"]}
    result = state["decision"]
    recommendations: list[Recommendation] = []
    if result is not None:
        for item in result.ranked:
            journey, metrics = journeys.get(item.journey_id), scored.get(item.journey_id)
            if journey is None or metrics is None:
                continue
            versions = dict(metrics.model_versions or {})
            if result.rank_model_version:
                versions.setdefault("rank", result.rank_model_version)
            enriched_journey = journey
            if metrics.leg_details:
                updated_legs = []
                for leg in journey.legs:
                    detail = metrics.leg_details.get(leg.leg_id)
                    if detail is None:
                        updated_legs.append(leg)
                    else:
                        leg_crowd, leg_cost = detail
                        update_fields: dict[str, object] = {}
                        if leg_crowd is not None:
                            update_fields["crowd_level"] = leg_crowd
                        if leg_cost is not None:
                            update_fields["cost_inr"] = leg_cost
                        updated_legs.append(
                            leg.model_copy(update=update_fields) if update_fields else leg
                        )
                enriched_journey = journey.model_copy(update={"legs": updated_legs})
            recommendations.append(
                Recommendation(
                    rank=len(recommendations) + 1,
                    score=item.score,
                    journey=enriched_journey,
                    metrics=metrics.metrics,
                    reasons=item.reasons,
                    model_versions=versions or None,
                )
            )
    return FinalResponse(
        status="ok",
        recommendations=recommendations,
        removed=result.removed if result is not None else [],
        next_bus_advice=with_route_names(state["next_bus"], list(journeys.values())),
        what_if=state["what_if"],
        latest_safe_departure=state["latest_safe_departure"],
        explanation_text=result.explanation_text if result is not None else None,
        audio_url=state["audio_url"],
        **common,
    )
