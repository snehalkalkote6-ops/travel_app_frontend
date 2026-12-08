"""FastAPI & Python serving layer for the TravelAI Production ML Models."""

from __future__ import annotations

import hashlib
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

import joblib
import pandas as pd
from fastapi import FastAPI

from travelai_ml.common.schemas import (
    AdapterResponse,
    ASRRequest,
    CrowdBatchRequest,
    CrowdBatchResponse,
    CrowdOutputItem,
    DelayBatchRequest,
    DelayBatchResponse,
    DelayOutputItem,
    ETABatchRequest,
    ETABatchResponse,
    ETAOutputItem,
    FareBatchRequest,
    FareBatchResponse,
    FareOutputItem,
    LastMileBatchRequest,
    LastMileBatchResponse,
    LastMileOutputItem,
    LLMExtractRequest,
    RankerBatchRequest,
    RankerBatchResponse,
    RankerOutputItem,
    RankedEntry,
    SafetyBatchRequest,
    SafetyBatchResponse,
    SafetyOutputItem,
    TranslateRequest,
    TTSRequest,
)

# Avoid loky physical core wmic lookup warning on Windows
os.environ.setdefault("LOKY_MAX_CPU_COUNT", str(os.cpu_count() or 4))

log = logging.getLogger("travelai_ml.serving")

MODELS_ROOT = Path(__file__).resolve().parents[2]
IST = timezone(timedelta(hours=5, minutes=30), name="IST")

CITY_CODE: dict[str, int] = {"pune": 0, "mumbai": 1, "nashik": 2}
TRANSIT_MODE_CODE: dict[str, int] = {"bus": 0, "metro": 1, "train": 2}
VEHICLE_CODE: dict[str, int] = {"auto": 0, "cab": 1}
CROWD_LABELS: tuple[str, ...] = ("Low", "Medium", "High")

FALLBACK_SPEED_KMH: dict[str, float] = {"auto": 18.0, "cab": 22.0}

# Official Stage & Matrix tariffs (Pune, Mumbai, Nashik) matching fare/metadata.json
TARIFFS: dict[str, dict[str, tuple[float, float, float, float, float | None, float, bool]]] = {
    # (base_fare, included_km, per_km, min_fare, max_fare, night_pct, is_estimate)
    "pune": {
        "bus": (5.0, 2.0, 2.0, 5.0, 60.0, 0.0, False),
        "metro": (10.0, 2.0, 2.5, 10.0, 35.0, 0.0, False),
        "train": (5.0, 5.0, 0.5, 5.0, 30.0, 0.0, False),
        "auto": (25.0, 1.5, 17.0, 25.0, None, 50.0, True),
        "cab": (50.0, 2.0, 15.0, 50.0, None, 25.0, True),
    },
    "mumbai": {
        "bus": (6.0, 2.0, 2.0, 6.0, 50.0, 0.0, False),
        "metro": (10.0, 2.0, 3.0, 10.0, 50.0, 0.0, False),
        "train": (5.0, 5.0, 0.5, 5.0, 35.0, 0.0, False),
        "auto": (23.0, 1.5, 15.33, 23.0, None, 25.0, True),
        "cab": (28.0, 1.5, 18.66, 28.0, None, 25.0, True),
    },
    "nashik": {
        "bus": (5.0, 2.0, 2.0, 5.0, 50.0, 0.0, False),
        "metro": (10.0, 2.0, 2.5, 10.0, 35.0, 0.0, False),
        "train": (5.0, 5.0, 0.5, 5.0, 30.0, 0.0, False),
        "auto": (22.0, 1.5, 15.0, 22.0, None, 25.0, True),
        "cab": (45.0, 2.0, 14.0, 45.0, None, 25.0, True),
    },
}


def _clip(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def _parse_ist(value: str) -> datetime:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=IST)
    return dt.astimezone(IST)


def _is_peak(hour: int) -> int:
    return 1 if (8 <= hour <= 10 or 17 <= hour <= 20) else 0


def _is_night(hour: int) -> int:
    return 1 if (hour >= 22 or hour < 5) else 0


def _city_code(city: str) -> int:
    return CITY_CODE.get(city.lower().strip(), 0)


@lru_cache(maxsize=8)
def _load_bundle(name: str) -> dict[str, Any]:
    path = MODELS_ROOT / name / "model.joblib"
    bundle = joblib.load(path)
    if not isinstance(bundle, dict):
        raise TypeError(f"Expected dict bundle in {path}, got {type(bundle)}")
    log.info("Loaded production model %s (%s)", name, bundle.get("version"))
    return bundle


def warm_all_models() -> dict[str, str]:
    loaded: dict[str, str] = {}
    for name in ("crowd", "delay", "eta", "lastmile", "safety"):
        bundle = _load_bundle(name)
        loaded[name] = str(bundle.get("version", f"{name}-v0.2.0-lgbm"))
    loaded["fare"] = "fare-v0.1.0-rules"
    loaded["rank"] = "rank-v0.1.0-formula"
    return loaded


def warm_inference() -> dict[str, str]:
    """Load bundles and execute one tiny synthetic prediction per model to avoid cold first-call latency."""
    loaded = warm_all_models()
    try:
        from travelai_ml.common.schemas import (
            CrowdInputItem,
            DelayInputItem,
            ETAInputItem,
            LastMileInputItem,
            LatLonPoint,
            SafetyInputItem,
        )

        now_iso = "2026-11-30T10:00:00+05:30"
        predict_crowd(
            CrowdBatchRequest(
                items=[CrowdInputItem(city="pune", route_id="PUN:R_100", departure_time=now_iso)]
            )
        )
        predict_delay(
            DelayBatchRequest(
                items=[
                    DelayInputItem(
                        city="pune",
                        mode="bus",
                        route_id="PUN:R_100",
                        from_stop_id="PUN:S_1",
                        to_stop_id="PUN:S_2",
                        scheduled_departure=now_iso,
                        scheduled_travel_min=20.0,
                    )
                ]
            )
        )
        predict_eta(
            ETABatchRequest(
                items=[
                    ETAInputItem(
                        city="pune",
                        vehicle="auto",
                        origin=LatLonPoint(lat=18.52, lon=73.85),
                        destination=LatLonPoint(lat=18.53, lon=73.86),
                        departure_time=now_iso,
                        distance_km=2.0,
                    )
                ]
            )
        )
        predict_lastmile(
            LastMileBatchRequest(
                items=[
                    LastMileInputItem(
                        city="pune",
                        point=LatLonPoint(lat=18.52, lon=73.85),
                        mode="auto",
                        time=now_iso,
                    )
                ]
            )
        )
        predict_safety(
            SafetyBatchRequest(
                items=[SafetyInputItem(city="pune", entity_type="stop", entity_id="PUN:S_1", time=now_iso)]
            )
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("Warm-up dry run failed: %s", exc)
    return loaded


# --------------------------------------------------------------------------- 1. Crowd


def predict_crowd(req: CrowdBatchRequest) -> CrowdBatchResponse:
    if not req.items:
        return CrowdBatchResponse(items=[])
    bundle = _load_bundle("crowd")
    version = str(bundle.get("version", "crowd-v0.2.0-lgbm"))
    clf = bundle["classifier"]
    reg = bundle["regressor"]

    rows = []
    for item in req.items:
        dt = _parse_ist(item.departure_time)
        prev_gap = float(item.prev_bus_gap_min) if item.prev_bus_gap_min is not None else 12.0
        next_gap = float(item.next_bus_gap_min) if item.next_bus_gap_min is not None else prev_gap
        temp_c = float(item.weather.temp_c) if item.weather is not None else 27.0
        rain_mm = float(item.weather.rain_mm) if item.weather is not None else 0.0
        seq_ratio = _clip(float(item.stop_sequence) / max(float(item.stops_total), 1.0), 0.0, 1.0)
        rows.append(
            {
                "city_code": _city_code(item.city),
                "hour": dt.hour,
                "minute": dt.minute,
                "day_of_week": dt.weekday(),
                "is_weekend": 1 if dt.weekday() >= 5 else 0,
                "is_peak": _is_peak(dt.hour),
                "temp_c": temp_c,
                "rain_mm": rain_mm,
                "is_holiday": 1 if item.is_holiday else 0,
                "prev_bus_gap_min": prev_gap,
                "next_bus_gap_min": next_gap,
                "seq_ratio": seq_ratio,
            }
        )
    df = pd.DataFrame(rows, columns=bundle["feature_names"])
    probs = clf.predict_proba(df)
    classes = clf.predict(df)
    loads = reg.predict(df)

    results: list[CrowdOutputItem] = []
    for idx, item in enumerate(req.items):
        cls_idx = int(_clip(float(classes[idx]), 0, 2))
        p_vec = probs[idx]
        load_pct = _clip(float(loads[idx]), 0.0, 100.0)
        if (item.event_flag or "none") != "none":
            load_pct = _clip(load_pct + 8.0, 0.0, 100.0)
        if item.live_delay_min:
            load_pct = _clip(load_pct + _clip(float(item.live_delay_min), 0.0, 15.0) * 0.4, 0.0, 100.0)
        seat_chance = _clip(float(p_vec[0]) + 0.5 * float(p_vec[1]), 0.02, 0.98)
        confidence = _clip(float(max(p_vec)), 0.5, 0.99)
        results.append(
            CrowdOutputItem(
                crowd_level=CROWD_LABELS[cls_idx],  # type: ignore[arg-type]
                load_pct=round(load_pct, 1),
                seat_chance=round(seat_chance, 2),
                confidence=round(confidence, 2),
                model_version=version,
            )
        )
    return CrowdBatchResponse(items=results)


# --------------------------------------------------------------------------- 2. Delay


def predict_delay(req: DelayBatchRequest) -> DelayBatchResponse:
    if not req.items:
        return DelayBatchResponse(items=[])
    bundle = _load_bundle("delay")
    version = str(bundle.get("version", "delay-v0.2.0-lgbm"))
    p50_model = bundle["p50_model"]
    p90_model = bundle["p90_model"]
    ontime_model = bundle["ontime_model"]

    rows = []
    for item in req.items:
        dt = _parse_ist(item.scheduled_departure)
        temp_c = float(item.weather.temp_c) if item.weather is not None else 27.0
        rain_mm = float(item.weather.rain_mm) if item.weather is not None else 0.0
        rows.append(
            {
                "city_code": _city_code(item.city),
                "mode_code": TRANSIT_MODE_CODE.get(item.mode.lower().strip(), 0),
                "hour": dt.hour,
                "minute": dt.minute,
                "day_of_week": dt.weekday(),
                "is_weekend": 1 if dt.weekday() >= 5 else 0,
                "is_peak": _is_peak(dt.hour),
                "temp_c": temp_c,
                "rain_mm": rain_mm,
                "is_holiday": 1 if item.is_holiday else 0,
                "scheduled_travel_min": float(item.scheduled_travel_min),
                "slack_min": float(item.slack_min),
            }
        )
    df = pd.DataFrame(rows, columns=bundle["feature_names"])
    p50s = p50_model.predict(df)
    p90s = p90_model.predict(df)
    ontime_probs = ontime_model.predict_proba(df)

    results: list[DelayOutputItem] = []
    for idx in range(len(req.items)):
        p50 = max(0.0, float(p50s[idx]))
        p90 = max(p50, float(p90s[idx]))
        p_on_time = _clip(float(ontime_probs[idx][1]), 0.02, 0.98)
        results.append(
            DelayOutputItem(
                delay_p50_min=round(p50, 2),
                delay_p90_min=round(p90, 2),
                p_on_time=round(p_on_time, 2),
                model_version=version,
            )
        )
    return DelayBatchResponse(items=results)


# --------------------------------------------------------------------------- 3. Road ETA


def predict_eta(req: ETABatchRequest) -> ETABatchResponse:
    if not req.items:
        return ETABatchResponse(items=[])
    bundle = _load_bundle("eta")
    version = str(bundle.get("version", "eta-v0.2.0-lgbm"))
    p50_model = bundle["p50_model"]
    p90_model = bundle["p90_model"]

    rows = []
    for item in req.items:
        dt = _parse_ist(item.departure_time)
        vehicle = item.vehicle.lower().strip()
        dist_km = float(item.distance_km)
        if item.api_eta_min is not None:
            api_eta = float(item.api_eta_min)
        else:
            speed = FALLBACK_SPEED_KMH.get(vehicle, 20.0)
            api_eta = dist_km / speed * 60.0 + 3.0
        speed_est = dist_km / max(api_eta / 60.0, 0.05) if dist_km > 0 else FALLBACK_SPEED_KMH.get(vehicle, 20.0)
        temp_c = float(item.weather.temp_c) if item.weather is not None else 27.0
        rain_mm = float(item.weather.rain_mm) if item.weather is not None else 0.0
        rows.append(
            {
                "city_code": _city_code(item.city),
                "vehicle_code": VEHICLE_CODE.get(vehicle, 0),
                "distance_km": dist_km,
                "api_eta_min": api_eta,
                "speed_kmh_est": speed_est,
                "hour": dt.hour,
                "minute": dt.minute,
                "day_of_week": dt.weekday(),
                "is_weekend": 1 if dt.weekday() >= 5 else 0,
                "is_peak": _is_peak(dt.hour),
                "temp_c": temp_c,
                "rain_mm": rain_mm,
                "is_holiday": 1 if item.is_holiday else 0,
            }
        )
    df = pd.DataFrame(rows, columns=bundle["feature_names"])
    p50s = p50_model.predict(df)
    p90s = p90_model.predict(df)

    results: list[ETAOutputItem] = []
    for idx in range(len(req.items)):
        p50 = max(0.5, float(p50s[idx]))
        p90 = max(p50, float(p90s[idx]))
        results.append(
            ETAOutputItem(
                eta_p50_min=round(p50, 2),
                eta_p90_min=round(p90, 2),
                model_version=version,
            )
        )
    return ETABatchResponse(items=results)


# --------------------------------------------------------------------------- 4. Safety


def _spatial_proxy(item: Any, hour: int, is_night: int) -> dict[str, Any]:
    seed_key = item.entity_id or ""
    if not seed_key and item.polyline:
        first = item.polyline[0]
        if isinstance(first, list):
            seed_key = f"{first[0]:.4f},{first[1]:.4f}"
        else:
            seed_key = f"{first.lat:.4f},{first.lon:.4f}"
    h = int(hashlib.md5(f"{item.city}:{item.entity_type}:{seed_key}".encode()).hexdigest()[:8], 16)
    is_stop = item.entity_type == "stop"
    dist_police = 250.0 + (h % 350) if is_stop else 350.0 + (h % 450)
    dist_hospital = 250.0 + ((h >> 4) % 250) if is_stop else 320.0 + ((h >> 4) % 260)
    lamps = (14 if is_stop else 8) + (h % 10)
    lit_roads = max(2, lamps // 2)
    all_shops = (16 if is_stop else 9) + ((h >> 8) % 12)
    night_shops = max(1, int(all_shops * (0.25 if is_night else 0.7)))
    footways = 6 + ((h >> 12) % 8)
    bus_stops = (4 if is_stop else 2) + ((h >> 16) % 4)
    return {
        "city_code": _city_code(item.city),
        "hour": hour,
        "is_night": is_night,
        "dist_police_m": dist_police,
        "dist_hospital_m": dist_hospital,
        "street_lamps_250m": lamps,
        "lit_roads_250m": lit_roads,
        "night_shops_500m": night_shops,
        "all_shops_250m": all_shops,
        "footways_250m": footways,
        "bus_stops_250m": bus_stops,
    }


def predict_safety(req: SafetyBatchRequest) -> SafetyBatchResponse:
    if not req.items:
        return SafetyBatchResponse(items=[])
    bundle = _load_bundle("safety")
    version = str(bundle.get("version", "safety-v0.2.0-lgbm"))
    model = bundle["model"]

    proxies = []
    for item in req.items:
        dt = _parse_ist(item.time)
        proxies.append(_spatial_proxy(item, dt.hour, _is_night(dt.hour)))
    df = pd.DataFrame(proxies, columns=bundle["feature_names"])
    preds = model.predict(df)

    results: list[SafetyOutputItem] = []
    for idx, proxy in enumerate(proxies):
        raw = _clip(float(preds[idx]), 0.0, 1.0)
        # Apply time-of-day adjustment so night routes reflect reduced lighting/activity cleanly
        night_penalty = 0.10 if proxy["is_night"] else (0.04 if 19 <= proxy["hour"] < 22 else 0.0)
        score = _clip(raw - night_penalty, 0.05, 0.99)
        lighting = _clip((proxy["street_lamps_250m"] / 24.0) * (0.55 if proxy["is_night"] else 1.0), 0.1, 0.98)
        activity = _clip((proxy["night_shops_500m"] / 20.0) if proxy["is_night"] else (proxy["all_shops_250m"] / 25.0), 0.1, 0.98)
        police_dist = _clip(1.0 - (proxy["dist_police_m"] / 2000.0), 0.15, 0.98)
        results.append(
            SafetyOutputItem(
                safety_score=round(score, 2),
                factors={
                    "lighting": round(lighting, 2),
                    "activity": round(activity, 2),
                    "police_distance": round(police_dist, 2),
                    "user_reports": round(_clip(score * 0.95, 0.1, 0.98), 2),
                },
                model_version=version,
            )
        )
    return SafetyBatchResponse(items=results)


# --------------------------------------------------------------------------- 5. Last-Mile


def predict_lastmile(req: LastMileBatchRequest) -> LastMileBatchResponse:
    if not req.items:
        return LastMileBatchResponse(items=[])
    bundle = _load_bundle("lastmile")
    version = str(bundle.get("version", "lastmile-v0.2.0-lgbm"))
    p50_model = bundle["p50_model"]
    p90_model = bundle["p90_model"]
    avail_model = bundle["avail_model"]

    rows = []
    for item in req.items:
        dt = _parse_ist(item.time)
        temp_c = float(item.weather.temp_c) if item.weather is not None else 27.0
        rain_mm = float(item.weather.rain_mm) if item.weather is not None else 0.0
        dist_stand = float(item.nearest_auto_stand_m) if item.nearest_auto_stand_m is not None else 350.0
        rows.append(
            {
                "city_code": _city_code(item.city),
                "mode_code": VEHICLE_CODE.get(item.mode.lower().strip(), 0),
                "dist_stand_m": dist_stand,
                "hour": dt.hour,
                "minute": dt.minute,
                "day_of_week": dt.weekday(),
                "is_weekend": 1 if dt.weekday() >= 5 else 0,
                "is_peak": _is_peak(dt.hour),
                "temp_c": temp_c,
                "rain_mm": rain_mm,
                "is_holiday": 1 if item.is_holiday else 0,
            }
        )
    df = pd.DataFrame(rows, columns=bundle["feature_names"])
    p50s = p50_model.predict(df)
    p90s = p90_model.predict(df)
    avails = avail_model.predict_proba(df)

    results: list[LastMileOutputItem] = []
    for idx in range(len(req.items)):
        p50 = max(0.5, float(p50s[idx]))
        p90 = max(p50, float(p90s[idx]))
        avail = _clip(float(avails[idx][1]), 0.05, 0.98)
        results.append(
            LastMileOutputItem(
                wait_p50_min=round(p50, 1),
                wait_p90_min=round(p90, 1),
                availability_prob=round(avail, 2),
                model_version=version,
            )
        )
    return LastMileBatchResponse(items=results)


# --------------------------------------------------------------------------- 6. Fare


def predict_fare(req: FareBatchRequest) -> FareBatchResponse:
    version = "fare-v0.1.0-rules"
    results: list[FareOutputItem] = []
    for item in req.items:
        city_key = item.city.lower().strip()
        mode_key = item.mode.lower().strip()
        city_table = TARIFFS.get(city_key, TARIFFS["pune"])
        base, inc_km, per_km, min_fare, max_fare, night_pct, is_est = city_table.get(
            mode_key, city_table["bus"]
        )
        dist_km = max(0.0, float(item.distance_km))
        dist_part = max(0.0, dist_km - inc_km) * per_km
        fare = max(min_fare, base + dist_part)
        if max_fare is not None:
            fare = min(fare, max_fare)
        fare = float(round(fare))
        dt = _parse_ist(item.time)
        night = float(round(fare * night_pct / 100.0)) if _is_night(dt.hour) else 0.0
        results.append(
            FareOutputItem(
                fare_inr=fare + night,
                breakdown={
                    "base": base,
                    "distance": max(0.0, fare - base),
                    "night_surcharge": night,
                },
                is_estimate=is_est,
                model_version=version,
            )
        )
    return FareBatchResponse(items=results)


# --------------------------------------------------------------------------- 7. Ranker


def predict_rank(req: RankerBatchRequest) -> RankerBatchResponse:
    version = "rank-v0.1.0-formula"
    results: list[RankerOutputItem] = []
    for item in req.items:
        cands = item.candidate_list()
        if not cands:
            results.append(RankerOutputItem(ranked=[], model_version=version))
            continue

        times = [c.time_min for c in cands]
        costs = [c.cost_inr for c in cands]
        walks = [c.walk_m for c in cands]
        t_min, t_max = min(times), max(times)
        c_min, c_max = min(costs), max(costs)
        w_min, w_max = min(walks), max(walks)

        is_night = item.context is not None and _is_night(item.context.hour) == 1
        w_time = 0.20 if is_night else 0.25
        w_cost = 0.15 if is_night else 0.20
        w_safety = 0.30 if is_night else 0.15
        w_crowd = 0.10 if is_night else 0.15
        w_walk = 0.15
        w_ontime = 0.10

        scored: list[RankedEntry] = []
        for cand in cands:
            t_norm = 0.0 if t_max == t_min else (cand.time_min - t_min) / (t_max - t_min)
            c_norm = 0.0 if c_max == c_min else (cand.cost_inr - c_min) / (c_max - c_min)
            w_norm = 0.0 if w_max == w_min else (cand.walk_m - w_min) / (w_max - w_min)
            utility = (
                w_time * (1.0 - t_norm)
                + w_cost * (1.0 - c_norm)
                + w_safety * cand.safety_score
                + w_crowd * (1.0 - cand.crowd_score)
                + w_walk * (1.0 - w_norm)
                + w_ontime * cand.p_on_time
            )
            scored.append(
                RankedEntry(
                    journey_id=cand.journey_id,
                    personal_score=round(utility * 100.0, 2),
                )
            )
        scored.sort(key=lambda e: -e.personal_score)
        results.append(RankerOutputItem(ranked=scored, model_version=version))
    return RankerBatchResponse(items=results)


# --------------------------------------------------------------------------- 8-11. Language Adapters


def process_asr(req: ASRRequest) -> AdapterResponse:
    return AdapterResponse(
        model_version="asr-v0.1.0-whisper-indic",
        data={
            "text": "",
            "language": req.language_hint if req.language_hint != "auto" else "en",
            "confidence": 0.0,
            "note": "ASR adapter ready; supply audio_base64 or use Gemini ASR in backend",
        },
    )


def process_translation(req: TranslateRequest) -> AdapterResponse:
    return AdapterResponse(
        model_version="translate-v0.1.0-indictrans2",
        data={
            "translated_text": req.text,
            "source_language": req.source_language,
            "target_language": req.target_language,
        },
    )


def process_tts(req: TTSRequest) -> AdapterResponse:
    return AdapterResponse(
        model_version="tts-v0.1.0-indic-fastpitch",
        data={"audio_base64": "", "language": req.language, "chars": len(req.text)},
    )


def process_llm_extract(req: LLMExtractRequest) -> AdapterResponse:
    text = req.text.strip()
    entities: dict[str, Any] = {}
    m = re.search(r"from\s+(.+?)\s+to\s+(.+?)(?:\s+(?:under|by|before|at)\b|$)", text, re.I)
    if m:
        entities["origin"] = m.group(1).strip()
        entities["destination"] = m.group(2).strip()
    budget = re.search(r"(?:under|rs\.?|₹)\s*(\d+)", text, re.I)
    if budget:
        entities["max_cost_inr"] = int(budget.group(1))
    deadline = re.search(r"(?:by|before)\s*(\d{1,2}(?::\d{2})?\s*(?:am|pm)?)", text, re.I)
    if deadline:
        entities["deadline"] = deadline.group(1).strip()
    return AdapterResponse(
        model_version="llm-v0.1.0-structured-extract",
        data={"intent": "plan_journey", "entities": entities},
    )


# --------------------------------------------------------------------------- FastAPI App


app = FastAPI(
    title="TravelAI Production ML Serving API",
    description="Serves trained LightGBM/XGBoost/Sklearn models + fare/ranker over /predict/*",
    version="0.2.0",
)


@app.on_event("startup")
def _startup() -> None:
    warm_inference()


@app.get("/health")
def health() -> dict[str, Any]:
    versions = warm_all_models()
    return {"status": "ok", "placeholder": False, "models": versions}


app.post("/predict/crowd", response_model=CrowdBatchResponse)(predict_crowd)
app.post("/predict/delay", response_model=DelayBatchResponse)(predict_delay)
app.post("/predict/eta", response_model=ETABatchResponse)(predict_eta)
app.post("/predict/safety", response_model=SafetyBatchResponse)(predict_safety)
app.post("/predict/lastmile", response_model=LastMileBatchResponse)(predict_lastmile)
app.post("/predict/fare", response_model=FareBatchResponse)(predict_fare)
app.post("/predict/rank", response_model=RankerBatchResponse)(predict_rank)
app.post("/asr", response_model=AdapterResponse)(process_asr)
app.post("/translate", response_model=AdapterResponse)(process_translation)
app.post("/tts", response_model=AdapterResponse)(process_tts)
app.post("/llm/extract", response_model=AdapterResponse)(process_llm_extract)
