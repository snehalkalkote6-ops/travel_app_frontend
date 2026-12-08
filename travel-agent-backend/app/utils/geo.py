"""Geography helpers: supported cities with bounding boxes, haversine distance."""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.schemas.common import City

EARTH_RADIUS_M = 6_371_000.0


@dataclass(frozen=True)
class BBox:
    min_lat: float
    min_lon: float
    max_lat: float
    max_lon: float

    def contains(self, lat: float, lon: float) -> bool:
        return self.min_lat <= lat <= self.max_lat and self.min_lon <= lon <= self.max_lon


@dataclass(frozen=True)
class CityInfo:
    id: City
    name: str
    prefix: str
    bbox: BBox
    center_lat: float
    center_lon: float


# Generous boxes covering the metro area (PCMC for Pune; Thane and Navi Mumbai for Mumbai).
CITIES: dict[City, CityInfo] = {
    City.pune: CityInfo(
        City.pune, "Pune", "PUN", BBox(18.40, 73.65, 18.75, 74.05), 18.5204, 73.8567
    ),
    City.mumbai: CityInfo(
        City.mumbai, "Mumbai", "MUM", BBox(18.85, 72.75, 19.35, 73.15), 19.0760, 72.8777
    ),
    City.nashik: CityInfo(
        City.nashik, "Nashik", "NSK", BBox(19.90, 73.65, 20.10, 73.95), 19.9975, 73.7898
    ),
}


def city_for_point(lat: float, lon: float) -> City | None:
    for info in CITIES.values():
        if info.bbox.contains(lat, lon):
            return info.id
    return None


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in metres."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = phi2 - phi1
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))
