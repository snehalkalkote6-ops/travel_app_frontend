"""Run the full LangGraph orchestrator (Agent 1) in form mode on real OTP and print the response.

    docker compose up -d otp postgres
    python scripts/try_orchestrator.py                 # both cases below
    python scripts/try_orchestrator.py --case comfort  # only the crowd-weight 0.4 case
    python scripts/try_orchestrator.py --lang mr       # Marathi explanation and stops
    python scripts/try_orchestrator.py --verbose       # also the app log (model calls, fallbacks)

The request is what the app sends from the form screen (open item O1): Hinjewadi Phase 1 ->
Swargate, departing after 08:15 (morning peak) on the next weekday, max_cost_inr 100, arrive_by
10:30 that day. Two cases:
    default   no slider weights: the app's default profile (crowd weight 0.15)
    comfort   slider weights with crowd 0.4 (time 0.15, cost 0.15, safety 0.10, walk 0.10,
              on_time 0.10): the user cares about a less crowded bus, so the next-bus rule's
              crowd-weight condition holds easily and "wait" is possible when bus 1 is High
Both cases share one set of clients, as the API does: after the ML server fails to connect, the
model client answers from the stubs for 30 s instead of waiting again.
Clients and budgets come from .env: real OTP, models as USE_STUB_* says, the section 12 node
timeouts and the 1.8 s deadline. Postgres is used for headways, holidays, accessibility tags and
stop names when it answers; without it the graph runs anyway.

Printed per case: status (and the error or clarification), the ranked recommendations (rank,
modes, routes, p50 minutes, cost, score, reason codes), removed journeys with their reason, the
next-bus advice (decision, reason_code and the rule's own reason, bus 1 and bus 2 with their
crowd levels, extra_wait_min, p_on_time_if_wait), the what-if rows (each offset with time, cost,
crowd and p_on_time), latest_safe_departure, the explanation, the warning codes, and each node's
time in ms plus latency_ms.

While there are no live bus positions, reason_code is always estimate_from_schedule; the rule's
own reason (next_bus_rule.RULE_CODES, e.g. bus_not_crowded) is printed next to it.

To see the one fatal case, stop OTP and run again: status error with a retry message.
    docker compose stop otp && python scripts/try_orchestrator.py; docker compose start otp

Exit code 0 when every case has status ok, 1 otherwise.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker  # noqa: E402

from app.agents.orchestrator import Deps, Outcome, execute, open_deps  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.logging import setup_logging  # noqa: E402
from app.data import db  # noqa: E402
from app.schemas.common import IST, TRANSIT_MODES, Place, Weights  # noqa: E402
from app.schemas.request import PlanRequest  # noqa: E402
from app.schemas.response import FinalResponse, NextBusAdvice, NextBusOption  # noqa: E402

HINJEWADI = Place(name="Hinjewadi Phase 1", lat=18.5913, lon=73.7389)
SWARGATE = Place(name="Swargate", lat=18.5018, lon=73.8636)
BUDGET_INR = 100
ARRIVE_BY = time(10, 30)
DEPART_AFTER = time(8, 15)  # inside the Pune morning peak (08:00-11:00)
# graph order, for printing the timings
NODE_ORDER = ("parse_form", "conversation", "route_planner", "last_mile", "transit_scoring",
              "finish_scoring", "next_bus_what_if", "decision", "display")  # fmt: skip


@dataclass(frozen=True)
class Case:
    name: str
    title: str
    weights: Weights | None  # slider values (ui_overrides.weights); None = app default profile


CASES = (
    Case("default", "default weights (crowd 0.15)", None),
    Case(
        "comfort",
        "crowd weight 0.4 (cares about a less crowded bus)",
        Weights(time=0.15, cost=0.15, safety=0.10, crowd=0.40, walk=0.10, on_time=0.10),
    ),
)


def next_weekday(today: date) -> date:
    day = today
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


def form_request(day: date, lang: str, case: Case = CASES[0]) -> PlanRequest:
    depart = datetime.combine(day, DEPART_AFTER, tzinfo=IST)
    weights = case.weights.model_dump() if case.weights is not None else None
    return PlanRequest.model_validate(
        {
            "request_id": f"r_try_orchestrator_{case.name}",
            "input_type": "form",
            "language_hint": lang,
            "now": depart,
            "ui_overrides": {"weights": weights},
            "form": {
                "origin": HINJEWADI.model_dump(),
                "destination": SWARGATE.model_dump(),
                "depart_after": depart,
                "constraints": {
                    "max_cost_inr": BUDGET_INR,
                    "arrive_by": datetime.combine(day, ARRIVE_BY, tzinfo=IST),
                },
            },
        }
    )


@asynccontextmanager
async def database() -> AsyncIterator[async_sessionmaker[AsyncSession] | None]:
    """A sessionmaker when Postgres answers, else None (the graph runs without it)."""
    engine = db.make_engine(get_settings().database_url)  # pooled, as in the app
    try:
        check = await db.check_postgres(engine)
        if not check.ok:
            print(f"(database not reachable, running without it: {check.error})")
            yield None
        else:
            yield db.make_sessionmaker(engine)
    finally:
        await engine.dispose()


# --------------------------------------------------------------------------- printing


def hhmm(when: datetime | None) -> str:
    return "-" if when is None else f"{when.astimezone(IST):%H:%M}"


def bus_line(label: str, bus: NextBusOption | None) -> str:
    if bus is None:
        return f"  {label}:             (no later departure known)"
    name = bus.route_short_name or bus.trip_id.split(":")[-1]
    return (
        f"  {label}:             Bus {name} ({bus.trip_id}) in {bus.arrives_in_min:.0f} min, "
        f"crowd {bus.crowd_level!s}, seat chance {bus.seat_chance:.2f}"
    )


def print_next_bus(advice: NextBusAdvice | None, rule_code: str | None) -> None:
    print("\nnext_bus_advice:")
    if advice is None:
        print("  (none: the plan has no bus or train, or the step fell back; see warnings)")
        return
    print(f"  decision:          {advice.decision}")
    print(f"  reason_code:       {advice.reason_code}  (rule's own reason: {rule_code or '-'})")
    print(bus_line("bus 1", advice.buses[0] if advice.buses else None))
    print(bus_line("bus 2", advice.buses[1] if len(advice.buses) > 1 else None))
    for n, bus in enumerate(advice.buses[2:], start=3):
        print(f"  (bus {n}:            in {bus.arrives_in_min:.0f} min, crowd {bus.crowd_level!s})")
    print(f"  extra_wait_min:    {advice.extra_wait_min:g}")
    p = advice.p_on_time_if_wait
    print(f"  p_on_time_if_wait: {'-' if p is None else f'{p:.2f}'}")


def print_what_if(response: FinalResponse) -> None:
    print("\nwhat_if:")
    if not response.what_if:
        print("  (none)")
    else:
        print(f"  {'offset':14} {'depart':6} {'min':>5} {'cost':>7}  {'crowd':7} {'p_on_time':>9}")
        for row in response.what_if:
            cost = f"Rs {row.cost_inr:g}"
            print(
                f"  {row.label:14} {hhmm(row.depart):6} {row.time_min:5.0f} {cost:>7}  "
                f"{row.crowd_level!s:7} {row.p_on_time:9.2f}"
            )
    print(f"latest_safe_departure: {hhmm(response.latest_safe_departure)}")


def print_response(
    response: FinalResponse, timings: dict[str, int], rule_code: str | None = None
) -> None:
    print(f"status: {response.status}")
    if response.error is not None:
        print(f"error:  {response.error.code}: {response.error.message}")
    if response.clarification_question:
        print(f"clarification_question: {response.clarification_question}")

    if response.recommendations:
        print("\nrecommendations:")
        head = f"{'rank':4} {'modes':22} {'routes':8} {'min':>5} {'cost':>7} {'score':>6}"
        print(f"  {head}  reasons")
        for rec in response.recommendations:
            legs = rec.journey.legs
            modes = ">".join(str(leg.mode) for leg in legs)
            routes = ",".join(
                leg.route_short_name or (leg.route_id or "?").split(":")[-1]
                for leg in legs
                if str(leg.mode) in TRANSIT_MODES
            )
            m = rec.metrics
            cost = f"Rs {m.total_cost_inr:g}{'*' if m.cost_is_estimate else ''}"
            print(
                f"  {rec.rank:<4} {modes:22} {routes or '-':8} {m.time_min_p50:5.0f} {cost:>7} "
                f"{rec.score:6.3f}  {', '.join(rec.reasons) or '-'}"
            )
        print("  * = cost is an estimate")

    print("\nremoved:")
    for gone in response.removed:
        print(f"  {gone.journey_id:18} {gone.reason}")
    if not response.removed:
        print("  (none)")

    if response.status == "ok":
        print_next_bus(response.next_bus_advice, rule_code)
        print_what_if(response)

    print(f"\nexplanation_text: {response.explanation_text}")
    print(f"warnings: {', '.join(response.warnings) or '(none)'}")

    print("\ntimings (ms):")
    ran = [n for n in NODE_ORDER if n in timings] + sorted(set(timings) - set(NODE_ORDER))
    for node in ran:
        print(f"  {node:18} {timings[node]:5}")
    print(f"  {'latency_ms':18} {response.latency_ms:5}  (whole request, end to end)")


async def run_case(case: Case, day: date, lang: str, deps: Deps) -> Outcome:
    print(
        f"=== case {case.name}: {HINJEWADI.name} -> {SWARGATE.name}, depart after "
        f"{day:%a %Y-%m-%d} {DEPART_AFTER:%H:%M}, budget Rs {BUDGET_INR}, arrive by "
        f"{ARRIVE_BY:%H:%M}, {case.title}, language {lang}\n"
    )
    outcome = await execute(form_request(day, lang, case), deps=deps)
    parsed = outcome.parsed
    if parsed is not None and not parsed.needs_clarification:
        threshold = get_settings().crowd_weight_threshold
        print(f"crowd weight used: {parsed.weights.crowd:.2f} (threshold {threshold:g})\n")
    print_response(outcome.response, outcome.timings, outcome.next_bus_rule)
    return outcome


async def main_async(lang: str, cases: tuple[Case, ...]) -> int:
    day = next_weekday(date.today())
    outcomes: list[Outcome] = []
    async with database() as sessions:
        with open_deps(sessions=sessions) as deps:  # one set of clients for every case
            for n, case in enumerate(cases):
                if n:
                    print()
                outcomes.append(await run_case(case, day, lang, deps))
    return 0 if all(o.response.status == "ok" for o in outcomes) else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the orchestrator graph on real OTP.")
    parser.add_argument("--lang", choices=("en", "hi", "mr"), default="en")
    parser.add_argument(
        "--case", choices=[c.name for c in CASES], help="run only this case (default: all)"
    )
    parser.add_argument("--verbose", action="store_true", help="print the INFO log too")
    args = parser.parse_args(argv)
    setup_logging("INFO" if args.verbose else "WARNING")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Hindi / Marathi on a Windows console
    cases = tuple(c for c in CASES if args.case in (None, c.name))
    return asyncio.run(main_async(args.lang, cases))


if __name__ == "__main__":
    raise SystemExit(main())
