"""TTS client: text, language -> audio file (Document 1 "Pre-trained models").

    tts: TTSClient = GTTSClient()  or  HttpTTS(TTS_URL)
    speech = await tts.synthesize("Best: Bus 125 ...", language="mr", timeout_s=2.5)

Every failure raises ServiceError.

GTTSClient (default; no key): the gTTS library (Google Translate's read-aloud voice) for en, hi
and mr; MP3 out. Pure Python, so Smart App Control allows it. It sends one request per ~100
characters; measured 2026-11-16 from Pune: ~0.6-0.75 s per request. Chosen because the Gemini key
in use has no TTS model (none listed; the omni preview answered 429, no quota).

HttpTTS, the contract a self-hosted model must follow:
    POST TTS_URL   JSON {"text": str, "language": "en"|"hi"|"mr"}
    200            the audio itself, WAV or MP3 (format read from the bytes)
"""

from __future__ import annotations

import asyncio
import io
from dataclasses import dataclass
from typing import Literal, Protocol, runtime_checkable

import httpx

from app.clients.service_errors import ServiceError, within

SpeechFormat = Literal["mp3", "wav"]
GTTS_LANGUAGES = frozenset({"en", "hi", "mr"})


@dataclass(frozen=True)
class Speech:
    data: bytes
    format: SpeechFormat


@runtime_checkable
class TTSClient(Protocol):
    @property
    def model_version(self) -> str: ...

    async def synthesize(self, text: str, *, language: str, timeout_s: float) -> Speech: ...


def speech_format(data: bytes) -> SpeechFormat | None:
    """WAV (RIFF/WAVE) or MP3 (an ID3 tag or an MPEG audio frame sync), from the bytes."""
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "wav"
    if data[:3] == b"ID3" or (len(data) >= 2 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0):
        return "mp3"
    return None


class GTTSClient:
    """gTTS: Google Translate's voice for en, hi, mr (no key)."""

    model_version = "gtts-2.5"

    async def synthesize(self, text: str, *, language: str, timeout_s: float) -> Speech:
        if language not in GTTS_LANGUAGES:
            raise ServiceError("bad_output", f"gTTS is used only for en, hi, mr, not {language!r}")

        def speak() -> bytes:
            from gtts import gTTS  # imported here: only needed when a reply is spoken

            buffer = io.BytesIO()
            gTTS(text, lang=language, timeout=timeout_s).write_to_fp(buffer)
            return buffer.getvalue()

        # the thread cannot be killed on timeout; gTTS's own request timeout bounds it
        data = await within(asyncio.to_thread(speak), timeout_s, "gTTS")
        if speech_format(data) != "mp3":
            raise ServiceError("bad_output", "gTTS did not return MP3 audio")
        return Speech(data, "mp3")


class HttpTTS:
    """A self-hosted TTS model at TTS_URL."""

    def __init__(self, url: str, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.url = url
        self._transport = transport

    @property
    def model_version(self) -> str:
        return f"http:{self.url}"

    async def synthesize(self, text: str, *, language: str, timeout_s: float) -> Speech:
        async def call() -> bytes:
            async with httpx.AsyncClient(timeout=timeout_s, transport=self._transport) as client:
                response = await client.post(self.url, json={"text": text, "language": language})
                response.raise_for_status()
                return response.content

        data = await within(call(), timeout_s, "TTS")
        fmt = speech_format(data)
        if fmt is None:
            raise ServiceError("bad_output", "the TTS answer is not WAV or MP3 audio")
        return Speech(data, fmt)
