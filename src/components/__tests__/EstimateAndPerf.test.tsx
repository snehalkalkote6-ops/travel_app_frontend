import { act, cleanup, fireEvent, render } from '@testing-library/react-native';
import { useLocalSearchParams } from 'expo-router';
import React from 'react';
import ResultsScreen from '@/app/(tabs)/results';
import RouteDetailScreen from '@/app/(tabs)/route/[journeyId]';
import { JourneyCard } from '@/components/JourneyCard';
import { NextBusPanel } from '@/components/NextBusSheet';
import { WhatIfPanel } from '@/components/WhatIfSheet';
import i18n from '@/i18n';
import { usePlanStore } from '@/store/plan';
import { usePrefsStore } from '@/store/prefs';
import type { PlanResponse } from '@/types';
import { DEFAULT_WEIGHTS } from '@/utils/weights';

import plan30CardsFixture from '../../../mocks/fixtures/plan_30_cards.json';
import planOkFixture from '../../../mocks/fixtures/plan_ok.json';

jest.mock('expo-router', () => ({
  router: {
    push: jest.fn(),
    navigate: jest.fn(),
    replace: jest.fn(),
  },
  useLocalSearchParams: jest.fn(() => ({ journeyId: 'j_001' })),
}));

jest.mock('@react-native-community/slider', () => {
  const React = require('react');
  const { View } = require('react-native');
  return function MockSlider(props: Record<string, unknown>) {
    return React.createElement(View, props);
  };
});

describe('Task 3 & 4: Complete Estimate tags (S07-S10) and 30-card Results performance', () => {
  beforeEach(async () => {
    await act(async () => {
      await i18n.changeLanguage('en');
    });
    usePrefsStore.setState({
      language: 'en',
      weights: { ...DEFAULT_WEIGHTS },
      maxWalkM: 800,
      nightMode: 'off',
      config: {
        feature_flags: { show_p_on_time: true, voice_enabled: true },
        default_weights: { ...DEFAULT_WEIGHTS },
        supported_cities: ['pune', 'mumbai', 'nashik'],
      },
    });
  });

  afterEach(async () => {
    await cleanup();
  });

  test('S07 JourneyCard shows Estimate tags on crowd, seat, safety, fare, on-time, and auto/cab when traffic_unavailable', async () => {
    const baseRec = (planOkFixture as PlanResponse).recommendations[0];
    const recWithAutoAndCab = {
      ...baseRec,
      journey: {
        ...baseRec.journey,
        legs: [
          ...baseRec.journey.legs,
          {
            mode: 'cab' as const,
            duration_min: 14,
            depart_time: '2026-11-26T08:45:00+05:30',
            arrive_time: '2026-11-26T08:59:00+05:30',
            cost_inr: 65,
          },
        ],
      },
      metrics: {
        ...baseRec.metrics,
        cost_is_estimate: true,
      },
    };

    const view = await render(
      <JourneyCard
        recommendation={recWithAutoAndCab}
        warnings={['crowd_is_estimate', 'delay_is_estimate', 'fare_is_estimate', 'traffic_unavailable']}
        showPOnTime
      />
    );

    expect(view.getByTestId('crowd-estimate-tag')).toBeTruthy();
    expect(view.getByTestId('seat-estimate-tag')).toBeTruthy();
    expect(view.getByTestId('safety-estimate-tag')).toBeTruthy();
    expect(view.getByTestId('fare-estimate-tag')).toBeTruthy();
    expect(view.getByTestId('ontime-estimate-tag')).toBeTruthy();
    expect(view.getByTestId('time-estimate-tag')).toBeTruthy();
    expect(view.getByTestId('mode-traffic-estimate-2')).toBeTruthy();
    expect(view.getByTestId('mode-traffic-estimate-3')).toBeTruthy();
  });

  test('S08 RouteDetail shows Estimate tags on metrics, auto/cab legs under traffic_unavailable, and last-mile auto fare', async () => {
    const base = planOkFixture as PlanResponse;
    const recWithAutoLastMile = {
      ...base.recommendations[0],
      journey: {
        ...base.recommendations[0].journey,
        last_mile: {
          mode: 'auto' as const,
          distance_m: 1200,
          wait_min: 4,
          auto_availability_prob: 0.72,
          cost_inr: 25,
          is_estimate: false,
        },
      },
    };
    usePlanStore.setState({
      lastResponse: {
        ...base,
        recommendations: [recWithAutoLastMile],
        warnings: ['crowd_is_estimate', 'delay_is_estimate', 'fare_is_estimate', 'traffic_unavailable'],
      },
    });
    (useLocalSearchParams as jest.Mock).mockReturnValue({ journeyId: 'j_001' });

    const view = await render(<RouteDetailScreen />);
    expect(view.getByTestId('route-delay-estimate-tag')).toBeTruthy();
    expect(view.getByTestId('route-fare-estimate-tag')).toBeTruthy();
    expect(view.getAllByTestId('crowd-estimate-tag').length).toBeGreaterThanOrEqual(2);
    expect(view.getByTestId('route-seat-estimate-tag')).toBeTruthy();
    expect(view.getByTestId('safety-estimate-tag')).toBeTruthy();
    expect(view.getByTestId('route-ontime-estimate-tag')).toBeTruthy();
    expect(view.getByTestId('lastmile-estimate-tag-1')).toBeTruthy();
    expect(view.getByTestId('leg-traffic-estimate-2')).toBeTruthy();
    expect(view.getByTestId('leg-fare-estimate-2')).toBeTruthy();
  });

  test('S09 NextBus shows Schedule based tag for both estimate_from_schedule and live_bus_missing plus seat/on-time Estimate tags', async () => {
    const base = planOkFixture as PlanResponse;

    usePlanStore.setState({
      lastResponse: {
        ...base,
        warnings: ['crowd_is_estimate'],
        next_bus_advice: {
          ...base.next_bus_advice!,
          reason_code: 'estimate_from_schedule',
        },
      },
    });
    const scheduleByReason = await render(<NextBusPanel />);
    expect(scheduleByReason.getByTestId('nextbus-schedule-tag')).toBeTruthy();
    expect(scheduleByReason.getByTestId('nextbus-schedule-item-0')).toBeTruthy();
    expect(scheduleByReason.getByTestId('nextbus-ontime-estimate-tag')).toBeTruthy();
    expect(scheduleByReason.getByTestId('nextbus-seat-estimate-0')).toBeTruthy();
    expect(scheduleByReason.getAllByTestId('crowd-estimate-tag').length).toBeGreaterThan(0);
    await cleanup();

    usePlanStore.setState({
      lastResponse: {
        ...base,
        warnings: ['live_bus_missing'],
        next_bus_advice: {
          ...base.next_bus_advice!,
          reason_code: 'lower_crowd_higher_on_time',
        },
      },
    });
    const scheduleByWarning = await render(<NextBusPanel />);
    expect(scheduleByWarning.getByTestId('nextbus-schedule-tag')).toBeTruthy();
  });

  test('S10 WhatIf shows Estimate tags for delay/traffic_unavailable, fare, crowd, and on-time chance', async () => {
    const base = planOkFixture as PlanResponse;
    usePlanStore.setState({
      lastResponse: {
        ...base,
        warnings: ['traffic_unavailable', 'fare_is_estimate', 'crowd_is_estimate'],
      },
    });

    const view = await render(<WhatIfPanel />);
    expect(view.getByTestId('whatif-delay-estimate-tag')).toBeTruthy();
    expect(view.getByTestId('whatif-fare-estimate-tag')).toBeTruthy();
    expect(view.getByTestId('crowd-estimate-tag')).toBeTruthy();
    expect(view.getByTestId('whatif-ontime-estimate-tag')).toBeTruthy();
  });

  test('ResultsScreen renders 30-card fixture in FlatList quickly with smooth scrolling', async () => {
    usePlanStore.setState({
      lastResponse: plan30CardsFixture as PlanResponse,
      constraints: { max_cost_inr: 100, arrive_by: '09:00', max_walk_m: 800 },
    });

    const t0 = Date.now();
    const view = await render(<ResultsScreen />);
    const firstCard = view.getByTestId('journey-card-j_001');
    const timeToFirstResultMs = Date.now() - t0;

    expect(firstCard).toBeTruthy();
    expect(timeToFirstResultMs).toBeLessThan(2500);

    fireEvent.scroll(view.getByTestId('results-ranked-list'), {
      nativeEvent: {
        contentOffset: { y: 1800, x: 0 },
        contentSize: { height: 9000, width: 400 },
        layoutMeasurement: { height: 800, width: 400 },
      },
    });
    expect(view.getByTestId('results-ranked-list').props.data).toHaveLength(30);
  });
});
