"""Error types and the one error format for every endpoint (Backend Guide section 6):

    {"error": {"code": "...", "message": "..."}, "request_id": "..."}

AppError is what agents and routes raise for expected failures. Validation errors, HTTP errors
and unexpected exceptions are converted to the same shape by the handlers registered here.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import current_request_id

log = logging.getLogger(__name__)

HTTP_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    410: "expired",
    413: "payload_too_large",
    422: "validation_error",
    429: "rate_limited",
    503: "service_unavailable",
}


class AppError(Exception):
    """An expected failure with a stable code the app can translate."""

    status_code = 400
    code = "bad_request"

    def __init__(
        self, message: str, *, code: str | None = None, status_code: int | None = None
    ) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"


class UnauthorizedError(AppError):
    status_code = 401
    code = "unauthorized"


class RateLimitedError(AppError):
    status_code = 429
    code = "rate_limited"


class UpstreamDownError(AppError):
    """The one fatal dependency case (OTP down): status error with a retry message."""

    status_code = 503
    code = "service_unavailable"


def error_body(code: str, message: str, request_id: str | None = None) -> dict[str, Any]:
    return {
        "error": {"code": code, "message": message},
        "request_id": request_id or current_request_id(),
    }


def request_id_of(request: Request) -> str:
    rid = getattr(request.state, "request_id", None)
    return str(rid) if rid else current_request_id()


def error_response(
    status_code: int, code: str, message: str, request: Request | None = None
) -> JSONResponse:
    request_id = request_id_of(request) if request is not None else current_request_id()
    return JSONResponse(
        status_code=status_code,
        content=error_body(code, message, request_id),
        headers={"X-Request-ID": request_id} if request_id != "-" else None,
    )


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError) -> JSONResponse:
        return error_response(exc.status_code, exc.code, exc.message, request)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else {}
        where = ".".join(str(p) for p in first.get("loc", ()) if p != "body")
        detail = first.get("msg", "invalid request")
        message = f"{where}: {detail}" if where else str(detail)
        return error_response(422, "validation_error", message, request)

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = HTTP_CODES.get(exc.status_code, "http_error")
        message = exc.detail if isinstance(exc.detail, str) else code.replace("_", " ")
        return error_response(exc.status_code, code, message, request)

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error on %s %s", request.method, request.url.path)
        return error_response(500, "internal_error", "Something went wrong. Please retry.", request)
