"""Latency budget and the node wrapper (Backend Guide sections 8 and 12).

Budget (section 12, configurable in .env):
    conversation                600 ms  target (skipped for form requests). A text parse waits
                                        for the LLM up to LLM_TIMEOUT_MS (1500 ms: no Gemini model
                                        answers under ~1.1 s) plus PLACES_S for the gazetteer,
                                        never past the global deadline
    route planner               400 ms  + one retry of up to 1000 ms when the first OTP call
                                        timed out (cold OTP), never past the global deadline
    last-mile + scoring         500 ms  shared: the parallel fork, then finish_scoring gets what
                                        the slower branch left (at least MIN_STEP_S)
    next-bus and what-if        200 ms
    listen (voice, hi/mr text)          ASR up to ASR_TIMEOUT_MS (3000), translation up to
                                        TRANSLATE_TIMEOUT_MS (1500). Not in the guide's table:
                                        the global deadline starts again after it (DEADLINE_MS
                                        for planning), capped by TOTAL_DEADLINE_MS (5500)
    decision and explanation    300 ms  the rules and the template text; then the explain node
                                        (in parallel with display) may wait for the LLM's
                                        wording up to LLM_TIMEOUT_MS, never past the global
                                        deadline, and not at all with under LLM_EXPLAIN_MIN_MS
                                        left
    display fields (O3)         200 ms  (not in the table: two small Postgres reads; measured
                                        40-100 ms locally, so 100 ms fired on normal requests)
    global deadline            1800 ms  after it, optional nodes are skipped
    speak (voice replies on)            TTS up to TTS_TIMEOUT_MS (2500), cut at TOTAL_DEADLINE_MS

Every node runs through guarded():
1. optional node past the deadline: skipped, its fallback applies;
2. otherwise the body runs under its timeout (an optional node also never runs past the deadline);
3. timeout or ANY exception: logged, the node's fallback runs, its warning code is appended;
4. a fallback that fails too leaves the state unchanged (logged), the warning is still appended;
5. the node's wall time in ms goes into timings[name], fallback included.

Limits of the timeout: synchronous agents (route planner, last-mile, decision) run in a worker
thread. A timeout stops waiting for the thread but cannot kill it; it finishes in the background
and its result is dropped. The HTTP clients' own timeouts (OTP_TIMEOUT_MS, MODEL_TIMEOUT_MS) bound
how long that can take.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from langchain_core.runnables import RunnableConfig

from app.core.config import Settings

if TYPE_CHECKING:
    from app.agents.orchestrator.deps import Deps
    from app.agents.orchestrator.state import OrchestratorState

log = logging.getLogger(__name__)

MIN_STEP_S = 0.15  # finish_scoring always gets at least this, even after a slow fork
PLACES_S = 0.3  # conversation: gazetteer lookups and the Redis draft after the LLM answered

Update = dict[str, Any]
Body = Callable[["OrchestratorState", "Deps"], Awaitable[Update]]
Fallback = Callable[["OrchestratorState", "Deps", BaseException | None], Awaitable[Update]]
TimeoutFn = Callable[["OrchestratorState", "Budgets"], float]
Node = Callable[["OrchestratorState", RunnableConfig], Awaitable[Update]]

# Warning codes the orchestrator adds when a node falls back (additive to open item O5; the app
# shows a generic banner for codes it does not know). The conversation node reuses llm_parse_failed,
# the explain node llm_explain_failed (both in KNOWN_WARNING_CODES).
NODE_WARNING_CODES: tuple[str, ...] = (
    "last_mile_fallback",
    "transit_scoring_fallback",
    "scoring_fallback",
    "next_bus_fallback",
    "decision_fallback",
    "display_fallback",
)


@dataclass(frozen=True)
class Budgets:
    """Timeouts in seconds."""

    conversation_s: float = 0.6
    conversation_llm_s: float = 1.5  # one LLM call (LLM_TIMEOUT_MS)
    explain_llm_s: float = 1.5  # the explanation's LLM call (LLM_TIMEOUT_MS)
    explain_min_s: float = 1.0  # less left before the deadline: template (LLM_EXPLAIN_MIN_MS)
    route_planner_s: float = 0.4
    route_planner_retry_s: float = 1.0
    last_mile_scoring_s: float = 0.5
    next_bus_s: float = 0.2
    decision_s: float = 0.3
    display_s: float = 0.2
    deadline_s: float = 1.8
    asr_s: float = 3.0  # ASR_TIMEOUT_MS
    translate_s: float = 1.5  # TRANSLATE_TIMEOUT_MS
    tts_s: float = 2.5  # TTS_TIMEOUT_MS
    total_s: float = 5.5  # TOTAL_DEADLINE_MS: nothing runs past it

    @classmethod
    def from_settings(cls, cfg: Settings) -> Budgets:
        return cls(
            conversation_s=cfg.budget_conversation_ms / 1000,
            conversation_llm_s=cfg.llm_timeout_ms / 1000,
            explain_llm_s=cfg.llm_timeout_ms / 1000,
            explain_min_s=cfg.llm_explain_min_ms / 1000,
            route_planner_s=cfg.budget_route_planner_ms / 1000,
            route_planner_retry_s=cfg.budget_route_planner_retry_ms / 1000,
            last_mile_scoring_s=cfg.budget_last_mile_scoring_ms / 1000,
            next_bus_s=cfg.budget_next_bus_ms / 1000,
            decision_s=cfg.budget_decision_ms / 1000,
            display_s=cfg.budget_display_ms / 1000,
            deadline_s=cfg.deadline_ms / 1000,
            asr_s=cfg.asr_timeout_ms / 1000,
            translate_s=cfg.translate_timeout_ms / 1000,
            tts_s=cfg.tts_timeout_ms / 1000,
            total_s=cfg.total_deadline_ms / 1000,
        )


def ms_since(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def conversation_llm_timeout(state: OrchestratorState, budgets: Budgets) -> float:
    """How long the LLM may take: LLM_TIMEOUT_MS, cut so the node ends by the global deadline."""
    left = state["deadline"] - time.perf_counter() - PLACES_S
    return max(0.05, min(budgets.conversation_llm_s, left))


def conversation_timeout(state: OrchestratorState, budgets: Budgets) -> float:
    """The conversation node's own limit: the LLM's time plus the place lookups."""
    return conversation_llm_timeout(state, budgets) + PLACES_S


def total_left(state: OrchestratorState, budgets: Budgets) -> float:
    """Seconds until TOTAL_DEADLINE_MS (negative once it has passed)."""
    return state["started"] + budgets.total_s - time.perf_counter()


def after_listening(state: OrchestratorState, budgets: Budgets) -> float:
    """The planning deadline once ASR / translation are done: DEADLINE_MS from now, so the 1.8 s
    budget covers planning only, but never past TOTAL_DEADLINE_MS."""
    return min(time.perf_counter() + budgets.deadline_s, state["started"] + budgets.total_s)


def listen_timeout(state: OrchestratorState, budgets: Budgets) -> float:
    """The listen node's own limit: ASR plus translation, a little over their own limits."""
    return budgets.asr_s + budgets.translate_s + MIN_STEP_S


def speak_timeout(state: OrchestratorState, budgets: Budgets) -> float:
    """The speak node's own limit: a little over the TTS call's (see nodes._speak)."""
    return max(0.0, min(budgets.tts_s, total_left(state, budgets))) + MIN_STEP_S


def explain_llm_timeout(state: OrchestratorState, budgets: Budgets) -> float:
    """What the explanation's LLM call may take: LLM_TIMEOUT_MS, cut at the global deadline.

    Zero or negative once the deadline has passed (explain.word then keeps the template).
    """
    return min(budgets.explain_llm_s, state["deadline"] - time.perf_counter())


def explain_timeout(state: OrchestratorState, budgets: Budgets) -> float:
    """The explain node's own limit: a little over the LLM's, so the LLM's fires first."""
    return max(0.0, explain_llm_timeout(state, budgets)) + MIN_STEP_S


def finish_scoring_timeout(state: OrchestratorState, budgets: Budgets) -> float:
    """What the shared last-mile + scoring row has left after the parallel fork."""
    timings = state["timings"]
    fork_s = max(timings.get("last_mile", 0), timings.get("transit_scoring", 0)) / 1000
    return max(MIN_STEP_S, budgets.last_mile_scoring_s - fork_s)


@dataclass(frozen=True)
class NodeSpec:
    name: str
    timeout: TimeoutFn
    warning: str | None  # appended whenever the fallback is used
    optional: bool = False  # skipped once the global deadline has passed


def deps_of(config: RunnableConfig) -> Deps:
    deps: Deps = (config.get("configurable") or {})["deps"]
    return deps


def guarded(spec: NodeSpec, body: Body, fallback: Fallback) -> Node:
    """Wrap `body` with timeout, fallback, warning code and timing (see the module docstring)."""

    async def node(state: OrchestratorState, config: RunnableConfig) -> Update:
        deps = deps_of(config)
        started = time.perf_counter()
        timeout = spec.timeout(state, deps.budgets)
        failure: BaseException | None = None
        why: str | None = None
        if spec.optional:
            left = state["deadline"] - started
            timeout = min(timeout, left)
            if left <= 0:
                why = "skipped: global deadline passed"
        update: Update = {}
        if why is None:
            try:
                update = await asyncio.wait_for(body(state, deps), timeout)
            except TimeoutError as exc:
                failure, why = exc, f"timeout after {timeout * 1000:.0f} ms"
            except Exception as exc:  # noqa: BLE001 - CLAUDE.md rule 4: fallback, never crash
                failure, why = exc, f"{type(exc).__name__}: {exc}"
                log.error("orchestrator node %s failed", spec.name, exc_info=exc)

        if why is not None:
            log.warning("orchestrator node %s -> fallback (%s)", spec.name, why)
            try:
                update = await fallback(state, deps, failure)
            except Exception as exc:  # noqa: BLE001 - the state stays as it was
                log.error("orchestrator node %s: fallback failed too", spec.name, exc_info=exc)
                update = {}
            if spec.warning:
                update["warnings"] = [*update.get("warnings", []), spec.warning]

        update["timings"] = {spec.name: ms_since(started)}
        return update

    node.__name__ = spec.name
    return node
