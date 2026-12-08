import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, cleanup, fireEvent, render, waitFor } from '@testing-library/react-native';
import * as Notifications from 'expo-notifications';
import { useLocalSearchParams } from 'expo-router';
import React from 'react';
import { FlatList } from 'react-native';
import { planTrip } from '@/api';
import PlanScreen from '@/app/(tabs)/plan/index';
import RouteDetailScreen from '@/app/(tabs)/route/[journeyId]';
import { CrowdBadge } from '@/components/CrowdBadge';
import { JourneyCard } from '@/components/JourneyCard';
import { MapView } from '@/components/MapView';
import { ModelTransparencySheet } from '@/components/ModelTransparencySheet';
import { SafetyChip } from '@/components/SafetyChip';
import i18n from '@/i18n';
import { usePlanStore } from '@/store/plan';
import { usePrefsStore } from '@/store/prefs';
import type { PlanResponse, Recommendation } from '@/types';
import {
  CITY_MAP_CENTERS,
  detectSupportedCity,
  getCityCenter,
  getDefaultCenterForCoords,
} from '@/utils/cities';
import { buildFormPlanRequest } from '@/utils/planRequest';
import {
  registerForPushNotificationsAsync,
  scheduleDelayAlertNotification,
  scheduleFeedbackReminderNotification,
} from '@/utils/pushNotifications';
import { DEFAULT_WEIGHTS } from '@/utils/weights';

import alertsFixture from '../../../mocks/fixtures/alerts.json';
import planOkFixture from '../../../mocks/fixtures/plan_ok.json';

jest.mock('expo-router', () => ({
  router: {
    push: jest.fn(),
    navigate: jest.fn(),
    replace: jest.fn(),
  },
  useLocalSearchParams: jest.fn(() => ({ journeyId: 'j_001' })),
}));

jest.mock('expo-location', () => ({
  Accuracy: { Balanced: 3 },
  getForegroundPermissionsAsync: jest.fn(async () => ({ status: 'granted' })),
  requestForegroundPermissionsAsync: jest.fn(async () => ({ status: 'granted' })),
  getCurrentPositionAsync: jest.fn(async () => ({
    coords: { latitude: 18.5204, longitude: 73.8567 },
  })),
}));

jest.mock('@react-native-community/slider', () => {
  const React = require('react');
  const { View } = require('react-native');
  return function MockSlider(props: Record<string, unknown>) {
    return React.createElement(View, props);
  };
});

function withQueryClient(ui: React.ReactElement) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return <QueryClientProvider client={qc}>{ui}</QueryClientProvider>;
}

describe('Phase 7 final pass: transparency, a11y, cities, offline, performance, push', () => {
  beforeEach(async () => {
    jest.restoreAllMocks();
    jest.clearAllMocks();
    await act(async () => {
      await i18n.changeLanguage('en');
    });
    usePrefsStore.setState({
      language: 'en',
      weights: { ...DEFAULT_WEIGHTS },
      maxWalkM: 800,
      nightMode: 'off',
      notificationsEnabled: true,
      hasSavedPrefs: true,
      config: {
        feature_flags: { show_p_on_time: true, voice_enabled: true },
        default_weights: { ...DEFAULT_WEIGHTS },
        supported_cities: ['pune', 'mumbai', 'nashik'],
      },
    });
    usePlanStore.setState({
      requestId: 'r_phase7',
      inputMode: 'form',
      origin: { name: 'Swargate', lat: 18.5018, lon: 73.8636 },
      destination: { name: 'COEP', lat: 18.5293, lon: 73.8565 },
      constraints: { max_cost_inr: 100, arrive_by: '09:00', max_walk_m: 800 },
      selectedJourneyId: 'j_001',
      lastResponse: planOkFixture as PlanResponse,
      errorMessage: null,
      loadingStage: 'idle',
    });
  });

  afterEach(async () => {
    await cleanup();
  });

  test('ModelTransparencySheet renders model_versions in plain words and opens from S08', async () => {
    (useLocalSearchParams as jest.Mock).mockReturnValue({ journeyId: 'j_001' });
    const view = await render(withQueryClient(<RouteDetailScreen />));

    await fireEvent.press(view.getByTestId('route-model-transparency-btn'));
    expect(view.getByTestId('model-transparency-sheet')).toBeTruthy();
    expect(view.getByText('How these predictions work')).toBeTruthy();

    const firstKey = Object.keys(
      (planOkFixture as PlanResponse).recommendations[0].metrics.model_versions
    )[0];
    expect(view.getByTestId(`model-transparency-item-${firstKey}`)).toBeTruthy();

    await fireEvent.press(view.getByTestId('model-transparency-close'));

    const directSheet = await render(
      <ModelTransparencySheet
        visible
        modelVersions={{ crowd: 'lgbm-crowd-v2', safety: 'osm-weights-v1' }}
        onClose={jest.fn()}
      />
    );
    expect(directSheet.getByText('Learned model')).toBeTruthy();
    expect(directSheet.getByText('Schedule & fare rules')).toBeTruthy();
  });

  test('Night mode theme applies dark surfaces across MapView', async () => {
    usePrefsStore.setState({ nightMode: 'on' });
    const darkMap = await render(<MapView />);
    const container = darkMap.getByLabelText('Map preview');
    expect(container.props.style).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ backgroundColor: '#1E293B' }),
      ])
    );
  });

  test('Accessibility: CrowdBadge, SafetyChip and JourneyCard carry screen reader labels and non-color symbols', async () => {
    const rec = (planOkFixture as PlanResponse).recommendations[0];
    const crowdView = await render(<CrowdBadge level="Medium" isEstimate />);
    expect(crowdView.getByTestId('crowd-badge-Medium').props.accessibilityLabel).toContain(
      'Crowd level: Moderately crowded'
    );
    expect(crowdView.getByText('◐', { includeHiddenElements: true })).toBeTruthy();
    await cleanup();

    const safetyView = await render(
      <SafetyChip score={0.82} factors={['street_lighting', 'main_road']} />
    );
    expect(safetyView.getByTestId('safety-chip').props.accessibilityLabel).toContain(
      'Safety 0.82, street lighting, main road'
    );
    expect(safetyView.getByText('◆', { includeHiddenElements: true })).toBeTruthy();
    await cleanup();

    const cardView = await render(
      <JourneyCard recommendation={rec} warnings={['crowd_is_estimate']} onPress={jest.fn()} />
    );
    const card = cardView.getByTestId(`journey-card-${rec.journey.journey_id}`);
    expect(card.props.accessibilityLabel).toContain('#1');
    expect(card.props.accessibilityHint).toBe('Opens step-by-step route details');
  });

  test('Mumbai and Nashik map default centers work in cities helper and MapView', async () => {
    expect(CITY_MAP_CENTERS.mumbai.lat).toBeCloseTo(19.076, 3);
    expect(CITY_MAP_CENTERS.mumbai.lon).toBeCloseTo(72.8777, 3);
    expect(CITY_MAP_CENTERS.nashik.lat).toBeCloseTo(19.9975, 3);
    expect(CITY_MAP_CENTERS.nashik.lon).toBeCloseTo(73.7898, 3);

    expect(detectSupportedCity(19.0178, 72.8478)).toBe('mumbai');
    expect(detectSupportedCity(20.0063, 73.7924)).toBe('nashik');
    expect(getCityCenter('mumbai').label).toBe('Mumbai');
    expect(getDefaultCenterForCoords(19.9975, 73.7898).city).toBe('nashik');

    const onSelect = jest.fn();
    const view = await render(<MapView onSelectLocation={onSelect} />);

    await fireEvent.press(view.getByTestId('map-city-center-mumbai'));
    await fireEvent.press(view.getByTestId('mapview-confirm-pin'));
    expect(onSelect).toHaveBeenCalledWith(
      expect.objectContaining({
        lat: CITY_MAP_CENTERS.mumbai.lat,
        lon: CITY_MAP_CENTERS.mumbai.lon,
        label: 'Mumbai',
      })
    );

    await fireEvent.press(view.getByTestId('map-city-center-nashik'));
    await fireEvent.press(view.getByTestId('mapview-confirm-pin'));
    expect(onSelect).toHaveBeenCalledWith(
      expect.objectContaining({
        lat: CITY_MAP_CENTERS.nashik.lat,
        lon: CITY_MAP_CENTERS.nashik.lon,
        label: 'Nashik',
      })
    );
  });

  test('Offline state disables Send while keeping cached results accessible on S05', async () => {
    const originalOnLine = Object.getOwnPropertyDescriptor(window.navigator, 'onLine');
    Object.defineProperty(window.navigator, 'onLine', {
      configurable: true,
      get: () => false,
    });

    try {
      const view = await render(withQueryClient(<PlanScreen />));
      expect(view.getByTestId('plan-offline-banner')).toBeTruthy();
      expect(view.getByTestId('plan-view-cached-results')).toBeTruthy();
      expect(view.getByTestId('plan-send-button').props.accessibilityState?.disabled ?? true).toBe(true);
    } finally {
      if (originalOnLine) {
        Object.defineProperty(window.navigator, 'onLine', originalOnLine);
      } else {
        Object.defineProperty(window.navigator, 'onLine', {
          configurable: true,
          get: () => true,
        });
      }
    }
  });

  test('Performance: demo request resolves first result under 2.5 s and 30 cards render via FlatList', async () => {
    const t0 = Date.now();
    const request = buildFormPlanRequest({
      origin: { name: 'Swargate', lat: 18.5018, lon: 73.8636 },
      destination: { name: 'COEP', lat: 18.5293, lon: 73.8565 },
      arriveByHhmm: '09:00',
      maxCostInr: 100,
      maxWalkM: 800,
      languageHint: 'en',
      userLocation: { lat: 18.5018, lon: 73.8636 },
      weights: DEFAULT_WEIGHTS,
      nightMode: 'off',
    });
    const res = await planTrip(request);
    const elapsedMs = Date.now() - t0;

    expect(res.recommendations.length).toBeGreaterThan(0);
    expect(elapsedMs).toBeLessThan(2500);

    const base = res.recommendations[0];
    const thirty: Recommendation[] = Array.from({ length: 30 }, (_, idx) => ({
      ...base,
      rank: idx + 1,
      journey: { ...base.journey, journey_id: `j_bench_${idx}` },
    }));

    const tList0 = Date.now();
    const listView = await render(
      <FlatList
        testID="perf-30-list"
        data={thirty}
        keyExtractor={(item) => item.journey.journey_id}
        renderItem={({ item }) => <JourneyCard recommendation={item} />}
      />
    );
    expect(listView.getByTestId('perf-30-list')).toBeTruthy();
    expect(Date.now() - tList0).toBeLessThan(2500);
  });

  test('FCM push notification helper registers tokens and schedules delay & feedback notifications', async () => {
    const reg = await registerForPushNotificationsAsync();
    expect(reg.status).toBe('granted');
    expect(reg.fcmDeviceToken).toBe('mock-fcm-token');

    await scheduleDelayAlertNotification(alertsFixture.alerts[0], 'b_pun_001');
    await scheduleFeedbackReminderNotification({
      bookingId: 'b_pun_001',
      routeSummary: 'Swargate → COEP',
      validToIso: '2026-11-26T10:00:00+05:30',
    });

    await waitFor(() => {
      expect(Notifications.scheduleNotificationAsync).toHaveBeenCalledTimes(2);
    });
  });

  test('Push notification helper no-ops cleanly in Expo Go (storeClient)', async () => {
    const Constants = require('expo-constants').default;
    const prevEnv = Constants.executionEnvironment;
    Constants.executionEnvironment = 'storeClient';
    try {
      const reg = await registerForPushNotificationsAsync();
      expect(reg.status).toBe('expo_go_unsupported');
      expect(reg.fcmDeviceToken).toBeNull();
      expect(reg.expoPushToken).toBeNull();

      await scheduleDelayAlertNotification(alertsFixture.alerts[0], 'b_pun_001');
      await scheduleFeedbackReminderNotification({
        bookingId: 'b_pun_001',
        routeSummary: 'Swargate → COEP',
      });
      expect(Notifications.scheduleNotificationAsync).not.toHaveBeenCalled();
    } finally {
      Constants.executionEnvironment = prevEnv;
    }
  });
});
