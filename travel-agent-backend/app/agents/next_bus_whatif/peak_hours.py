"""Per-city peak windows (Backend Guide section 9, Agent 6 step 6). Pure, no I/O.

Each window has a start, a busiest moment and an end (local time, IST). The What-if agent uses
them to turn the offsets "peak" and "after_peak" into a departure time:

    peak         the busiest moment of the window we are in, or of the next window today;
                 if we are already past that moment (inside the window), "now" is the peak
    after_peak   the end of that same window

Late in the evening, after the last window has ended, there is no peak left today and both
offsets are skipped (a what-if for tomorrow would not help a trip planned for today).

The windows are working assumptions until the ML person confirms them from the crowd data:
- pune    08:00-11:00 and 17:00-21:00, the same hours the rule-based stubs treat as peak
          (app/stubs/_base.py MORNING_PEAK / EVENING_PEAK); a unit test keeps the two in step.
- mumbai  07:30-11:00 and 17:30-21:30: suburban rail and BEST buses peak earlier in the
          morning and later in the evening (long commutes, later office hours).
- nashik  08:30-10:30 and 17:30-20:00: a smaller city with shorter, sharper peaks.
Weekends and holidays use the same windows for now (the crowd model already knows is_holiday).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time

from app.schemas.common import IST, City


@dataclass(frozen=True)
class PeakWindow:
    start: time
    busiest: time
    end: time  # exclusive: at `end` the peak is over

    def __post_init__(self) -> None:
        if not self.start <= self.busiest < self.end:
            raise ValueError(f"peak window must have start <= busiest < end, got {self}")


PEAK_WINDOWS: dict[City, tuple[PeakWindow, ...]] = {
    City.pune: (
        PeakWindow(time(8, 0), time(9, 0), time(11, 0)),
        PeakWindow(time(17, 0), time(18, 30), time(21, 0)),
    ),
    City.mumbai: (
        PeakWindow(time(7, 30), time(9, 0), time(11, 0)),
        PeakWindow(time(17, 30), time(19, 0), time(21, 30)),
    ),
    City.nashik: (
        PeakWindow(time(8, 30), time(9, 30), time(10, 30)),
        PeakWindow(time(17, 30), time(18, 30), time(20, 0)),
    ),
}


@dataclass(frozen=True)
class PeakSpan:
    """One window placed on a real day."""

    start: datetime
    busiest: datetime
    end: datetime


def windows(city: City | str) -> tuple[PeakWindow, ...]:
    return PEAK_WINDOWS[City(city)]


def _on_day(window: PeakWindow, day: datetime) -> PeakSpan:
    def at(t: time) -> datetime:
        return day.replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)

    return PeakSpan(at(window.start), at(window.busiest), at(window.end))


def is_peak(city: City | str, when: datetime) -> bool:
    local = when.astimezone(IST)
    return any(w.start <= local.time() < w.end for w in windows(city))


def current_or_next(city: City | str, when: datetime) -> PeakSpan | None:
    """The window `when` falls in, else the next one later the same day, else None."""
    local = when.astimezone(IST)
    for window in windows(city):
        span = _on_day(window, local)
        if local < span.end:
            return span
    return None


def peak_departure(city: City | str, when: datetime) -> datetime | None:
    """When to leave to travel at the peak: its busiest moment, never before `when`."""
    span = current_or_next(city, when)
    if span is None:
        return None
    return max(span.busiest, when.astimezone(IST))


def after_peak_departure(city: City | str, when: datetime) -> datetime | None:
    """When the current (or next) peak is over."""
    span = current_or_next(city, when)
    return None if span is None else span.end
