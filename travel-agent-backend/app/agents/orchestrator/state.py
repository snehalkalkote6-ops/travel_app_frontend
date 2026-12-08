"""Orchestrator state (Backend Guide section 8): one dict per request, passed between the nodes.

Each node returns only the keys it changes; LangGraph merges them into the state. `warnings` and
`timings` have reducers because the two parallel branches (Last-mile and transit scoring) write
them in the same step: warnings are appended without repeats, timings are merged.

Keys from the guide: request, parsed, candidates, enriched, scored, next_bus, what_if, decision,
warnings, timings, deadline. Four more carry results between steps:
    transit_scores         the transit-scoring branch's crowd/delay answers and database context,
                           used by finish_scoring and next_bus_what_if
    latest_safe_departure  Agent 6's latest departure that still meets min_p_on_time
    next_bus_rule          the next-bus rule's own reason code (not in the response: there
                           reason_code says estimate_from_schedule while no live data exists)
    error                  set when no candidate journey exists at all (status error)
    listened               the listen node's result: what the parser reads (transcript and/or
                           English translation) for voice and Devanagari text
    audio_url              the spoken reply (relative signed URL), when voice replies are on
    started                time.perf_counter() at the start; TOTAL_DEADLINE_MS counts from it
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, TypedDict

from app.agents.decision import DecisionResult
from app.agents.scoring import TransitAnswers
from app.schemas.journey import Journey
from app.schemas.request import ParsedRequest, PlanRequest
from app.schemas.response import ErrorBody, NextBusAdvice, WhatIfOption
from app.schemas.scoring import ScoredJourney


def add_warnings(left: list[str], right: list[str]) -> list[str]:
    """Reducer: keep the order, never repeat a code."""
    out = list(left)
    for code in right:
        if code not in out:
            out.append(code)
    return out


def merge_timings(left: dict[str, int], right: dict[str, int]) -> dict[str, int]:
    """Reducer: node name -> milliseconds."""
    return {**left, **right}


@dataclass(frozen=True)
class Listened:
    """Agent 2 steps 1-2 (ASR, translation) for the parser."""

    parser_text: str  # the English translation, else what the user said / typed
    transcript: str | None  # voice only: what the ASR heard, in the user's script
    language: str  # the spoken or written language (en, hi, mr)
    translated: bool


class OrchestratorState(TypedDict):
    request: PlanRequest
    parsed: ParsedRequest | None  # None until parsed; needs_clarification stops the graph
    candidates: list[Journey]  # Route planner output (10-30)
    enriched: list[Journey]  # after Last-mile (door to door, auto variants); display fields last
    transit_scores: TransitAnswers | None
    scored: list[ScoredJourney]
    next_bus: NextBusAdvice | None
    what_if: list[WhatIfOption]
    latest_safe_departure: datetime | None
    next_bus_rule: str | None
    decision: DecisionResult | None
    warnings: Annotated[list[str], add_warnings]
    timings: Annotated[dict[str, int], merge_timings]
    deadline: float  # time.perf_counter() value after which optional work is skipped
    error: ErrorBody | None
    listened: Listened | None
    audio_url: str | None
    started: float


def initial_state(
    request: PlanRequest, deadline: float, started: float | None = None
) -> OrchestratorState:
    return OrchestratorState(
        request=request,
        parsed=None,
        candidates=[],
        enriched=[],
        transit_scores=None,
        scored=[],
        next_bus=None,
        what_if=[],
        latest_safe_departure=None,
        next_bus_rule=None,
        decision=None,
        warnings=[],
        timings={},
        deadline=deadline,
        error=None,
        listened=None,
        audio_url=None,
        started=started if started is not None else deadline,
    )
