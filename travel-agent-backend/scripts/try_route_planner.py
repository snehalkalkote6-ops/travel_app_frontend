"""Run Route planner (Agent 3) -> Last-mile (Agent 4) -> Scoring (Agent 5) -> Decision (Agent 7)
on real OTP, departing after 08:15 on the next weekday, and print the journeys, their first / last
mile, their scores and the decision.

    docker compose up -d otp
    python scripts/try_route_planner.py                      # both demo cases below
    python scripts/try_route_planner.py --from 18.5590,73.7868 --to 18.5018,73.8636 --max-walk 300
    python scripts/try_route_planner.py --max-walk 500        # demo cases with another limit

Demo cases
    1. Hinjewadi Phase 1 -> Swargate with budget Rs 100, arrive by 10:30, max_walk_m 800 and the
       app's default weights; this case also runs the Decision agent.
    2. Baner -> Swargate with max_walk_m 300: Baner has no bus in the demo GTFS, so the first
       walk to the 125 at Aundh is long and the Last-mile agent adds an auto variant.

--from / --to are "lat,lon" and go together; --max-walk is metres (the user's max_walk_m);
--budget is rupees and --arrive-by HH:MM (a custom trip always runs the Decision agent).
Table 1, journeys: dep/arr door to door, "board" = when the bus leaves the stop, "next" = the next
buses on the same legs. Table 2, first and last mile: mode, distance_m, wait_p50_min, fare_inr
(the mile's cost_inr) and is_estimate. Table 3, scores: time_min_p50 / p90, total_cost_inr
(* = estimate), crowd_level and crowd_score, seat_chance, safety_score, walk_m, p_on_time and the
models used (their model_versions are listed under the table), then the case's warning codes.
Scoring reads headways and holidays from Postgres when it is reachable, and runs without them
(unknown gaps, no holiday) when it is not. Decision: the removed journeys with reason codes, the
ranked list (rank, score, reason codes) and the template explanation in en, hi and mr.

Exit code 1 when OTP is down, a point is outside the service area, or a case found nothing.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.agents import decision, last_mile, route_planner, scoring  # noqa: E402
from app.agents.route_planner.dedupe import walk_m  # noqa: E402
from app.clients.model_client import ModelClient  # noqa: E402
from app.clients.routing_client import RoutingClient  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.errors import AppError  # noqa: E402
from app.data import db  # noqa: E402
from app.schemas.common import (  # noqa: E402
    DEFAULT_MAX_WALK_M,
    DEFAULT_WEIGHTS,
    IST,
    TRANSIT_MODES,
    Constraints,
    Place,
)
from app.schemas.journey import Journey, MileLeg  # noqa: E402
from app.schemas.request import ParsedRequest  # noqa: E402
from app.schemas.scoring import ScoredJourney  # noqa: E402

HINJEWADI = Place(name="Hinjewadi Phase 1", lat=18.5913, lon=73.7389)
BANER = Place(name="Baner", lat=18.5590, lon=73.7868)
SWARGATE = Place(name="Swargate", lat=18.5018, lon=73.8636)


@dataclass(frozen=True)
class Case:
    origin: Place
    destination: Place
    max_walk_m: int | None = None  # None = the user stated nothing: app default applies
    max_cost_inr: float | None = None
    arrive_by: time | None = None  # on the travel day
    decide: bool = False  # also run the Decision agent


DEMOS = (
    Case(
        HINJEWADI, SWARGATE, max_walk_m=800, max_cost_inr=100, arrive_by=time(10, 30), decide=True
    ),  # fmt: skip
    Case(BANER, SWARGATE, max_walk_m=300),
)


# --------------------------------------------------------------------------- arguments


def lat_lon(name: str) -> Callable[[str], Place]:
    """argparse type: "lat,lon" -> Place called `name`."""

    def parse(value: str) -> Place:
        try:
            lat, lon = (float(part) for part in value.split(","))
            return Place(name=name, lat=lat, lon=lon)
        except ValueError as exc:  # wrong format or out of range (pydantic ValidationError)
            raise argparse.ArgumentTypeError(
                f"expected lat,lon such as 18.5590,73.7868: {exc}"
            ) from exc

    return parse


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Route planner -> Last-mile on real OTP.")
    parser.add_argument("--from", dest="origin", type=lat_lon("Origin"), metavar="LAT,LON")
    parser.add_argument("--to", dest="destination", type=lat_lon("Destination"), metavar="LAT,LON")
    parser.add_argument("--max-walk", dest="max_walk", type=int, metavar="M",
                        help="max_walk_m in metres (default: 800 m app default)")  # fmt: skip
    parser.add_argument("--budget", type=float, metavar="RS", help="max_cost_inr (custom trip)")
    parser.add_argument("--arrive-by", dest="arrive_by", type=hh_mm, metavar="HH:MM",
                        help="arrive_by on the travel day (custom trip)")  # fmt: skip
    args = parser.parse_args(argv)
    if (args.origin is None) != (args.destination is None):
        parser.error("--from and --to go together")
    if args.max_walk is not None and args.max_walk < 0:
        parser.error("--max-walk must be 0 or more")
    return args


def cases(args: argparse.Namespace) -> list[Case]:
    if args.origin is not None:
        return [
            Case(args.origin, args.destination, args.max_walk, args.budget, args.arrive_by, True)
        ]
    if args.max_walk is not None:
        return [replace(c, max_walk_m=args.max_walk) for c in DEMOS]
    return list(DEMOS)


def hh_mm(value: str) -> time:
    try:
        hours, minutes = (int(part) for part in value.split(":"))
        return time(hours, minutes)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"expected HH:MM such as 10:30: {exc}") from exc


# --------------------------------------------------------------------------- printing


def next_weekday(today: date) -> date:
    day = today
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


def request(case: Case, depart_after: datetime) -> ParsedRequest:
    return ParsedRequest(
        request_id="r_try_route_planner",
        language="en",
        origin=case.origin,
        destination=case.destination,
        depart_after=depart_after,
        constraints=Constraints(
            max_walk_m=case.max_walk_m,
            max_cost_inr=case.max_cost_inr,
            arrive_by=(
                datetime.combine(depart_after.date(), case.arrive_by, tzinfo=IST)
                if case.arrive_by
                else None
            ),
        ),
        weights=DEFAULT_WEIGHTS,
        confidence=1.0,
    )


def journey_row(journey: Journey) -> str:
    modes = ">".join(str(leg.mode) for leg in journey.legs)
    transit = [leg for leg in journey.legs if str(leg.mode) in TRANSIT_MODES]
    routes = ",".join(leg.route_short_name or leg.route_id or "?" for leg in transit)
    board = f"{transit[0].depart:%H:%M}" if transit else "-"
    nexts = " ".join(f"{nd.depart:%H:%M}" for nd in journey.next_departures)
    return (
        f"{journey.journey_id:16} {modes:16} {routes or '-':7} "
        f"{journey.depart:%H:%M}  {journey.arrive:%H:%M}  {journey.scheduled_total_min:6.1f}  "
        f"{walk_m(journey):6}  {journey.transfers:2}  {board:5}  {nexts or '-'}"
    )


def mile(m: MileLeg | None) -> str:
    """mode, distance_m, wait_p50_min, fare_inr, is_estimate of one first/last mile."""
    if m is None:
        return f"{'-':4} {'':>6} {'':>5} {'':>5} {'':3}"
    return (
        f"{m.mode:4} {m.distance_m:6} {m.wait_p50_min:5.1f} {m.cost_inr:5.0f} "
        f"{'yes' if m.is_estimate else 'no':3}"
    )


def print_case(case: Case, journeys: list[Journey]) -> None:
    print(
        f"{'id':16} {'modes':16} {'routes':7} {'dep':5}  {'arr':5}  {'min':>6}  {'walk_m':>6}  "
        f"tr  {'board':5}  next"
    )
    for journey in journeys:
        print(journey_row(journey))

    head = f"{'mode':4} {'dist_m':>6} {'wait':>5} {'fare':>5} {'est':3}"
    print(f"\n{'id':16} first: {head}   last: {head}   variants")
    for journey in journeys:
        print(
            f"{journey.journey_id:16}        {mile(journey.first_mile)}         "
            f"{mile(journey.last_mile)}   {','.join(journey.variants) or '-'}"
        )
    print(f"{len(journeys)} journey(s)")


async def score(
    journeys: list[Journey], parsed: ParsedRequest, models: ModelClient, warnings: list[str]
) -> list[ScoredJourney]:
    """Scoring agent with a database session when Postgres answers, without one otherwise."""
    engine = db.make_engine(get_settings().database_url, pooled=False)
    try:
        check = await db.check_postgres(engine)
        if not check.ok:
            print(f"(database not reachable, scoring without headways/holidays: {check.error})")
            return await scoring.run(journeys, parsed, models=models, warnings=warnings)
        async with db.make_sessionmaker(engine)() as session:
            return await scoring.run(
                journeys, parsed, session=session, models=models, warnings=warnings
            )
    finally:
        await engine.dispose()


def print_scores(journeys: list[Journey], scored: list[ScoredJourney]) -> None:
    print()
    print(
        f"{'id':16} {'p50':>6} {'p90':>6} {'cost_inr':>9} {'crowd':6} {'score':>5} "
        f"{'seat':>4} {'safety':>6} {'walk_m':>6} {'on_time':>7}  models"
    )
    versions: dict[str, set[str]] = {}
    for sj in scored:
        m = sj.metrics
        cost = f"{m.total_cost_inr:g}{'*' if m.cost_is_estimate else ''}"
        print(
            f"{sj.journey_id:16} {m.time_min_p50:6.1f} {m.time_min_p90:6.1f} {cost:>9} "
            f"{m.crowd_level:6} {m.crowd_score:5.2f} {m.seat_chance:4.2f} {m.safety_score:6.2f} "
            f"{m.walk_m:6} {m.p_on_time:7.2f}  {','.join(sorted(sj.model_versions)) or '-'}"
        )
        for model, version in sj.model_versions.items():
            versions.setdefault(model, set()).add(version)
    print("* = cost is an estimate")
    print("model versions: " + "; ".join(
        f"{model} {', '.join(sorted(v))}" for model, v in sorted(versions.items())
    ))  # fmt: skip
    assert [j.journey_id for j in journeys] == [sj.journey_id for sj in scored]


def print_decision(
    journeys: list[Journey], scored: list[ScoredJourney], parsed: ParsedRequest, models: ModelClient
) -> None:
    """Decision agent once per language: same ranking, explanation in en, hi and mr."""
    results = {
        lang: decision.run(
            scored, journeys, parsed.model_copy(update={"language": lang}), models=models
        )
        for lang in ("en", "hi", "mr")
    }
    result = results["en"]
    print()
    flag = "  (NOTHING PASSED: closest options)" if result.nothing_passed else ""
    print(f"--- decision{flag}")
    print("removed:")
    for gone in result.removed:
        print(f"  {gone.journey_id:16} {gone.reason}")
    if not result.removed:
        print("  (none)")
    if result.pareto_dropped:
        dropped = ", ".join(f"{d} (by {b})" for d, b in result.pareto_dropped)
        print(f"pareto (logged, not in removed): {dropped}")
    print(f"ranked:  (rank model {result.rank_model_version or 'not used'})")
    print(f"  {'rank':4} {'id':16} {'score':>6}  reasons")
    for item in result.ranked:
        print(f"  {item.rank:<4} {item.journey_id:16} {item.score:6.4f}  {', '.join(item.reasons)}")
    if result.notice:
        print(f"notice: {result.notice}")
    for lang, res in results.items():
        print(f"explanation [{lang}]: {res.explanation_text}")


def run_case(case: Case, depart_after: datetime, otp: RoutingClient, models: ModelClient) -> bool:
    limit = case.max_walk_m if case.max_walk_m is not None else DEFAULT_MAX_WALK_M
    origin, dest = case.origin, case.destination
    print(
        f"\n=== {origin.name} ({origin.lat},{origin.lon}) -> {dest.name} ({dest.lat},{dest.lon})"
        f"  max_walk_m {limit}{'' if case.max_walk_m is not None else ' (app default)'}"
        f"  depart after {depart_after:%a %Y-%m-%d %H:%M}"
    )
    if case.max_cost_inr is not None or case.arrive_by is not None:
        budget = f"Rs {case.max_cost_inr:g}" if case.max_cost_inr is not None else "-"
        deadline = case.arrive_by.strftime("%H:%M") if case.arrive_by else "-"
        print(f"    budget {budget}  arrive by {deadline}  weights: app defaults")
    parsed = request(case, depart_after)
    first_call = len(models.calls)
    try:
        candidates = route_planner.run(parsed, client=otp)
        journeys = last_mile.run(candidates, parsed, otp=otp, models=models)
    except AppError as exc:  # OTP down (service_unavailable) or outside_service_area
        print(f"error: {exc.message} (code {exc.code})")
        return False
    print_case(case, journeys)

    warnings: list[str] = []
    scored = asyncio.run(score(journeys, parsed, models, warnings))
    print_scores(journeys, scored)
    for call in models.calls[first_call:]:  # Last-mile's lastmile/fare batches of this case
        warnings.extend(w for w in call.warnings if w not in warnings)
    print(f"warnings: {warnings}")
    if case.decide:
        print_decision(journeys, scored, parsed, models)
    return bool(journeys)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Hindi / Marathi on a Windows console
    depart_after = datetime.combine(next_weekday(date.today()), time(8, 15), tzinfo=IST)
    ok = True
    with RoutingClient() as otp, ModelClient() as models:
        for case in cases(args):
            ok = run_case(case, depart_after, otp, models) and ok
        stubbed = sorted({c.model for c in models.calls if c.used_stub})
        warnings = sorted({w for c in models.calls for w in c.warnings})
    print(f"\nmodels answered by stub: {', '.join(stubbed) or 'none'}; "
          f"warnings: {', '.join(warnings) or 'none'}")  # fmt: skip
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
