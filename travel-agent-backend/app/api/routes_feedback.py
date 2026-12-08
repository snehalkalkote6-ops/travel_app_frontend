"""POST /v1/feedback: a crowd tap, a trip rating, or both (Backend Guide section 6).

Needs the Bearer token and is limited to FEEDBACK_PER_HOUR calls per user (429), so nobody can
flood the ML person's crowd training data. The user is used ONLY for those two checks: the
crowd_feedback row is written without any user id (section 13), as before.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.monitoring import feedback_store
from app.api.deps import CurrentUser, feedback_rate_limit
from app.data.db import get_session
from app.schemas.request import FeedbackRequest
from app.schemas.response import FeedbackResponse

router = APIRouter(prefix="/v1", tags=["feedback"])


@router.post(
    "/feedback",
    response_model=FeedbackResponse,
    response_model_exclude_none=True,
    dependencies=[Depends(feedback_rate_limit)],
)
async def post_feedback(
    body: FeedbackRequest,
    user: CurrentUser,  # authentication only; never stored with the feedback
    session: Annotated[AsyncSession, Depends(get_session)],
) -> FeedbackResponse:
    # Pydantic already enforced: crowd in Empty/Seats/Standing/Packed, IDs prefixed PUN:/MUM:/NSK:,
    # stars 1..5, and at least one of feedback / rating present.
    del user  # the token proved who is calling; the rows below carry no user id by design
    # The token lookup already began the session's transaction; the writes join it (one commit,
    # all or nothing; the session is closed, so rolled back, on any error).
    if body.feedback is not None:
        await feedback_store.save_crowd_feedback(session, body.feedback)
    rating_saved: bool | None = None
    if body.rating is not None:
        await feedback_store.save_rating(session, body.rating)
        rating_saved = True
    await session.commit()
    return FeedbackResponse(feedback_saved=body.feedback is not None, rating_saved=rating_saved)
