"""LLM client: one door to the language model (Backend Guide section 9, Agent 2 step 3).

The LLM is used for language only (CLAUDE.md rule 2): parsing the user's request into JSON
(Conversation agent), wording the explanation, and by default transcribing voice and translating
Hindi / Marathi (app/agents/conversation/asr.py, translate.py). Everything that decides stays in
code.

    llm = make_llm_client(settings)          # None when no key is set: callers use their fallback
    data = await llm.generate_json(system=..., prompt=..., schema=..., timeout_s=1.5)

LLMClient is the interface (a Protocol): any provider with generate_json() can replace Gemini;
LLM_PROVIDER selects it. Tests use a fake with the same method and never call a real API.

GeminiClient (google-genai SDK, key LLM_API_KEY, model LLM_MODEL):
- structured output: response_mime_type application/json + response_json_schema, temperature 0;
- thinking: LLM_THINKING_LEVEL (minimal by default; empty = the model's own default). Measured
  on 2026-11-16 from Pune with the real parse prompt: gemini-3.5-flash-lite with minimal thinking
  answers in a median of ~1.4 s (1.2-1.9 s), its default thinking ~1.5 s, gemini-3.1-flash-lite
  ~2 s; thinking_budget=0 is refused (HTTP 400) by the 3.5 models. No model answered under 1 s,
  so the 600 ms conversation budget cannot hold for a parse: see LLM_TIMEOUT_MS;
- a hard time limit per call with asyncio.wait_for (the request is cancelled on our side), so a
  slow answer never holds the request. NOT the SDK's own timeout: the SDK sends it to Google as a
  server deadline and the API refuses deadlines under 10 s (HTTP 400). No SDK retries either (the
  request has no time for them);
- overload (HTTP 503 "high demand" or 429): ONE retry after a 50-200 ms random pause, then the
  backup model LLM_FALLBACK_MODEL, all inside the same `timeout_s` (one deadline for every
  attempt, so the caller's timeout and the orchestrator's global deadline still hold). When the
  pause would not end before the deadline, it raises LLMError("timeout") at once instead of
  retrying. The log says which model answered. Other errors (400, network, timeout, bad JSON)
  are not retried;
- every failure (timeout, HTTP error, blocked or empty answer, text that is not a JSON object)
  raises LLMError with a short code, never anything else. The caller decides the fallback.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import time
from typing import Any, Literal, Protocol, runtime_checkable

from app.core.config import Settings, get_settings

log = logging.getLogger(__name__)

LLMErrorCode = Literal["not_configured", "timeout", "unavailable", "bad_output"]

OVERLOAD_STATUSES = frozenset({429, 503})  # worth one retry, then the fallback model
RETRY_DELAY_S = (0.05, 0.2)  # random pause before the one retry (spreads out retries)


class LLMError(Exception):
    """The LLM gave no usable answer. `code` says why (for logs and tests); `status` is the
    provider's HTTP status when it answered with an error (503 / 429 = overloaded)."""

    def __init__(self, code: LLMErrorCode, message: str, *, status: int | None = None) -> None:
        super().__init__(f"{code}: {message}")
        self.code: LLMErrorCode = code
        self.message = message
        self.status = status

    @property
    def overloaded(self) -> bool:
        """The provider said "busy, try later" (HTTP 503 or 429), not "your request is wrong"."""
        return self.status in OVERLOAD_STATUSES


@runtime_checkable
class LLMClient(Protocol):
    """What the agents need from any LLM provider."""

    @property
    def model_version(self) -> str:
        """Provider and model, e.g. gemini:gemini-3.5-flash-lite (logged with each parse)."""
        ...

    async def generate_json(
        self, *, system: str, prompt: str, schema: dict[str, Any], timeout_s: float
    ) -> dict[str, Any]:
        """One JSON object that follows `schema`, within `timeout_s`; LLMError otherwise."""
        ...


def parse_json_object(text: str | None) -> dict[str, Any]:
    """The model's text -> a JSON object, tolerating a ```json fence around it."""
    if not text or not text.strip():
        raise LLMError("bad_output", "empty answer")
    body = text.strip()
    if body.startswith("```"):
        body = body.strip("`")
        body = body.removeprefix("json").strip()
    try:
        data = json.loads(body)
    except json.JSONDecodeError as exc:
        raise LLMError("bad_output", f"not JSON: {exc.msg}") from exc
    if not isinstance(data, dict):
        raise LLMError("bad_output", f"expected a JSON object, got {type(data).__name__}")
    return data


class GeminiClient:
    """Google Gemini through the official google-genai SDK."""

    def __init__(self, *, settings: Settings | None = None, client: Any | None = None) -> None:
        cfg = settings or get_settings()
        self.model = cfg.llm_model
        fallback = cfg.llm_fallback_model.strip()
        self.fallback_model = fallback if fallback and fallback != self.model else None
        self.thinking_level = cfg.llm_thinking_level.strip() or None
        if client is None:
            if not cfg.llm_api_key.strip():
                raise LLMError("not_configured", "LLM_API_KEY is empty")
            from google import genai  # imported here: the SDK is only needed with a key
            from google.genai import types

            client = genai.Client(
                api_key=cfg.llm_api_key,
                http_options=types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1)),
            )
        self._client = client

    @property
    def model_version(self) -> str:
        return f"gemini:{self.model}"

    async def generate_json(
        self, *, system: str, prompt: str, schema: dict[str, Any], timeout_s: float
    ) -> dict[str, Any]:
        return await self.generate_json_from(
            system=system, contents=prompt, schema=schema, timeout_s=timeout_s
        )

    async def generate_json_from(
        self, *, system: str, contents: Any, schema: dict[str, Any], timeout_s: float
    ) -> dict[str, Any]:
        """generate_json() with any Gemini contents, e.g. [audio Part, text] for transcription.

        HTTP 503 / 429 (overloaded): one retry of LLM_MODEL after a short random pause, then
        LLM_FALLBACK_MODEL once. All attempts share ONE deadline, `timeout_s` from now: the
        caller's timeout (already cut to the orchestrator's global deadline) is never exceeded.
        Any other error is not retried. The last error is raised as LLMError.
        """
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_s
        started = time.perf_counter()
        last_status: int | None = None  # the overload status that triggered the retry
        models = [self.model, self.model]
        if self.fallback_model:
            models.append(self.fallback_model)
        for attempt, model in enumerate(models):
            if attempt == 1:  # the retry: a short random pause first, never past the deadline
                # RETRY_DELAY_S is read here, at call time (tests patch it)
                pause = random.uniform(*RETRY_DELAY_S)  # noqa: S311 - jitter, not crypto
                if pause >= deadline - loop.time():
                    # The retry could not even start before the deadline: give up now. Sleeping
                    # "until the deadline" is not safe either: asyncio fires timers up to one
                    # clock tick early (15.6 ms on Windows), so a retry would slip out with a
                    # few ms left and could answer after the caller's deadline.
                    raise LLMError(
                        "timeout",
                        f"HTTP {last_status}, no time left for a retry within "
                        f"{timeout_s * 1000:.0f} ms",
                    )
                await asyncio.sleep(pause)
            left = deadline - loop.time()
            if left <= 0:
                raise LLMError("timeout", f"no answer within {timeout_s * 1000:.0f} ms")
            try:
                data = await self._ask(model, system, contents, schema, left, timeout_s)
            except LLMError as exc:
                if not exc.overloaded or attempt == len(models) - 1:
                    raise
                last_status = exc.status
                step = "retrying" if attempt == 0 else f"trying fallback {self.fallback_model}"
                log.warning("llm gemini:%s answered HTTP %s: %s", model, exc.status, step)
                continue
            log.info(
                "llm gemini:%s answered in %d ms%s",
                model,
                int((time.perf_counter() - started) * 1000),
                "" if attempt == 0 else f" (attempt {attempt + 1}, after HTTP 503/429)",
            )
            return data
        raise AssertionError("unreachable: the last attempt returns or raises")

    async def _ask(
        self,
        model: str,
        system: str,
        contents: Any,
        schema: dict[str, Any],
        wait_s: float,
        timeout_s: float,
    ) -> dict[str, Any]:
        """One request to `model`, waiting at most `wait_s`; LLMError on any failure."""
        from google.genai import errors, types

        thinking = (
            types.ThinkingConfig(thinking_level=self.thinking_level)
            if self.thinking_level
            else None
        )
        config = types.GenerateContentConfig(
            system_instruction=system,
            temperature=0.0,
            response_mime_type="application/json",
            response_json_schema=schema,
            thinking_config=thinking,
        )
        try:
            response = await asyncio.wait_for(
                self._client.aio.models.generate_content(
                    model=model, contents=contents, config=config
                ),
                wait_s,
            )
        except TimeoutError as exc:
            raise LLMError("timeout", f"no answer within {timeout_s * 1000:.0f} ms") from exc
        except errors.APIError as exc:
            raise LLMError(
                "unavailable", f"HTTP {exc.code}: {exc.message}", status=exc.code
            ) from exc
        except Exception as exc:  # noqa: BLE001 - network errors, SDK bugs: one error type out
            raise LLMError("unavailable", f"{type(exc).__name__}: {exc}") from exc
        try:
            text = response.text
        except Exception as exc:  # noqa: BLE001 - a blocked answer can raise on .text
            raise LLMError("bad_output", f"no text in the answer: {exc}") from exc
        return parse_json_object(text)


def make_llm_client(settings: Settings | None = None) -> LLMClient | None:
    """The configured provider, or None when it cannot be used (no key): callers fall back."""
    cfg = settings or get_settings()
    if not cfg.llm_api_key.strip():
        log.info("LLM_API_KEY is empty: requests in words get the no-LLM fallback")
        return None
    if cfg.llm_provider == "gemini":
        return GeminiClient(settings=cfg)
    raise ValueError(f"unknown LLM_PROVIDER {cfg.llm_provider!r}; supported: gemini")
