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

describe('Estimate removal (S07-S10), WhatIf savings deltas, and 30-card Results performance', () => {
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

  test('S07 JourneyCard hides all Estimate tags and clearly shows Best overall, time, cost, and crowd', async () => {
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

    expect(view.queryByTestId('crowd-estimate-tag')).toBeNull();
    expect(view.queryByTestId('seat-estimate-tag')).toBeNull();
    expect(view.queryByTestId('safety-estimate-tag')).toBeNull();
    expect(view.queryByTestId('fare-estimate-tag')).toBeNull();
    expect(view.queryByTestId('ontime-estimate-tag')).toBeNull();
    expect(view.queryByTestId('time-estimate-tag')).toBeNull();
    expect(view.queryByText(/Estimate/i)).toBeNull();
    expect(view.getByText(/Best overall/)).toBeTruthy();
    expect(view.getByTestId('journey-cost-j_001').props.children).toBe('Rs 45');
  });

  test('S08 RouteDetail renders overview, upcoming buses, and zero Estimate tags', async () => {
    const base = planOkFixture as PlanResponse;
    usePlanStore.setState({
      lastResponse: {
        ...base,
        warnings: ['crowd_is_estimate', 'delay_is_estimate', 'fare_is_estimate', 'traffic_unavailable'],
      },
    });
    (useLocalSearchParams as jest.Mock).mockReturnValue({ journeyId: 'j_001' });

    const view = await render(<RouteDetailScreen />);
    expect(view.getByTestId('route-overview-card')).toBeTruthy();
    expect(view.getByTestId('route-upcoming-buses-card')).toBeTruthy();
    expect(view.queryByTestId('route-delay-estimate-tag')).toBeNull();
    expect(view.queryByTestId('route-fare-estimate-tag')).toBeNull();
    expect(view.queryByTestId('crowd-estimate-tag')).toBeNull();
    expect(view.queryByText(/Estimate/i)).toBeNull();
  });

  test('S09 NextBus shows buses without Estimate or Schedule based pills', async () => {
    const base = planOkFixture as PlanResponse;

    usePlanStore.setState({
      lastResponse: {
        ...base,
        warnings: ['crowd_is_estimate', 'live_bus_missing'],
        next_bus_advice: {
          ...base.next_bus_advice!,
          reason_code: 'estimate_from_schedule',
        },
      },
    });
    const view = await render(<NextBusPanel />);
    expect(view.getByTestId('nextbus-item-0')).toBeTruthy();
    expect(view.queryByTestId('nextbus-schedule-tag')).toBeNull();
    expect(view.queryByTestId('nextbus-ontime-estimate-tag')).toBeNull();
    expect(view.queryByTestId('crowd-estimate-tag')).toBeNull();
  });

  test('S10 WhatIf shows 20 min earlier/later savings comparison vs now and zero Estimate pills', async () => {
    const base = planOkFixture as PlanResponse;
    usePlanStore.setState({
      lastResponse: {
        ...base,
        what_if: [
          {
            scenario: 'leave_minus_20',
            depart_time: '2026-11-26T07:40:00+05:30',
            time_min: 38,
            cost_inr: 35,
            crowd_level: 'Low',
            p_on_time: 0.94,
          },
          ...base.what_if,
        ],
        warnings: ['traffic_unavailable', 'fare_is_estimate', 'crowd_is_estimate'],
      },
    });

    const view = await render(<WhatIfPanel />);
    expect(view.queryByTestId('whatif-delay-estimate-tag')).toBeNull();
    expect(view.queryByTestId('whatif-fare-estimate-tag')).toBeNull();
    expect(view.getByTestId('whatif-tab-leave_minus_20')).toBeTruthy();
    expect(view.getByTestId('whatif-savings-box')).toBeTruthy();
    expect(view.getByTestId('whatif-comparison-list')).toBeTruthy();
    expect(view.getAllByText(/Save 8 min faster/).length).toBeGreaterThanOrEqual(1);
    expect(view.getAllByText(/Save Rs 10/).length).toBeGreaterThanOrEqual(1);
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
