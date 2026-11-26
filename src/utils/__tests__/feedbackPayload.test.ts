import Ajv from 'ajv';
import feedbackSchema from '../../../contracts/agents/feedback.json';
import { buildFeedbackPayload } from '@/utils/feedbackPayload';

const ajv = new Ajv({ allErrors: true, strict: false });

describe('buildFeedbackPayload', () => {
  it('builds a two-tap feedback payload without name or phone and validates against schema', () => {
    const payload = buildFeedbackPayload({
      routeId: 'PUN:route_125',
      stopId: 'PUN:stop_swargate_01',
      crowd: 'Seats',
      couldBoard: true,
    });

    expect(payload.feedback.route_id).toBe('PUN:route_125');
    expect(payload.feedback.stop_id).toBe('PUN:stop_swargate_01');
    expect(payload.feedback.crowd).toBe('Seats');
    expect(payload.feedback.could_board).toBe(true);
    expect(payload.feedback.time).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+05:30$/);
    expect(payload.rating).toBeUndefined();
    expect(JSON.stringify(payload)).not.toMatch(/name|phone/i);

    const validate = ajv.compile({
      $schema: feedbackSchema.$schema,
      definitions: feedbackSchema.definitions,
      $ref: '#/definitions/FeedbackRequest',
    });
    expect(validate(payload)).toBe(true);
  });

  it('includes optional rating when stars 1 to 5 and bookingId are provided', () => {
    const payload = buildFeedbackPayload({
      routeId: 'PUN:route_125',
      stopId: 'PUN:stop_swargate_01',
      time: '2026-11-26T08:15:00+05:30',
      crowd: 'Packed',
      couldBoard: false,
      bookingId: 'b_pun_003',
      stars: 4,
    });

    expect(payload.rating).toEqual({
      booking_id: 'b_pun_003',
      stars: 4,
    });

    const validate = ajv.compile({
      $schema: feedbackSchema.$schema,
      definitions: feedbackSchema.definitions,
      $ref: '#/definitions/FeedbackRequest',
    });
    expect(validate(payload)).toBe(true);
  });
});

