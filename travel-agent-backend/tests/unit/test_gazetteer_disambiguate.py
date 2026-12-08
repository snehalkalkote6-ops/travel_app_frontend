"""Tests for false gazetteer match filtering and ambiguous geocoder disambiguation."""

from __future__ import annotations

from app.agents.conversation.geocode import resolve
from app.agents.conversation.parser import PlaceMention
from app.clients.geocoder_client import GeocodeResult
from app.data.gazetteer import MIN_WORD_SIMILARITY, _sqlite_similarity
from app.schemas.common import City, Coordinates


def test_generic_word_and_unrelated_area_do_not_match_seed_gazetteer() -> None:
    mean_score, word_score = _sqlite_similarity("jspm college", "Fergusson College")
    assert word_score < MIN_WORD_SIMILARITY
    assert mean_score < MIN_WORD_SIMILARITY

    t_mean, t_word = _sqlite_similarity("tathawade", "Dagdusheth Halwai Ganpati")
    assert t_word < MIN_WORD_SIMILARITY and t_mean < MIN_WORD_SIMILARITY

    good_mean, good_word = _sqlite_similarity("hinjewdi phase 1", "Hinjewadi Phase 1")
    assert good_word >= MIN_WORD_SIMILARITY and good_mean >= 0.55

    sw_mean, sw_word = _sqlite_similarity("swargte", "Swargate")
    assert sw_word >= MIN_WORD_SIMILARITY and sw_mean >= 0.55


async def test_ambiguous_geocoder_branches_trigger_clarification() -> None:
    async def no_gazetteer(*_args: object) -> list[object]:
        return []

    async def multi_jspm(_q: str, _city: City | None) -> list[GeocodeResult]:
        return [
            GeocodeResult("Jspm College Rd, Pune", 18.4445, 73.8329, "address", "pune"),
            GeocodeResult("Opp Jspm College, Tathawade", 18.6196, 73.7447, "poi", "pune"),
        ]

    res = await resolve(
        PlaceMention(kind="place", text="jspm college"),
        "destination",
        search=no_gazetteer,  # type: ignore[arg-type]
        geocode=multi_jspm,
        city=City.pune,
    )
    assert res.place is None
    assert res.question is not None
    assert res.question.key == "clarify.place_ambiguous"
    assert res.question.values["a"] == "Jspm College Rd, Pune"
    assert res.question.values["b"] == "Opp Jspm College, Tathawade"


async def test_specific_tathawade_query_resolves_directly() -> None:
    async def no_gazetteer(*_args: object) -> list[object]:
        return []

    async def tathawade_first(_q: str, _city: City | None) -> list[GeocodeResult]:
        return [
            GeocodeResult("Opp Jspm College, Tathawade", 18.6196, 73.7447, "poi", "pune"),
            GeocodeResult("Jspm College Rd, Pune", 18.4445, 73.8329, "address", "pune"),
        ]

    res = await resolve(
        PlaceMention(kind="place", text="jspm college tathawade"),
        "destination",
        search=no_gazetteer,  # type: ignore[arg-type]
        geocode=tathawade_first,
        city=City.pune,
    )
    assert res.question is None
    assert res.place is not None
    assert res.place.name == "Opp Jspm College, Tathawade"
    assert round(res.place.lat, 4) == 18.6196


async def test_current_location_uses_exact_user_coordinates() -> None:
    res = await resolve(
        PlaceMention(kind="current_location", text="my current location"),
        "origin",
        search=None,
        user_location=Coordinates(lat=18.6205, lon=73.7466),
    )
    assert res.place is not None
    assert res.source == "current_location"
    assert res.place.lat == 18.6205 and res.place.lon == 73.7466


async def test_geocoder_client_nominatim_fallback_respects_city_bounds() -> None:
    import httpx
    from app.clients.geocoder_client import GeocoderClient
    from app.core.config import Settings

    def handler(req: httpx.Request) -> httpx.Response:
        assert "/search" in str(req.url)
        return httpx.Response(
            200,
            json=[
                {"name": "Opp Jspm College", "display_name": "Opp Jspm College, Tathawade, Pune", "lat": "18.6196", "lon": "73.7447", "type": "college"},
                {"name": "Outside Delhi", "display_name": "Delhi, India", "lat": "28.6139", "lon": "77.2090", "type": "city"},
            ],
        )

    cfg = Settings(_env_file=None, traffic_api_key="")
    gc = GeocoderClient(settings=cfg, transport=httpx.MockTransport(handler))
    try:
        hits = await gc.search("jspm college tathawade", city=City.pune)
        assert len(hits) == 1
        assert hits[0].name == "Opp Jspm College"
        assert hits[0].city == "pune"
    finally:
        await gc.aclose()

