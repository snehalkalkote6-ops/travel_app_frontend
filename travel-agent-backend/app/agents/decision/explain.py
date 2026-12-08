"""Step 7, explanation (Backend Guide section 9, Agent 7 step 7; fallback in section 12).

1. Facts in code: every number the user will read, with a stable key (explain_ranked,
   explain_nothing, explain_empty), and the deterministic template text from app/utils/i18n.py
   (en, hi, mr). Synchronous, inside decision.run. Template text in the normal case:
       Best: Bus 125 + auto. Rs 55, about 48 min, 400 m of walking in total.
       88% chance to arrive by 09:00.                      (only with a deadline)
       Metro + auto was removed: Rs 120 is over your Rs 100 limit.   (the nearest miss, if any)
   When nothing passes, see explain_nothing().
2. Wording, word() (async; the orchestrator's explain node calls it after the decision): the LLM
   gets the facts (prompts/explain.md, prompts/explain.schema.json) and writes 1-3 friendly
   sentences in the user's language. check_text() accepts its text only if
     - every number in it is a number in the facts: ASCII digits and Devanagari digits (०-९,
       Hindi and Marathi) alike, in fact any Unicode digits, so no script slips past the check;
       "09:00" counts as 9 and 0, "1,200" as 1200; internal IDs are not facts;
     - it is in the right script (Devanagari for hi and mr, none for en), not empty, not too long.
   Otherwise the template text from step 1 stays:
       no LLM configured, deadline near, nothing to explain -> template, no warning (planned)
       timeout, LLM error, bad answer, failed check         -> template + llm_explain_failed
   Numbers written as words ("two") cannot be checked; the prompt forbids them.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from functools import cache
from pathlib import Path
from typing import Any, Literal

from app.agents.decision.candidate import Candidate
from app.agents.decision.filter import Violation, total_excess
from app.clients.llm_client import LLMClient, LLMError
from app.schemas.common import IST, ROAD_MODES, TRANSIT_MODES, Language
from app.schemas.journey import Journey
from app.utils.i18n import mode_name, money, t

log = logging.getLogger(__name__)

EXPLAIN_FAILED = "llm_explain_failed"  # warning code: the LLM's text could not be used


@dataclass(frozen=True)
class Fact:
    key: str
    value: Any


def journey_label(journey: Journey, lang: Language | str) -> str:
    """'Bus 125 + auto', 'Metro', 'Cab', 'Walk': the vehicles in order, walking left out."""
    parts: list[str] = []
    for leg in journey.legs:
        mode = str(leg.mode)
        if mode in TRANSIT_MODES:
            name = mode_name(lang, mode)
            route = leg.route_short_name or (leg.route_id or "").split(":")[-1]
            parts.append(f"{name} {route}".strip())
        elif mode in ROAD_MODES:
            parts.append(mode_name(lang, mode))
    if not parts:
        parts.append(mode_name(lang, "walk"))
    label = " + ".join(parts)
    return label[:1].upper() + label[1:]


def _clock(minute_of_day: float) -> str:
    minutes = round(minute_of_day)
    return f"{minutes // 60 % 24:02d}:{minutes % 60:02d}"


def violation_values(lang: Language | str, v: Violation) -> dict[str, str]:
    """The value and limit of a violation as the user reads them."""
    if v.reason == "over_budget":
        return {"value": money(lang, v.value), "limit": money(lang, v.limit)}
    if v.reason == "too_late":
        return {"value": _clock(v.value), "limit": _clock(v.limit)}
    if v.reason == "over_walk_limit":
        return {"value": str(round(v.value)), "limit": str(round(v.limit))}
    return {"value": str(round(v.value * 100)), "limit": str(round(v.limit * 100))}


def cost_text(lang: Language | str, c: Candidate) -> str:
    """'Rs 55', or 'fare not known' when a paid leg has no price (never a made-up Rs 0)."""
    return money(lang, c.m.total_cost_inr) if c.cost_known else t(lang, "cost_unknown")


def _summary_facts(prefix: str, c: Candidate, lang: Language | str) -> list[Fact]:
    return [
        Fact(f"{prefix}.journey_id", c.id),
        Fact(f"{prefix}.label", journey_label(c.journey, lang)),
        Fact(f"{prefix}.cost_inr", c.m.total_cost_inr if c.cost_known else None),
        Fact(f"{prefix}.time_min", round(c.m.time_min_p50)),
        Fact(f"{prefix}.walk_m", c.m.walk_m),
        Fact(f"{prefix}.p_on_time_pct", round(c.m.p_on_time * 100)),
    ]


def _summary_text(key: str, c: Candidate, lang: Language | str) -> str:
    return t(
        lang,
        key,
        label=journey_label(c.journey, lang),
        cost=cost_text(lang, c),
        minutes=round(c.m.time_min_p50),
        walk_m=c.m.walk_m,
    )


def explain_ranked(
    best: Candidate,
    failed: Sequence[tuple[Candidate, list[Violation]]],
    arrive_by: datetime | None,
    lang: Language | str,
) -> tuple[str, list[Fact]]:
    facts = [Fact("status", "ok"), *_summary_facts("best", best, lang)]
    parts = [_summary_text("best", best, lang)]
    if arrive_by is not None:
        deadline = arrive_by.astimezone(IST).strftime("%H:%M")
        facts.append(Fact("deadline", deadline))
        parts.append(t(lang, "on_time", pct=round(best.m.p_on_time * 100), deadline=deadline))
    if failed:  # the nearest miss tells the user what their limits cost them
        cand, broken = min(failed, key=lambda cv: total_excess(cv[1]))
        first = broken[0]
        values = violation_values(lang, first)
        facts += [
            Fact("removed.label", journey_label(cand.journey, lang)),
            Fact("removed.reason", first.reason),
            Fact("removed.value", values["value"]),
            Fact("removed.limit", values["limit"]),
            Fact("removed.count", len(failed)),
        ]
        why = t(lang, f"why.{first.reason}", **values)
        parts.append(t(lang, "removed", label=journey_label(cand.journey, lang), why=why))
    return " ".join(parts), facts


def explain_nothing(
    closest: Candidate,
    closest_broken: Sequence[Violation],
    impossible: Sequence[Violation],
    lang: Language | str,
) -> tuple[str, list[Fact], str]:
    """(text, facts, notice) when no journey passes the limits.

    `impossible` holds, per limit that NO journey can meet, the best value any journey reaches
    ("Cheapest route is Rs 120, over your Rs 100 limit"). When every limit can be met on its own
    but no journey meets them all together, the closest option's own misses are named instead.
    """
    facts = [Fact("status", "nothing_passed"), *_summary_facts("closest", closest, lang)]
    if impossible:
        notes = [t(lang, f"impossible.{v.reason}", **violation_values(lang, v)) for v in impossible]
        for v in impossible:
            values = violation_values(lang, v)
            facts += [Fact(f"failed.{v.reason}.best", values["value"]),
                      Fact(f"failed.{v.reason}.limit", values["limit"])]  # fmt: skip
        notice = " ".join(notes)
    else:
        whys = [t(lang, f"why.{v.reason}", **violation_values(lang, v)) for v in closest_broken]
        for v in closest_broken:
            values = violation_values(lang, v)
            facts += [Fact(f"closest.{v.reason}.value", values["value"]),
                      Fact(f"closest.{v.reason}.limit", values["limit"])]  # fmt: skip
        notice = t(
            lang,
            "closest_why",
            label=journey_label(closest.journey, lang),
            why=t(lang, "join").join(whys),
        )
    text = " ".join([t(lang, "nothing"), notice, _summary_text("closest", closest, lang)])
    return text, facts, notice


def explain_empty(lang: Language | str) -> tuple[str, list[Fact]]:
    return t(lang, "none_found"), [Fact("status", "no_routes")]


# --------------------------------------------------------------------------- LLM wording

PROMPTS = Path(__file__).resolve().parent / "prompts"
MAX_CHARS = 500  # the prompt asks for at most 60 words
GRACE_S = 0.1  # our own hard limit is the LLM timeout plus this (a provider may not honour it)
HIDDEN_SUFFIXES = (".journey_id",)  # internal IDs: never shown to the LLM, never allowed numbers
WORDED_STATUSES = frozenset({"ok", "nothing_passed"})  # "no_routes" keeps its one-line template
LANGUAGES: dict[str, tuple[str, str]] = {  # code -> (name, script) for the prompt
    "en": ("English", "Latin letters"),
    "hi": ("Hindi", "Devanagari"),
    "mr": ("Marathi", "Devanagari"),
}

_NUMBER = re.compile(r"\d+(?:,\d+)*(?:\.\d+)?")  # \d is every Unicode digit, Devanagari too
_DEVANAGARI = re.compile("[\u0900-\u097f]")  # the Devanagari block (hi, mr)

Source = Literal["llm", "template"]


@dataclass(frozen=True)
class Wording:
    """The explanation to show and where it came from."""

    text: str
    source: Source
    warning: str | None = None  # EXPLAIN_FAILED when the template replaced a failed LLM text
    reason: str = ""  # why the template was kept (logs and tests): no_llm, deadline, timeout...
    llm_ms: int | None = None


def numbers_in(text: str) -> set[Decimal]:
    """Every number in `text`, whatever its digits: '₹७०' and 'Rs 70' both give 70.

    Commas between digits are thousand separators ('1,200' -> 1200, '1,20,000' -> 120000);
    '09:00' gives 9 and 0; '84%' gives 84.
    """
    out: set[Decimal] = set()
    for match in _NUMBER.finditer(text):
        ascii_digits = "".join(
            str(unicodedata.decimal(ch)) if ch.isdecimal() else ch for ch in match.group()
        )
        out.add(Decimal(ascii_digits.replace(",", "")))
    return out


def render(value: Any) -> str:
    """A fact's value as the LLM reads it: 70.0 -> '70', 55.5 -> '55.5', None -> 'unknown'."""
    if value is None:
        return "unknown"
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else f"{value:.2f}".rstrip("0").rstrip(".")
    return str(value)


def visible_facts(facts: Sequence[Fact]) -> list[tuple[str, str]]:
    """(key, rendered value) for every fact the LLM may use."""
    return [(f.key, render(f.value)) for f in facts if not f.key.endswith(HIDDEN_SUFFIXES)]


def allowed_numbers(facts: Sequence[Fact]) -> set[Decimal]:
    out: set[Decimal] = set()
    for _, value in visible_facts(facts):
        out |= numbers_in(value)
    return out


def check_text(text: str, facts: Sequence[Fact], lang: Language | str) -> str | None:
    """None when the LLM's text may be shown, else what is wrong with it."""
    body = text.strip()
    if not body:
        return "empty text"
    if len(body) > MAX_CHARS:
        return f"too long ({len(body)} characters)"
    invented = numbers_in(body) - allowed_numbers(facts)
    if invented:
        return "numbers not in the facts: " + ", ".join(str(n) for n in sorted(invented))
    wants_devanagari = str(lang) in ("hi", "mr")
    if wants_devanagari != bool(_DEVANAGARI.search(body)):
        return f"not written in {LANGUAGES.get(str(lang), LANGUAGES['en'])[0]}"
    return None


@cache
def schema() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(
        (PROMPTS / "explain.schema.json").read_text(encoding="utf-8")
    )
    return loaded


@cache
def _system_template() -> str:
    return (PROMPTS / "explain.md").read_text(encoding="utf-8")


def system_prompt(lang: Language | str) -> str:
    name, script = LANGUAGES.get(str(lang), LANGUAGES["en"])
    return _system_template().format(language_name=name, script=script)


def user_prompt(facts: Sequence[Fact], template_text: str) -> str:
    lines = ["Facts:", *(f"- {key}: {value}" for key, value in visible_facts(facts))]
    lines += ["", "Plain version (same facts; write your own, friendlier wording):", template_text]
    return "\n".join(lines)


def _status(facts: Sequence[Fact]) -> str | None:
    return next((str(f.value) for f in facts if f.key == "status"), None)


async def word(
    template_text: str,
    facts: Sequence[Fact],
    lang: Language | str,
    llm: LLMClient | None,
    *,
    timeout_s: float,
    min_s: float = 0.0,
) -> Wording:
    """The LLM's wording of `facts` if it passes check_text(), else `template_text`.

    `timeout_s` is what is left for the call (LLM_TIMEOUT_MS cut by the global deadline); below
    `min_s` the LLM is not called at all: it could not answer in time (deadline near).
    Never raises (CLAUDE.md rule 4).
    """

    def template(reason: str, *, failed: bool = False, llm_ms: int | None = None) -> Wording:
        if failed:
            log.warning("explanation: LLM text not used (%s); template kept", reason)
        else:
            log.info("explanation: template (%s)", reason)
        warning = EXPLAIN_FAILED if failed else None
        return Wording(template_text, "template", warning, reason, llm_ms)

    if llm is None:
        return template("no_llm")
    if _status(facts) not in WORDED_STATUSES:
        return template("nothing_to_explain")
    if timeout_s < min_s or timeout_s <= 0:
        return template(f"deadline: {timeout_s * 1000:.0f} ms left")

    started = time.perf_counter()
    try:
        data = await asyncio.wait_for(
            llm.generate_json(
                system=system_prompt(lang),
                prompt=user_prompt(facts, template_text),
                schema=schema(),
                timeout_s=timeout_s,
            ),
            timeout_s + GRACE_S,
        )
    except TimeoutError:
        return template("timeout", failed=True, llm_ms=_ms(started))
    except LLMError as exc:
        reason = "timeout" if exc.code == "timeout" else f"{exc.code}: {exc.message}"
        return template(reason, failed=True, llm_ms=_ms(started))
    except Exception as exc:  # noqa: BLE001 - any provider failure: the template, never a crash
        return template(f"{type(exc).__name__}: {exc}", failed=True, llm_ms=_ms(started))

    llm_ms = _ms(started)
    text = data.get("text")
    if not isinstance(text, str):
        return template("bad_output: no text field", failed=True, llm_ms=llm_ms)
    problem = check_text(text, facts, lang)
    if problem is not None:
        return template(f"check failed: {problem}", failed=True, llm_ms=llm_ms)
    log.info("explanation: LLM text used (%d ms)", llm_ms)
    return Wording(" ".join(text.split()), "llm", llm_ms=llm_ms)


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)
