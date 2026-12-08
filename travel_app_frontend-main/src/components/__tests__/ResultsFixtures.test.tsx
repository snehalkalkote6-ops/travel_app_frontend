import { act, cleanup, fireEvent, render, waitFor } from '@testing-library/react-native';
import React from 'react';
import * as planApi from '@/api/plan';
import { WarningsBanner } from '@/components/WarningsBanner';
import i18n from '@/i18n';
import ResultsScreen from '@/app/(tabs)/results';
import { usePlanStore } from '@/store/plan';
import { usePrefsStore } from '@/store/prefs';
import type { PlanResponse } from '@/types';
import { WEIGHT_PRESETS } from '@/utils/weights';

import planErrorFixture from '../../../mocks/fixtures/plan_error.json';
import planNoRouteFixture from '../../../mocks/fixtures/plan_no_route.json';
import planOkFixture from '../../../mocks/fixtures/plan_ok.json';
import planUnknownCodesFixture from '../../../mocks/fixtures/plan_unknown_codes.json';

jest.mock('expo-router', () => ({
  router: {
    push: jest.fn(),
    navigate: jest.fn(),
    replace: jest.fn(),
  },
}));

jest.mock('@react-native-community/slider', () => {
  const React = require('react');
  const { View } = require('react-native');
  return function MockSlider(props: Record<string, unknown>) {
    return React.createElement(View, props);
  };
});

describe('S07 Results & WarningsBanner across all plan fixtures', () => {
  beforeEach(async () => {
    jest.useFakeTimers();
    await act(async () => {
      await i18n.changeLanguage('en');
    });
    usePrefsStore.setState({
      language: 'en',
      weights: { ...WEIGHT_PRESETS.cheapest },
      maxWalkM: 800,
      nightMode: 'off',
    });
  });

  afterEach(async () => {
    await cleanup();
    jest.useRealTimers();
    jest.restoreAllMocks();
  });

  it('renders plan_ok with 3 cards, explanation (no speaker when audio_url is null), next-bus strip, and removed reasons', async () => {
    usePlanStore.setState({
      lastResponse: planOkFixture as PlanResponse,
      constraints: { max_cost_inr: 100, arrive_by: '09:00', max_walk_m: 800 },
    });

    const { getByTestId, queryByTestId, getByText } = await render(<ResultsScreen />);

    expect(queryByTestId('warnings-banner')).toBeNull();
    expect(getByTestId('results-quick-picks')).toBeTruthy();
    expect(getByTestId('results-explanation-card')).toBeTruthy();
    expect(queryByTestId('results-audio-button')).toBeNull();
    expect(getByTestId('results-next-bus-strip')).toBeTruthy();
    expect(getByTestId('journey-card-j_001')).toBeTruthy();
    expect(getByTestId('journey-card-j_002')).toBeTruthy();
    expect(getByTestId('journey-card-j_003')).toBeTruthy();

    await fireEvent.press(getByTestId('results-tab-removed'));
    expect(getByText('Over budget')).toBeTruthy();
    expect(getByText('Too late')).toBeTruthy();
  });

  it('renders plan_no_route with explanation and Raise budget / Edit weights buttons', async () => {
    usePlanStore.setState({
      lastResponse: planNoRouteFixture as PlanResponse,
      constraints: { max_cost_inr: 100 },
    });

    const { getByTestId, getByText } = await render(<ResultsScreen />);

    expect(getByText(/Cheapest route is Rs 120/)).toBeTruthy();
    expect(getByTestId('results-no-route-actions')).toBeTruthy();
    expect(getByTestId('results-raise-budget')).toBeTruthy();
    expect(getByTestId('results-edit-weights')).toBeTruthy();
    expect(getByTestId('journey-card-j_101')).toBeTruthy();
  });

  it('handles plan_unknown_codes: generic warning banner, debug log only, empty unknown reason chip, Not suitable for removed', async () => {
    const debugSpy = jest.spyOn(console, 'debug').mockImplementation(() => {});
    usePlanStore.setState({
      lastResponse: planUnknownCodesFixture as PlanResponse,
      constraints: {},
    });

    const { getByText, queryByText, getByTestId } = await render(<ResultsScreen />);

    expect(getByText('Some live details may be limited.')).toBeTruthy();
    expect(queryByText('unknown_warning_code_xyz')).toBeNull();
    expect(queryByText('unknown_reason_code_xyz')).toBeNull();
    expect(debugSpy).toHaveBeenCalledWith(
      '[WarningsBanner] Unknown warning code:',
      'unknown_warning_code_xyz'
    );

    await fireEvent.press(getByTestId('results-tab-removed'));
    expect(getByText('Not suitable')).toBeTruthy();
  });

  it('renders plan_error with Retry and Use sliders instead buttons', async () => {
    usePlanStore.setState({
      lastResponse: planErrorFixture as PlanResponse,
    });

    const { getByText } = await render(<ResultsScreen />);
    expect(getByText(/Routing engine temporarily unavailable/)).toBeTruthy();
    expect(getByText('Retry')).toBeTruthy();
    expect(getByText('Use sliders instead')).toBeTruthy();
  });

  it('sends a new POST /v1/plan with ui_overrides.weights when WeightsSheet Done is pressed', async () => {
    const planSpy = jest
      .spyOn(planApi, 'planTrip')
      .mockResolvedValueOnce(planOkFixture as PlanResponse);

    usePlanStore.setState({
      lastResponse: planOkFixture as PlanResponse,
      origin: { name: 'Swargate', lat: 18.5018, lon: 73.8636 },
      destination: { name: 'COEP', lat: 18.5293, lon: 73.8565 },
    });

    const { getByTestId } = await render(<ResultsScreen />);
    await fireEvent.press(getByTestId('results-weights-button'));
    await fireEvent.press(getByTestId('preset-fastest'));
    await fireEvent.press(getByTestId('weights-sheet-done'));

    await waitFor(() => {
      expect(planSpy).toHaveBeenCalledTimes(1);
    });
    const sentReq = planSpy.mock.calls[0][0];
    expect(sentReq.ui_overrides?.weights).toEqual(WEIGHT_PRESETS.fastest);
  });

  it('logs unknown warning code only to debug in standalone WarningsBanner', async () => {
    const debugSpy = jest.spyOn(console, 'debug').mockImplementation(() => {});
    const { getByText, queryByText } = await render(
      <WarningsBanner warnings={['brand_new_warning_99']} />
    );
    expect(getByText('Some live details may be limited.')).toBeTruthy();
    expect(queryByText('brand_new_warning_99')).toBeNull();
    expect(debugSpy).toHaveBeenCalledWith(
      '[WarningsBanner] Unknown warning code:',
      'brand_new_warning_99'
    );
  });
});

