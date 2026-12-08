"""Helpers shared by the rule-based stubs. Stubs are pure functions on plain dicts so they have the
exact same wire format as the real /predict/* endpoints (Document 1 section 3)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.schemas.common import IST

Item = dict[str, Any]
Items = list[dict[str, Any]]

# Pune-style peaks; per-city windows move to app/agents/next_bus_whatif/peak_hours.py later.
MORNING_PEAK = range(8, 11)  # 08:00-10:59
EVENING_PEAK = range(17, 21)  # 17:00-20:59
SHOULDER = (7, 11, 16, 21)


def parse_time(value: str) -> datetime:
    """ISO 8601 with offset -> aware datetime in IST."""
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=IST)
    return dt.astimezone(IST)


def hour_of(value: str) -> int:
    return parse_time(value).hour


def is_peak(hour: int) -> bool:
    return hour in MORNING_PEAK or hour in EVENING_PEAK


def is_shoulder(hour: int) -> bool:
    return hour in SHOULDER


def is_night(hour: int) -> bool:
    """22:00-04:59: night surcharge window and lower safety."""
    return hour >= 22 or hour < 5


def is_evening(hour: int) -> bool:
    return 19 <= hour < 22


def rain_mm(item: Item) -> float:
    weather = item.get("weather") or {}
    return float(weather.get("rain_mm") or 0.0)


def clip(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def r1(x: float) -> float:
    return round(x, 1)


def r2(x: float) -> float:
    return round(x, 2)
