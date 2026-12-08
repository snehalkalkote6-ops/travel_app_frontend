import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, cleanup, fireEvent, render, waitFor } from '@testing-library/react-native';
import React from 'react';
import * as planApi from '@/api/plan';
import PlanScreen from '@/app/(tabs)/plan/index';
import i18n from '@/i18n';
import { usePlanStore } from '@/store/plan';
import { usePrefsStore } from '@/store/prefs';
import type { PlanResponse } from '@/types';
import { DEFAULT_WEIGHTS } from '@/utils/weights';

import planOkFixture from '../../../mocks/fixtures/plan_ok.json';

jest.mock('expo-router', () => ({
  router: {
    push: jest.fn(),
    navigate: jest.fn(),
    replace: jest.fn(),
  },
}));

jest.mock('expo-location', () => ({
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

describe('Home budget selector (Rs 50, Rs 100, Rs 200, Custom, No limit)', () => {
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
    usePlanStore.setState({
      requestId: 'r_budget_test',
      inputMode: 'form',
      origin: { name: 'Swargate', lat: 18.5018, lon: 73.8636 },
      destination: { name: 'COEP', lat: 18.5293, lon: 73.8565 },
      constraints: {},
      slidersModified: false,
      clarifyQuestion: null,
      transcriptEcho: null,
      lastResponse: null,
      loadingStage: 'idle',
      errorMessage: null,
    });
  });

  afterEach(async () => {
    await cleanup();
    jest.restoreAllMocks();
  });

  it('renders Rs 50, Rs 100, Rs 200, Custom, and No limit instead of Any', async () => {
    const { getByTestId, getByText, queryByTestId } = await render(withQueryClient(<PlanScreen />));

    expect(getByTestId('plan-budget-chip-50')).toBeTruthy();
    expect(getByTestId('plan-budget-chip-100')).toBeTruthy();
    expect(getByTestId('plan-budget-chip-200')).toBeTruthy();
    expect(getByTestId('plan-budget-chip-custom')).toBeTruthy();
    expect(getByTestId('plan-budget-no-limit')).toBeTruthy();
    expect(getByText('Custom')).toBeTruthy();
    expect(getByText('No limit')).toBeTruthy();
    expect(queryByTestId('plan-budget-chip-any')).toBeNull();
  });

  it('validates custom budget whole numbers 1..10000 and blocks invalid submission', async () => {
    const planSpy = jest
      .spyOn(planApi, 'planTrip')
      .mockResolvedValue(planOkFixture as PlanResponse);

    const { getByTestId, getByText, queryByTestId } = await render(
      withQueryClient(<PlanScreen />)
    );

    await fireEvent.press(getByTestId('plan-budget-chip-custom'));
    expect(getByTestId('plan-budget-custom-prefix')).toBeTruthy();
    const input = getByTestId('plan-budget-custom-input');
    expect(input.props.keyboardType).toBe('number-pad');
    expect(input.props.placeholder).toBe('Enter your exact budget (Rs)');

    for (const bad of ['0', '10001', '12.5', '-5', 'abc', '']) {
      await fireEvent.changeText(input, bad);
      await waitFor(() => {
        expect(getByTestId('plan-budget-custom-error')).toBeTruthy();
      });
      expect(getByText('Enter a whole number from Rs 1 to Rs 10000.')).toBeTruthy();
    }

    await fireEvent.press(getByTestId('plan-send-button'));
    expect(planSpy).not.toHaveBeenCalled();

    await fireEvent.changeText(input, '150');
    await waitFor(() => {
      expect(queryByTestId('plan-budget-custom-error')).toBeNull();
    });
    expect(getByText('Rs 150')).toBeTruthy();

    await fireEvent.press(getByTestId('plan-send-button'));
    await waitFor(() => {
      expect(planSpy).toHaveBeenCalledTimes(1);
    });
    expect(planSpy.mock.calls[0][0].form?.constraints?.max_cost_inr).toBe(150);
  });

  it('remembers last custom budget on chip when switching to No limit or preset', async () => {
    const planSpy = jest
      .spyOn(planApi, 'planTrip')
      .mockResolvedValue(planOkFixture as PlanResponse);

    const { getByTestId, getByText } = await render(withQueryClient(<PlanScreen />));

    await fireEvent.press(getByTestId('plan-budget-chip-custom'));
    await fireEvent.changeText(getByTestId('plan-budget-custom-input'), '150');
    expect(getByText('Rs 150')).toBeTruthy();

    await fireEvent.press(getByTestId('plan-budget-no-limit'));
    expect(getByText('Rs 150')).toBeTruthy();

    await fireEvent.press(getByTestId('plan-send-button'));
    await waitFor(() => {
      expect(planSpy).toHaveBeenCalledTimes(1);
    });
    expect(planSpy.mock.calls[0][0].form?.constraints?.max_cost_inr).toBeUndefined();

    await fireEvent.press(getByTestId('plan-budget-chip-custom'));
    expect(getByTestId('plan-budget-custom-input').props.value).toBe('150');

    await fireEvent.press(getByTestId('plan-send-button'));
    await waitFor(() => {
      expect(planSpy).toHaveBeenCalledTimes(2);
    });
    expect(planSpy.mock.calls[1][0].form?.constraints?.max_cost_inr).toBe(150);
  });
});
