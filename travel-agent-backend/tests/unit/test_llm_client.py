"""GeminiClient on HTTP 503 / 429: one quick retry, then LLM_FALLBACK_MODEL, all inside timeout_s.

A FAKE SDK client plays a script of outcomes (an answer, an overload error, a slow answer) and
records which model each request asked; no real API call.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

import pytest
from google.genai import errors

from app.clients import llm_client
from app.clients.llm_client import GeminiClient, LLMError
from app.core.config import Settings


def overloaded(code: int = 503) -> errors.APIError:
    status = "UNAVAILABLE" if code == 503 else "RESOURCE_EXHAUSTED"
    message = "This model is currently experiencing high demand."
    return errors.ServerError(code, {"error": {"code": code, "message": message, "status": status}})


SLOW = "slow"  # the fake waits 1 s before answering


class ScriptedModels:
    """generate_content() plays `script` in order: an exception is raised, SLOW sleeps 1 s,
    anything else is the JSON answer."""

    def __init__(self, *script: Any) -> None:
        self.script = list(script)
        self.asked: list[str] = []

    async def generate_content(self, *, model: str, contents: Any, config: Any) -> Any:
        self.asked.append(model)
        step = self.script.pop(0)
        if step == SLOW:
            await asyncio.sleep(1)
            step = {"late": True}
        if isinstance(step, BaseException):
            raise step
        return type("Response", (), {"text": json.dumps(step)})()


def gemini(*script: Any, fallback: str = "backup-1") -> tuple[GeminiClient, ScriptedModels]:
    models = ScriptedModels(*script)
    sdk = type("Client", (), {"aio": type("Aio", (), {"models": models})()})()
    cfg = Settings(_env_file=None, llm_model="main-1", llm_fallback_model=fallback)
    return GeminiClient(settings=cfg, client=sdk), models


@pytest.fixture(autouse=True)
def quick_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm_client, "RETRY_DELAY_S", (0.01, 0.02))


async def ask(client: GeminiClient, timeout_s: float = 1.0) -> dict[str, Any]:
    return await client.generate_json(system="s", prompt="p", schema={}, timeout_s=timeout_s)


async def test_first_answer_needs_no_retry() -> None:
    client, models = gemini({"ok": 1})
    assert await ask(client) == {"ok": 1}
    assert models.asked == ["main-1"]


async def test_503_then_the_retry_answers(caplog: pytest.LogCaptureFixture) -> None:
    client, models = gemini(overloaded(503), {"ok": 2})
    with caplog.at_level(logging.INFO, logger="app.clients.llm_client"):
        assert await ask(client) == {"ok": 2}
    assert models.asked == ["main-1", "main-1"]
    assert "gemini:main-1 answered in" in caplog.text and "attempt 2" in caplog.text


async def test_503_twice_then_the_fallback_model_answers(caplog: pytest.LogCaptureFixture) -> None:
    client, models = gemini(overloaded(503), overloaded(429), {"ok": 3})
    with caplog.at_level(logging.INFO, logger="app.clients.llm_client"):
        assert await ask(client) == {"ok": 3}
    assert models.asked == ["main-1", "main-1", "backup-1"]
    assert "trying fallback backup-1" in caplog.text
    assert "gemini:backup-1 answered in" in caplog.text  # the log says which model answered


async def test_all_overloaded_is_an_llm_error() -> None:
    client, models = gemini(overloaded(), overloaded(), overloaded(429))
    with pytest.raises(LLMError) as err:
        await ask(client)
    assert err.value.code == "unavailable" and err.value.status == 429 and err.value.overloaded
    assert models.asked == ["main-1", "main-1", "backup-1"]


async def test_no_fallback_model_configured_stops_after_the_retry() -> None:
    client, models = gemini(overloaded(), overloaded(), fallback="")
    with pytest.raises(LLMError) as err:
        await ask(client)
    assert err.value.overloaded and models.asked == ["main-1", "main-1"]
    same, _ = gemini(fallback="main-1")  # the main model as its own backup: no third call
    assert same.fallback_model is None


async def test_other_errors_are_not_retried() -> None:
    bad_request = errors.ClientError(400, {"error": {"message": "bad", "status": "INVALID"}})
    for failure in (bad_request, ConnectionError("no route to host")):
        client, models = gemini(failure, {"never": "asked"})
        with pytest.raises(LLMError) as err:
            await ask(client)
        assert err.value.code == "unavailable" and not err.value.overloaded
        assert models.asked == ["main-1"]
    slow, models = gemini(SLOW, {"never": "asked"})
    with pytest.raises(LLMError) as err:
        await ask(slow, timeout_s=0.05)
    assert err.value.code == "timeout" and models.asked == ["main-1"]


async def test_retry_and_fallback_never_run_past_the_callers_timeout() -> None:
    # 503, 503, then a fallback that would take 1 s: cut at the ONE 0.3 s deadline
    client, models = gemini(overloaded(), overloaded(), SLOW)
    started = time.perf_counter()
    with pytest.raises(LLMError) as err:
        await ask(client, timeout_s=0.3)
    elapsed = time.perf_counter() - started
    assert err.value.code == "timeout" and models.asked == ["main-1", "main-1", "backup-1"]
    assert 0.25 <= elapsed < 0.45  # the whole sequence, not 0.3 s per attempt


async def test_retry_pause_is_read_at_call_time(monkeypatch: pytest.MonkeyPatch) -> None:
    # patched AFTER the client was built: the pause must still be 0.3 s, not the 10-20 ms default
    client, models = gemini(overloaded(), {"ok": 4})
    monkeypatch.setattr(llm_client, "RETRY_DELAY_S", (0.3, 0.3))
    started = time.perf_counter()
    assert await ask(client, timeout_s=2.0) == {"ok": 4}
    assert models.asked == ["main-1", "main-1"]
    assert time.perf_counter() - started >= 0.28  # asyncio may wake one 15.6 ms tick early


@pytest.mark.parametrize("run", range(20))  # it used to fail ~1 run in 5: run it many times
async def test_retry_pause_is_cut_at_the_deadline(
    monkeypatch: pytest.MonkeyPatch, run: int
) -> None:
    # a 5 s pause with a 0.1 s timeout: LLMError("timeout") on time, the retry is never sent
    monkeypatch.setattr(llm_client, "RETRY_DELAY_S", (5.0, 5.0))
    client, models = gemini(overloaded(), {"never": "asked"})
    started = time.perf_counter()
    with pytest.raises(LLMError) as err:
        await ask(client, timeout_s=0.1)
    assert err.value.code == "timeout" and "no time left for a retry" in err.value.message
    assert models.asked == ["main-1"]
    assert time.perf_counter() - started < 0.1
