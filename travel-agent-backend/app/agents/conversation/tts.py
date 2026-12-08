"""Spoken reply: the explanation as audio in the user's language (Document 1 "Pre-trained models").

    tts = make_tts(settings)                    # HttpTTS at TTS_URL | GTTSClient (default)
    reply = await speak(text, "mr", tts, settings, timeout_s=2.5)
    reply.audio_url    '/v1/voice/files/v_r_<id>.mp3?expires=..&sig=..' or None

Only when the user switched voice replies on (preferences.voice_replies) and VOICE_ENABLED is
true; the orchestrator's speak node decides. The audio is stored like a voice upload
(voice_store.store_reply): signed URL, deleted after 24 h by the hourly cleanup job.

Before speaking, " + " in route labels ("Bus 125 + auto") becomes the word for "and" in the
user's language, so the voice does not read "plus".

Failure (timeout, error, no time left before TOTAL_DEADLINE_MS, no TTS): no audio_url, the text
answer stands, warning tts_failed.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from app.clients.service_errors import ServiceError
from app.clients.tts_client import GTTSClient, HttpTTS, TTSClient
from app.core.config import Settings
from app.data import voice_store
from app.utils.i18n import t

log = logging.getLogger(__name__)

TTS_FAILED = "tts_failed"
MIN_TTS_S = 0.3  # less time than this left: not even tried


def make_tts(settings: Settings) -> TTSClient:
    """TTS_URL when set (a self-hosted model), else gTTS (needs no key)."""
    if settings.tts_url.strip():
        return HttpTTS(settings.tts_url.strip())
    return GTTSClient()


def spoken_text(text: str, language: str) -> str:
    return text.replace(" + ", f" {t(language, 'and')} ")


@dataclass(frozen=True)
class SpokenReply:
    audio_url: str | None
    warning: str | None = None
    reason: str = ""
    ms: int | None = None
    file_name: str | None = None  # the stored reply, for its owner record (Delete my data)


async def speak(
    text: str | None,
    language: str,
    tts: TTSClient | None,
    settings: Settings,
    *,
    timeout_s: float,
) -> SpokenReply:
    """The stored reply's relative audio_url, or a reply without audio (never raises)."""

    def failed(reason: str, ms: int | None = None) -> SpokenReply:
        log.warning("tts: %s; text only", reason)
        return SpokenReply(None, TTS_FAILED, reason, ms)

    if not text or not text.strip():
        return failed("nothing to say")
    if tts is None:
        return failed("no TTS configured")
    if timeout_s < MIN_TTS_S:
        return failed(f"only {timeout_s * 1000:.0f} ms left before the total deadline")
    started = time.perf_counter()
    try:
        speech = await tts.synthesize(
            spoken_text(text, language), language=language, timeout_s=timeout_s
        )
        stored = voice_store.store_reply(speech.data, speech.format, settings)
    except ServiceError as exc:
        return failed(str(exc), _ms(started))
    except Exception as exc:  # noqa: BLE001 - any failure: the text answer stands
        return failed(f"{type(exc).__name__}: {exc}", _ms(started))
    ms = _ms(started)
    log.info("tts %s: %s, %d bytes in %d ms", tts.model_version, stored.format,
             stored.size_bytes, ms)  # fmt: skip
    path = voice_store.signed_path(stored, settings)
    return SpokenReply(path, ms=ms, file_name=stored.file_name)


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)
