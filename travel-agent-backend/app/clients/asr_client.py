"""ASR client: audio -> text, language, confidence (Document 1 "Pre-trained models").

    asr: ASRClient = GeminiASR(gemini, instructions=..., schema=...)  or  HttpASR(ASR_URL)
    heard = await asr.transcribe(audio, mime_type="audio/wav", language_hint="mr", timeout_s=3)

ASRClient is the interface: the real model (Whisper or AI4Bharat) plugs in by URL with HttpASR,
no code change. Every failure raises ServiceError.

GeminiASR (default, LLM_API_KEY): the audio goes to Gemini with the instructions from
app/agents/conversation/prompts/transcribe.md and a JSON schema. It also returns an English
version with the place names kept, which saves the separate translation call for voice.
Measured 2026-11-16 on a 6 s Marathi clip: ~2.1-2.4 s with gemini-3.5-flash-lite.

HttpASR, the contract a self-hosted model must follow:
    POST ASR_URL   multipart/form-data: file = the audio (WAV or M4A), language_hint = en|hi|mr
    200 JSON       {"text": str, "language": "en"|"hi"|"mr", "confidence": 0..1,
                    "model_version": str (optional), "english": str (optional)}
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

import httpx

from app.clients.llm_client import GeminiClient, LLMError
from app.clients.service_errors import ServiceError, within


@dataclass(frozen=True)
class Transcript:
    text: str  # what was said, in its own script
    language: str  # en, hi, mr; anything else is reported as said ("other")
    confidence: float  # 0..1
    model_version: str
    english: str | None = None  # an English version with place names kept, when given


@runtime_checkable
class ASRClient(Protocol):
    @property
    def model_version(self) -> str: ...

    async def transcribe(
        self, audio: bytes, *, mime_type: str, language_hint: str | None, timeout_s: float
    ) -> Transcript: ...


def transcript_from(data: dict[str, Any], model_version: str) -> Transcript:
    """A service's JSON -> Transcript; ServiceError bad_output when the shape is wrong."""
    text, language, confidence = data.get("text"), data.get("language"), data.get("confidence")
    if not isinstance(text, str) or not isinstance(language, str):
        raise ServiceError("bad_output", "the answer needs text and language strings")
    if not isinstance(confidence, int | float) or isinstance(confidence, bool):
        raise ServiceError("bad_output", "the answer needs a numeric confidence")
    english = data.get("english")
    return Transcript(
        text=text.strip(),
        language=language.strip().lower(),
        confidence=min(1.0, max(0.0, float(confidence))),
        model_version=str(data.get("model_version") or model_version),
        english=(english.strip() or None) if isinstance(english, str) else None,
    )


class GeminiASR:
    """Transcription by Gemini (the LLM client's model and key)."""

    def __init__(self, gemini: GeminiClient, *, instructions: str, schema: dict[str, Any]) -> None:
        self._gemini = gemini
        self._instructions = instructions
        self._schema = schema

    @property
    def model_version(self) -> str:
        return f"{self._gemini.model_version}:asr"

    async def transcribe(
        self, audio: bytes, *, mime_type: str, language_hint: str | None, timeout_s: float
    ) -> Transcript:
        from google.genai import types

        hint = f"Language hint from the app: {language_hint or 'none'}."
        try:
            data = await self._gemini.generate_json_from(
                system=self._instructions,
                contents=[types.Part.from_bytes(data=audio, mime_type=mime_type), hint],
                schema=self._schema,
                timeout_s=timeout_s,
            )
        except LLMError as exc:
            raise ServiceError(exc.code, exc.message) from exc
        return transcript_from(data, self.model_version)


class HttpASR:
    """A self-hosted ASR model (Whisper, AI4Bharat IndicConformer, ...) at ASR_URL."""

    def __init__(self, url: str, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.url = url
        self._transport = transport

    @property
    def model_version(self) -> str:
        return f"http:{self.url}"

    async def transcribe(
        self, audio: bytes, *, mime_type: str, language_hint: str | None, timeout_s: float
    ) -> Transcript:
        async def call() -> dict[str, Any]:
            async with httpx.AsyncClient(timeout=timeout_s, transport=self._transport) as client:
                response = await client.post(
                    self.url,
                    files={"file": ("audio", audio, mime_type)},
                    data={"language_hint": language_hint or ""},
                )
                response.raise_for_status()
                data = response.json()
            if not isinstance(data, dict):
                raise ServiceError("bad_output", "expected a JSON object")
            return data

        return transcript_from(await within(call(), timeout_s, "ASR"), self.model_version)
