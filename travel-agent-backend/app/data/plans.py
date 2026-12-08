"""plan_requests, plan_results and model_call_log for POST /v1/plan (Backend Guide section 6).

Safe retry (step 2): only a finished **ok** plan is replayed. A stored clarify or error is not:
    clarify  the same request_id comes back carrying the user's answer (section 8, step 2)
    error    the app's Retry button resends the same request_id (Frontend guide section 8), and
             replaying "OTP down" would make Retry useless
so those run again and their rows are overwritten (upsert). A request_id that belongs to another
user is refused (409) instead of leaking that user's plan.

plan_results keeps the response and every evaluated journey ({journey_id: Journey}) for 24 h, so
POST /v1/book can load the journey by request_id and journey_id until it expires.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.model_client import ModelResult
from app.core.errors import AppError
from app.data.models import ModelCallLog
from app.data.models import PlanRequest as PlanRequestRow
from app.data.models import PlanResult as PlanResultRow
from app.schemas.journey import Journey
from app.schemas.request import ParsedRequest, PlanRequest
from app.schemas.response import FinalResponse

RESULT_TTL = timedelta(hours=24)


async def finished_response(
    session: AsyncSession, request_id: str, user_id: str, now: datetime
) -> FinalResponse | None:
    """The stored ok response for this request_id, or None when the plan must (re)run."""
    row = await session.get(PlanRequestRow, request_id)
    if row is None:
        return None
    if row.user_id != user_id:
        raise AppError(
            "This request_id was already used. Create a new one for a new plan.",
            code="conflict",
            status_code=409,
        )
    if row.status != "ok":
        return None
    result = await session.get(PlanResultRow, request_id)
    if result is None or result.expires_at <= now:
        return None
    return FinalResponse.model_validate(result.response)


def _upsert(table: Any, values: dict[str, Any], *, is_sqlite: bool = False) -> Any:
    if is_sqlite:
        stmt = sqlite_insert(table).values(**values)
        changed = {k: stmt.excluded[k] for k in values if k != "request_id"}
        return stmt.on_conflict_do_update(index_elements=["request_id"], set_=changed)
    pg_stmt = pg_insert(table).values(**values)
    pg_changed = {k: pg_stmt.excluded[k] for k in values if k != "request_id"}
    return pg_stmt.on_conflict_do_update(index_elements=["request_id"], set_=pg_changed)


async def save_plan(
    session: AsyncSession,
    *,
    request: PlanRequest,
    user_id: str,
    response: FinalResponse,
    parsed: ParsedRequest | None,
    journeys: Sequence[Journey],
    calls: Sequence[ModelResult],
    now: datetime,
) -> None:
    """One transaction: plan_requests + plan_results (upserts) and the model_call_log rows."""
    bind = session.get_bind()
    is_sqlite = bind is not None and bind.dialect.name == "sqlite"
    async with session.begin():
        await session.execute(
            _upsert(
                PlanRequestRow,
                {
                    "request_id": request.request_id,
                    "user_id": user_id,
                    "input_type": request.input_type,
                    "language": str(response.language),
                    "parsed_request": parsed.model_dump(mode="json") if parsed else None,
                    "status": response.status,
                    "latency_ms": response.latency_ms,
                    "warnings": list(response.warnings),
                },
                is_sqlite=is_sqlite,
            )
        )
        await session.execute(
            _upsert(
                PlanResultRow,
                {
                    "request_id": request.request_id,
                    "response": response.model_dump(mode="json", by_alias=True),
                    "journeys": {
                        j.journey_id: j.model_dump(mode="json", by_alias=True) for j in journeys
                    },
                    "expires_at": now + RESULT_TTL,
                },
                is_sqlite=is_sqlite,
            )
        )
        session.add_all(
            ModelCallLog(
                request_id=request.request_id,
                model=call.model,
                model_version=call.model_version,
                used_stub=call.used_stub,
                latency_ms=call.latency_ms,
                error=call.error,
            )
            for call in calls
            if call.items  # an empty batch is not a call
        )
