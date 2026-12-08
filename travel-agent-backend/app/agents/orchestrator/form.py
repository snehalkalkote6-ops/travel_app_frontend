"""input_type form (open item O1): build the ParsedRequest in code, no LLM.

Rules (Backend Guide section 9, Agent 2 steps 5 and 6, applied to a form):
    origin, destination  from the form
    depart_after         form.depart_after, else the request's `now`
    language             language_hint, else en
    constraints          exactly what the form sent; nothing is invented, except:
      max_walk_m         the user's saved default when the form has none
      min_p_on_time      the app setting (MIN_P_ON_TIME), only when arrive_by is set and the form
                         sent none
    weights              slider values (ui_overrides.weights), else the user's saved weights, else
                         the night profile (night_mode switch, or after sunset in the city) or the
                         day profile
    confidence           1.0 (the user chose every value)
"""

from __future__ import annotations

from app.agents.scoring.aggregate import night_mode, weights_for
from app.core.config import Settings
from app.schemas.common import City, Language
from app.schemas.request import ParsedRequest, PlanRequest, UserDefaults
from app.utils.geo import city_for_point


def parsed_from_form(
    request: PlanRequest, settings: Settings, defaults: UserDefaults | None = None
) -> ParsedRequest:
    form = request.form
    if form is None:
        raise ValueError("input_type form requires form")
    depart_after = form.depart_after or request.now

    constraints = form.constraints.model_copy()
    if constraints.max_walk_m is None and defaults is not None:
        constraints.max_walk_m = defaults.max_walk_m
    if constraints.arrive_by is not None and constraints.min_p_on_time is None:
        constraints.min_p_on_time = settings.min_p_on_time

    city = city_for_point(form.origin.lat, form.origin.lon) or City.pune
    saved_night = defaults.night_mode if defaults is not None else "auto"
    night = night_mode(city, depart_after, request.ui_overrides.night_mode, saved_night)
    saved = defaults.weights if defaults is not None else None
    weights = weights_for(request.ui_overrides.weights or saved, night)

    return ParsedRequest(
        request_id=request.request_id,
        language=request.language_hint or Language.en,
        origin=form.origin,
        destination=form.destination,
        depart_after=depart_after,
        constraints=constraints,
        weights=weights,
        confidence=1.0,
    )
