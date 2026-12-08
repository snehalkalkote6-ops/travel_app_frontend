"""Agent 1, Orchestrator: the LangGraph state graph for one /v1/plan request (Backend Guide 8).

    START -> input_type form:        parse_form (ParsedRequest built in code)
             input_type text, voice: listen (ASR; Devanagari -> English) -> voice not
                                     understood? -----------------------> END (status clarify)
                                     -> conversation (LLM parse, places)
      -> needs_clarification? ------------------------------------------> END (status clarify)
      -> route_planner
      -> no candidate journey at all? ----------------------------------> END (status error)
      -> last_mile | transit_scoring     (in parallel; finish_scoring waits for both)
      -> finish_scoring -> next_bus_what_if -> decision
      -> explain | display               (in parallel)
      -> speak (the explanation as audio when voice replies are on) -> END

    response = await run(plan_request, deps=...)          # FinalResponse
    outcome = await execute(plan_request, deps=...)       # + parsed, journeys, timings

Every node is wrapped by timing.guarded (own timeout, fallback, warning code, timings[name]);
next_bus_what_if and display are optional and skipped after the 1.8 s global deadline. The graph
is compiled once, without a checkpointer (the state lives for one request); clients, database and
the user's defaults reach the nodes as config["configurable"]["deps"].
"""

from __future__ import annotations

import logging
import time
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from functools import cache
from typing import Any

# The package __init__ imports _compat (the ormsgpack shim) before this module loads langgraph.
from langgraph.graph import END, START, StateGraph

from app.agents.orchestrator.deps import Deps, open_deps
from app.agents.orchestrator.nodes import NODES, door_to_door
from app.agents.orchestrator.response import build_response
from app.agents.orchestrator.state import OrchestratorState, initial_state
from app.agents.orchestrator.timing import ms_since
from app.core.logging import bind_request_id, request_id_var
from app.schemas.journey import Journey
from app.schemas.request import ParsedRequest, PlanRequest
from app.schemas.response import ErrorBody, FinalResponse

log = logging.getLogger(__name__)

FORK = ["last_mile", "transit_scoring"]


def _after_start(state: OrchestratorState) -> str:
    return "parse_form" if state["request"].input_type == "form" else "listen"


def _after_listen(state: OrchestratorState) -> str:
    return END if state["parsed"] is not None else "conversation"  # voice not understood


def _after_parse(state: OrchestratorState) -> str:
    parsed = state["parsed"]
    if parsed is None or parsed.needs_clarification:
        return END
    return "route_planner"


def _after_route_planner(state: OrchestratorState) -> list[str] | str:
    if state["error"] is not None or not state["candidates"]:
        return END
    return FORK


def build_graph() -> Any:
    graph = StateGraph(OrchestratorState)
    for name, node in NODES.items():
        graph.add_node(name, node)  # type: ignore[call-overload]

    graph.add_conditional_edges(START, _after_start, ["parse_form", "listen"])
    graph.add_conditional_edges("listen", _after_listen, ["conversation", END])
    for parser in ("parse_form", "conversation"):
        graph.add_conditional_edges(parser, _after_parse, ["route_planner", END])
    graph.add_conditional_edges("route_planner", _after_route_planner, [*FORK, END])
    graph.add_edge(FORK, "finish_scoring")  # waits for both branches
    graph.add_edge("finish_scoring", "next_bus_what_if")
    graph.add_edge("next_bus_what_if", "decision")
    for side in ("explain", "display"):  # the LLM's wording never delays the display names
        graph.add_edge("decision", side)
    graph.add_edge(["explain", "display"], "speak")  # speaks the final explanation text
    graph.add_edge("speak", END)
    return graph.compile()


@cache
def compiled_graph() -> Any:
    return build_graph()


@dataclass
class Outcome:
    """Everything the API stores about one run (execute); run() returns only the response."""

    response: FinalResponse
    parsed: ParsedRequest | None = None
    journeys: list[Journey] = field(default_factory=list)  # door to door, display fields filled
    timings: dict[str, int] = field(default_factory=dict)  # node -> ms
    next_bus_rule: str | None = None  # the rule's own reason (next_bus_rule.RULE_CODES)


async def execute(request: PlanRequest, *, deps: Deps | None = None) -> Outcome:
    """Run the graph for one request. Never raises: a crash becomes status error."""
    started = time.perf_counter()
    token = bind_request_id(request.request_id)
    try:
        holder: AbstractContextManager[Deps] = open_deps() if deps is None else nullcontext(deps)
        with holder as d:
            state0 = initial_state(request, started + d.budgets.deadline_s, started)
            final: OrchestratorState = await compiled_graph().ainvoke(
                state0, config={"configurable": {"deps": d}}
            )
        response = build_response(final, ms_since(started))
        log.info(
            "orchestrator status=%s latency_ms=%d timings=%s warnings=%s",
            response.status,
            response.latency_ms,
            final["timings"],
            final["warnings"],
        )
        return Outcome(
            response,
            final["parsed"],
            door_to_door(final),
            dict(final["timings"]),
            final["next_bus_rule"],
        )
    except Exception:  # noqa: BLE001 - the API always answers in the response format
        log.exception("orchestrator crashed")
        crashed = FinalResponse(
            request_id=request.request_id,
            language=request.language_hint or "en",
            status="error",
            error=ErrorBody(code="internal_error", message="Something went wrong. Please retry."),
            latency_ms=ms_since(started),
        )
        return Outcome(crashed)
    finally:
        request_id_var.reset(token)


async def run(
    request: PlanRequest, *, deps: Deps | None = None, timings: dict[str, int] | None = None
) -> FinalResponse:
    """execute() returning only the response.

    `timings`, when given, receives the milliseconds of every node that ran (not part of the
    response contract; for logs and scripts).
    """
    outcome = await execute(request, deps=deps)
    if timings is not None:
        timings.update(outcome.timings)
    return outcome.response
