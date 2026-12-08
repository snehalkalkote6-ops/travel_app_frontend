"""Sunrise and sunset per city and date (Backend Guide 10.3, night mode).

NOAA's general solar position equations (accurate to about a minute at Indian latitudes): the
equation of time and the sun's declination for the day give the hour angle at which the sun's
centre is 0.833 degrees below the horizon (refraction plus the sun's radius). Times are returned
in IST (+05:30). City centres come from app/utils/geo.py.
"""

from __future__ import annotations

import math
from datetime import UTC, date, datetime, time, timedelta

from app.schemas.common import IST, City
from app.utils.geo import CITIES

ZENITH_DEG = 90.833


def _sun_minutes_utc(day: date, lat: float, lon: float, *, rising: bool) -> float:
    """Minutes after UTC midnight of sunrise (rising=True) or sunset."""
    gamma = 2 * math.pi / 365 * (day.timetuple().tm_yday - 1)
    eqtime = 229.18 * (
        0.000075
        + 0.001868 * math.cos(gamma)
        - 0.032077 * math.sin(gamma)
        - 0.014615 * math.cos(2 * gamma)
        - 0.040849 * math.sin(2 * gamma)
    )
    decl = (
        0.006918
        - 0.399912 * math.cos(gamma)
        + 0.070257 * math.sin(gamma)
        - 0.006758 * math.cos(2 * gamma)
        + 0.000907 * math.sin(2 * gamma)
        - 0.002697 * math.cos(3 * gamma)
        + 0.00148 * math.sin(3 * gamma)
    )
    phi = math.radians(lat)
    cos_ha = math.cos(math.radians(ZENITH_DEG)) / (math.cos(phi) * math.cos(decl)) - math.tan(
        phi
    ) * math.tan(decl)
    ha = math.degrees(math.acos(max(-1.0, min(1.0, cos_ha))))
    return 720 - 4 * (lon + ha if rising else lon - ha) - eqtime


def _local(day: date, minutes_utc: float) -> time:
    utc_midnight = datetime(day.year, day.month, day.day, tzinfo=UTC)
    return (utc_midnight + timedelta(minutes=minutes_utc)).astimezone(IST).timetz()


def sunrise(city: City | str, day: date) -> time:
    info = CITIES[City(city)]
    return _local(day, _sun_minutes_utc(day, info.center_lat, info.center_lon, rising=True))


def sunset(city: City | str, day: date) -> time:
    info = CITIES[City(city)]
    return _local(day, _sun_minutes_utc(day, info.center_lat, info.center_lon, rising=False))


def is_dark(city: City | str, when: datetime) -> bool:
    """True between sunset and the next sunrise in that city."""
    local = when.astimezone(IST)
    now = local.timetz()
    return now >= sunset(city, local.date()) or now < sunrise(city, local.date())
