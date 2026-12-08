"""Voice notes: check, store, sign and expire uploaded audio (Backend Guide sections 6 and 13).

- Accepted: WAV (RIFF/WAVE) and M4A (MP4 audio, an "ftyp" box). The format is read from the file's
  own bytes, never from its name or Content-Type, so a renamed file cannot slip through.
- Limits: VOICE_MAX_BYTES (5 MB) and VOICE_MAX_SECONDS (30 s). WAV duration = data bytes /
  byte rate (from the fmt chunk); M4A duration = mvhd duration / timescale.
- Storage: VOICE_DIR/<voice_id>.<ext> on local disk (not in Git). No user id in the file or
  name: the file is reachable only through its signed URL and is deleted after 24 h.
- audio_url: /v1/voice/files/<file>?expires=<unix>&sig=<hmac>; the HMAC (SHA-256, JWT_SECRET)
  covers the file name and expiry, so the URL can be handed to the ASR service without a token
  and stops working after VOICE_URL_TTL_H hours.
- delete_expired(): removes files older than the TTL. cleanup_forever() runs it at startup and
  then hourly inside the API process (main.py), so voice data is gone within 24 h (+1 h) even if
  nobody asks for it; cleanup_voice_job is the same for an arq worker once one exists.
- read_signed(): the ASR step reads an upload back from its audio_url (checked like a download;
  only this server's own signed links are accepted, never an outside URL).
- store_reply(): a spoken reply (TTS, MP3 or WAV) is saved the same way, v_r_<id>.<ext>, with the
  same signed URL and the same 24 h deletion.
- Owner: files and names carry no user id. For "Delete my data" only, Redis remembers the user's
  file names (voice_owner:{user_id}, expiring with the files, 24 h); delete_owned() removes them.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import secrets
import struct
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from urllib.parse import parse_qs, urlsplit

from app.core.config import Settings, get_settings

log = logging.getLogger(__name__)

AudioFormat = Literal["wav", "m4a"]  # what an upload may be
FileFormat = Literal["wav", "m4a", "mp3"]  # what is stored (spoken replies may be MP3)
MEDIA_TYPES: dict[FileFormat, str] = {"wav": "audio/wav", "m4a": "audio/mp4", "mp3": "audio/mpeg"}
FILES_PATH = "/v1/voice/files/"  # routes_voice.get_voice_file
M4A_BRANDS = frozenset({b"M4A ", b"M4B ", b"mp41", b"mp42", b"isom", b"iso2", b"3gp4", b"3gp5"})
SIG_HEX = 32  # characters of the HMAC kept in the URL (128 bits)


class AudioError(ValueError):
    """A file the endpoint must refuse; `code` and `status_code` go to the error response."""

    def __init__(self, message: str, code: str, status_code: int) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


@dataclass(frozen=True)
class StoredVoice:
    file_name: str
    format: FileFormat
    duration_s: float
    size_bytes: int
    expires_at: int  # unix seconds


# --------------------------------------------------------------------------- format and length


def sniff_format(head: bytes) -> AudioFormat | None:
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "wav"
    if len(head) >= 12 and head[4:8] == b"ftyp" and head[8:12] in M4A_BRANDS:
        return "m4a"
    return None


def wav_duration_s(data: bytes) -> float:
    """Walk the RIFF chunks: byte rate from "fmt ", length from "data"."""
    pos, byte_rate, data_size = 12, 0, None
    while pos + 8 <= len(data):
        chunk_id, size = data[pos : pos + 4], struct.unpack_from("<I", data, pos + 4)[0]
        body = pos + 8
        if chunk_id == b"fmt " and size >= 16:
            byte_rate = struct.unpack_from("<I", data, body + 8)[0]
        elif chunk_id == b"data":
            data_size = min(size, len(data) - body)  # a streamed WAV may claim more than it has
            break
        pos = body + size + (size & 1)  # chunks are padded to an even length
    if not byte_rate or data_size is None:
        raise ValueError("WAV has no fmt or data chunk")
    return float(data_size) / float(byte_rate)


def _boxes(data: bytes, start: int, end: int) -> list[tuple[bytes, int, int]]:
    """(type, body_start, box_end) for each MP4 box in data[start:end]."""
    boxes, pos = [], start
    while pos + 8 <= end:
        size, kind = struct.unpack_from(">I4s", data, pos)
        header = 8
        if size == 1 and pos + 16 <= end:  # 64-bit size
            size, header = struct.unpack_from(">Q", data, pos + 8)[0], 16
        elif size == 0:  # box runs to the end of the file
            size = end - pos
        if size < header:
            break
        boxes.append((kind, pos + header, min(pos + size, end)))
        pos += size
    return boxes


def m4a_duration_s(data: bytes) -> float:
    """moov / mvhd: duration / timescale (version 0 and 1 layouts)."""
    for kind, body, end in _boxes(data, 0, len(data)):
        if kind != b"moov":
            continue
        for inner, ibody, _ in _boxes(data, body, end):
            if inner != b"mvhd":
                continue
            version = data[ibody]
            if version == 1:
                timescale, duration = struct.unpack_from(">IQ", data, ibody + 20)
            else:
                timescale, duration = struct.unpack_from(">II", data, ibody + 12)
            if timescale:
                return float(duration) / float(timescale)
    raise ValueError("M4A has no moov/mvhd box")


def check_audio(data: bytes, settings: Settings) -> tuple[AudioFormat, float]:
    """(format, duration_s) or AudioError with the HTTP status to answer."""
    if not data:
        raise AudioError("the audio file is empty", "validation_error", 422)
    if len(data) > settings.voice_max_bytes:
        mb = settings.voice_max_bytes / (1024 * 1024)
        raise AudioError(f"audio file is larger than {mb:g} MB", "payload_too_large", 413)
    fmt = sniff_format(data[:12])
    if fmt is None:
        raise AudioError("only WAV and M4A audio are accepted", "unsupported_media_type", 415)
    try:
        duration = wav_duration_s(data) if fmt == "wav" else m4a_duration_s(data)
    except (ValueError, struct.error) as exc:
        raise AudioError(f"cannot read the audio file: {exc}", "validation_error", 422) from exc
    if duration > settings.voice_max_seconds:
        raise AudioError(
            f"audio is {duration:.1f} s; the limit is {settings.voice_max_seconds:g} s",
            "audio_too_long",
            422,
        )
    return fmt, round(duration, 2)


# --------------------------------------------------------------------------- signing


def sign(file_name: str, expires: int, settings: Settings) -> str:
    message = f"{file_name}:{expires}".encode()
    digest = hmac.new(settings.jwt_secret.encode(), message, hashlib.sha256).hexdigest()
    return digest[:SIG_HEX]


def verify(
    file_name: str, expires: int, sig: str, settings: Settings, now: float | None = None
) -> Literal["ok", "bad_signature", "expired"]:
    if not hmac.compare_digest(sign(file_name, expires, settings), sig):
        return "bad_signature"
    if (now if now is not None else time.time()) > expires:
        return "expired"
    return "ok"


# --------------------------------------------------------------------------- files


def voice_dir(settings: Settings) -> Path:
    path = Path(settings.voice_dir)
    path.mkdir(parents=True, exist_ok=True)
    return path


def store(data: bytes, settings: Settings, now: float | None = None) -> StoredVoice:
    """Check and save an upload; raises AudioError for anything the endpoint must refuse."""
    fmt, duration = check_audio(data, settings)
    file_name = f"v_{secrets.token_hex(12)}.{fmt}"
    (voice_dir(settings) / file_name).write_bytes(data)
    issued = int(now if now is not None else time.time())
    return StoredVoice(
        file_name=file_name,
        format=fmt,
        duration_s=duration,
        size_bytes=len(data),
        expires_at=issued + settings.voice_url_ttl_h * 3600,
    )


def store_reply(
    data: bytes, fmt: FileFormat, settings: Settings, now: float | None = None
) -> StoredVoice:
    """Save a spoken reply (our own TTS output, so no upload checks); deleted after 24 h too."""
    file_name = f"v_r_{secrets.token_hex(12)}.{fmt}"
    (voice_dir(settings) / file_name).write_bytes(data)
    issued = int(now if now is not None else time.time())
    return StoredVoice(
        file_name=file_name,
        format=fmt,
        duration_s=0.0,  # not measured for replies
        size_bytes=len(data),
        expires_at=issued + settings.voice_url_ttl_h * 3600,
    )


def signed_path(stored: StoredVoice, settings: Settings) -> str:
    """'/v1/voice/files/<file>?expires=..&sig=..' (the API adds its own host)."""
    sig = sign(stored.file_name, stored.expires_at, settings)
    return f"{FILES_PATH}{stored.file_name}?expires={stored.expires_at}&sig={sig}"


def media_type_of(file_name: str) -> str:
    by_ext: dict[str, str] = {str(k): v for k, v in MEDIA_TYPES.items()}
    return by_ext.get(file_name.rsplit(".", 1)[-1], "application/octet-stream")


def read_signed(
    audio_url: str, settings: Settings, now: float | None = None
) -> tuple[bytes, AudioFormat]:
    """The uploaded audio behind one of our signed audio_urls, or AudioError.

    The host is ignored (the app may reach the API under another name); the path, expiry and
    signature must be ours. An outside URL is never fetched.
    """
    parts = urlsplit(audio_url)
    if not parts.path.startswith(FILES_PATH):
        raise AudioError("audio_url is not a voice upload of this server", "bad_audio_url", 422)
    file_name = parts.path[len(FILES_PATH) :]
    query = parse_qs(parts.query)
    try:
        expires, sig = int(query["expires"][0]), query["sig"][0]
    except (KeyError, IndexError, ValueError) as exc:
        raise AudioError("audio_url has no valid signature", "bad_audio_url", 422) from exc
    check = verify(file_name, expires, sig, settings, now)
    if check != "ok":
        raise AudioError(f"audio_url is not usable ({check})", "bad_audio_url", 422)
    path = path_of(file_name, settings)
    if path is None:
        raise AudioError("the voice file is gone", "expired", 410)
    data = path.read_bytes()
    fmt = sniff_format(data[:12])
    if fmt is None:
        raise AudioError("the voice file is not WAV or M4A", "unsupported_media_type", 415)
    return data, fmt


def path_of(file_name: str, settings: Settings) -> Path | None:
    """The stored file for a name from a URL, or None (also for anything path-like)."""
    if Path(file_name).name != file_name or not file_name.startswith("v_"):
        return None
    path = Path(settings.voice_dir) / file_name
    return path if path.is_file() else None


def delete_expired(settings: Settings, now: float | None = None) -> int:
    """Delete voice files older than VOICE_URL_TTL_H hours; returns how many were removed."""
    folder = Path(settings.voice_dir)
    if not folder.is_dir():
        return 0
    cutoff = (now if now is not None else time.time()) - settings.voice_url_ttl_h * 3600
    removed = 0
    for path in folder.glob("v_*"):
        try:
            if path.is_file() and path.stat().st_mtime < cutoff:
                path.unlink()
                removed += 1
        except OSError as exc:  # a file in use or already gone: try again next run
            log.warning("could not delete %s: %s", path.name, exc)
    if removed:
        log.info("voice cleanup removed %d file(s)", removed)
    return removed


# --------------------------------------------------------------------------- owner (Delete my data)


def owner_key(user_id: str) -> str:
    return f"voice_owner:{user_id}"


async def remember_owner(redis: Any, user_id: str, file_name: str, settings: Settings) -> None:
    """Note that `file_name` belongs to the user, for as long as the file lives."""
    key = owner_key(user_id)
    await redis.sadd(key, file_name)
    await redis.expire(key, settings.voice_url_ttl_h * 3600)


async def delete_owned(redis: Any, user_id: str, settings: Settings) -> int:
    """Delete the user's voice uploads and spoken replies now; returns how many files."""
    key = owner_key(user_id)
    removed = 0
    for name in await redis.smembers(key):
        path = path_of(str(name), settings)
        if path is not None:
            try:
                path.unlink()
                removed += 1
            except OSError as exc:  # gone already, or in use: the hourly sweep removes it
                log.warning("could not delete %s: %s", path.name, exc)
    await redis.delete(key)
    return removed


CLEANUP_EVERY_S = 3600


async def cleanup_forever(settings: Settings, every_s: float = CLEANUP_EVERY_S) -> None:
    """delete_expired() now and then every `every_s` seconds, until cancelled (API lifespan)."""
    while True:
        try:
            await asyncio.to_thread(delete_expired, settings)
        except Exception:  # noqa: BLE001 - a failed sweep is retried next time
            log.exception("voice cleanup failed")
        await asyncio.sleep(every_s)


async def cleanup_voice_job(ctx: dict[str, Any]) -> int:
    """arq job (worker, hourly cron): delete voice files older than 24 h."""
    settings = ctx.get("settings") if isinstance(ctx.get("settings"), Settings) else None
    return delete_expired(settings or get_settings())
