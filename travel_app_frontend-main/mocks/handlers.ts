import alertsFixture from './fixtures/alerts.json';
import authOtpRequestFixture from './fixtures/auth_otp_request.json';
import authOtpVerifyFixture from './fixtures/auth_otp_verify.json';
import bookOkFixture from './fixtures/book_ok.json';
import bookingDetailFixture from './fixtures/booking_detail.json';
import bookingsListFixture from './fixtures/bookings_list.json';
import configFixture from './fixtures/config.json';
import feedbackOkFixture from './fixtures/feedback_ok.json';
import placesSuggestFixture from './fixtures/places_suggest.json';
import planClarifyFixture from './fixtures/plan_clarify.json';
import planErrorFixture from './fixtures/plan_error.json';
import planNoRouteFixture from './fixtures/plan_no_route.json';
import planOkFixture from './fixtures/plan_ok.json';
import planUnknownCodesFixture from './fixtures/plan_unknown_codes.json';
import preferencesFixture from './fixtures/preferences.json';
import type {
  AlertsResponse,
  AuthContract,
  BookingDetail,
  BookingsListResponse,
  BookResponse,
  ConfigResponse,
  FeedbackResponse,
  PlacesSuggestResponse,
  PlanRequest,
  PlanResponse,
  Preferences,
  VoiceUploadResponse,
} from '@/types';

export interface MockResult {
  status: number;
  body: unknown;
}

/**
 * Local mock router serving fixtures from mocks/fixtures/ for Expo Go, Web, and Jest.
 * Replaces MSW because MSW's service-worker / interceptor polyfills are incompatible
 * with Expo Go without custom native/metro polyfills.
 */
export async function handleMockRequest(
  method: string,
  path: string,
  body?: unknown
): Promise<MockResult> {
  const upperMethod = method.toUpperCase();
  const cleanPath = path.split('?')[0];

  if (upperMethod === 'GET' && cleanPath === '/v1/config') {
    return { status: 200, body: configFixture as ConfigResponse };
  }

  if (upperMethod === 'POST' && cleanPath === '/v1/auth/otp/request') {
    return { status: 200, body: authOtpRequestFixture as AuthContract['otp_request_response'] };
  }

  if (upperMethod === 'POST' && cleanPath === '/v1/auth/otp/verify') {
    return { status: 200, body: authOtpVerifyFixture as AuthContract['otp_verify_response'] };
  }

  if (upperMethod === 'POST' && cleanPath === '/v1/auth/refresh') {
    return { status: 200, body: authOtpVerifyFixture as AuthContract['otp_verify_response'] };
  }

  if (upperMethod === 'GET' && cleanPath === '/v1/me/preferences') {
    return { status: 200, body: preferencesFixture as Preferences };
  }

  if (upperMethod === 'PUT' && cleanPath === '/v1/me/preferences') {
    return { status: 200, body: (body as Preferences) ?? (preferencesFixture as Preferences) };
  }

  if (upperMethod === 'GET' && cleanPath === '/v1/places/suggest') {
    const queryMatch = /[?&]q=([^&]*)/.exec(path);
    const q = queryMatch ? decodeURIComponent(queryMatch[1]).trim().toLowerCase() : '';
    const data = placesSuggestFixture as PlacesSuggestResponse;
    if (!q) {
      return { status: 200, body: data };
    }
    return {
      status: 200,
      body: {
        suggestions: data.suggestions.filter((s) => s.name.toLowerCase().includes(q)),
      },
    };
  }

  if (upperMethod === 'POST' && cleanPath === '/v1/voice/upload') {
    const voiceResp: VoiceUploadResponse = {
      audio_url: 'https://mock.local/audio/sample.wav',
      duration_sec: 3.2,
    };
    return { status: 200, body: voiceResp };
  }

  if (upperMethod === 'POST' && cleanPath === '/v1/plan') {
    const req = (body ?? {}) as Partial<PlanRequest>;
    const text = (req.text ?? req.form?.destination?.name ?? '').toLowerCase();
    let fixture: PlanResponse = planOkFixture as PlanResponse;

    if (req.input_type === 'voice') {
      fixture = {
        ...(planOkFixture as PlanResponse),
        transcript:
          req.language_hint === 'mr'
            ? 'मला दगडूशेठपासून कॉलेजला 9 पर्यंत 100 रुपयांत जायचे आहे'
            : req.language_hint === 'hi'
              ? 'मुझे सुबह 9 बजे तक 100 रुपये के अंदर कॉलेज जाना है'
              : 'Take me to college by 9 AM under Rs 100',
        parsed_constraints: {
          max_cost_inr: 100,
          arrive_by: '09:00',
          max_walk_m: 500,
        },
      };
    } else if (text.includes('clarify')) {
      fixture = planClarifyFixture as PlanResponse;
    } else if (text.includes('error')) {
      fixture = planErrorFixture as PlanResponse;
    } else if (
      (text.includes('no_route') || text.includes('noroute')) &&
      !(req.form?.constraints?.max_cost_inr && req.form.constraints.max_cost_inr >= 120)
    ) {
      fixture = planNoRouteFixture as PlanResponse;
    } else if (text.includes('unknown')) {
      fixture = planUnknownCodesFixture as PlanResponse;
    } else if (req.input_type === 'text') {
      fixture = {
        ...(planOkFixture as PlanResponse),
        parsed_constraints: {
          max_cost_inr: 100,
          arrive_by: '09:00',
          max_walk_m: 500,
        },
      };
    }

    return {
      status: 200,
      body: {
        ...fixture,
        request_id: req.request_id ?? fixture.request_id,
      },
    };
  }

  if (upperMethod === 'POST' && cleanPath === '/v1/book') {
    return { status: 200, body: bookOkFixture as BookResponse };
  }

  if (upperMethod === 'GET' && cleanPath === '/v1/bookings') {
    return { status: 200, body: bookingsListFixture as BookingsListResponse };
  }

  if (upperMethod === 'GET' && cleanPath.startsWith('/v1/bookings/')) {
    const id = cleanPath.replace('/v1/bookings/', '');
    const base = bookingDetailFixture as BookingDetail;
    return {
      status: 200,
      body: {
        ...base,
        booking_id: id || base.booking_id,
      },
    };
  }

  if (upperMethod === 'GET' && cleanPath === '/v1/alerts') {
    return { status: 200, body: alertsFixture as AlertsResponse };
  }

  if (upperMethod === 'POST' && /^\/v1\/alerts\/[^/]+\/read$/.test(cleanPath)) {
    const id = cleanPath.split('/')[3] ?? 'a_1';
    const base = (alertsFixture as AlertsResponse).alerts[0];
    return {
      status: 200,
      body: {
        ...(base ?? {
          alert_id: id,
          type: 'delay',
          message: 'Marked read',
          suggested_action: 'none',
          created_at: new Date().toISOString(),
        }),
        alert_id: id,
      },
    };
  }

  if (upperMethod === 'POST' && cleanPath === '/v1/feedback') {
    const req = body as {
      feedback?: {
        route_id?: unknown;
        stop_id?: unknown;
        time?: unknown;
        crowd?: unknown;
        could_board?: unknown;
      };
      rating?: {
        booking_id?: unknown;
        stars?: unknown;
      };
    } | null;

    const fb = req?.feedback;
    const validCrowd =
      fb?.crowd === 'Empty' ||
      fb?.crowd === 'Seats' ||
      fb?.crowd === 'Standing' ||
      fb?.crowd === 'Packed';

    if (
      !fb ||
      typeof fb.route_id !== 'string' ||
      typeof fb.stop_id !== 'string' ||
      typeof fb.time !== 'string' ||
      !validCrowd ||
      typeof fb.could_board !== 'boolean'
    ) {
      return { status: 400, body: { detail: 'Invalid feedback payload shape' } };
    }

    return { status: 200, body: feedbackOkFixture as FeedbackResponse };
  }

  return { status: 404, body: { detail: `Mock route not found: ${upperMethod} ${cleanPath}` } };
}

