"""Push client: FCM HTTP v1 for Agent 9's delay alerts (Backend Guide section 9; Frontend guide).

    pusher = make_pusher(settings)      # None while FCM_ENABLED=false (the default)
    await pusher.send(token, title="Delay on your trip", body="Bus 125 ...", data={...})

Off by default: it needs the frontend person's Firebase project (FCM_PROJECT_ID) and a service
account JSON (FCM_CREDENTIALS_FILE, never in Git). With it:
    POST https://fcm.googleapis.com/v1/projects/{project}/messages:send
    Authorization: Bearer <OAuth token for the service account, scope firebase.messaging>
    {"message": {"token": ..., "notification": {"title", "body"}, "data": {string: string}}}
google-auth (already installed with google-genai) makes the OAuth token. Every failure raises
ServiceError; the caller logs it, the alert itself is already stored (GET /v1/alerts shows it).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Protocol, runtime_checkable

import httpx

from app.clients.service_errors import ServiceError, within
from app.core.config import Settings

log = logging.getLogger(__name__)

FCM_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
FCM_URL = "https://fcm.googleapis.com/v1/projects/{project}/messages:send"
SEND_TIMEOUT_S = 5.0


@runtime_checkable
class Pusher(Protocol):
    async def send(self, token: str, *, title: str, body: str, data: dict[str, str]) -> None: ...


class FCMPusher:
    def __init__(
        self,
        project_id: str,
        credentials: Any,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.url = FCM_URL.format(project=project_id)
        self._credentials = credentials  # google.oauth2.service_account.Credentials
        self._transport = transport

    @classmethod
    def from_file(cls, project_id: str, credentials_file: str) -> FCMPusher:
        from google.oauth2 import service_account

        credentials = service_account.Credentials.from_service_account_file(  # type: ignore[no-untyped-call]
            credentials_file, scopes=[FCM_SCOPE]
        )
        return cls(project_id, credentials)

    async def _access_token(self) -> str:
        if not self._credentials.valid:
            from google.auth.transport.requests import Request

            await asyncio.to_thread(self._credentials.refresh, Request())
        return str(self._credentials.token)

    async def send(self, token: str, *, title: str, body: str, data: dict[str, str]) -> None:
        async def call() -> None:
            bearer = await self._access_token()
            message = {"token": token, "notification": {"title": title, "body": body},
                       "data": data}  # fmt: skip
            async with httpx.AsyncClient(timeout=SEND_TIMEOUT_S, transport=self._transport) as c:
                response = await c.post(
                    self.url,
                    json={"message": message},
                    headers={"Authorization": f"Bearer {bearer}"},
                )
                response.raise_for_status()

        await within(call(), SEND_TIMEOUT_S, "FCM")


def make_pusher(settings: Settings) -> Pusher | None:
    """FCMPusher when FCM_ENABLED and configured; None otherwise (alerts are still stored)."""
    if not settings.fcm_enabled:
        return None
    if not (settings.fcm_project_id.strip() and settings.fcm_credentials_file.strip()):
        log.error("FCM_ENABLED=true but FCM_PROJECT_ID / FCM_CREDENTIALS_FILE are empty: no push")
        return None
    try:
        return FCMPusher.from_file(settings.fcm_project_id, settings.fcm_credentials_file)
    except Exception as exc:  # noqa: BLE001 - a bad credentials file must not stop the API
        log.error("FCM credentials not usable: %s", exc)
        return None


async def push_all(pusher: Pusher, messages: list[tuple[str, str, str, dict[str, str]]]) -> int:
    """(token, title, body, data) each; returns how many were sent. Never raises."""
    sent = 0
    for token, title, body, data in messages:
        try:
            await pusher.send(token, title=title, body=body, data=data)
            sent += 1
        except ServiceError as exc:
            log.warning("push failed: %s", exc)
    return sent
