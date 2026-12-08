"""OPTIONAL live check of the real LLM (Gemini) and gTTS with the real prompts.

Marked `live`: NOT part of the default `python -m pytest` run (pyproject.toml addopts
-m "not live"), because it calls the real internet. Run it on purpose with `.\\tasks.ps1
test-live` (= python -m pytest -m live). Also skipped when LLM_API_KEY is empty. With a key it
makes about one real call per test (1-2 s each). The timeout is generous here: this checks that
the prompts, schemas and model work together, not the request latency budget.

When Google is busy or slow (HTTP 503 / 429, or no answer within the timeout) the test is
SKIPPED with a clear message, not failed: see tests/live.py.
"""

from __future__ import annotations

from typing import Any

import pytest

from app.agents.conversation.evidence import has_money
from app.agents.conversation.parser import schema, system_prompt, user_prompt, validate
from app.agents.conversation.translate import LLMTranslator, to_english
from app.agents.decision.explain import check_text, word
from app.clients.llm_client import GeminiClient, LLMError, make_llm_client
from app.clients.service_errors import ServiceError
from app.clients.tts_client import GTTSClient, Speech
from tests.live import busy_reason, skip_message
from tests.otp_fakes import dt
from tests.settings_env import developer_settings
from tests.unit.test_decision import ALL, decide, request

SETTINGS = developer_settings()  # the real LLM_API_KEY and model from .env

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        not SETTINGS.llm_api_key.strip(), reason="LLM_API_KEY is empty: live LLM test skipped"
    ),
]


@pytest.fixture(autouse=True)
def skip_when_google_is_busy(monkeypatch: pytest.MonkeyPatch) -> None:
    """HTTP 503 ("high demand") / 429, or no answer in time, from Gemini (after the client's
    retry and fallback model) or gTTS: Google is busy, our code is not wrong, so the test is
    SKIPPED, not failed. Every Gemini call (parse, explanation, translation, ASR) goes through
    GeminiClient.generate_json_from; every gTTS call through GTTSClient.synthesize. pytest.skip
    raises a BaseException, so the app's `except Exception` fallbacks cannot swallow it."""
    real_gemini = GeminiClient.generate_json_from
    real_gtts = GTTSClient.synthesize

    async def gemini(self: GeminiClient, **kwargs: Any) -> dict[str, Any]:
        try:
            return await real_gemini(self, **kwargs)
        except LLMError as exc:
            if reason := busy_reason(exc):
                pytest.skip(skip_message("Gemini", reason, exc))
            raise

    async def gtts(self: GTTSClient, text: str, *, language: str, timeout_s: float) -> Speech:
        try:
            return await real_gtts(self, text, language=language, timeout_s=timeout_s)
        except ServiceError as exc:
            if reason := busy_reason(exc):
                pytest.skip(skip_message("gTTS", reason, exc))
            raise

    monkeypatch.setattr(GeminiClient, "generate_json_from", gemini)
    monkeypatch.setattr(GTTSClient, "synthesize", gtts)


async def test_gemini_parses_a_full_sentence() -> None:
    llm = make_llm_client(SETTINGS)
    assert llm is not None
    text = (
        "I have Rs 100, need to reach COEP by 9 AM from Hinjewadi Phase 1, don't want to walk much"
    )
    data = await llm.generate_json(
        system=system_prompt(dt("07:40"), "pune"),
        prompt=user_prompt([text]),
        schema=schema(),
        timeout_s=10.0,
    )
    ex = validate(data)
    assert ex.origin.kind == "place" and "hinjewadi" in (ex.origin.text or "").lower()
    assert ex.destination.kind == "place" and (ex.destination.text or "").upper() == "COEP"
    assert ex.max_cost_inr == 100 and ex.max_walk_m is None
    assert ex.arrive_by.time == "09:00"
    assert ex.preferences.walk == "high"


async def test_gemini_explains_in_hindi_using_only_the_facts() -> None:
    llm = make_llm_client(SETTINGS)
    assert llm is not None
    result = decide(ALL, request("hi", max_cost_inr=100, arrive_by="09:00"))
    wording = await word(result.explanation_text, result.facts, "hi", llm, timeout_s=10.0)
    print(wording)  # shown with pytest -s: the wording the real model chose
    assert wording.source == "llm", wording.reason
    assert check_text(wording.text, result.facts, "hi") is None


@pytest.mark.parametrize(
    ("lang", "text"),
    [
        ("mr", "मला हिंजवडीहून स्वारगेटला नऊ वाजेपर्यंत पोहोचायचं आहे, शंभर रुपयांच्या आत"),
        ("hi", "मुझे हिंजवडी से स्वारगेट नौ बजे तक पहुँचना है, सौ रुपये के अंदर"),
    ],
)
async def test_gemini_translates_then_parses_keeping_place_names(lang: str, text: str) -> None:
    llm = make_llm_client(SETTINGS)
    assert llm is not None
    result = await to_english(text, lang, LLMTranslator(llm), timeout_s=10.0)
    print(result.text)  # shown with pytest -s
    assert result.translated, result.reason
    assert "स्वारगेट" in result.text  # the place name kept in its script, case ending removed
    assert has_money(result.text, 100)  # "शंभर" / "सौ" became digits the evidence check reads

    data = await llm.generate_json(
        system=system_prompt(dt("07:40"), "pune"),
        prompt=user_prompt([result.text]),
        schema=schema(),
        timeout_s=10.0,
    )
    ex = validate(data)
    assert ex.destination.text == "स्वारगेट" and ex.max_cost_inr == 100
    assert ex.arrive_by.time == "09:00"


async def test_gemini_transcribes_a_marathi_voice_note() -> None:
    """gTTS speaks a Marathi request (network, no key); Gemini transcribes it (2 real calls)."""
    from app.agents.conversation.asr import instructions
    from app.agents.conversation.asr import schema as asr_schema
    from app.clients.asr_client import GeminiASR

    speech = await GTTSClient().synthesize(
        "मला स्वारगेटला जायचं आहे, शंभर रुपयांच्या आत", language="mr", timeout_s=10.0
    )
    gemini = make_llm_client(SETTINGS)
    assert isinstance(gemini, GeminiClient)
    asr = GeminiASR(gemini, instructions=instructions(), schema=asr_schema())
    heard = await asr.transcribe(speech.data, mime_type="audio/mp3", language_hint="mr",
                                 timeout_s=10.0)  # fmt: skip
    print(heard)
    assert heard.language == "mr" and heard.confidence >= SETTINGS.asr_min_confidence
    assert "स्वारगेट" in heard.text
    assert heard.english is not None and has_money(heard.english, 100)
