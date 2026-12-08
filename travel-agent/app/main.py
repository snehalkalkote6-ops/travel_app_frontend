"""FastAPI backend entry point for the AI Multimodal Travel Decision Agent.

Endpoints:
- GET  /health
- POST /v1/plan
- POST /v1/book
- POST /v1/feedback
- GET  /v1/monitor
- POST /v1/monitor
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from fastapi import FastAPI, HTTPException, Request

from app.agents import orchestrator
from app.booking import BookingService, InvalidBookingError, JourneyNotFoundError
from app.feedback import FeedbackAndMonitoringService, FeedbackStorageError
from app.model_client import ModelClient
from app.schemas import (
    BookingRequest,
    BookingResponse,
    CrowdFeedback,
    FinalResponse,
    MonitoringInput,
    MonitoringResponse,
    PlanRequest,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("travel_agent.api")


def create_app(
    model_client: ModelClient | None = None,
    booking_service: BookingService | None = None,
    feedback_service: FeedbackAndMonitoringService | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application with injectable services."""
    application = FastAPI(
        title="AI Multimodal Travel Decision Agent (Pune, Mumbai, Nashik)",
        description=(
            "Backend and LangGraph multi-agent workflow (Simulated MVP: uses deterministic "
            "sample routes, rule-based ML stubs, demo ticketing, and simulated monitoring events)."
        ),
        version="0.1.0",
    )

    application.state.model_client = model_client or ModelClient()
    application.state.booking_service = booking_service or BookingService()
    application.state.feedback_service = feedback_service or FeedbackAndMonitoringService()

    @application.get("/health")
    def health(request: Request) -> dict[str, Any]:
        client: ModelClient = request.app.state.model_client
        fb_svc: FeedbackAndMonitoringService = request.app.state.feedback_service
        try:
            fb_count = fb_svc.get_feedback_summary()["total"]
            fb_ok = True
        except FeedbackStorageError:
            fb_count = 0
            fb_ok = False
        return {
            "status": "ok",
            "service": "travel-agent-backend",
            "mode": "simulated_mvp",
            "use_stub_models": client.use_stub,
            "feedback_count": fb_count,
            "feedback_storage_ok": fb_ok,
        }

    @application.post("/v1/plan", response_model=FinalResponse)
    def plan_trip(payload: PlanRequest, request: Request) -> FinalResponse:
        client: ModelClient = request.app.state.model_client
        book_svc: BookingService = request.app.state.booking_service
        try:
            response = orchestrator.run(payload, model_client=client)
        except Exception as exc:
            logger.exception("Unexpected /v1/plan failure for request_id=%s", payload.request_id)
            raise HTTPException(status_code=500, detail=f"Planning failed: {exc}") from exc

        if response.recommendations:
            book_svc.register_recommendations(response.recommendations)
        return response

    @application.post("/v1/book", response_model=BookingResponse)
    def book_demo_ticket(payload: BookingRequest, request: Request) -> BookingResponse:
        book_svc: BookingService = request.app.state.booking_service
        try:
            return book_svc.book(payload)
        except JourneyNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except InvalidBookingError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @application.post("/v1/feedback", response_model=MonitoringResponse)
    def submit_feedback(payload: CrowdFeedback, request: Request) -> MonitoringResponse:
        fb_svc: FeedbackAndMonitoringService = request.app.state.feedback_service
        try:
            _row, created = fb_svc.save_feedback_with_status(payload)
        except FeedbackStorageError as exc:
            logger.warning("Failed to persist feedback: %s", exc)
            raise HTTPException(
                status_code=503,
                detail="Feedback storage is unavailable; feedback was not saved.",
            ) from exc
        warnings = [] if created else ["duplicate_feedback_ignored"]
        return MonitoringResponse(
            alerts=[],
            feedback_saved=True,
            status="ok",
            warnings=warnings,
            is_live_transit=False,
        )

    @application.get("/v1/monitor", response_model=MonitoringResponse)
    def get_monitoring_report(
        request: Request,
        route_id: str | None = None,
        stop_id: str | None = None,
        since: datetime | None = None,
    ) -> MonitoringResponse:
        fb_svc: FeedbackAndMonitoringService = request.app.state.feedback_service
        return fb_svc.get_monitoring_report(route_id=route_id, stop_id=stop_id, since=since)

    @application.post("/v1/monitor", response_model=MonitoringResponse)
    def monitor_events(payload: MonitoringInput, request: Request) -> MonitoringResponse:
        fb_svc: FeedbackAndMonitoringService = request.app.state.feedback_service
        return fb_svc.process_monitoring(payload)

    return application


app = create_app()
