"""Translation client: text, source_lang, target_lang -> translated_text (Document 1).

    translator: Translator = LLMTranslator(...)   (app/agents/conversation/translate.py, default)
                          or HttpTranslator(TRANSLATE_URL)   (IndicTrans2)
    english = await translator.translate(text, source_lang="mr", target_lang="en", timeout_s=1.5)

Every failure raises ServiceError.

HttpTranslator, the contract a self-hosted IndicTrans2 server must follow:
    POST TRANSLATE_URL  JSON {"text": str, "source_lang": "hi"|"mr", "target_lang": "en",
                              "keep_place_names": true}
    200 JSON            {"translated_text": str, "model_version": str (optional)}
keep_place_names asks the server to leave place names in their original script (mask them before
translating). IndicTrans2 on its own transliterates them ("स्वारगेट" -> "Swargate"), which the
gazetteer's English names and aliases still match, but it may also translate a name that is made of
words ("शनिवार वाडा" -> "Saturday Palace"), which nothing matches.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

import httpx

from app.clients.service_errors import ServiceError, within


@runtime_checkable
class Translator(Protocol):
    @property
    def model_version(self) -> str: ...

    async def translate(
        self, text: str, *, source_lang: str, target_lang: str, timeout_s: float
    ) -> str: ...


class HttpTranslator:
    """A self-hosted translation model (IndicTrans2) at TRANSLATE_URL."""

    def __init__(self, url: str, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.url = url
        self._transport = transport

    @property
    def model_version(self) -> str:
        return f"http:{self.url}"

    async def translate(
        self, text: str, *, source_lang: str, target_lang: str, timeout_s: float
    ) -> str:
        async def call() -> Any:
            async with httpx.AsyncClient(timeout=timeout_s, transport=self._transport) as client:
                response = await client.post(
                    self.url,
                    json={
                        "text": text,
                        "source_lang": source_lang,
                        "target_lang": target_lang,
                        "keep_place_names": True,
                    },
                )
                response.raise_for_status()
                return response.json()

        data = await within(call(), timeout_s, "translation")
        translated = data.get("translated_text") if isinstance(data, dict) else None
        if not isinstance(translated, str) or not translated.strip():
            raise ServiceError("bad_output", "no translated_text in the answer")
        return translated.strip()
