import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, cleanup, fireEvent, render, waitFor } from '@testing-library/react-native';
import { router, useLocalSearchParams } from 'expo-router';
import React from 'react';
import { adaptBookingDetailResponse } from '@/api/adapter';
import * as bookingApi from '@/api/booking';
import BookingReviewScreen from '@/app/(tabs)/booking/[journeyId]';
import TicketScreen from '@/app/(tabs)/ticket/[bookingId]';
import i18n from '@/i18n';
import { usePlanStore } from '@/store/plan';
import { usePrefsStore } from '@/store/prefs';
import type { PlanResponse } from '@/types';
import { clearTicketCache } from '@/utils/ticketCache';
import { DEFAULT_WEIGHTS } from '@/utils/weights';

import bookOkFixture from '../../../mocks/fixtures/book_ok.json';
import planOkFixture from '../../../mocks/fixtures/plan_ok.json';

jest.mock('expo-router', () => ({
  router: {
    push: jest.fn(),
    navigate: jest.fn(),
    replace: jest.fn(),
  },
  useLocalSearchParams: jest.fn(() => ({ journeyId: 'j_001', bookingId: 'b_pun_001' })),
}));

jest.mock('react-native-qrcode-svg', () => {
  const React = require('react');
  const { Text } = require('react-native');
  return function MockQRCode(props: { value: string }) {
    return React.createElement(Text, { testID: 'mock-qr-code' }, props.value);
  };
});

function withQueryClient(ui: React.ReactElement) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return <QueryClientProvider client={qc}>{ui}</QueryClientProvider>;
}

function makeThirtyRupeePlan(): PlanResponse {
  const base = planOkFixture as PlanResponse;
  return {
    ...base,
    recommendations: base.recommendations.map((rec, idx) =>
      idx === 0
        ? {
            ...rec,
            metrics: {
              ...rec.metrics,
              total_cost_inr: 30,
            },
          }
        : rec
    ),
  };
}

describe('Booking passengers, fare breakdown, and Ticket passenger display', () => {
  beforeEach(async () => {
    await clearTicketCache();
    await act(async () => {
      await i18n.changeLanguage('en');
    });
    usePrefsStore.setState({
      language: 'en',
      weights: { ...DEFAULT_WEIGHTS },
      maxWalkM: 800,
      nightMode: 'off',
      notificationsEnabled: false,
    });
    usePlanStore.setState({
      requestId: 'r_pax_test',
      inputMode: 'form',
      origin: { name: 'Swargate', lat: 18.5018, lon: 73.8636 },
      destination: { name: 'COEP', lat: 18.5293, lon: 73.8565 },
      constraints: {},
      selectedJourneyId: 'j_001',
      lastResponse: makeThirtyRupeePlan(),
      errorMessage: null,
    });
    (router.replace as jest.Mock).mockClear();
  });

  afterEach(async () => {
    await cleanup();
    jest.restoreAllMocks();
  });

  it('adaptBookingDetailResponse omits passengers when missing on backend GET /v1/bookings/{id}', () => {
    const adapted = adaptBookingDetailResponse({
      booking_id: 'b_99',
      status: 'confirmed',
      total_cost_inr: 90,
      ticket: { qr_payload: 'DEMO|b_99', valid_from: 't1', valid_to: 't2' },
    });
    expect(adapted.passengers).toBeUndefined();
  });

  it('allows stepping 1..6 passengers, collects Name/Age/Gender, shows Rs 30 x 3 passengers = Rs 90, and preserves count + list on Ticket even when server omits passengers', async () => {
    (useLocalSearchParams as jest.Mock).mockReturnValue({
      journeyId: 'j_001',
      bookingId: 'b_pun_001',
    });

    const bookSpy = jest.spyOn(bookingApi, 'createDemoBooking').mockResolvedValueOnce({
      ...bookOkFixture,
      is_demo: true,
      total_cost_inr: 90,
    });

    const bookingView = await render(withQueryClient(<BookingReviewScreen />));

    expect(bookingView.getByTestId('booking-fare-breakdown').props.children).toBe(
      'Rs 30 x 1 passenger = Rs 30'
    );

    // Step up to 6 and verify cap at 6
    for (let i = 0; i < 6; i += 1) {
      await fireEvent.press(bookingView.getByTestId('passenger-plus'));
    }
    expect(bookingView.getByTestId('passenger-count').props.children).toBe(6);
    expect(bookingView.getByTestId('booking-passenger-form-6')).toBeTruthy();

    // Step back down to 3
    for (let i = 0; i < 3; i += 1) {
      await fireEvent.press(bookingView.getByTestId('passenger-minus'));
    }
    expect(bookingView.getByTestId('passenger-count').props.children).toBe(3);
    expect(bookingView.getByTestId('booking-fare-breakdown').props.children).toBe(
      'Rs 30 x 3 passengers = Rs 90'
    );

    // Fill invalid age first -> blocks confirm with error
    await fireEvent.changeText(bookingView.getByTestId('booking-passenger-age-1'), '150');
    await waitFor(() => {
      expect(bookingView.getByTestId('booking-passenger-age-error-1')).toBeTruthy();
    });
    await fireEvent.press(bookingView.getByTestId('confirm-demo-booking'));
    expect(bookSpy).not.toHaveBeenCalled();

    // Enter valid details for all 3 passengers
    await fireEvent.changeText(bookingView.getByTestId('booking-passenger-name-1'), 'Asha');
    await fireEvent.changeText(bookingView.getByTestId('booking-passenger-age-1'), '28');
    await fireEvent.press(bookingView.getByTestId('booking-passenger-gender-1-female'));

    // Passenger 2 leaves Name blank (optional)
    await fireEvent.changeText(bookingView.getByTestId('booking-passenger-age-2'), '31');
    await fireEvent.press(bookingView.getByTestId('booking-passenger-gender-2-male'));

    await fireEvent.changeText(bookingView.getByTestId('booking-passenger-name-3'), 'Sam');
    await fireEvent.changeText(bookingView.getByTestId('booking-passenger-age-3'), '24');
    await fireEvent.press(bookingView.getByTestId('booking-passenger-gender-3-other'));

    await fireEvent.press(bookingView.getByTestId('confirm-demo-booking'));

    await waitFor(() => {
      expect(bookSpy).toHaveBeenCalledTimes(1);
    });
    expect(bookSpy.mock.calls[0][0]).toEqual({
      journey_id: 'j_001',
      request_id: planOkFixture.request_id,
      passengers: 3,
      payment_mode: 'demo',
    });

    await cleanup();

    // Mock GET /v1/bookings/{id} returning response where server omits passengers
    jest.spyOn(bookingApi, 'getBooking').mockResolvedValueOnce({
      booking_id: 'b_pun_001',
      status: 'confirmed',
      is_demo: true,
      route_summary: 'Swargate → COEP',
      depart_time: '2026-11-26T08:05:00+05:30',
      total_cost_inr: 90,
      has_feedback: false,
      ticket: bookOkFixture.ticket,
    });

    const ticketView = await render(withQueryClient(<TicketScreen />));

    await waitFor(() => {
      expect(ticketView.getByTestId('ticket-passenger-count')).toBeTruthy();
    });
    expect(ticketView.getByTestId('ticket-passenger-count').props.children).toBe(3);
    expect(ticketView.getByTestId('ticket-fare-breakdown').props.children).toBe(
      'Rs 30 x 3 passengers = Rs 90'
    );
    expect(ticketView.getByTestId('ticket-passenger-list')).toBeTruthy();
    expect(ticketView.getByText('1. Asha')).toBeTruthy();
    expect(ticketView.getByText('Female · 28 yrs')).toBeTruthy();
    expect(ticketView.getByText('2. Passenger 2')).toBeTruthy();
    expect(ticketView.getByText('Male · 31 yrs')).toBeTruthy();
    expect(ticketView.getByText('3. Sam')).toBeTruthy();
    expect(ticketView.getByText('Other · 24 yrs')).toBeTruthy();
  });
});
