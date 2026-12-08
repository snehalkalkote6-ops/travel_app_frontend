import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, cleanup, fireEvent, render, waitFor } from '@testing-library/react-native';
import Ajv from 'ajv';
import { router, useLocalSearchParams } from 'expo-router';
import React from 'react';
import * as authApi from '@/api/auth';
import * as bookingApi from '@/api/booking';
import * as planApi from '@/api/plan';
import BookingReviewScreen from '@/app/(tabs)/booking/[journeyId]';
import ProfileScreen from '@/app/(tabs)/profile';
import TicketScreen from '@/app/(tabs)/ticket/[bookingId]';
import ActiveTripScreen, { ALERTS_POLL_INTERVAL_MS } from '@/app/(tabs)/trip/[bookingId]';
import TripsScreen from '@/app/(tabs)/trips/index';
import { LegTimeline } from '@/components/LegTimeline';
import { QrTicket } from '@/components/QrTicket';
import i18n from '@/i18n';
import { usePlanStore } from '@/store/plan';
import { usePrefsStore } from '@/store/prefs';
import { useSessionStore } from '@/store/session';
import type { PlanResponse } from '@/types';
import { clearTicketCache, getCachedBooking, saveBookingTicket } from '@/utils/ticketCache';
import { DEFAULT_WEIGHTS } from '@/utils/weights';

import bookingSchema from '../../../contracts/agents/booking.json';
import alertsFixture from '../../../mocks/fixtures/alerts.json';
import bookOkFixture from '../../../mocks/fixtures/book_ok.json';
import bookingDetailFixture from '../../../mocks/fixtures/booking_detail.json';
import bookingsListFixture from '../../../mocks/fixtures/bookings_list.json';
import planOkFixture from '../../../mocks/fixtures/plan_ok.json';

const ajv = new Ajv({ allErrors: true, strict: false });

jest.mock('expo-router', () => ({
  router: {
    push: jest.fn(),
    navigate: jest.fn(),
    replace: jest.fn(),
  },
  useLocalSearchParams: jest.fn(() => ({})),
  useFocusEffect: (cb: () => (() => void) | void) => {
    const React = require('react');
    React.useEffect(() => cb(), []);
  },
}));

jest.mock('expo-location', () => ({
  Accuracy: { Balanced: 3 },
  getForegroundPermissionsAsync: jest.fn(async () => ({ status: 'granted' })),
  requestForegroundPermissionsAsync: jest.fn(async () => ({ status: 'granted' })),
  getCurrentPositionAsync: jest.fn(async () => ({
    coords: { latitude: 18.5018, longitude: 73.8636 },
  })),
}));

jest.mock('expo-audio', () => ({
  AudioModule: { AudioRecorder: jest.fn() },
  getRecordingPermissionsAsync: jest.fn(async () => ({ status: 'granted' })),
  requestRecordingPermissionsAsync: jest.fn(async () => ({ status: 'granted' })),
}));

jest.mock('@react-native-community/slider', () => {
  const React = require('react');
  const { View } = require('react-native');
  return function MockSlider(props: Record<string, unknown>) {
    return React.createElement(View, props);
  };
});

jest.mock('react-native-qrcode-svg', () => {
  const React = require('react');
  const { Text } = require('react-native');
  return function MockQrCode({ value }: { value: string }) {
    return React.createElement(Text, { testID: 'mock-qr-code' }, value);
  };
});

function withQueryClient(ui: React.ReactElement) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return <QueryClientProvider client={qc}>{ui}</QueryClientProvider>;
}

describe('Phase 6: S11, S12, S13, S15, S16 & en/hi/mr completeness', () => {
  beforeEach(async () => {
    jest.restoreAllMocks();
    jest.clearAllMocks();
    await clearTicketCache();
    await act(async () => {
      await i18n.changeLanguage('en');
    });
    usePrefsStore.setState({
      language: 'en',
      weights: { ...DEFAULT_WEIGHTS },
      maxWalkM: 800,
      nightMode: 'auto',
      voiceReplies: true,
      units: 'auto_km_m',
      notificationsEnabled: true,
      hasSavedPrefs: true,
      config: {
        feature_flags: { show_p_on_time: true, voice_enabled: true },
        default_weights: { ...DEFAULT_WEIGHTS },
        supported_cities: ['pune', 'mumbai', 'nashik'],
      },
    });
    usePlanStore.setState({
      requestId: 'r_abc123',
      inputMode: 'form',
      origin: { name: 'Swargate', lat: 18.5018, lon: 73.8636 },
      destination: { name: 'COEP', lat: 18.5293, lon: 73.8565 },
      constraints: { max_cost_inr: 100, arrive_by: '09:00', max_walk_m: 800 },
      selectedJourneyId: 'j_001',
      lastResponse: planOkFixture as PlanResponse,
      errorMessage: null,
    });
    useSessionStore.setState({
      accessToken: 'tok_demo',
      refreshToken: 'ref_demo',
      hasCompletedOnboarding: true,
      authFailed: false,
      isHydrated: true,
    });
  });

  afterEach(async () => {
    jest.useRealTimers();
    await cleanup();
  });

  test('S12: QrTicket renders permanent non-hideable Demo ticket watermark and opens offline from cache', async () => {
    const view = await render(
      <QrTicket
        bookingId="b_pun_001"
        ticket={bookOkFixture.ticket}
        totalCostInr={45}
        language="en"
        routeSummary="Swargate → COEP"
        passengers={2}
      />
    );

    expect(view.getByTestId('demo-ticket-watermark')).toBeTruthy();
    expect(view.getByText('Demo ticket')).toBeTruthy();
    expect(view.getByTestId('ticket-booking-id').props.children).toBe('b_pun_001');
    expect(view.getByTestId('mock-qr-code').props.children).toBe(bookOkFixture.ticket.qr_payload);

    await saveBookingTicket(
      { ...bookOkFixture, is_demo: true },
      { routeSummary: 'Swargate → COEP', departTime: '2026-11-26T08:05:00+05:30', passengers: 2 }
    );
    const cached = await getCachedBooking('b_pun_001');
    expect(cached?.passengers).toBe(2);

    (useLocalSearchParams as jest.Mock).mockReturnValue({ bookingId: 'b_pun_001' });
    jest.spyOn(bookingApi, 'getBooking').mockRejectedValueOnce(new Error('Network offline'));

    const offlineTicketView = await render(withQueryClient(<TicketScreen />));
    await waitFor(() => {
      expect(offlineTicketView.getByTestId('ticket-offline-banner')).toBeTruthy();
      expect(offlineTicketView.getByTestId('demo-ticket-watermark')).toBeTruthy();
      expect(offlineTicketView.getByText('Swargate → COEP')).toBeTruthy();
    });
  });

  test('S11: Booking review shows permanent red demo payment label, steps passengers 1..4, and posts schema-valid demo booking', async () => {
    (useLocalSearchParams as jest.Mock).mockReturnValue({ journeyId: 'j_001' });
    const bookSpy = jest
      .spyOn(bookingApi, 'createDemoBooking')
      .mockResolvedValueOnce({ ...bookOkFixture, is_demo: true });

    const view = await render(withQueryClient(<BookingReviewScreen />));

    expect(view.getByTestId('demo-payment-warning')).toBeTruthy();
    expect(view.getByText('Demo only: no real payment')).toBeTruthy();
    expect(view.getByTestId('passenger-count').props.children).toBe(1);

    await fireEvent.press(view.getByTestId('passenger-plus'));
    await fireEvent.press(view.getByTestId('passenger-plus'));
    expect(view.getByTestId('passenger-count').props.children).toBe(3);

    await fireEvent.press(view.getByTestId('confirm-demo-booking'));

    await waitFor(() => {
      expect(bookSpy).toHaveBeenCalledTimes(1);
    });

    const sentPayload = bookSpy.mock.calls[0][0];
    expect(sentPayload).toEqual({
      journey_id: 'j_001',
      request_id: planOkFixture.request_id,
      passengers: 3,
      payment_mode: 'demo',
    });

    const validate = ajv.compile({
      ...bookingSchema.definitions.BookRequest,
      definitions: bookingSchema.definitions,
    });
    expect(validate(sentPayload)).toBe(true);
    expect(router.replace).toHaveBeenCalledWith('/ticket/b_pun_001');
  });

  test('S13: Highlights current leg by time, polls alerts every 30 s, and re-plans from current location on rebook', async () => {
    const timeline = await render(
      <LegTimeline
        legs={bookingDetailFixture.legs}
        highlightCurrentByTime
        nowDate={new Date('2026-11-26T08:20:00+05:30')}
      />
    );
    expect(timeline.getByTestId('current-leg-1')).toBeTruthy();
    expect(timeline.getByText('Current leg')).toBeTruthy();

    jest.useFakeTimers();
    (useLocalSearchParams as jest.Mock).mockReturnValue({ bookingId: 'b_pun_001' });
    jest.spyOn(bookingApi, 'getBooking').mockResolvedValue({
      ...bookingDetailFixture,
      is_demo: true,
    });
    const alertsSpy = jest
      .spyOn(bookingApi, 'getBookingAlerts')
      .mockResolvedValue(alertsFixture);
    const planSpy = jest
      .spyOn(planApi, 'planTrip')
      .mockResolvedValueOnce(planOkFixture as PlanResponse);

    const view = await render(withQueryClient(<ActiveTripScreen />));

    await waitFor(() => {
      expect(view.getByTestId('alert-card-al_001')).toBeTruthy();
      expect(view.getByTestId('rebook-button-al_001')).toBeTruthy();
    });
    expect(alertsSpy).toHaveBeenCalledTimes(1);

    await act(async () => {
      jest.advanceTimersByTime(ALERTS_POLL_INTERVAL_MS + 100);
    });

    await waitFor(() => {
      expect(alertsSpy.mock.calls.length).toBeGreaterThanOrEqual(2);
    });

    await fireEvent.press(view.getByTestId('rebook-button-al_001'));

    await waitFor(() => {
      expect(planSpy).toHaveBeenCalledTimes(1);
      expect(router.push).toHaveBeenCalledWith('/results');
    });
  });

  test('S15: Trip history groups Upcoming vs Past, shows Rate this ride where feedback missing, and routes on tap', async () => {
    jest.spyOn(bookingApi, 'listBookings').mockResolvedValueOnce({
      bookings: bookingsListFixture.bookings.map((b) => ({ ...b, is_demo: true as const })),
    });

    const view = await render(withQueryClient(<TripsScreen />));

    await waitFor(() => {
      expect(view.getAllByText('Upcoming').length).toBeGreaterThanOrEqual(2);
      expect(view.getByText('Past')).toBeTruthy();
      expect(view.getByTestId('trip-card-b_pun_001')).toBeTruthy();
      expect(view.getByTestId('trip-card-b_pun_003')).toBeTruthy();
      expect(view.getByTestId('trip-card-b_nsk_002')).toBeTruthy();
    });

    expect(view.getByTestId('rate-ride-b_pun_001')).toBeTruthy();
    expect(view.getByTestId('rate-ride-b_pun_003')).toBeTruthy();
    expect(view.queryByTestId('rate-ride-b_nsk_002')).toBeNull();

    await fireEvent.press(view.getByTestId('rate-ride-b_pun_003'));
    expect(router.push).toHaveBeenCalledWith('/feedback/b_pun_003');

    await fireEvent.press(view.getByTestId('trip-card-b_pun_001'));
    expect(router.push).toHaveBeenCalledWith('/ticket/b_pun_001');
  });

  test('S16 & Marathi i18n: Language switch renders natural Marathi, About notes estimates/demo, and Delete my data clears state', async () => {
    jest.spyOn(authApi, 'updatePreferences').mockImplementation(async (p) => p);

    const view = await render(withQueryClient(<ProfileScreen />));
    expect(view.getByTestId('profile-about-card')).toBeTruthy();
    expect(view.getByText(/demo-only with no real payment/i)).toBeTruthy();

    await act(async () => {
      await fireEvent.press(view.getByTestId('profile-lang-mr'));
    });

    await waitFor(() => {
      expect(view.getByText('प्रोफाइल आणि सेटिंग्ज')).toBeTruthy();
      expect(view.getByText(/फक्त डेमो आहेत/)).toBeTruthy();
    });

    await fireEvent.press(view.getByTestId('profile-delete-data-button'));
    await waitFor(() => {
      expect(view.getByTestId('confirm-delete-data-button')).toBeTruthy();
    });
    await act(async () => {
      await fireEvent.press(view.getByTestId('confirm-delete-data-button'));
    });

    await waitFor(() => {
      expect(useSessionStore.getState().accessToken).toBeNull();
      expect(router.replace).toHaveBeenCalledWith('/onboarding');
    });

    await act(async () => {
      await i18n.changeLanguage('mr');
    });
    const marathiTicket = await render(
      <QrTicket
        bookingId="b_pun_001"
        ticket={bookOkFixture.ticket}
        totalCostInr={45}
        language="mr"
        routeSummary="स्वारगेट (Swargate) → COEP (Bus 125 + Auto)"
      />
    );
    expect(marathiTicket.getByText('डेमो तिकीट')).toBeTruthy();
  });
});
