import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, waitFor } from '@testing-library/react-native';
import Ajv from 'ajv';
import React from 'react';
import * as bookingApi from '@/api/booking';
import * as clientApi from '@/api/client';
import * as feedbackApi from '@/api/feedback';
import FeedbackScreen from '@/app/(tabs)/feedback/[bookingId]';
import { buildFeedbackPayload } from '@/utils/feedbackPayload';
import feedbackSchema from '../../../contracts/agents/feedback.json';

jest.mock('expo-router', () => ({
  router: { replace: jest.fn() },
  useLocalSearchParams: jest.fn(() => ({ bookingId: 'b_multi_001' })),
}));

const ajv = new Ajv({ allErrors: true, strict: false });

describe('buildFeedbackPayload & multi-leg POST /v1/feedback', () => {
  afterEach(() => {
    jest.restoreAllMocks();
  });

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

  it('submitFeedbackForLegs sends one exact POST /v1/feedback request per leg', async () => {
    const apiSpy = jest.spyOn(clientApi, 'apiRequest').mockResolvedValue({
      status: 'ok',
      feedback_id: 'fb_001',
      message: 'Thanks',
    });

    const leg1 = buildFeedbackPayload({
      routeId: 'PUN:route_125',
      stopId: 'PUN:stop_swargate_01',
      time: '2026-11-26T08:15:00+05:30',
      crowd: 'Seats',
      couldBoard: true,
    });
    const leg2 = buildFeedbackPayload({
      routeId: 'PUN:route_201',
      stopId: 'PUN:stop_coep_01',
      time: '2026-11-26T08:35:00+05:30',
      crowd: 'Packed',
      couldBoard: false,
      bookingId: 'b_multi_001',
      stars: 3,
    });

    await feedbackApi.submitFeedbackForLegs([leg1, leg2]);

    expect(apiSpy).toHaveBeenCalledTimes(2);
    expect(apiSpy).toHaveBeenNthCalledWith(1, '/v1/feedback', {
      method: 'POST',
      body: leg1,
    });
    expect(apiSpy).toHaveBeenNthCalledWith(2, '/v1/feedback', {
      method: 'POST',
      body: leg2,
    });
  });

  it('S14 sends one POST /v1/feedback request per bus leg on a multi-leg trip', async () => {
    jest.spyOn(bookingApi, 'getBooking').mockResolvedValueOnce({
      booking_id: 'b_multi_001',
      status: 'completed',
      is_demo: true,
      route_summary: 'Bus 125 + Bus 201',
      depart_time: '2026-11-26T08:15:00+05:30',
      total_cost_inr: 30,
      has_feedback: false,
      ticket: {
        qr_payload: 'DEMO:b_multi_001',
        valid_from: '2026-11-26T08:00:00+05:30',
        valid_to: '2026-11-26T10:00:00+05:30',
      },
      legs: [
        {
          mode: 'bus',
          route_id: 'PUN:route_125',
          route_short_name: '125',
          stop_id: 'PUN:stop_swargate_01',
          stop_name: 'Swargate',
          depart_time: '2026-11-26T08:15:00+05:30',
          arrive_time: '2026-11-26T08:30:00+05:30',
        },
        {
          mode: 'bus',
          route_id: 'PUN:route_201',
          route_short_name: '201',
          stop_id: 'PUN:stop_shivajinagar_01',
          stop_name: 'Shivajinagar',
          depart_time: '2026-11-26T08:35:00+05:30',
          arrive_time: '2026-11-26T08:50:00+05:30',
        },
      ],
    });

    const submitSpy = jest.spyOn(feedbackApi, 'submitFeedback').mockResolvedValue({
      status: 'ok',
      feedback_id: 'fb_multi',
      message: 'Thanks',
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
    const view = await render(
      React.createElement(QueryClientProvider, { client: qc }, React.createElement(FeedbackScreen))
    );

    await waitFor(() => {
      expect(view.getByTestId('feedback-crowd-0-Seats')).toBeTruthy();
      expect(view.getByTestId('feedback-crowd-1-Standing')).toBeTruthy();
    });

    await fireEvent.press(view.getByTestId('feedback-crowd-0-Seats'));
    await fireEvent.press(view.getByTestId('feedback-board-yes-0'));

    await waitFor(() => {
      expect(submitSpy).toHaveBeenCalledTimes(1);
      expect(view.getByTestId('feedback-leg-submitted-0')).toBeTruthy();
    });
    expect(submitSpy.mock.calls[0][0]).toEqual({
      feedback: {
        route_id: 'PUN:route_125',
        stop_id: 'PUN:stop_swargate_01',
        time: '2026-11-26T08:15:00+05:30',
        crowd: 'Seats',
        could_board: true,
      },
    });

    await fireEvent.press(view.getByTestId('feedback-crowd-1-Standing'));
    await fireEvent.press(view.getByTestId('feedback-board-no-1'));

    await waitFor(() => {
      expect(submitSpy).toHaveBeenCalledTimes(2);
      expect(view.getByTestId('feedback-thank-you')).toBeTruthy();
    });
    expect(submitSpy.mock.calls[1][0]).toEqual({
      feedback: {
        route_id: 'PUN:route_201',
        stop_id: 'PUN:stop_shivajinagar_01',
        time: '2026-11-26T08:35:00+05:30',
        crowd: 'Standing',
        could_board: false,
      },
    });
  });
});

