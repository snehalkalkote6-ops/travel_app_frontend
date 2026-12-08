"""Agent 2 step 2: Hindi / Marathi text -> English for the parser, place names KEPT.

    translator = make_translator(settings, llm)   # HttpTranslator (IndicTrans2 at TRANSLATE_URL)
                                                  # | LLMTranslator (default) | None
    result = await to_english(text, "mr", translator, timeout_s=1.5)
    result.text      what the parser reads: the English, or the original text on any failure

Why translate when the LLM parser reads Hindi and Marathi itself: the hard-limit check
(evidence.py) only finds numbers written in digits or in English words, so "शंभर रुपये" would be
dropped as invented while "Rs 100" is kept. The translation rules (prompts/translate.md) therefore
ask for digits, and keep place names in their original script so the gazetteer matches them on
name_hi / name_mr ("स्वारगेटला" -> "स्वारगेट", only the case ending removed).

When: the text contains Devanagari (needs_translation). Romanised Hindi ("mujhe Swargate jana
hai") and English go to the parser unchanged.

Failure (timeout, error, an answer with no English in it): the original text goes to the parser,
which still reads it, with warning translate_failed. No translator configured: same text, no
warning.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from app.clients.llm_client import LLMClient, LLMError
from app.clients.service_errors import ServiceError
from app.clients.translate_client import HttpTranslator, Translator
from app.core.config import Settings

log = logging.getLogger(__name__)

TRANSLATE_FAILED = "translate_failed"
PROMPTS = Path(__file__).resolve().parent / "prompts"
LANGUAGE_NAMES = {"hi": "Hindi", "mr": "Marathi"}

_DEVANAGARI = re.compile("[ऀ-ॿ]")
_LATIN_WORD = re.compile(r"[A-Za-z]{2,}")


def needs_translation(text: str | None) -> bool:
    return bool(text and _DEVANAGARI.search(text))


@cache
def translation_rules() -> str:
    return (PROMPTS / "translate.md").read_text(encoding="utf-8")


@cache
def schema() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(
        (PROMPTS / "translate.schema.json").read_text(encoding="utf-8")
    )
    return loaded


class LLMTranslator:
    """Translation by the LLM with prompts/translate.md (the default)."""

    def __init__(self, llm: LLMClient) -> None:
        self._llm = llm

    @property
    def model_version(self) -> str:
        return f"{self._llm.model_version}:translate"

    async def translate(
        self, text: str, *, source_lang: str, target_lang: str, timeout_s: float
    ) -> str:
        source = LANGUAGE_NAMES.get(source_lang, "Hindi or Marathi")
        try:
            data = await self._llm.generate_json(
                system=translation_rules(),
                prompt=f"Source language: {source}. Target language: English.\nText: {text}",
                schema=schema(),
                timeout_s=timeout_s,
            )
        except LLMError as exc:
            raise ServiceError(exc.code, exc.message) from exc
        answer = data.get("text")
        if not isinstance(answer, str) or not answer.strip():
            raise ServiceError("bad_output", "no text in the translation")
        return answer.strip()


def make_translator(settings: Settings, llm: LLMClient | None) -> Translator | None:
    """TRANSLATE_URL when set (IndicTrans2), else the LLM, else None."""
    if settings.translate_url.strip():
        return HttpTranslator(settings.translate_url.strip())
    if llm is not None:
        return LLMTranslator(llm)
    return None


@dataclass(frozen=True)
class Translation:
    text: str  # what the parser reads
    translated: bool
    warning: str | None = None
    reason: str = ""
    ms: int | None = None


def source_language(language: str | None) -> str:
    """hi or mr; Devanagari text under an English hint is sent as Hindi (IndicTrans2 needs one)."""
    return language if language in LANGUAGE_NAMES else "hi"


async def to_english(
    text: str, language: str | None, translator: Translator | None, *, timeout_s: float
) -> Translation:
    """English for the parser, or the original text (never raises)."""
    if not needs_translation(text):
        return Translation(text, False, reason="no Devanagari")
    if translator is None:
        log.info("translate: no translator configured; the parser reads the original text")
        return Translation(text, False, reason="no translator")

    def failed(reason: str, ms: int | None) -> Translation:
        log.warning("translate: %s; the parser reads the original text", reason)
        return Translation(text, False, TRANSLATE_FAILED, reason, ms)

    if timeout_s <= 0:
        return failed("no time left", None)
    started = time.perf_counter()
    try:
        english = await translator.translate(
            text, source_lang=source_language(language), target_lang="en", timeout_s=timeout_s
        )
    except ServiceError as exc:
        return failed(str(exc), _ms(started))
    except Exception as exc:  # noqa: BLE001 - any provider failure: the original text
        return failed(f"{type(exc).__name__}: {exc}", _ms(started))
    if not _LATIN_WORD.search(english):
        return failed("the answer has no English in it", _ms(started))
    ms = _ms(started)
    log.info("translate %s: %d ms", translator.model_version, ms)
    return Translation(english, True, ms=ms)


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)
