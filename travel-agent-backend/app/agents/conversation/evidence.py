"""Evidence for hard limits: is a number or time really in what the user wrote? Pure code.

Golden rule (Backend Guide section 9, Agent 2 step 6): hard limits are NEVER invented. The LLM
may hallucinate "max_cost_inr: 150" or turn the 100 of "Rs 100" into a 100 m walking limit, so
after it answers every limit is checked here against the user's own words, with its unit:

    money     has_money(text, 100)        "Rs 100", "₹100", "100 rupees", "1,000 rs", "budget 100",
                                          "a hundred rupees"; a bare number counts, a number
                                          written as a time or a distance does not
    distance  has_distance_m(text, 500)   "500 m", "500 metres", "half a km" (500), "1 km" (1000);
                                          a bare number never counts
    clock     has_clock(text, 9, 0)       "9", "9 am", "9:00", "nine", "9 o'clock", "21:00" for
                                          21:00; am/pm must agree; "half past 8" (8:30), "quarter
                                          to 9" (8:45), "noon", "midnight"
    minutes   has_minutes(text, 30)       "30 minutes", "30 min", "half an hour", "an hour" (60)

numbers() does the scanning: digits (with Indian or Western thousands commas, decimals, a "k"
suffix) and English number words up to the thousands, each with the unit written next to it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

Unit = Literal["money", "m", "km", "clock", "minutes", "hours"]

EPS = 1e-6

_UNIT_WORDS: dict[str, Unit] = {
    "rupee": "money", "rupees": "money", "rs": "money", "inr": "money", "bucks": "money",
    "m": "m", "mtr": "m", "mtrs": "m", "meter": "m", "meters": "m", "metre": "m", "metres": "m",
    "km": "km", "kms": "km", "kilometer": "km", "kilometers": "km", "kilometre": "km",
    "kilometres": "km",
    "am": "clock", "pm": "clock", "oclock": "clock",
    "min": "minutes", "mins": "minutes", "minute": "minutes", "minutes": "minutes",
    "hr": "hours", "hrs": "hours", "hour": "hours", "hours": "hours",
}  # fmt: skip
_CURRENCY_BEFORE = ("rs", "inr", "₹")

_ONES = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
}  # fmt: skip
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
         "eighty": 80, "ninety": 90}  # fmt: skip
_SCALES = {"hundred": 100, "thousand": 1000}

_DIGITS = re.compile(
    r"(?<![\w.])(?P<num>\d{1,3}(?:,\d{2,3})+|\d+(?:\.\d+)?)"
    r"(?P<k>k\b)?(?::(?P<minute>[0-5]\d))?\s*(?P<unit>[a-z]+)?"
)
_WORD = re.compile(r"[a-z]+")


@dataclass(frozen=True)
class Number:
    value: float
    unit: Unit | None = None
    minute: int | None = None  # "8:45" -> value 8, minute 45
    meridiem: Literal["am", "pm"] | None = None


def _clean(text: str) -> str:
    """Lower case; a.m./p.m., o'clock and "rs." folded so the unit is one plain word."""
    out = text.lower().replace("₹", " ₹ ")
    out = re.sub(r"\ba\.\s?m\.?", "am", out)
    out = re.sub(r"\bp\.\s?m\.?", "pm", out)
    out = re.sub(r"\bo'?\s?clock\b", "oclock", out)
    return re.sub(r"\brs\.", "rs ", out)


def _unit(word: str | None) -> tuple[Unit | None, Literal["am", "pm"] | None]:
    if word is None:
        return None, None
    unit = _UNIT_WORDS.get(word)
    meridiem: Literal["am", "pm"] | None = None
    if word == "am":
        meridiem = "am"
    elif word == "pm":
        meridiem = "pm"
    return unit, meridiem


def _digit_numbers(text: str) -> list[Number]:
    found: list[Number] = []
    for match in _DIGITS.finditer(text):
        value = float(match["num"].replace(",", ""))
        if match["k"]:
            value *= 1000
        unit, meridiem = _unit(match["unit"])
        if unit == "money" and text[match.end() :].lstrip()[:1].isdigit():
            unit = None  # "by 9 Rs 100": the Rs belongs to the 100, not to the 9
        minute = int(match["minute"]) if match["minute"] else None
        if minute is not None and unit is None:
            unit = "clock"  # "9:30" is a time even without am/pm
        before = text[: match.start()].rstrip()
        if unit is None and before.endswith(_CURRENCY_BEFORE):
            unit = "money"
        found.append(Number(value, unit, minute, meridiem))
    return found


def _word_numbers(text: str) -> list[Number]:
    """English number words ("two hundred rupees", "half a km", "an hour", "noon")."""
    words = _WORD.findall(text)
    found: list[Number] = []
    i = 0
    while i < len(words):
        word = words[i]
        if word in ("noon", "midday"):
            found.append(Number(12, "clock", 0, "pm"))
        elif word == "midnight":
            found.append(Number(0, "clock", 0, "am"))
        elif word == "half" or (word in ("a", "an") and i + 1 < len(words)):
            # "half a km", "half an hour", "an hour", "a km"
            j = i + 1
            value = 0.5 if word == "half" else 1.0
            if word == "half" and j < len(words) and words[j] in ("a", "an"):
                j += 1
            unit, _ = _unit(words[j] if j < len(words) else None)
            if unit in ("km", "hours"):
                found.append(Number(value, unit))
                i = j
        elif word in _ONES or word in _TENS or word in _SCALES:  # "a hundred" starts at hundred
            total, current, j = 0, 0, i
            while j < len(words) and (
                words[j] in _ONES or words[j] in _TENS or words[j] in _SCALES or words[j] == "and"
            ):
                w = words[j]
                if w in _ONES:
                    current += _ONES[w]
                elif w in _TENS:
                    current += _TENS[w]
                elif w == "hundred":
                    current = max(current, 1) * 100
                elif w == "thousand":
                    total += max(current, 1) * 1000
                    current = 0
                j += 1
            unit, meridiem = _unit(words[j] if j < len(words) else None)
            prev = words[i - 1] if i > 0 else ""
            if unit is None and prev in _CURRENCY_BEFORE:
                unit = "money"
            found.append(Number(float(total + current), unit, None, meridiem))
            i = j - 1
        i += 1
    return found


def _phrase_times(text: str) -> list[Number]:
    """ "half past 8" -> 8:30, "quarter past 8" -> 8:15, "quarter to 9" -> 8:45."""
    found: list[Number] = []
    for match in re.finditer(r"\b(half|quarter)\s+(past|to)\s+(\d{1,2}|[a-z]+)", text):
        kind, way, hour_text = match.groups()
        if hour_text.isdigit():
            hour = int(hour_text)
        elif hour_text in _ONES:
            hour = _ONES[hour_text]
        else:
            continue
        if way == "past":
            found.append(Number(hour, "clock", 30 if kind == "half" else 15))
        elif kind == "quarter":
            found.append(Number((hour - 1) % 12 or 12, "clock", 45))
    return found


def numbers(text: str) -> list[Number]:
    """Every number in `text` with the unit written next to it (None when there is none)."""
    clean = _clean(text)
    return _digit_numbers(clean) + _word_numbers(clean) + _phrase_times(clean)


def _same(a: float, b: float) -> bool:
    return abs(a - b) < EPS


def has_money(text: str, value: float) -> bool:
    return any(n.unit in ("money", None) and _same(n.value, value) for n in numbers(text))


def has_distance_m(text: str, metres: float) -> bool:
    return any(
        (n.unit == "m" and _same(n.value, metres))
        or (n.unit == "km" and _same(n.value * 1000, metres))
        for n in numbers(text)
    )


def has_minutes(text: str, minutes: float) -> bool:
    return any(
        (n.unit == "minutes" and _same(n.value, minutes))
        or (n.unit == "hours" and _same(n.value * 60, minutes))
        for n in numbers(text)
    )


def has_clock(text: str, hour: int, minute: int) -> bool:
    """`hour`:`minute` (24 h) is written in `text` as a time or a bare hour."""
    for n in numbers(text):
        if n.unit not in ("clock", None) or n.value != int(n.value) or not 0 <= n.value <= 24:
            continue
        said = int(n.value)
        if said % 12 != hour % 12 or (n.minute or 0) != minute:
            continue
        if n.meridiem == "am" and hour >= 12:
            continue
        if n.meridiem == "pm" and hour < 12:
            continue
        if said > 12 and said != hour:  # "21:00" means exactly 21
            continue
        return True
    return False


def has_word(text: str, word: str) -> bool:
    return re.search(rf"\b{re.escape(word)}\b", text.lower()) is not None
