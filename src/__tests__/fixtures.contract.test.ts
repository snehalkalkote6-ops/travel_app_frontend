import Ajv from 'ajv';
import authSchema from '../../contracts/agents/auth.json';
import bookingSchema from '../../contracts/agents/booking.json';
import configSchema from '../../contracts/agents/config.json';
import feedbackSchema from '../../contracts/agents/feedback.json';
import placesSchema from '../../contracts/agents/places.json';
import planSchema from '../../contracts/agents/plan.json';
import preferencesSchema from '../../contracts/agents/preferences.json';

import alertsFixture from '../../mocks/fixtures/alerts.json';
import authOtpRequestFixture from '../../mocks/fixtures/auth_otp_request.json';
import authOtpVerifyFixture from '../../mocks/fixtures/auth_otp_verify.json';
import bookOkFixture from '../../mocks/fixtures/book_ok.json';
import bookingDetailFixture from '../../mocks/fixtures/booking_detail.json';
import bookingsListFixture from '../../mocks/fixtures/bookings_list.json';
import configFixture from '../../mocks/fixtures/config.json';
import feedbackOkFixture from '../../mocks/fixtures/feedback_ok.json';
import feedbackRequestFixture from '../../mocks/fixtures/feedback_request.json';
import placesSuggestFixture from '../../mocks/fixtures/places_suggest.json';
import planClarifyFixture from '../../mocks/fixtures/plan_clarify.json';
import planErrorFixture from '../../mocks/fixtures/plan_error.json';
import planNoRouteFixture from '../../mocks/fixtures/plan_no_route.json';
import planOkFixture from '../../mocks/fixtures/plan_ok.json';
import plan30CardsFixture from '../../mocks/fixtures/plan_30_cards.json';
import planUnknownCodesFixture from '../../mocks/fixtures/plan_unknown_codes.json';
import preferencesFixture from '../../mocks/fixtures/preferences.json';

import type {
  AlertsResponse,
  AuthContract,
  BookResponse,
  BookingDetail,
  BookingsListResponse,
  ConfigResponse,
  FeedbackRequest,
  FeedbackResponse,
  PlacesSuggestResponse,
  PlanResponse,
  Preferences,
} from '@/types';

const ajv = new Ajv({ allErrors: true, strict: false });

function validateWithSchema(schema: Record<string, unknown>, data: unknown, defPath?: string) {
  const targetSchema = defPath
    ? {
        $schema: schema.$schema,
        definitions: schema.definitions,
        properties: schema.properties,
        $ref: defPath,
      }
    : schema;
  const validate = ajv.compile(targetSchema);
  const valid = validate(data);
  if (!valid) {
    throw new Error(
      `Schema validation failed${defPath ? ` (${defPath})` : ''}: ${ajv.errorsText(validate.errors)}`
    );
  }
}

describe('fixture contract compliance', () => {
  it('validates config, auth, preferences, places and feedback fixtures against schemas and generated types', () => {
    const cfg: ConfigResponse = configFixture as ConfigResponse;
    const otpReq: NonNullable<AuthContract['otp_request_response']> =
      authOtpRequestFixture as NonNullable<AuthContract['otp_request_response']>;
    const otpVer: NonNullable<AuthContract['otp_verify_response']> =
      authOtpVerifyFixture as NonNullable<AuthContract['otp_verify_response']>;
    const prefs: Preferences = preferencesFixture as Preferences;
    const places: PlacesSuggestResponse = placesSuggestFixture as PlacesSuggestResponse;
    const fbReq: FeedbackRequest = feedbackRequestFixture as FeedbackRequest;
    const fb: FeedbackResponse = feedbackOkFixture as FeedbackResponse;

    validateWithSchema(configSchema, cfg);
    validateWithSchema(authSchema, otpReq, '#/properties/otp_request_response');
    validateWithSchema(authSchema, otpVer, '#/properties/otp_verify_response');
    validateWithSchema(preferencesSchema, prefs);
    validateWithSchema(placesSchema, places);
    validateWithSchema(feedbackSchema, fbReq, '#/definitions/FeedbackRequest');
    validateWithSchema(feedbackSchema, fb, '#/definitions/FeedbackResponse');
  });

  it('validates every /v1/plan fixture against PlanResponse schema and generated types', () => {
    const planFixtures: Array<[string, PlanResponse]> = [
      ['plan_ok', planOkFixture as PlanResponse],
      ['plan_clarify', planClarifyFixture as PlanResponse],
      ['plan_error', planErrorFixture as PlanResponse],
      ['plan_no_route', planNoRouteFixture as PlanResponse],
      ['plan_unknown_codes', planUnknownCodesFixture as PlanResponse],
      ['plan_30_cards', plan30CardsFixture as PlanResponse],
    ];

    for (const [, fixture] of planFixtures) {
      validateWithSchema(planSchema, fixture, '#/definitions/PlanResponse');
    }

    expect(planOkFixture.recommendations).toHaveLength(3);
    expect(planOkFixture.next_bus_advice?.buses).toHaveLength(4);
    expect(planOkFixture.what_if).toHaveLength(4);
    expect(planOkFixture.audio_url).toBeNull();
  });

  it('validates booking and alerts fixtures against BookingContract schemas and generated types', () => {
    const bookOk: BookResponse = bookOkFixture as BookResponse;
    const bookingsList: BookingsListResponse = bookingsListFixture as BookingsListResponse;
    const bookingDetail: BookingDetail = bookingDetailFixture as BookingDetail;
    const alerts: AlertsResponse = alertsFixture as AlertsResponse;

    validateWithSchema(bookingSchema, bookOk, '#/definitions/BookResponse');
    validateWithSchema(bookingSchema, bookingsList, '#/definitions/BookingsListResponse');
    validateWithSchema(bookingSchema, bookingDetail, '#/definitions/BookingDetail');
    validateWithSchema(bookingSchema, alerts, '#/definitions/AlertsResponse');

    expect(alerts.alerts.some((a) => a.suggested_action === 'rebook')).toBe(true);
  });
});

