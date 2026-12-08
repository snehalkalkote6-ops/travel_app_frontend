"""Agent 7 step 7: the LLM's explanation, its number check and the template fallback.

The facts come from a real decision run on the journeys of test_decision.py:
    best B   Bus 125 + auto, Rs 70, 40 min, 350 m walking, 84% on time by 09:00
    removed  Metro L1 + auto, Rs 120 over the Rs 100 limit
so the numbers the LLM may use are 125, 70, 40, 350, 84, 9, 0 (09:00), 1 (L1 and the count),
120 and 100. A fake LLM answers; no test here reaches a real API.
"""

from __future__ import annotations

import asyncio
import time
from decimal import Decimal
from typing import Any

import pytest

from app.agents.decision.explain import (
    EXPLAIN_FAILED,
    Fact,
    Wording,
    check_text,
    explain_empty,
    numbers_in,
    system_prompt,
    user_prompt,
    word,
)
from app.clients.llm_client import LLMError
from tests.unit.test_conversation import FakeLLM
from tests.unit.test_decision import ALL, decide, request


def ranked(lang: str = "en") -> tuple[str, list[Fact]]:
    result = decide(ALL, request(lang, max_cost_inr=100, arrive_by="09:00"))
    return result.explanation_text, result.facts


async def wording(answer: Any, lang: str = "en", **kwargs: Any) -> tuple[Wording, FakeLLM, str]:
    template, facts = ranked(lang)
    llm = FakeLLM(answer)
    kwargs.setdefault("timeout_s", 1.5)
    return await word(template, facts, lang, llm, **kwargs), llm, template


class SlowLLM:
    """Never answers in time and ignores its own timeout (our hard limit must still hold)."""

    model_version = "fake:slow"

    async def generate_json(
        self, *, system: str, prompt: str, schema: dict[str, Any], timeout_s: float
    ) -> dict[str, Any]:
        await asyncio.sleep(5)
        return {"text": "too late"}


# --------------------------------------------------------------------------- numbers


@pytest.mark.parametrize(
    ("text", "numbers"),
    [
        ("Rs 70, about 40 min", {70, 40}),
        ("₹७०, लगभग ४० मिनट", {70, 40}),  # Hindi / Marathi digits
        ("by 09:00", {9, 0}),
        ("०९:०० पर्यंत", {9, 0}),
        ("84%.", {84}),  # the full stop is not a decimal point
        ("1,200 m and 1,20,000", {1200, 120000}),  # thousands, Indian grouping
        ("Rs 55.5", {Decimal("55.5")}),
        ("Bus 125 + auto, Metro L1", {125, 1}),
        ("no numbers here", set()),
    ],
)
def test_numbers_in_any_digits(text: str, numbers: set[Any]) -> None:
    assert numbers_in(text) == {Decimal(n) for n in numbers}


def test_numbers_from_internal_ids_are_not_allowed() -> None:
    facts = [Fact("status", "ok"), Fact("best.journey_id", "PUN:J_2231"), Fact("best.walk_m", 350)]
    assert check_text("Only 350 m of walking.", facts, "en") is None
    assert check_text("Route 2231, 350 m of walking.", facts, "en") == (
        "numbers not in the facts: 2231"
    )


def test_the_prompt_lists_the_facts_but_no_ids() -> None:
    template, facts = ranked("mr")
    prompt = user_prompt(facts, template)
    assert "- best.label: बस 125 + रिक्षा" in prompt
    assert "- best.cost_inr: 70\n" in prompt  # 70.0 is shown as the user reads it
    assert "- removed.value: ₹120" in prompt
    assert "journey_id" not in prompt
    assert template in prompt
    assert "Marathi" in system_prompt("mr") and "Devanagari" in system_prompt("mr")


# --------------------------------------------------------------------------- accepted


async def test_good_english_text_is_used() -> None:
    text = (
        "Take Bus 125 and then an auto: Rs 70 and about 40 minutes, with only 350 m on foot. "
        "You have an 84% chance to arrive by 09:00. Metro L1 + auto was left out at Rs 120, "
        "over your Rs 100 budget."
    )
    w, llm, _ = await wording({"text": text})
    assert w == Wording(text, "llm", None, "", w.llm_ms)
    assert len(llm.calls) == 1
    call = llm.calls[0]
    assert call["timeout_s"] == 1.5 and call["schema"]["required"] == ["text"]


async def test_hindi_text_with_devanagari_digits_is_used() -> None:
    text = (
        "बस 125 और फिर ऑटो लें: ₹७०, लगभग ४० मिनट और कुल ३५० मीटर पैदल। ०९:०० तक पहुँचने की संभावना ८४% है।"
    )
    w, _, _ = await wording({"text": text}, "hi")
    assert w.source == "llm" and w.text == text and w.warning is None


async def test_marathi_text_with_mixed_digits_is_used() -> None:
    text = "बस 125 आणि रिक्षा: ₹70, सुमारे ४० मिनिटे, एकूण 350 मीटर चालणे."
    w, _, _ = await wording({"text": text}, "mr")
    assert w.source == "llm"


async def test_nothing_passed_is_worded_too() -> None:
    result = decide(ALL, request(max_cost_inr=20))
    text = "No route fits Rs 20. The cheapest, Bus 110 + Bus 5, costs Rs 25 and takes 56 min."
    w = await word(result.explanation_text, result.facts, "en", FakeLLM({"text": text}),
                   timeout_s=1.5)  # fmt: skip
    assert w.source == "llm" and w.text == text


# --------------------------------------------------------------------------- rejected


async def test_an_invented_number_falls_back_to_the_template() -> None:
    text = "Take Bus 125 and an auto: Rs 70, about 45 minutes."  # 45 is not a fact
    w, _, template = await wording({"text": text})
    assert w.source == "template" and w.text == template
    assert w.warning == EXPLAIN_FAILED
    assert w.reason == "check failed: numbers not in the facts: 45"


async def test_an_invented_devanagari_number_is_caught() -> None:
    text = "बस 125 आणि रिक्षा: ₹८०, सुमारे ४० मिनिटे."  # ₹80 instead of ₹70
    w, _, template = await wording({"text": text}, "mr")
    assert w.text == template and w.warning == EXPLAIN_FAILED
    assert w.reason.endswith("numbers not in the facts: 80")


@pytest.mark.parametrize(
    ("lang", "text"),
    [
        ("hi", "Take Bus 125 and an auto, Rs 70."),  # English for a Hindi user
        ("en", "बस 125 और ऑटो, ₹70।"),  # Hindi for an English user
    ],
)
async def test_the_wrong_language_falls_back(lang: str, text: str) -> None:
    w, _, template = await wording({"text": text}, lang)
    assert w.text == template and w.warning == EXPLAIN_FAILED
    assert "not written in" in w.reason


@pytest.mark.parametrize("answer", [{"text": ""}, {"text": "x" * 501}, {"words": "Bus 125"}])
async def test_an_empty_long_or_malformed_answer_falls_back(answer: dict[str, Any]) -> None:
    w, _, template = await wording(answer)
    assert w.text == template and w.warning == EXPLAIN_FAILED


# --------------------------------------------------------------------------- failures and skips


async def test_a_timeout_falls_back_without_waiting() -> None:
    template, facts = ranked()
    started = time.perf_counter()
    w = await word(template, facts, "en", SlowLLM(), timeout_s=0.05)
    assert time.perf_counter() - started < 1  # our own limit, not the fake's 5 s
    assert w.text == template and w.warning == EXPLAIN_FAILED and w.reason == "timeout"


async def test_the_providers_own_timeout_falls_back_too() -> None:
    w, _, template = await wording(LLMError("timeout", "no answer within 1500 ms"))
    assert w.text == template and w.warning == EXPLAIN_FAILED and w.reason == "timeout"


@pytest.mark.parametrize("error", [LLMError("unavailable", "HTTP 503"), RuntimeError("SDK bug")])
async def test_any_llm_error_falls_back(error: Exception) -> None:
    w, _, template = await wording(error)
    assert w.text == template and w.warning == EXPLAIN_FAILED


async def test_no_llm_keeps_the_template_without_a_warning() -> None:
    template, facts = ranked()
    w = await word(template, facts, "en", None, timeout_s=1.5)
    assert w == Wording(template, "template", None, "no_llm")


async def test_near_the_deadline_the_llm_is_not_called() -> None:
    w, llm, template = await wording({"text": "unused"}, timeout_s=0.4, min_s=1.0)
    assert llm.calls == []
    assert w.text == template and w.warning is None and w.reason.startswith("deadline")


async def test_past_the_deadline_the_llm_is_not_called() -> None:
    w, llm, _ = await wording({"text": "unused"}, timeout_s=-0.2)
    assert llm.calls == [] and w.warning is None


async def test_no_routes_keeps_its_one_line_template() -> None:
    text, facts = explain_empty("hi")
    llm = FakeLLM({"text": "unused"})
    w = await word(text, facts, "hi", llm, timeout_s=1.5)
    assert llm.calls == [] and w.text == text and w.warning is None
