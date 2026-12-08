import {
  adaptAlertItem,
  adaptAlertsResponse,
  adaptBookingDetailResponse,
  adaptBookingsListResponse,
  adaptBookResponse,
  adaptConfigResponse,
  adaptFeedbackResponse,
  adaptOtpRequestResponse,
  adaptOtpVerifyResponse,
  adaptPlacesSuggestResponse,
  adaptPlanResponse,
  adaptPreferences,
  adaptVoiceUploadResponse,
  deriveEndpointsFromPlan,
  toBackendPlanRequest,
  toBackendPreferencesPayload,
} from '../adapter';
import type { PlanRequest } from '@/types';

describe('API backend-frontend adapters', () => {
  it('adapts config and auth responses cleanly', () => {
    const cfg = adaptConfigResponse({
      show_p_on_time: true,
      voice_enabled: true,
      default_weights: {
        time: 0.25,
        cost: 0.2,
        safety: 0.15,
        crowd: 0.15,
        walk: 0.15,
        on_time: 0.1,
      },
      cities: [{ id: 'pune' }, { id: 'mumbai' }, { id: 'nashik' }],
    });
    expect(cfg.feature_flags).toEqual({ show_p_on_time: true, voice_enabled: true });
    expect(cfg.supported_cities).toEqual(['pune', 'mumbai', 'nashik']);

    expect(
      adaptOtpRequestResponse({ sent: true, demo: true, expires_in_s: 300 })
    ).toEqual({ request_sent: true, is_demo: true, expires_in_sec: 300 });

    expect(
      adaptOtpVerifyResponse({
        access_token: 'acc',
        refresh_token: 'ref',
        token_type: 'bearer',
        expires_in: 900,
      })
    ).toEqual({
      access_token: 'acc',
      refresh_token: 'ref',
      token_type: 'bearer',
      expires_in_sec: 900,
    });
  });

  it('strips extra fields on outbound PlanRequest and maps places & voice', () => {
    const req: PlanRequest = {
      request_id: 'req_1',
      input_type: 'form',
      language_hint: 'en',
      user_location: { lat: 18.5905, lon: 73.7412 },
      now: '2026-11-30T10:00:00+05:30',
      ui_overrides: {
        night_mode: 'on',
      },
      form: {
        origin: { place_id: 'PUN:hinjewadi', name: 'Hinjewadi', lat: 18.5905, lon: 73.7412 },
        destination: { place_id: 'PUN:coep', name: 'COEP', lat: 18.529, lon: 73.855 },
      },
    };
    const backendReq = toBackendPlanRequest(req) as any;
    expect(backendReq.ui_overrides.night_mode).toBe(true);
    expect(backendReq.form.origin.place_id).toBeUndefined();
    expect(backendReq.form.destination.place_id).toBeUndefined();

    const places = adaptPlacesSuggestResponse({
      suggestions: [{ name: 'Swargate', name_en: 'Swargate', lat: 18.5018, lon: 73.8636, city: 'pune' }],
    });
    expect(places.suggestions[0].place_id).toBe('PUN:swargate');

    expect(adaptVoiceUploadResponse({ audio_url: '/v1/voice/v_1.m4a', duration_s: 4.2 })).toEqual({
      audio_url: '/v1/voice/v_1.m4a',
      duration_sec: 4.2,
    });
  });

  it('maps FinalResponse, booking, alerts, preferences, and feedback', () => {
    const prefs = adaptPreferences({
      weights: { time: 0.3, cost: 0.2, safety: 0.2, crowd: 0.1, walk: 0.1, on_time: 0.1 },
      max_walk_m: 600,
      language: 'mr',
      night_mode: 'auto',
      voice_replies: true,
    });
    expect(toBackendPreferencesPayload(prefs)).toEqual({
      weights: { time: 0.3, cost: 0.2, safety: 0.2, crowd: 0.1, walk: 0.1, on_time: 0.1 },
      max_walk_m: 600,
      language: 'mr',
      night_mode: 'auto',
      voice_replies: true,
    });

    const plan = adaptPlanResponse({
      request_id: 'req_1',
      language: 'en',
      status: 'ok',
      recommendations: [
        {
          rank: 1,
          score: 84.5,
          model_versions: { crowd: 'crowd-v0.2.0-lgbm' },
          reasons: ['Fast'],
          journey: {
            journey_id: 'j_001',
            polyline: 'encodedPolylineHere',
            first_mile: { mode: 'walk', distance_m: 200, wait_p50_min: 0, is_estimate: false },
            last_mile: {
              mode: 'auto',
              distance_m: 1200,
              wait_p50_min: 4,
              availability_prob: 0.85,
              cost_inr: 35,
              is_estimate: true,
            },
            legs: [
              {
                leg_id: 'leg_1',
                mode: 'bus',
                route_id: 'PUN:R_100',
                route_short_name: '100',
                trip_id: 'PUN:R_100_0900',
                from: { stop_id: 'PUN:S_1', name: 'Hinjewadi', lat: 18.59, lon: 73.74 },
                to: { stop_id: 'PUN:S_2', name: 'COEP', lat: 18.529, lon: 73.855 },
                depart: '2026-11-30T10:05:00+05:30',
                arrive: '2026-11-30T10:45:00+05:30',
                distance_m: 14000,
                stop_sequence: 1,
                stops_total: 8,
              },
            ],
          },
          metrics: {
            time_min_p50: 44,
            time_min_p90: 54,
            total_cost_inr: 55,
            cost_is_estimate: true,
            crowd_level: 'Medium',
            crowd_score: 0.45,
            seat_chance: 0.62,
            walk_m: 200,
            safety_score: 0.96,
            safety_factors: { lighting: 0.92 },
            p_on_time: 0.84,
            accessibility: { step_free: true, footpath_quality: 'good', is_known: true },
          },
        },
      ],
      removed: [],
      next_bus_advice: {
        decision: 'wait',
        extra_wait_min: 7,
        reason_code: 'less_crowded_next_bus',
        p_on_time_if_wait: 0.82,
        buses: [
          {
            trip_id: 'PUN:R_100_0912',
            route_short_name: '100',
            arrives_in_min: 7,
            crowd_level: 'Low',
            seat_chance: 0.88,
          },
        ],
      },
      what_if: [
        {
          label: 'Leave +20 min',
          depart: '2026-11-30T10:20:00+05:30',
          time_min: 42,
          cost_inr: 55,
          crowd_level: 'Low',
          p_on_time: 0.87,
        },
      ],
      latest_safe_departure: null,
      explanation_text: 'Take bus 100.',
      audio_url: '/v1/voice/files/v_1.mp3',
      warnings: [],
      latency_ms: 120,
    });

    expect(plan.recommendations[0].journey.legs[0].polyline).toBe('encodedPolylineHere');
    expect(plan.recommendations[0].journey.legs[0].to_lat).toBe(18.529);
    expect(plan.recommendations[0].journey.legs[0].to_lon).toBe(73.855);
    expect(plan.recommendations[0].metrics.accessibility).toBe('step_free');
    expect(plan.recommendations[0].metrics.model_versions.crowd).toBe('crowd-v0.2.0-lgbm');
    expect(plan.next_bus_advice?.wait_min).toBe(7);
    expect(plan.next_bus_advice?.buses[0].stop_id).toBe('PUN:S_1');
    expect(plan.what_if[0].scenario).toBe('leave_plus_20');
    expect(plan.audio_url).toContain('/v1/voice/files/v_1.mp3');

    const endpoints = deriveEndpointsFromPlan(
      null,
      null,
      plan,
      'My location',
      { lat: 18.5204, lon: 73.8567 }
    );
    expect(endpoints.origin.name).toBe('Hinjewadi');
    expect(endpoints.destination.name).toBe('COEP');
    expect(endpoints.destination.lat).toBe(18.529);

    expect(
      adaptAlertItem({ id: 7, type: 'delay', message: 'Delayed', suggested_action: 'rebook', created_at: 't1' })
    ).toEqual({
      alert_id: '7',
      type: 'delay',
      message: 'Delayed',
      suggested_action: 'rebook',
      created_at: 't1',
    });

    expect(
      adaptBookResponse({
        booking_id: 'b_1',
        status: 'confirmed',
        is_demo: true,
        ticket: { qr_payload: 'DEMO|b_1', valid_from: 't1', valid_to: 't2' },
        total_cost_inr: 55,
      }).is_demo
    ).toBe(true);

    const list = adaptBookingsListResponse({
      bookings: [
        {
          booking_id: 'b_1',
          status: 'confirmed',
          is_demo: true,
          route_summary: '100',
          depart: '2026-11-30T10:05:00+05:30',
          arrive: '2026-11-30T10:45:00+05:30',
          total_cost_inr: 55,
          has_feedback: false,
        },
      ],
    });
    expect(list.bookings[0].depart_time).toBe('2026-11-30T10:05:00+05:30');

    const detail = adaptBookingDetailResponse({
      booking_id: 'b_1',
      status: 'confirmed',
      is_demo: true,
      total_cost_inr: 55,
      ticket: { qr_payload: 'DEMO|b_1', valid_from: 't1', valid_to: 't2' },
      journey: {
        legs: [
          {
            mode: 'bus',
            route_id: 'PUN:R_100',
            route_short_name: '100',
            from: { stop_id: 'PUN:S_1', stop_name: 'Hinjewadi' },
            depart: 't1',
            arrive: 't2',
          },
        ],
      },
    });
    expect(detail.legs?.[0].stop_id).toBe('PUN:S_1');

    expect(
      adaptAlertsResponse({
        booking_id: 'b_1',
        alerts: [{ id: 42, type: 'delay', message: 'Late 5m', suggested_action: null, created_at: 't1' }],
      }).alerts[0].alert_id
    ).toBe('42');

    expect(
      adaptFeedbackResponse(
        { feedback_saved: true, rating_saved: true },
        {
          feedback: {
            route_id: 'PUN:R_100',
            stop_id: 'PUN:S_1',
            time: '2026-11-30T10:05:00+05:30',
            crowd: 'Seats',
            could_board: true,
          },
          rating: { booking_id: 'b_1', stars: 5 },
        }
      ).status
    ).toBe('ok');
  });
});
