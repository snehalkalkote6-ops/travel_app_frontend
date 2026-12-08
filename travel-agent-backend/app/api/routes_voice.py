"""Voice notes (Backend Guide sections 6 and 13).

POST /v1/voice/upload  multipart field "file": WAV or M4A, at most 5 MB and 30 s.
    -> {audio_url, expires_at, format, duration_s, size_bytes}; the app sends audio_url in
       POST /v1/plan with input_type voice. Needs a logged-in user and VOICE_ENABLED=true.
GET /v1/voice/files/{file}?expires=&sig=  the audio itself: an upload, or a spoken reply (MP3)
    from POST /v1/plan's audio_url. No token: the signed, expiring URL is the permission (see
    app/data/voice_store.py).

Refusals use the standard error body: 413 payload_too_large, 415 unsupported_media_type,
422 audio_too_long / validation_error, 403 voice_disabled, 410 expired.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, File, Query, Request, UploadFile
from fastapi.responses import FileResponse

from app.api.deps import CurrentUser, OptionalRedisDep, SettingsDep
from app.core.errors import AppError, NotFoundError
from app.data import voice_store
from app.schemas.common import IST
from app.schemas.response import VoiceUploadResponse

log = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/voice", tags=["voice"])

READ_CHUNK = 64 * 1024


async def read_limited(upload: UploadFile, max_bytes: int) -> bytes:
    """Read at most max_bytes + 1 bytes: an oversized upload is refused without reading it all."""
    chunks: list[bytes] = []
    total = 0
    while chunk := await upload.read(READ_CHUNK):
        chunks.append(chunk)
        total += len(chunk)
        if total > max_bytes:
            break
    return b"".join(chunks)


@router.post("/upload", response_model=VoiceUploadResponse)
async def upload_voice(
    request: Request,
    user: CurrentUser,
    settings: SettingsDep,
    redis: OptionalRedisDep,
    file: Annotated[UploadFile, File(description="WAV or M4A, at most 30 s and 5 MB")],
) -> VoiceUploadResponse:
    if not settings.voice_enabled:
        raise AppError("voice input is switched off", code="voice_disabled", status_code=403)
    data = await read_limited(file, settings.voice_max_bytes)
    try:
        stored = voice_store.store(data, settings)
    except voice_store.AudioError as exc:
        raise AppError(str(exc), code=exc.code, status_code=exc.status_code) from exc

    try:  # for Delete my data only; the 24 h deletion does not depend on it
        if redis is not None:
            await voice_store.remember_owner(redis, user.id, stored.file_name, settings)
    except Exception as exc:  # noqa: BLE001 - Redis down must not lose the upload
        log.warning("voice owner not recorded: %s", exc)
    sig = voice_store.sign(stored.file_name, stored.expires_at, settings)
    url = request.url_for("get_voice_file", file_name=stored.file_name)
    audio_url = str(url.include_query_params(expires=stored.expires_at, sig=sig))
    return VoiceUploadResponse(
        audio_url=audio_url,
        expires_at=datetime.fromtimestamp(stored.expires_at, tz=IST),
        format=stored.format,
        duration_s=stored.duration_s,
        size_bytes=stored.size_bytes,
    )


@router.get("/files/{file_name}", name="get_voice_file", response_class=FileResponse)
async def get_voice_file(
    file_name: str,
    settings: SettingsDep,
    expires: Annotated[int, Query()],
    sig: Annotated[str, Query(min_length=1, max_length=128)],
) -> FileResponse:
    check = voice_store.verify(file_name, expires, sig, settings)
    if check == "bad_signature":
        raise NotFoundError("unknown voice file")  # do not reveal whether the file exists
    if check == "expired":
        raise AppError("this voice link has expired", code="expired", status_code=410)
    path = voice_store.path_of(file_name, settings)
    if path is None:
        raise NotFoundError("unknown voice file")
    return FileResponse(path, media_type=voice_store.media_type_of(file_name))
