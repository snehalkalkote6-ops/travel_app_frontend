"""Agent 2 step 1: voice -> text (Backend Guide section 9; Document 1 "Pre-trained models").

    asr = make_asr(settings, llm)       # HttpASR at ASR_URL | GeminiASR (default) | None
    heard = await listen(audio_url, language_hint, asr, settings, timeout_s=3.0)

1. The audio is read back from our own signed audio_url (voice_store.read_signed): only files
   uploaded to this server, never an outside URL.
2. The ASR client transcribes it; language_hint goes along (it helps Hindi vs Marathi).
3. The transcript is used only if it is not empty and its confidence is at least
   ASR_MIN_CONFIDENCE. Otherwise NotHeard: the orchestrator asks the user to type the trip
   (warning asr_failed). The same happens when voice is switched off or no ASR is configured.

Heard.english is the ASR's own English version (Gemini gives one); when it is there, the separate
translation step (translate.py) is skipped.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from app.agents.conversation.translate import translation_rules
from app.clients.asr_client import ASRClient, GeminiASR, HttpASR
from app.clients.llm_client import GeminiClient, LLMClient
from app.clients.service_errors import ServiceError
from app.core.config import Settings
from app.data import voice_store

log = logging.getLogger(__name__)

ASR_FAILED = "asr_failed"
PROMPTS = Path(__file__).resolve().parent / "prompts"
LANGUAGES = frozenset({"en", "hi", "mr"})
MIME_TYPES = {"wav": "audio/wav", "m4a": "audio/mp4"}


@dataclass(frozen=True)
class Heard:
    text: str  # what the user said, in their own script
    language: str  # en, hi or mr (the hint when the ASR reported another language)
    confidence: float
    english: str | None  # the ASR's English version, if it gave one
    model_version: str
    ms: int


class NotHeard(Exception):
    """No usable transcript; `reason` is for the log."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@cache
def instructions() -> str:
    template = (PROMPTS / "transcribe.md").read_text(encoding="utf-8")
    return template.replace("{translation_rules}", translation_rules())


@cache
def schema() -> dict[str, Any]:
    import json

    loaded: dict[str, Any] = json.loads(
        (PROMPTS / "transcribe.schema.json").read_text(encoding="utf-8")
    )
    return loaded


def make_asr(settings: Settings, llm: LLMClient | None) -> ASRClient | None:
    """ASR_URL when set (a self-hosted Whisper / AI4Bharat), else Gemini, else None."""
    if settings.asr_url.strip():
        return HttpASR(settings.asr_url.strip())
    if isinstance(llm, GeminiClient):
        return GeminiASR(llm, instructions=instructions(), schema=schema())
    return None


async def listen(
    audio_url: str | None,
    language_hint: str | None,
    asr: ASRClient | None,
    settings: Settings,
    *,
    timeout_s: float,
) -> Heard:
    """The transcript of the user's voice note, or NotHeard (never any other exception)."""
    if not settings.voice_enabled:
        raise NotHeard("voice input is switched off (VOICE_ENABLED=false)")
    if asr is None:
        raise NotHeard("no ASR configured (no ASR_URL and no LLM key)")
    if not audio_url:
        raise NotHeard("no audio_url")
    try:
        audio, fmt = voice_store.read_signed(audio_url, settings)
    except (voice_store.AudioError, OSError) as exc:
        raise NotHeard(f"audio not readable: {exc}") from exc
    if timeout_s <= 0:
        raise NotHeard("no time left")

    started = time.perf_counter()
    try:
        transcript = await asr.transcribe(
            audio, mime_type=MIME_TYPES[fmt], language_hint=language_hint, timeout_s=timeout_s
        )
    except ServiceError as exc:
        raise NotHeard(f"ASR failed: {exc}") from exc
    except Exception as exc:  # noqa: BLE001 - any provider failure: ask to type
        raise NotHeard(f"ASR failed: {type(exc).__name__}: {exc}") from exc
    ms = int((time.perf_counter() - started) * 1000)

    text = transcript.text.strip()  # any ASR implementation, not only ours, may pad it
    if not text:
        raise NotHeard("empty transcript")
    if transcript.confidence < settings.asr_min_confidence:
        raise NotHeard(
            f"confidence {transcript.confidence:.2f} < {settings.asr_min_confidence:.2f}"
        )
    language = transcript.language if transcript.language in LANGUAGES else None
    heard = Heard(
        text=text,
        language=language or language_hint or "en",
        confidence=transcript.confidence,
        english=transcript.english,
        model_version=transcript.model_version,
        ms=ms,
    )
    log.info(
        "asr %s: language=%s confidence=%.2f english=%s in %d ms",
        heard.model_version, heard.language, heard.confidence, heard.english is not None, ms,
    )  # fmt: skip
    return heard
