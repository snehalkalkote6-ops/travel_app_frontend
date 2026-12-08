"""The partial parse kept while the user answers a question (Backend Guide section 8 step 2; O1).

When the Conversation agent has to ask (missing or unclear origin / destination), it saves what it
understood so far in Redis under partial:{request_id} for PARTIAL_TTL_S (10 minutes). The app
sends the answer as a new text request with the SAME request_id; the agent loads the draft, adds
the answer and parses the whole conversation. Once nothing is missing the draft is deleted.

The draft keeps:
    texts        every user message so far (the evidence for the hard limits covers all of them)
    question     the question that was asked (the LLM sees it in the conversation)
    asking       which place the question was about: origin, destination or both
    extraction   the last parse (used when the LLM fails on the answer)
    origin / destination      places already resolved, with the words they came from, so an
                              answer about the destination does not search the origin again
    user_id      the owner: another user's request_id never merges into this draft

Redis problems never fail a request (CLAUDE.md rule 4): reads give "no draft", writes are
skipped; each is logged. Without a draft the answer is parsed on its own.
"""

from __future__ import annotations

import logging
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field, ValidationError

from app.schemas.common import Place

log = logging.getLogger(__name__)

PARTIAL_TTL_S = 600
Asking = Literal["origin", "destination", "both"]


class ResolvedPlace(BaseModel):
    text: str | None  # the words it came from (None for the current location)
    place: Place


class Draft(BaseModel):
    texts: list[str] = Field(min_length=1)
    question: str
    asking: Asking
    extraction: dict[str, Any] | None = None
    origin: ResolvedPlace | None = None
    destination: ResolvedPlace | None = None
    user_id: str | None = None


class KeyValueStore(Protocol):
    """The part of redis.asyncio.Redis this module uses (tests pass an in-memory fake).

    Each call returns an awaitable (redis-py types it as Awaitable | Any).
    """

    def get(self, name: str) -> Any: ...

    def set(self, name: str, value: str, ex: int | None = None) -> Any: ...

    def delete(self, *names: str) -> Any: ...


def key(request_id: str) -> str:
    return f"partial:{request_id}"


class PartialStore:
    def __init__(self, client: KeyValueStore, ttl_s: int = PARTIAL_TTL_S) -> None:
        self._client = client
        self.ttl_s = ttl_s

    async def get(self, request_id: str, user_id: str | None = None) -> Draft | None:
        try:
            raw = await self._client.get(key(request_id))
        except Exception as exc:  # noqa: BLE001 - a cache outage only loses the draft
            log.warning("partial %s: read failed: %s", request_id, exc)
            return None
        if raw is None:
            return None
        try:
            draft = Draft.model_validate_json(raw)
        except ValidationError as exc:
            log.warning("partial %s: unreadable draft ignored: %s", request_id, exc)
            return None
        if draft.user_id != user_id:
            log.warning("partial %s: belongs to another user, ignored", request_id)
            return None
        return draft

    async def save(self, request_id: str, draft: Draft) -> bool:
        try:
            await self._client.set(key(request_id), draft.model_dump_json(), ex=self.ttl_s)
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("partial %s: write failed: %s", request_id, exc)
            return False

    async def delete(self, request_id: str) -> None:
        try:
            await self._client.delete(key(request_id))
        except Exception as exc:  # noqa: BLE001
            log.warning("partial %s: delete failed: %s", request_id, exc)
