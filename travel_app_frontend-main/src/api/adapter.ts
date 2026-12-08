import { env } from '@/config/env';
import type {
  AlertItem,
  AlertsResponse,
  AuthContract,
  BookingDetail,
  BookingsListResponse,
  BookResponse,
  ConfigResponse,
  CrowdLevel,
  FeedbackRequest,
  FeedbackResponse,
  Journey,
  JourneyMetrics,
  Language,
  LastMileSegment,
  Leg,
  NextBusAdvice,
  PlaceRef,
  PlacesSuggestResponse,
  PlanRequest,
  PlanResponse,
  Preferences,
  Recommendation,
  VoiceUploadResponse,
  WhatIfOption,
} from '@/types';

const CITY_PREFIX: Record<string, string> = {
  pune: 'PUN',
  mumbai: 'MUM',
  nashik: 'NSK',
};

const SCENARIO_MAP: Record<string, WhatIfOption['scenario']> = {
  'leave -20 min': 'leave_minus_20',
  leave_minus_20: 'leave_minus_20',
  'leave now': 'leave_now',
  leave_now: 'leave_now',
  'leave +20 min': 'leave_plus_20',
  leave_plus_20: 'leave_plus_20',
  peak: 'peak',
  'after peak': 'after_peak',
  after_peak: 'after_peak',
};

function resolveMediaUrl(url: string | null | undefined): string | null {
  if (!url) return null;
  if (/^https?:\/\//i.test(url)) return url;
  const base = env.API_BASE_URL.replace(/\/$/, '');
  return `${base}${url.startsWith('/') ? url : `/${url}`}`;
}

function normalizeCity(city: unknown): 'pune' | 'mumbai' | 'nashik' | undefined {
  if (typeof city !== 'string') return undefined;
  const low = city.toLowerCase();
  if (low === 'pune' || low === 'mumbai' || low === 'nashik') return low;
  return undefined;
}

function normalizeCrowd(level: unknown): CrowdLevel {
  if (level === 'Low' || level === 'Medium' || level === 'High') return level;
  return 'Medium';
}

function normalizeMode(mode: unknown): Leg['mode'] {
  if (typeof mode !== 'string') return 'bus';
  const low = mode.toLowerCase();
  if (low === 'rail') return 'train';
  if (
    low === 'walk' ||
    low === 'bus' ||
    low === 'metro' ||
    low === 'train' ||
    low === 'auto' ||
    low === 'cab'
  ) {
    return low;
  }
  return 'bus';
}

function durationMin(departIso: string, arriveIso: string): number {
  const start = Date.parse(departIso);
  const end = Date.parse(arriveIso);
  if (Number.isFinite(start) && Number.isFinite(end) && end >= start) {
    return Math.max(1, Math.round((end - start) / 60000));
  }
  return 1;
}

export function adaptConfigResponse(raw: any): ConfigResponse {
  const citiesRaw = Array.isArray(raw?.cities)
    ? raw.cities.map((c: any) => normalizeCity(c?.id ?? c)).filter(Boolean)
    : Array.isArray(raw?.supported_cities)
      ? raw.supported_cities
      : ['pune', 'mumbai', 'nashik'];

  return {
    feature_flags: {
      show_p_on_time: Boolean(raw?.feature_flags?.show_p_on_time ?? raw?.show_p_on_time ?? true),
      voice_enabled: Boolean(raw?.feature_flags?.voice_enabled ?? raw?.voice_enabled ?? true),
    },
    default_weights: raw?.default_weights ?? {
      time: 0.25,
      cost: 0.2,
      safety: 0.15,
      crowd: 0.15,
      walk: 0.15,
      on_time: 0.1,
    },
    supported_cities: (citiesRaw.length ? citiesRaw : ['pune', 'mumbai', 'nashik']) as (
      | 'pune'
      | 'mumbai'
      | 'nashik'
    )[],
  };
}

export function adaptOtpRequestResponse(
  raw: any
): NonNullable<AuthContract['otp_request_response']> {
  return {
    request_sent: Boolean(raw?.request_sent ?? raw?.sent ?? true),
    expires_in_sec: Number(raw?.expires_in_sec ?? raw?.expires_in_s ?? 300),
    is_demo: Boolean(raw?.is_demo ?? raw?.demo ?? true),
  };
}

export function adaptOtpVerifyResponse(
  raw: any
): NonNullable<AuthContract['otp_verify_response']> {
  return {
    access_token: String(raw?.access_token ?? ''),
    refresh_token: String(raw?.refresh_token ?? ''),
    token_type: 'bearer',
    expires_in_sec: Number(raw?.expires_in_sec ?? raw?.expires_in ?? 900),
  };
}

export function adaptPreferences(raw: any): Preferences {
  const lang = raw?.language === 'hi' || raw?.language === 'mr' ? raw.language : 'en';
  const night =
    raw?.night_mode === 'on' || raw?.night_mode === 'off' ? raw.night_mode : 'auto';
  return {
    weights: raw?.weights ?? {
      time: 0.25,
      cost: 0.2,
      safety: 0.15,
      crowd: 0.15,
      walk: 0.15,
      on_time: 0.1,
    },
    max_walk_m: Number(raw?.max_walk_m ?? 800),
    language: lang,
    night_mode: night,
    ...(typeof raw?.voice_replies === 'boolean' ? { voice_replies: raw.voice_replies } : {}),
  };
}

export function toBackendPreferencesPayload(prefs: Preferences): Preferences {
  return {
    weights: {
      time: Number(prefs.weights.time),
      cost: Number(prefs.weights.cost),
      safety: Number(prefs.weights.safety),
      crowd: Number(prefs.weights.crowd),
      walk: Number(prefs.weights.walk),
      on_time: Number(prefs.weights.on_time),
    },
    max_walk_m: Math.round(Number(prefs.max_walk_m)),
    language: prefs.language,
    night_mode: prefs.night_mode,
    ...(typeof prefs.voice_replies === 'boolean' ? { voice_replies: prefs.voice_replies } : {}),
  };
}

export function adaptPlacesSuggestResponse(raw: any): PlacesSuggestResponse {
  const items = Array.isArray(raw?.suggestions) ? raw.suggestions : [];
  return {
    suggestions: items.map((item: any, idx: number) => {
      const city = normalizeCity(item?.city);
      const prefix = (city && CITY_PREFIX[city]) || 'PUN';
      const baseName = String(item?.name_en || item?.name || `place_${idx}`);
      const slug =
        baseName
          .toLowerCase()
          .replace(/[^a-z0-9]+/g, '_')
          .replace(/^_|_$/g, '')
          .slice(0, 32) || `p_${idx}`;
      return {
        place_id: item?.place_id ? String(item.place_id) : `${prefix}:${slug}`,
        name: String(item?.name ?? item?.name_en ?? 'Place'),
        city,
        lat: Number(item?.lat),
        lon: Number(item?.lon),
      };
    }),
  };
}

export function adaptVoiceUploadResponse(raw: any): VoiceUploadResponse {
  return {
    audio_url: String(raw?.audio_url ?? ''),
    duration_sec: Number(raw?.duration_sec ?? raw?.duration_s ?? 0),
  };
}

export function toBackendPlanRequest(req: PlanRequest): Record<string, unknown> {
  const payload: Record<string, unknown> = {
    request_id: req.request_id,
    input_type: req.input_type,
    language_hint: req.language_hint,
    user_location: {
      lat: req.user_location.lat,
      lon: req.user_location.lon,
    },
    now: req.now,
  };

  if (req.text != null) {
    payload.text = req.text;
  }
  if (req.audio_url != null) {
    payload.audio_url = req.audio_url;
  }
  if (req.ui_overrides) {
    const overrides: Record<string, unknown> = {};
    if (req.ui_overrides.weights) {
      overrides.weights = req.ui_overrides.weights;
    }
    if (req.ui_overrides.night_mode === 'on') {
      overrides.night_mode = true;
    } else if (req.ui_overrides.night_mode === 'off') {
      overrides.night_mode = false;
    }
    if (Object.keys(overrides).length > 0) {
      payload.ui_overrides = overrides;
    }
  }
  if (req.form) {
    const formPayload: Record<string, unknown> = {
      origin: {
        name: req.form.origin.name,
        lat: req.form.origin.lat,
        lon: req.form.origin.lon,
      },
      destination: {
        name: req.form.destination.name,
        lat: req.form.destination.lat,
        lon: req.form.destination.lon,
      },
    };
    if (req.form.depart_after) {
      formPayload.depart_after = req.form.depart_after;
    }
    if (req.form.constraints) {
      const cleaned: Record<string, unknown> = {};
      for (const [k, v] of Object.entries(req.form.constraints)) {
        if (v !== undefined && v !== null) {
          cleaned[k] = v;
        }
      }
      if (Object.keys(cleaned).length > 0) {
        formPayload.constraints = cleaned;
      }
    }
    payload.form = formPayload;
  }

  return payload;
}

function adaptMileSegment(raw: any): LastMileSegment | null {
  if (!raw) return null;
  return {
    mode: raw.mode === 'auto' ? 'auto' : 'walk',
    distance_m: Number(raw.distance_m ?? 0),
    wait_min: Number(raw.wait_min ?? raw.wait_p50_min ?? 0),
    auto_availability_prob:
      raw.auto_availability_prob ?? raw.availability_prob ?? undefined,
    cost_inr: raw.cost_inr ?? undefined,
    is_estimate: Boolean(raw.is_estimate ?? true),
  };
}

function adaptLeg(raw: any, fallbackPolyline?: string | null): Leg {
  const mode = normalizeMode(raw?.mode);
  const depart = String(raw?.depart_time ?? raw?.depart ?? '');
  const arrive = String(raw?.arrive_time ?? raw?.arrive ?? '');
  const fromObj = raw?.from ?? {};
  const toObj = raw?.to ?? {};
  const stopsCount =
    raw?.stops_count ??
    (raw?.stops_total != null && raw?.stop_sequence != null
      ? Math.max(1, Number(raw.stops_total) - Number(raw.stop_sequence) + 1)
      : raw?.stops_total ?? undefined);

  return {
    mode,
    duration_min:
      raw?.duration_min != null ? Number(raw.duration_min) : durationMin(depart, arrive),
    distance_m: raw?.distance_m != null ? Number(raw.distance_m) : undefined,
    depart_time: depart,
    arrive_time: arrive,
    from_stop_id: raw?.from_stop_id ?? fromObj.stop_id ?? undefined,
    from_stop_name: raw?.from_stop_name ?? fromObj.stop_name ?? fromObj.name ?? undefined,
    to_stop_id: raw?.to_stop_id ?? toObj.stop_id ?? undefined,
    to_stop_name: raw?.to_stop_name ?? toObj.stop_name ?? toObj.name ?? undefined,
    stop_id: raw?.stop_id ?? fromObj.stop_id ?? toObj.stop_id ?? undefined,
    stop_name:
      raw?.stop_name ??
      fromObj.stop_name ??
      fromObj.name ??
      toObj.stop_name ??
      toObj.name ??
      undefined,
    lat: raw?.lat ?? fromObj.lat ?? toObj.lat ?? undefined,
    lon: raw?.lon ?? fromObj.lon ?? toObj.lon ?? undefined,
    to_lat: raw?.to_lat ?? toObj.lat ?? undefined,
    to_lon: raw?.to_lon ?? toObj.lon ?? undefined,
    route_id: raw?.route_id ?? undefined,
    route_short_name: raw?.route_short_name ?? undefined,
    stops_count: stopsCount,
    polyline: raw?.polyline ?? fallbackPolyline ?? undefined,
    cost_inr: raw?.cost_inr ?? undefined,
    crowd_level: raw?.crowd_level ? normalizeCrowd(raw.crowd_level) : undefined,
  };
}

function adaptAccessibility(raw: any): string {
  if (typeof raw === 'string') return raw;
  if (raw && typeof raw === 'object') {
    if (!raw.is_known) return 'unknown';
    if (raw.step_free) return 'step_free';
    return String(raw.footpath_quality || 'partial');
  }
  return 'unknown';
}

function adaptSafetyFactors(raw: any): string[] | undefined {
  if (!raw) return undefined;
  if (Array.isArray(raw)) return raw.map(String);
  if (typeof raw === 'object') {
    return Object.entries(raw).map(([k, v]) => {
      const label = k.replace(/_/g, ' ');
      const num = Number(v);
      const formatted = Number.isFinite(num) && num <= 1 ? `${Math.round(num * 100)}%` : String(v);
      return `${label}: ${formatted}`;
    });
  }
  return undefined;
}

function adaptMetrics(rawMetrics: any, recModelVersions: any): JourneyMetrics {
  return {
    time_min_p50: Number(rawMetrics?.time_min_p50 ?? 0),
    time_min_p90: Number(rawMetrics?.time_min_p90 ?? 0),
    total_cost_inr: Number(rawMetrics?.total_cost_inr ?? 0),
    cost_is_estimate: Boolean(rawMetrics?.cost_is_estimate ?? false),
    cost_breakdown: rawMetrics?.cost_breakdown ?? undefined,
    crowd_level: normalizeCrowd(rawMetrics?.crowd_level),
    crowd_score: Number(rawMetrics?.crowd_score ?? 0),
    seat_chance: Number(rawMetrics?.seat_chance ?? 0),
    walk_m: Number(rawMetrics?.walk_m ?? 0),
    safety_score: Number(rawMetrics?.safety_score ?? 0),
    safety_factors: adaptSafetyFactors(rawMetrics?.safety_factors),
    p_on_time: Number(rawMetrics?.p_on_time ?? 0),
    accessibility: adaptAccessibility(rawMetrics?.accessibility),
    model_versions: rawMetrics?.model_versions ?? recModelVersions ?? {},
  };
}

function adaptRecommendation(raw: any): Recommendation {
  const rawJourney = raw?.journey ?? {};
  const rawLegs = Array.isArray(rawJourney.legs) ? rawJourney.legs : [];
  const firstTransitIdx = rawLegs.findIndex((l: any) =>
    ['bus', 'metro', 'train', 'rail'].includes(String(l?.mode ?? '').toLowerCase())
  );
  const polylineIdx = firstTransitIdx >= 0 ? firstTransitIdx : 0;

  const journey: Journey = {
    journey_id: String(rawJourney.journey_id ?? ''),
    legs: rawLegs.map((l: any, idx: number) =>
      adaptLeg(l, idx === polylineIdx ? rawJourney.polyline : undefined)
    ),
    first_mile: adaptMileSegment(rawJourney.first_mile),
    last_mile: adaptMileSegment(rawJourney.last_mile),
  };

  return {
    rank: Number(raw?.rank ?? 1),
    score: Number(raw?.score ?? 0),
    journey,
    metrics: adaptMetrics(raw?.metrics ?? {}, raw?.model_versions),
    reasons: Array.isArray(raw?.reasons) ? raw.reasons.map(String) : [],
  };
}

function adaptNextBusAdvice(
  raw: any,
  recs: Recommendation[]
): NextBusAdvice | null {
  if (!raw) return null;
  const transitLegs = recs.flatMap((r) => r.journey.legs).filter((l) => l.mode !== 'walk');
  const rawBuses = Array.isArray(raw.buses) ? raw.buses : [];

  return {
    decision: raw.decision === 'wait' ? 'wait' : 'take_now',
    wait_min: raw.wait_min ?? raw.extra_wait_min ?? undefined,
    reason_code: String(raw.reason_code ?? ''),
    p_on_time_if_wait: raw.p_on_time_if_wait ?? undefined,
    buses: rawBuses.map((b: any) => {
      const matched =
        transitLegs.find(
          (l) =>
            (b.route_short_name && l.route_short_name === b.route_short_name) ||
            (b.route_id && l.route_id === b.route_id)
        ) ?? transitLegs[0];
      const derivedRouteId =
        b.route_id ??
        matched?.route_id ??
        (typeof b.trip_id === 'string' && b.trip_id.includes('_')
          ? b.trip_id.split('_').slice(0, 2).join('_')
          : 'PUN:R_100');
      return {
        route_id: String(derivedRouteId),
        route_short_name: String(b.route_short_name ?? matched?.route_short_name ?? ''),
        stop_id: String(b.stop_id ?? matched?.from_stop_id ?? matched?.stop_id ?? ''),
        stop_name: b.stop_name ?? matched?.from_stop_name ?? matched?.stop_name,
        arrives_in_min: Number(b.arrives_in_min ?? 0),
        crowd_level: normalizeCrowd(b.crowd_level),
        seat_chance: Number(b.seat_chance ?? 0),
      };
    }),
  };
}

export function adaptPlanResponse(raw: any): PlanResponse {
  const recs: Recommendation[] = Array.isArray(raw?.recommendations)
    ? raw.recommendations.map(adaptRecommendation)
    : [];

  const whatIf: WhatIfOption[] = Array.isArray(raw?.what_if)
    ? raw.what_if.map((w: any) => {
        const key = String(w?.scenario ?? w?.label ?? 'leave_now').toLowerCase().trim();
        return {
          scenario: SCENARIO_MAP[key] ?? 'leave_now',
          depart_time: String(w?.depart_time ?? w?.depart ?? ''),
          time_min: Number(w?.time_min ?? 0),
          cost_inr: Number(w?.cost_inr ?? 0),
          crowd_level: normalizeCrowd(w?.crowd_level),
          p_on_time: Number(w?.p_on_time ?? 0),
        };
      })
    : [];

  const lang: Language =
    raw?.language === 'hi' || raw?.language === 'mr' ? raw.language : 'en';
  const status =
    raw?.status === 'clarify' || raw?.status === 'error' ? raw.status : 'ok';

  return {
    request_id: String(raw?.request_id ?? ''),
    language: lang,
    status,
    recommendations: recs,
    removed: Array.isArray(raw?.removed)
      ? raw.removed.map((r: any) => ({
          journey_id: String(r?.journey_id ?? ''),
          summary: r?.summary ?? undefined,
          reason: String(r?.reason ?? ''),
        }))
      : [],
    next_bus_advice: adaptNextBusAdvice(raw?.next_bus_advice, recs),
    what_if: whatIf,
    latest_safe_departure: raw?.latest_safe_departure ?? null,
    explanation_text: String(
      raw?.explanation_text ?? raw?.clarification_question ?? raw?.error?.message ?? ''
    ),
    audio_url: resolveMediaUrl(raw?.audio_url),
    transcript: raw?.transcript ?? null,
    warnings: Array.isArray(raw?.warnings) ? raw.warnings.map(String) : [],
    latency_ms: Number(raw?.latency_ms ?? 0),
    clarification_question: raw?.clarification_question ?? null,
    error_message: raw?.error_message ?? raw?.error?.message ?? null,
    parsed_constraints: raw?.parsed_constraints ?? null,
  };
}

export function adaptBookResponse(raw: any): BookResponse {
  return {
    booking_id: String(raw?.booking_id ?? ''),
    status: String(raw?.status ?? 'confirmed'),
    is_demo: true,
    ticket: {
      qr_payload: String(raw?.ticket?.qr_payload ?? ''),
      valid_from: String(raw?.ticket?.valid_from ?? ''),
      valid_to: String(raw?.ticket?.valid_to ?? ''),
    },
    total_cost_inr: Number(raw?.total_cost_inr ?? 0),
  };
}

export function adaptBookingsListResponse(raw: any): BookingsListResponse {
  const items = Array.isArray(raw?.bookings) ? raw.bookings : [];
  return {
    bookings: items.map((b: any): BookingDetail => {
      const depart = String(b?.depart_time ?? b?.depart ?? b?.created_at ?? '');
      const arrive = String(b?.arrive ?? b?.valid_to ?? depart);
      return {
        booking_id: String(b?.booking_id ?? ''),
        status: String(b?.status ?? 'confirmed'),
        is_demo: true,
        passengers: b?.passengers ?? 1,
        route_summary: String(b?.route_summary ?? 'Trip'),
        depart_time: depart,
        total_cost_inr: Number(b?.total_cost_inr ?? 0),
        has_feedback: Boolean(b?.has_feedback ?? false),
        ticket: b?.ticket ?? {
          qr_payload: `DEMO|${b?.booking_id ?? ''}`,
          valid_from: depart,
          valid_to: arrive,
        },
      };
    }),
  };
}

export function adaptBookingDetailResponse(raw: any): BookingDetail {
  const rawJourney = raw?.journey ?? {};
  const rawLegs = Array.isArray(rawJourney?.legs)
    ? rawJourney.legs
    : Array.isArray(raw?.legs)
      ? raw.legs
      : [];

  const legs = rawLegs.map((l: any) => ({
    mode: String(l?.mode ?? 'bus').toLowerCase(),
    route_id: l?.route_id ?? undefined,
    route_short_name: l?.route_short_name ?? undefined,
    stop_id: l?.stop_id ?? l?.from?.stop_id ?? undefined,
    stop_name: l?.stop_name ?? l?.from?.stop_name ?? l?.from?.name ?? undefined,
    depart_time: String(l?.depart_time ?? l?.depart ?? ''),
    arrive_time: String(l?.arrive_time ?? l?.arrive ?? ''),
  }));

  const summaryParts = legs
    .filter((l: any) => l.mode !== 'walk')
    .map((l: any) => l.route_short_name || l.mode.toUpperCase());

  const departTime = String(
    raw?.depart_time ?? legs[0]?.depart_time ?? raw?.ticket?.valid_from ?? raw?.created_at ?? ''
  );

  return {
    booking_id: String(raw?.booking_id ?? ''),
    status: String(raw?.status ?? 'confirmed'),
    is_demo: true,
    ...(raw?.passengers !== undefined && raw?.passengers !== null
      ? { passengers: Number(raw.passengers) }
      : {}),
    route_summary: String(
      raw?.route_summary ?? (summaryParts.length > 0 ? summaryParts.join(' → ') : 'Walk trip')
    ),
    depart_time: departTime,
    total_cost_inr: Number(raw?.total_cost_inr ?? 0),
    has_feedback: Boolean(raw?.has_feedback ?? false),
    ticket: {
      qr_payload: String(raw?.ticket?.qr_payload ?? ''),
      valid_from: String(raw?.ticket?.valid_from ?? departTime),
      valid_to: String(raw?.ticket?.valid_to ?? departTime),
    },
    legs,
  };
}

export function adaptAlertItem(a: any): AlertItem {
  return {
    alert_id: String(a?.alert_id ?? a?.id ?? ''),
    type: String(a?.type ?? 'info'),
    message: String(a?.message ?? ''),
    suggested_action: String(a?.suggested_action ?? 'none'),
    created_at: String(a?.created_at ?? ''),
  };
}

export function adaptAlertsResponse(raw: any): AlertsResponse {
  const items = Array.isArray(raw?.alerts) ? raw.alerts : [];
  return {
    booking_id: String(raw?.booking_id ?? ''),
    alerts: items.map(adaptAlertItem),
  };
}

/**
 * Recovers origin & destination coordinates/names from the active plan response
 * when the user planned via natural-language Chat or Voice rather than Form inputs.
 */
export function deriveEndpointsFromPlan(
  origin: PlaceRef | null,
  destination: PlaceRef | null,
  lastResponse: PlanResponse | null | undefined,
  fallbackOriginLabel: string,
  fallbackCenter: { lat: number; lon: number }
): { origin: PlaceRef; destination: PlaceRef } {
  const legs = lastResponse?.recommendations?.[0]?.journey?.legs ?? [];
  const firstLeg = legs[0];
  const lastLeg = legs[legs.length - 1];

  const resolvedOrigin: PlaceRef =
    origin ??
    (firstLeg && typeof firstLeg.lat === 'number' && typeof firstLeg.lon === 'number'
      ? {
          name: firstLeg.from_stop_name ?? firstLeg.stop_name ?? fallbackOriginLabel,
          lat: firstLeg.lat,
          lon: firstLeg.lon,
        }
      : {
          name: fallbackOriginLabel,
          lat: fallbackCenter.lat,
          lon: fallbackCenter.lon,
        });

  const destLat = lastLeg?.to_lat ?? lastLeg?.lat;
  const destLon = lastLeg?.to_lon ?? lastLeg?.lon;
  const resolvedDestination: PlaceRef =
    destination ??
    (lastLeg && typeof destLat === 'number' && typeof destLon === 'number'
      ? {
          name: lastLeg.to_stop_name ?? lastLeg.stop_name ?? 'Destination',
          lat: destLat,
          lon: destLon,
        }
      : {
          name: 'COEP Technological University',
          lat: 18.5293,
          lon: 73.8565,
        });

  return { origin: resolvedOrigin, destination: resolvedDestination };
}

export function adaptFeedbackResponse(
  raw: any,
  req: FeedbackRequest
): FeedbackResponse {
  if (raw?.status === 'ok' && raw?.feedback_id) {
    return raw as FeedbackResponse;
  }
  return {
    status: 'ok',
    feedback_id: req.rating?.booking_id
      ? `fb_${req.rating.booking_id}`
      : `fb_${Date.now()}`,
    message: raw?.feedback_saved ? 'Feedback recorded.' : 'Saved.',
  };
}
