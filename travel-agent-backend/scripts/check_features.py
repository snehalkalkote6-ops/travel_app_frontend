"""Can the backend supply every feature a model uses? (open item M2, Backend Guide 10.2 and 10.4)

    python scripts/check_features.py crowd                     models_cache/crowd/...
    python scripts/check_features.py --all                     every model folder found
    python scripts/check_features.py crowd --root "G:/My Drive/TravelAI/06_serving_bundle"
    python scripts/check_features.py crowd --file path/to/feature_list.json

Reads the model's feature_list.json (Document 1 section 7: a JSON list of names; {"features":
[...]} and [{"name": ...}] work too) from <root>/<model>/feature_list.json, or from the version
folder registry.json names as current (<root>/<model>/<version>/), or else the newest version
folder that has one. Each feature is put in one of five groups:

    sent             a field of contracts/models/<model>.input.json: the backend sends it now
    derived          computed from fields the backend sends (hour from departure_time, a one-hot
                     column of bus_type, ...): the ML server computes it from the request
    ml_side          the ML server's own data looked up by a key the backend sends (stop_id,
                     route_id, point, polyline): nothing to do for the backend
    contract_change  the backend HAS this data but the contract does not carry it: an additive
                     contract pull request both approve (golden rule 3)
    missing          the backend cannot build it; the reason says why, or that it is unknown

It also checks that the folder's input_schema.json / output_schema.json equal contracts/models.
Exit code 0 when every feature is sent, derived or ml_side and the schemas match; 1 otherwise;
2 when no feature_list.json was found.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.clients.model_client import load_schema  # noqa: E402
from app.core.config import MODEL_NAMES  # noqa: E402

GROUPS = ("sent", "derived", "ml_side", "contract_change", "missing")
OK_GROUPS = {"sent", "derived", "ml_side"}

# the field each model's time features come from
TIME_FIELD = {
    "crowd": "departure_time",
    "delay": "scheduled_departure",
    "eta": "departure_time",
    "safety": "time",
    "lastmile": "time",
    "fare": "time",
    "rank": "context.hour and context.day",
}
TIME_FEATURES = {
    "hour", "hour_of_day", "minute", "minute_of_day", "minutes_since_midnight", "time_of_day",
    "day_of_week", "dow", "weekday", "day", "is_weekend", "is_weekday", "day_type", "month",
    "day_of_month", "week_of_year", "hour_sin", "hour_cos", "dow_sin", "dow_cos", "is_peak",
    "is_morning_peak", "is_evening_peak", "is_night", "is_evening", "time_bucket", "hour_bucket",
}  # fmt: skip
WEATHER_FEATURES = {
    "rain": "weather.rain_mm", "rain_mm": "weather.rain_mm", "is_raining": "weather.rain_mm",
    "heavy_rain": "weather.rain_mm", "temp": "weather.temp_c", "temp_c": "weather.temp_c",
    "temperature": "weather.temp_c", "holiday": "is_holiday",
}  # fmt: skip

# per model: feature -> how it is derived from the fields the backend sends
DERIVED: dict[str, dict[str, str]] = {
    "crowd": {
        "stop_position": "stop_sequence / stops_total",
        "stop_frac": "stop_sequence / stops_total",
        "stop_ratio": "stop_sequence / stops_total",
        "stop_sequence_ratio": "stop_sequence / stops_total",
        "relative_stop_position": "stop_sequence / stops_total",
        "stops_remaining": "stops_total - stop_sequence",
        "gap_ratio": "prev_bus_gap_min / next_bus_gap_min",
        "headway_ratio": "prev_bus_gap_min / next_bus_gap_min",
        "gap_sum": "prev_bus_gap_min + next_bus_gap_min",
        "is_bunched": "next_bus_gap_min small",
        "delay": "live_delay_min",
        "event": "event_flag",
        "has_event": "event_flag",
        "prev_gap": "prev_bus_gap_min",
        "next_gap": "next_bus_gap_min",
    },
    "delay": {
        "slack": "slack_min",
        "slack_ratio": "slack_min / scheduled_travel_min",
        "travel_min": "scheduled_travel_min",
        "route": "route_id",
    },
    "eta": {
        "api_speed_kmph": "distance_km / api_eta_min * 60",
        "speed_kmph": "distance_km / api_eta_min * 60",
        "api_kmph": "distance_km / api_eta_min * 60",
        "log_api_eta": "log(api_eta_min)",
        "haversine_km": "origin, destination",
        "straight_km": "origin, destination",
        "detour_ratio": "distance_km / straight-line distance",
        "bearing": "origin, destination",
    },
    "safety": {
        "is_route": "entity_type",
        "is_stop": "entity_type",
        "route_length_km": "polyline",
        "polyline_length_km": "polyline",
        "n_points": "polyline",
    },
    "lastmile": {
        "stand_distance_m": "nearest_auto_stand_m",
        "is_near_stand": "nearest_auto_stand_m",
        "lat": "point.lat",
        "lon": "point.lon",
    },
    "fare": {"distance": "distance_km", "wait": "wait_min"},
    "rank": {"time": "journeys[].time_min", "cost": "journeys[].cost_inr"},
}

# looked up by the ML server in its own feature tables, keyed by what the backend sends
ML_SIDE: dict[str, dict[str, str]] = {
    "crowd": {
        "stop_popularity": "ML feature table by stop_id",
        "route_popularity": "ML feature table by route_id",
        "historical_load_pct": "ML feature table by route_id, stop_id, hour",
        "avg_load_pct": "ML feature table by route_id, stop_id, hour",
        "feedback_count": "crowd feedback the backend exports nightly, by route_id, stop_id",
    },
    "delay": {
        "route_avg_delay": "ML feature table by route_id, hour (live-feed history D8)",
        "route_mean_delay": "ML feature table by route_id, hour (live-feed history D8)",
        "historical_delay_p50": "ML feature table by route_id, hour (live-feed history D8)",
        "stop_distance_km": "GTFS by from_stop_id, to_stop_id",
        "stops_between": "GTFS by trip_id, from_stop_id, to_stop_id",
    },
    "eta": {"historical_ratio": "ML feature table by area and hour"},
    "safety": {
        "lighting": "OSM street lights near entity_id / polyline",
        "street_lights": "OSM street lights near entity_id / polyline",
        "police_distance": "OSM police stations near entity_id / polyline",
        "police_distance_m": "OSM police stations near entity_id / polyline",
        "hospital_distance_m": "OSM hospitals near entity_id / polyline",
        "shops_open_night": "OSM shops near entity_id / polyline",
        "footpath": "OSM footways along the polyline",
        "activity": "OSM / POI density near entity_id / polyline",
        "user_reports": "safety reports (D12) near entity_id / polyline",
    },
    "lastmile": {
        "area_type": "ML lookup by point (station, market, residential)",
        "survey_wait_p50": "field survey D11 by area and hour",
    },
    "fare": {"fare_stage": "fare tables by from_stop_id, to_stop_id"},
    "rank": {"user_history": "ML lookup by user_id (route_choices export)"},
}

# the backend has this data, but the input contract does not carry it
CONTRACT_CHANGE: dict[str, str] = {
    "stop_type": "stops.stop_type (college, it_park, station, ...); not in the input contract",
    "stop_lat": "stops.geom; not in the input contract",
    "stop_lon": "stops.geom; not in the input contract",
    "route_short_name": "routes.short_name; not in the input contract",
    "headway_median_min": "headways.median_gap_min; not in the input contract",
    "median_gap_min": "headways.median_gap_min; not in the input contract",
    "holiday_name": "holidays_events.name; only is_holiday is sent",
    "bus_type": "routes.bus_type; sent to crowd only",
    "nearest_auto_stand_m": "PostGIS distance to auto_stands; sent to lastmile only",
    "walk_m": "journey walk_m; sent to rank only",
}

# the backend cannot build these
MISSING_REASON: dict[str, str] = {
    "recent_delay_min": "needs live-feed history (D8); the backend keeps none",
    "recent_route_delay": "needs live-feed history (D8); the backend keeps none",
    "live_vehicle_count": "needs live vehicle positions; not in the backend yet",
    "ridership": "no ridership or ticketing data in the backend",
    "boardings": "no ridership or ticketing data in the backend",
    "traffic_speed": "TRAFFIC_API_KEY is read by nothing yet (no traffic client)",
    "user_age": "the backend keeps no personal data (section 13)",
    "user_gender": "the backend keeps no personal data (section 13)",
}


@dataclass
class Feature:
    name: str
    group: str
    how: str


@dataclass
class FeatureReport:
    model: str
    source: Path
    features: list[Feature]
    schema_notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        schemas_ok = not any(n.startswith("DIFFERENT") for n in self.schema_notes)
        return schemas_ok and all(f.group in OK_GROUPS for f in self.features)

    def group(self, name: str) -> list[Feature]:
        return [f for f in self.features if f.group == name]


# --------------------------------------------------------------------------- reading


def norm(name: str) -> str:
    """snake_case with every separator (., /, [], -, space) as one underscore."""
    return re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")


def read_feature_list(path: Path) -> list[str]:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(data, dict):
        data = data.get("features") or data.get("feature_names") or data.get("columns")
    if not isinstance(data, list):
        raise ValueError(f"{path}: expected a list of feature names")
    names = []
    for entry in data:
        name = entry.get("name") if isinstance(entry, dict) else entry
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"{path}: not a feature name: {entry!r}")
        names.append(name.strip())
    return names


def read_registry(root: Path) -> dict[str, Any]:
    path = root / "registry.json"
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    return data if isinstance(data, dict) else {}


def _version_key(name: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", name)[:3]) or (-1,)


def find_model_dir(root: Path, model: str) -> Path | None:
    """<root>/<model>/ itself, the registry's current version folder, or the newest one."""
    base = root / model
    if (base / "feature_list.json").is_file():
        return base
    if not base.is_dir():
        return None
    entry = read_registry(root).get(model)
    current = str(entry.get("current") or "") if isinstance(entry, dict) else ""
    if current:
        short = current.split("-", 1)[0]  # registry "v0.2.0-lgbm", folder "v0.2.0"
        for candidate in (current, short, f"{model}-{current}"):
            if (base / candidate / "feature_list.json").is_file():
                return base / candidate
    versions = [d for d in base.iterdir() if (d / "feature_list.json").is_file()]
    return max(versions, key=lambda d: _version_key(d.name)) if versions else None


# --------------------------------------------------------------------------- classifying


@cache
def contract_fields(model: str) -> dict[str, str]:
    """Normalised name -> dotted path of every input field (nested and list items included)."""
    item = load_schema(model, "input")["properties"]["items"]["items"]
    out: dict[str, str] = {}

    def walk(schema: dict[str, Any], prefix: str) -> None:
        for key, sub in (schema.get("properties") or {}).items():
            path = f"{prefix}{key}"
            out[norm(path)] = path
            out.setdefault(norm(key), path)  # leaf name: rain_mm -> weather.rain_mm
            walk(sub, path + ".")
            if isinstance(sub.get("items"), dict):
                walk(sub["items"], path + "[].")

    walk(item, "")
    return out


@cache
def categorical_fields(model: str) -> tuple[str, ...]:
    """Input fields a one-hot column can come from (strings, enums, booleans)."""
    item = load_schema(model, "input")["properties"]["items"]["items"]
    names = []
    for key, sub in (item.get("properties") or {}).items():
        types = sub.get("type", [])
        types = [types] if isinstance(types, str) else types
        if "enum" in sub or "string" in types or "boolean" in types:
            names.append(key)
    return tuple(names)


def classify(model: str, name: str) -> Feature:
    key = norm(name)
    fields = contract_fields(model)
    if key in fields:
        return Feature(name, "sent", f"input field {fields[key]}")
    if key in TIME_FEATURES:
        return Feature(name, "derived", f"from {TIME_FIELD[model]}")
    derived = DERIVED.get(model, {})
    if key in derived:
        return Feature(name, "derived", f"from {derived[key]}")
    weather = WEATHER_FEATURES.get(key)
    if weather and norm(weather) in fields:
        return Feature(name, "derived", f"from {weather}")
    for cat in categorical_fields(model):
        if key.startswith(norm(cat) + "_"):
            return Feature(name, "derived", f"one-hot of {cat}")
    ml_side = ML_SIDE.get(model, {})
    if key in ml_side:
        return Feature(name, "ml_side", ml_side[key])
    if key in CONTRACT_CHANGE:
        return Feature(name, "contract_change", CONTRACT_CHANGE[key])
    if key in MISSING_REASON:
        return Feature(name, "missing", MISSING_REASON[key])
    return Feature(
        name,
        "missing",
        "unknown to the backend: say how to compute it from the input contract, or confirm the "
        "ML server looks it up itself",
    )


def compare_schemas(model_dir: Path, model: str) -> list[str]:
    notes = []
    for kind, file in (("input", "input_schema.json"), ("output", "output_schema.json")):
        path = model_dir / file
        if not path.is_file():
            notes.append(f"{file}: not in the folder (Document 1 section 4 rule 2 asks for it)")
            continue
        theirs = json.loads(path.read_text(encoding="utf-8-sig"))
        ours = load_schema(model, kind)
        if _canonical(theirs) == _canonical(ours):
            notes.append(f"{file}: same as contracts/models/{model}.{kind}.json")
        else:
            notes.append(
                f"DIFFERENT {file}: version {theirs.get('version', '?')} vs contracts/models "
                f"{ours.get('version', '?')}; a contract change needs a PR both approve"
            )
    return notes


def _canonical(schema: Any) -> str:
    if isinstance(schema, dict):
        schema = {k: v for k, v in schema.items() if k not in ("$id", "title", "description")}
    return json.dumps(schema, sort_keys=True)


def check(model: str, feature_list: Path, model_dir: Path | None = None) -> FeatureReport:
    features = [classify(model, name) for name in read_feature_list(feature_list)]
    notes = compare_schemas(model_dir, model) if model_dir is not None else []
    return FeatureReport(model, feature_list, features, notes)


# --------------------------------------------------------------------------- output


def render(report: FeatureReport) -> str:
    lines = [f"Model {report.model}: {len(report.features)} features in {report.source}"]
    titles = {
        "sent": "Sent by the backend now",
        "derived": "Derived from what the backend sends (the ML server computes them)",
        "ml_side": "ML server's own data, looked up by a key the backend sends",
        "contract_change": "Backend HAS the data, but the contract does not carry it (needs a PR)",
        "missing": "Backend CANNOT build these",
    }
    for group in GROUPS:
        members = report.group(group)
        if members:
            lines += ["", f"{titles[group]} ({len(members)}):"]
            lines += [f"  {f.name:<28} {f.how}" for f in members]
    if report.schema_notes:
        lines += ["", "Schemas:"] + [f"  {n}" for n in report.schema_notes]
    lines += [
        "",
        "OK: the backend can supply every feature."
        if report.ok
        else "NOT OK: agree the features above with the ML person before switching (M2).",
    ]
    return "\n".join(lines)


def models_in(root: Path) -> Iterable[str]:
    return [m for m in MODEL_NAMES if find_model_dir(root, m) is not None]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("model", nargs="?", choices=MODEL_NAMES)
    parser.add_argument("--all", action="store_true", help="every model folder under --root")
    parser.add_argument("--root", type=Path, default=ROOT / "models_cache",
                        help="models_cache/ (default) or a 06_serving_bundle folder")  # fmt: skip
    parser.add_argument("--file", type=Path, help="a feature_list.json to check directly")
    args = parser.parse_args(argv)
    if not args.all and args.model is None:
        parser.error("name a model or use --all")
    if args.file and not args.model:
        parser.error("--file needs a model name")

    targets: list[tuple[str, Path, Path | None]]
    if args.file:
        targets = [(args.model, args.file, None)]
    else:
        names = list(models_in(args.root)) if args.all else [args.model]
        targets = []
        for model in names:
            model_dir = find_model_dir(args.root, model)
            if model_dir is None:
                print(f"{model}: no feature_list.json under {args.root / model}", file=sys.stderr)
                return 2
            targets.append((model, model_dir / "feature_list.json", model_dir))
        if not targets:
            print(f"no model folder with a feature_list.json under {args.root}", file=sys.stderr)
            return 2

    ok = True
    for n, (model, path, model_dir) in enumerate(targets):
        report = check(model, path, model_dir)
        print(("\n" + "=" * 72 + "\n" if n else "") + render(report))
        ok = ok and report.ok
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
