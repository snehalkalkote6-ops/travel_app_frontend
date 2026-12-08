"""Google encoded polyline (precision 1e-5): the format of Journey.polyline and of OTP legGeometry.

OTP returns each leg's shape as an encoded polyline with the same algorithm and precision, so a
journey polyline is made by decoding every leg's shape, joining the points in travel order and
encoding once more (app/agents/route_planner/shapes.py).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

Point = tuple[float, float]  # (lat, lon)


def _encode_value(value: int) -> str:
    value = ~(value << 1) if value < 0 else value << 1
    chunks = []
    while value >= 0x20:
        chunks.append(chr((0x20 | (value & 0x1F)) + 63))
        value >>= 5
    chunks.append(chr(value + 63))
    return "".join(chunks)


def encode_polyline(points: Sequence[Point]) -> str:
    """Google encoded polyline algorithm, precision 1e-5, (lat, lon) pairs."""
    out: list[str] = []
    prev_lat = prev_lon = 0
    for lat, lon in points:
        ilat, ilon = round(lat * 1e5), round(lon * 1e5)
        out.append(_encode_value(ilat - prev_lat))
        out.append(_encode_value(ilon - prev_lon))
        prev_lat, prev_lon = ilat, ilon
    return "".join(out)


def decode_polyline(encoded: str) -> list[Point]:
    """Inverse of encode_polyline. Raises ValueError for a truncated or malformed string."""
    points: list[Point] = []
    index, lat, lon = 0, 0, 0
    length = len(encoded)
    while index < length:
        deltas = []
        for _ in range(2):
            shift = result = 0
            while True:
                if index >= length:
                    raise ValueError("truncated encoded polyline")
                byte = ord(encoded[index]) - 63
                index += 1
                if byte < 0 or byte > 0x3F:
                    raise ValueError(f"invalid character in encoded polyline at {index - 1}")
                result |= (byte & 0x1F) << shift
                shift += 5
                if byte < 0x20:
                    break
            deltas.append(~(result >> 1) if result & 1 else result >> 1)
        lat += deltas[0]
        lon += deltas[1]
        points.append((lat / 1e5, lon / 1e5))
    return points


def join_points(parts: Iterable[Sequence[Point]]) -> list[Point]:
    """Concatenate point lists in order, dropping a point equal (at 1e-5) to the one before."""
    out: list[Point] = []
    for part in parts:
        for lat, lon in part:
            p = (round(lat, 5), round(lon, 5))
            if not out or out[-1] != p:
                out.append(p)
    return out
