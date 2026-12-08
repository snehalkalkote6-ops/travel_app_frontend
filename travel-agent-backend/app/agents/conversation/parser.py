"""The LLM's answer -> checked request parts (Backend Guide section 9, Agent 2 steps 3 and 6).

1. Prompt: prompts/parse_request.md (rules, the current time and city) as the system text, the
   user's message(s) as the content; prompts/parse_request.schema.json is the structured-output
   schema. A reply to a clarifying question is sent as the whole conversation so the LLM returns
   the combined request.
2. validate(): the LLM's JSON -> Extraction (Pydantic). Extra keys are ignored, a malformed time
   becomes null; a wrong shape raises ValidationError (the caller treats it as an LLM failure).
3. check(): the hard limits, with evidence (evidence.py). Each number or time must be in the
   user's own words (all their messages in this conversation), else it is DROPPED and named in
   `dropped`:
      max_cost_inr   money amount in the text
      max_walk_m     distance in the text; else the user's saved max_walk_m (allowed: it came
                     from their preferences), else none
      arrive_by      clock time in the text; "tomorrow" only when the word is there
      depart_after   "in N minutes" or a clock time in the text, else now
   Times are resolved in code, not by the LLM: HH:MM on today's date (IST), the next day when
   that moment has already passed (or "tomorrow" was said); never before now.
   min_p_on_time is the app setting (MIN_P_ON_TIME) and only when there is an arrive_by.
4. simple_extraction(): the no-LLM fallback (places only, no limits), used when the LLM fails or
   is not configured. Deliberately narrow, because guessing a place is worse than asking: only
   "... from X to Y" and a message that starts with "to Y" / "reach Y" / "go to Y". A bare
   "X to Y" is NOT read ("Safest way to my college" would make "Safest way" the origin); the
   clarifying question asks for the "from X to Y" form instead. Words only the user knows (home,
   my college, office ...) become personal places, which are asked about, never searched.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.agents.conversation import evidence
from app.core.config import Settings
from app.schemas.common import IST, Constraints

PROMPTS = Path(__file__).resolve().parent / "prompts"

PlaceKind = Literal["place", "current_location", "personal", "none"]
Importance = Literal["high", "low", "not_stated"]
Day = Literal["today", "tomorrow"]


class _Lenient(BaseModel):
    model_config = ConfigDict(extra="ignore")


def _hhmm(value: Any) -> str | None:
    """'9:00' / '09:00' -> '09:00'; anything else -> None (one bad field never fails the parse)."""
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", value)
    if not match:
        return None
    hour, minute = int(match[1]), int(match[2])
    if hour > 23 or minute > 59:
        return None
    return f"{hour:02d}:{minute:02d}"


class PlaceMention(_Lenient):
    text: str | None = None
    kind: PlaceKind = "none"

    @field_validator("text")
    @classmethod
    def _strip(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = " ".join(value.split()).strip(" ,.;:!?\"'")
        return cleaned or None

    @model_validator(mode="after")
    def _consistent(self) -> PlaceMention:
        if self.kind in ("place", "personal") and self.text is None:
            self.kind = "none"
        if self.kind == "none":
            self.text = None
        return self


class Depart(_Lenient):
    time: str | None = None
    in_minutes: int | None = Field(default=None, ge=0, le=24 * 60)
    day: Day | None = None

    @field_validator("time", mode="before")
    @classmethod
    def _time(cls, value: Any) -> str | None:
        return _hhmm(value)


class ArriveBy(_Lenient):
    time: str | None = None
    day: Day | None = None

    @field_validator("time", mode="before")
    @classmethod
    def _time(cls, value: Any) -> str | None:
        return _hhmm(value)


class Preferences(_Lenient):
    time: Importance = "not_stated"
    cost: Importance = "not_stated"
    safety: Importance = "not_stated"
    crowd: Importance = "not_stated"
    walk: Importance = "not_stated"
    on_time: Importance = "not_stated"

    def stated(self) -> dict[str, Importance]:
        return {k: v for k, v in self.model_dump().items() if v != "not_stated"}


class Extraction(_Lenient):
    """What the user said about the trip (the LLM's answer, or the no-LLM fallback's)."""

    origin: PlaceMention = Field(default_factory=PlaceMention)
    destination: PlaceMention = Field(default_factory=PlaceMention)
    depart: Depart = Field(default_factory=Depart)
    arrive_by: ArriveBy = Field(default_factory=ArriveBy)
    max_cost_inr: float | None = Field(default=None, ge=0)
    max_walk_m: float | None = Field(default=None, ge=0)
    preferences: Preferences = Field(default_factory=Preferences)
    confidence: float = Field(default=0.5, ge=0, le=1)


def validate(data: dict[str, Any]) -> Extraction:
    return Extraction.model_validate(data)


# --------------------------------------------------------------------------- prompt


@cache
def schema() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(
        (PROMPTS / "parse_request.schema.json").read_text(encoding="utf-8")
    )
    return loaded


@cache
def _system_template() -> str:
    return (PROMPTS / "parse_request.md").read_text(encoding="utf-8")


def system_prompt(now: datetime, city: str) -> str:
    local = now.astimezone(IST)
    return _system_template().format(
        now=f"{local:%Y-%m-%d %H:%M}", weekday=f"{local:%A}", city=city
    )


def user_prompt(texts: Sequence[str], question: str | None = None) -> str:
    """One message, or the conversation: earlier message(s), our question, the answer."""
    if len(texts) == 1 or question is None:
        return "\n".join(f"User: {t}" for t in texts)
    earlier, answer = texts[:-1], texts[-1]
    lines = [f"User: {t}" for t in earlier]
    lines += [f"Assistant (asked): {question}", f"User: {answer}"]
    return "\n".join(lines)


# --------------------------------------------------------------------------- limits


@dataclass
class Checked:
    constraints: Constraints
    depart_after: datetime
    dropped: list[str] = field(default_factory=list)  # limits the user never stated


def _at(now: datetime, hhmm: str, day: Day | None, not_before: datetime) -> datetime:
    local = now.astimezone(IST)
    hour, minute = (int(x) for x in hhmm.split(":"))
    when = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if day == "tomorrow":
        return when + timedelta(days=1)
    if when <= not_before:
        when += timedelta(days=1)  # "by 9" said at 22:00 means tomorrow 09:00
    return when


def check(
    ex: Extraction,
    texts: Sequence[str],
    now: datetime,
    settings: Settings,
    saved_max_walk_m: int | None = None,
) -> Checked:
    said = "\n".join(texts)
    dropped: list[str] = []
    now = now.astimezone(IST)

    def day_of(day: Day | None) -> Day | None:
        return day if day != "tomorrow" or evidence.has_word(said, "tomorrow") else None

    depart_after = now
    if ex.depart.in_minutes is not None:
        if evidence.has_minutes(said, ex.depart.in_minutes):
            depart_after = now + timedelta(minutes=ex.depart.in_minutes)
        else:
            dropped.append("depart_after")
    elif ex.depart.time is not None:
        hour, minute = (int(x) for x in ex.depart.time.split(":"))
        if evidence.has_clock(said, hour, minute):
            depart_after = max(now, _at(now, ex.depart.time, day_of(ex.depart.day), now))
        else:
            dropped.append("depart_after")

    arrive_by = None
    if ex.arrive_by.time is not None:
        hour, minute = (int(x) for x in ex.arrive_by.time.split(":"))
        if evidence.has_clock(said, hour, minute):
            arrive_by = _at(now, ex.arrive_by.time, day_of(ex.arrive_by.day), depart_after)
        else:
            dropped.append("arrive_by")

    max_cost = None
    if ex.max_cost_inr is not None:
        if evidence.has_money(said, ex.max_cost_inr):
            max_cost = ex.max_cost_inr
        else:
            dropped.append("max_cost_inr")

    max_walk: int | None = None
    if ex.max_walk_m is not None:
        if evidence.has_distance_m(said, ex.max_walk_m):
            max_walk = round(ex.max_walk_m)
        else:
            dropped.append("max_walk_m")
    if max_walk is None:
        max_walk = saved_max_walk_m  # from the user's saved preferences, not invented

    constraints = Constraints(
        max_cost_inr=max_cost,
        arrive_by=arrive_by,
        max_walk_m=max_walk,
        min_p_on_time=settings.min_p_on_time if arrive_by is not None else None,
    )
    return Checked(constraints, depart_after, dropped)


# --------------------------------------------------------------------------- no-LLM fallback

_STOP = r"(?=\s*(?:[,.!?;]|\bby\b|\bbefore\b|\bat\b|\bunder\b|\bwithin\b|\bfor\b|\band\b|\bin\b|$))"
_FROM_TO = re.compile(rf"\bfrom\s+(?P<o>[^,.!?;]+?)\s+to\s+(?P<d>[^,.!?;]+?){_STOP}", re.I)
_PERSONAL = re.compile(
    r"^(?:my\s+.+|home|office|work|college|school|hostel|class|the\s+office|my place)$", re.I
)
_TO_ONLY = re.compile(
    r"^\s*(?:(?:i\s+)?(?:want|need|have)\s+to\s+)?"
    r"(?:go(?:ing)?\s+to|get\s+to|reach|take\s+me\s+to|to)\s+"
    rf"(?P<d>[^,.!?;]+?){_STOP}",
    re.I,
)
_HI_FROM_TO = re.compile(
    r"(?P<o>[^\s,.!?;][^,.!?;]*?)\s+(?:से|पासून)\s+(?P<d>[^\s,.!?;][^,.!?;]*?)\s+(?:तक|पर्यंत)",
)
_BY_TIME = re.compile(
    r"\b(?:by|before)\s+(?P<h>\d{1,2})(?::(?P<m>[0-5]\d))?\s*(?P<ap>a\.?m\.?|p\.?m\.?)?\b",
    re.I,
)
_LEAVE_AT = re.compile(
    r"\b(?:leave|depart|start|at|after)\s+(?P<h>\d{1,2})(?::(?P<m>[0-5]\d))?\s*(?P<ap>a\.?m\.?|p\.?m\.?)\b",
    re.I,
)
_IN_MINS = re.compile(r"\bin\s+(?P<n>\d{1,3})\s*(?:min|mins|minute|minutes)\b", re.I)
_BUDGET = re.compile(
    r"(?:(?:under|below|max|within|budget)\s*(?:rs\.?|inr|₹)?\s*(?P<a1>\d+(?:\.\d+)?)"
    r"|(?:rs\.?|inr|₹)\s*(?P<a2>\d+(?:\.\d+)?)"
    r"|(?P<a3>\d+(?:\.\d+)?)\s*(?:rupees|rs\.?|inr))\b",
    re.I,
)
_WALK_LIMIT = re.compile(
    r"\b(?:walk(?:ing)?(?:\s+limit|\s+under|\s+less\s+than)?\s*(?:of\s*)?|within\s+)"
    r"(?P<w>\d+(?:\.\d+)?)\s*(?P<u>km|kms|m|mtr|mtrs|meter|meters|metre|metres)\b",
    re.I,
)


def _mention(text: str) -> PlaceMention:
    words = text.strip()
    return PlaceMention(text=words, kind="personal" if _PERSONAL.match(words) else "place")


def _parse_hhmm(h_str: str, m_str: str | None, ap: str | None) -> str | None:
    hour = int(h_str)
    minute = int(m_str) if m_str else 0
    if ap:
        low = ap.lower().replace(".", "")
        if low == "pm" and hour < 12:
            hour += 12
        elif low == "am" and hour == 12:
            hour = 0
    if 0 <= hour <= 23 and 0 <= minute <= 59:
        return f"{hour:02d}:{minute:02d}"
    return None


def _extract_preferences(text: str) -> Preferences:
    low = text.lower()
    prefs = Preferences()
    if re.search(r"\b(?:safest|safe|safety|secure)\b|सुरक्षित", low):
        prefs.safety = "high"
    if re.search(
        r"\b(?:cost|price|money)\s+(?:doesn'?t|does\s+not)\s+matter\b|\bany\s+cost\b", low
    ):
        prefs.cost = "low"
    elif re.search(r"\b(?:cheapest|cheap|budget|low\s+cost|economical)\b|स्वस्त|सस्ता", low):
        prefs.cost = "high"
    if re.search(r"\bnot\s+in\s+a\s+hurry\b|\bno\s+rush\b", low):
        prefs.time = "low"
    elif re.search(r"\b(?:fastest|fast|quick|quickly|hurry|urgent)\b|लवकर|जल्दी", low):
        prefs.time = "high"
    if re.search(
        r"\b(?:less\s+crowd|less\s+crowded|unpacked|empty|comfortable|seat)\b"
        r"|कमी\s+गर्दी|कम\s+भीड़",
        low,
    ):
        prefs.crowd = "high"
    if re.search(
        r"\b(?:less\s+walk|minimal\s+walk|no\s+walk|wheelchair|step[- ]free)\b|कमी\s+चालणे",
        low,
    ):
        prefs.walk = "high"
    if re.search(r"\b(?:on\s+time|punctual|reliable)\b", low):
        prefs.on_time = "high"
    return prefs


def _enrich_extraction(
    text: str, origin: PlaceMention | None = None, destination: PlaceMention | None = None
) -> Extraction:
    day: Day | None = "tomorrow" if re.search(r"\btomorrow\b|उद्या|कल", text, re.I) else None
    depart = Depart(day=day)
    if (m := _IN_MINS.search(text)) is not None:
        depart = Depart(in_minutes=int(m["n"]), day=day)
    elif (m := _LEAVE_AT.search(text)) is not None:
        depart = Depart(time=_parse_hhmm(m["h"], m["m"], m["ap"]), day=day)

    arrive_by = ArriveBy()
    if (m := _BY_TIME.search(text)) is not None:
        arrive_by = ArriveBy(time=_parse_hhmm(m["h"], m["m"], m["ap"]), day=day)

    max_cost: float | None = None
    if (m := _BUDGET.search(text)) is not None:
        raw_cost = m["a1"] or m["a2"] or m["a3"]
        if raw_cost:
            max_cost = float(raw_cost)

    max_walk: float | None = None
    if (m := _WALK_LIMIT.search(text)) is not None:
        val = float(m["w"])
        unit = m["u"].lower()
        max_walk = val * 1000.0 if unit.startswith("km") else val

    return Extraction(
        origin=origin or PlaceMention(),
        destination=destination or PlaceMention(),
        depart=depart,
        arrive_by=arrive_by,
        max_cost_inr=max_cost,
        max_walk_m=max_walk,
        preferences=_extract_preferences(text),
        confidence=0.5,
    )


def simple_extraction(text: str) -> Extraction | None:
    """Places + constraints/prefs from explicit '... from X to Y', leading 'to Y', or HI/MR."""
    cleaned = text.strip()
    match = _FROM_TO.search(cleaned)
    if match:
        return _enrich_extraction(
            cleaned, origin=_mention(match["o"]), destination=_mention(match["d"])
        )
    match = _HI_FROM_TO.search(cleaned)
    if match:
        return _enrich_extraction(
            cleaned, origin=_mention(match["o"]), destination=_mention(match["d"])
        )
    match = _TO_ONLY.match(cleaned)
    if match:
        return _enrich_extraction(cleaned, destination=_mention(match["d"]))
    return None
