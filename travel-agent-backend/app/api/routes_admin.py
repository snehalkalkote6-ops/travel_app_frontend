"""Admin routes: GET /health (Postgres and Redis) and GET /v1/models/status (versions, stub flags).

POST /internal/live-events: a delay feed (operator, poller) pushes {type: delay, route_id,
delay_min}; the Monitoring agent (Agent 9) writes alerts for the active bookings on that route and
queues FCM pushes (sent after the answer). Service token only (X-Service-Token), never a user's.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.agents.monitoring import agent as monitoring
from app.api.deps import ClockDep, SessionDep, SettingsDep, require_service_token
from app.clients.push_client import push_all
from app.core.config import MODEL_NAMES, Settings, get_settings
from app.data import cache, db
from app.data.registry import read_registry, version_in
from app.schemas.common import IST
from app.schemas.request import LiveEvent
from app.schemas.response import LiveEventResult
from app.stubs import MODEL_VERSIONS

router = APIRouter(tags=["admin"])


class CheckOut(BaseModel):
    ok: bool
    latency_ms: int
    error: str | None = None


class HealthOut(BaseModel):
    status: str  # ok | degraded
    version: str
    time: datetime
    checks: dict[str, CheckOut]


class ModelStatus(BaseModel):
    name: str
    uses_stub: bool
    source: str  # stub | remote
    model_version: str | None
    stub_version: str
    registry_version: str | None = None
    warning_when_stub: str | None = None


class ModelsStatusOut(BaseModel):
    model_base_url: str
    timeout_ms: int
    registry_path: str
    registry_found: bool
    models: list[ModelStatus]


@router.get("/health", response_model=HealthOut, responses={503: {"model": HealthOut}})
async def health(
    request: Request, settings: Annotated[Settings, Depends(get_settings)]
) -> JSONResponse:
    pg, rd = await asyncio.gather(
        db.check_postgres(request.app.state.engine), cache.check_redis(request.app.state.redis)
    )
    checks = {"postgres": pg, "redis": rd}
    all_ok = all(c.ok for c in checks.values())
    body = HealthOut(
        status="ok" if all_ok else "degraded",
        version=settings.app_version,
        time=datetime.now(IST),
        checks={
            k: CheckOut(ok=c.ok, latency_ms=c.latency_ms, error=c.error) for k, c in checks.items()
        },
    )
    return JSONResponse(status_code=200 if all_ok else 503, content=body.model_dump(mode="json"))


@router.get("/v1/models/status", response_model=ModelsStatusOut)
def models_status(settings: Annotated[Settings, Depends(get_settings)]) -> ModelsStatusOut:
    from app.clients.model_client import STUB_WARNING  # local import keeps startup light

    registry = read_registry(settings.registry_path)
    models: list[ModelStatus] = []
    for name in MODEL_NAMES:
        uses_stub = settings.use_stub(name)
        registry_version = version_in(registry, name)  # registry stores "v0.1.0-rules"
        models.append(
            ModelStatus(
                name=name,
                uses_stub=uses_stub,
                source="stub" if uses_stub else "remote",
                model_version=MODEL_VERSIONS[name] if uses_stub else registry_version,
                stub_version=MODEL_VERSIONS[name],
                registry_version=registry_version,
                warning_when_stub=STUB_WARNING[name],
            )
        )
    return ModelsStatusOut(
        model_base_url=settings.model_base_url,
        timeout_ms=settings.model_timeout_ms,
        registry_path=settings.registry_path,
        registry_found=registry is not None,
        models=models,
    )


@router.post(
    "/internal/live-events",
    response_model=LiveEventResult,
    dependencies=[Depends(require_service_token)],
    include_in_schema=False,
)
async def post_live_event(
    event: LiveEvent,
    request: Request,
    background: BackgroundTasks,
    session: SessionDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> LiveEventResult:
    pusher = getattr(request.app.state, "pusher", None)
    result, messages = await monitoring.run(
        session, event, now=clock(), settings=settings, pusher=pusher
    )
    if pusher is not None and messages:
        background.add_task(push_all, pusher, messages)
    return result
