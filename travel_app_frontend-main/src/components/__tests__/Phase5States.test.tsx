import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, cleanup, fireEvent, render, waitFor } from '@testing-library/react-native';
import Ajv from 'ajv';
import * as ExpoAudio from 'expo-audio';
import { router } from 'expo-router';
import React from 'react';
import { Linking } from 'react-native';
import * as planApi from '@/api/plan';
import * as voiceApi from '@/api/voice';
import { ApiError } from '@/api/client';
import PlanScreen from '@/app/(tabs)/plan/index';
import NextBusScreen from '@/app/(tabs)/nextbus';
import WhatIfScreen from '@/app/(tabs)/whatif';
import { NextBusPanel } from '@/components/NextBusSheet';
import { WarningsBanner } from '@/components/WarningsBanner';
import i18n from '@/i18n';
import { usePlanStore } from '@/store/plan';
import { usePrefsStore } from '@/store/prefs';
import type { PlanResponse } from '@/types';
import { buildTextPlanRequest, buildVoicePlanRequest } from '@/utils/planRequest';
import { DEFAULT_WEIGHTS } from '@/utils/weights';

import planSchema from '../../../contracts/agents/plan.json';
import planClarifyFixture from '../../../mocks/fixtures/plan_clarify.json';
import planErrorFixture from '../../../mocks/fixtures/plan_error.json';
import planOkFixture from '../../../mocks/fixtures/plan_ok.json';

const ajv = new Ajv({ allErrors: true, strict: false });

jest.mock('expo-router', () => ({
  router: {
    push: jest.fn(),
    navigate: jest.fn(),
    replace: jest.fn(),
  },
}));

jest.mock('expo-location', () => ({
  getForegroundPermissionsAsync: jest.fn(async () => ({ status: 'denied' })),
  requestForegroundPermissionsAsync: jest.fn(async () => ({ status: 'denied' })),
  getCurrentPositionAsync: jest.fn(),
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

describe('Phase 5: Chat, Voice, Clarify, Warnings, S09 Next-bus & S10 What-if', () => {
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
      requestId: 'r_init0001',
      inputMode: 'chat',
      origin: null,
      destination: null,
      constraints: {},
      slidersModified: false,
      clarifyQuestion: null,
      transcriptEcho: null,
      lastResponse: null,
      loadingStage: 'idle',
      errorMessage: null,
    });
    (ExpoAudio.getRecordingPermissionsAsync as jest.Mock).mockResolvedValue({
      status: 'granted',
    });
    (router.push as jest.Mock).mockClear();
    (router.replace as jest.Mock).mockClear();
  });

  afterEach(async () => {
    await cleanup();
    jest.restoreAllMocks();
  });

  it('builds text and voice requests without weights unless sliders were modified', () => {
    const validate = ajv.compile({
      $schema: planSchema.$schema,
      definitions: planSchema.definitions,
      $ref: '#/definitions/PlanRequest',
    });

    const textNoWeights = buildTextPlanRequest({
      text: 'Swargate to COEP under 100',
      languageHint: 'en',
      userLocation: { lat: 18.5204, lon: 73.8567 },
      nightMode: 'auto',
    });
    expect(textNoWeights.input_type).toBe('text');
    expect(textNoWeights.ui_overrides?.weights).toBeUndefined();
    expect(validate(textNoWeights)).toBe(true);

    const voiceWithWeights = buildVoicePlanRequest({
      audioUrl: 'https://mock.local/audio/a.wav',
      languageHint: 'mr',
      userLocation: { lat: 18.5204, lon: 73.8567 },
      weights: DEFAULT_WEIGHTS,
      includeSliderWeights: true,
      nightMode: 'on',
    });
    expect(voiceWithWeights.input_type).toBe('voice');
    expect(voiceWithWeights.audio_url).toBe('https://mock.local/audio/a.wav');
    expect(voiceWithWeights.ui_overrides?.weights).toBeDefined();
    expect(validate(voiceWithWeights)).toBe(true);
  });

  it('S05 Chat: shows trilingual examples, handles ClarifyBubble and reuses same request_id on reply', async () => {
    const planSpy = jest
      .spyOn(planApi, 'planTrip')
      .mockResolvedValueOnce(planClarifyFixture as PlanResponse)
      .mockResolvedValueOnce({
        ...(planOkFixture as PlanResponse),
        parsed_constraints: { max_cost_inr: 100, arrive_by: '09:00', max_walk_m: 500 },
      });

    const { getByTestId, getByText } = await render(withQueryClient(<PlanScreen />));

    expect(getByTestId('plan-example-en')).toBeTruthy();
    expect(getByTestId('plan-example-hi')).toBeTruthy();
    expect(getByTestId('plan-example-mr')).toBeTruthy();

    await fireEvent.press(getByTestId('plan-example-mr'));
    await fireEvent.press(getByTestId('plan-chat-send'));

    await waitFor(() => {
      expect(getByTestId('clarify-bubble')).toBeTruthy();
    });
    expect(
      getByText('तुम्हाला दगडूशेठ हलवाई गणपती (पुणे) ला कधी पोहोचायचे आहे?')
    ).toBeTruthy();

    const firstReqId = planSpy.mock.calls[0][0].request_id;
    expect(planSpy.mock.calls[0][0].ui_overrides?.weights).toBeUndefined();

    await fireEvent.changeText(getByTestId('plan-chat-input'), '9 AM');
    await fireEvent.press(getByTestId('plan-chat-send'));

    await waitFor(() => {
      expect(planSpy).toHaveBeenCalledTimes(2);
    });
    expect(planSpy.mock.calls[1][0].request_id).toBe(firstReqId);
    expect(usePlanStore.getState().constraints.max_cost_inr).toBe(100);
    expect(router.push).toHaveBeenCalledWith('/results');
  });

  it('S05 Voice: uploads multipart audio, calls /v1/plan voice, and shows editable transcript echo', async () => {
    usePlanStore.setState({ inputMode: 'voice' });

    const uploadSpy = jest
      .spyOn(voiceApi, 'uploadVoiceAudio')
      .mockResolvedValueOnce({ audio_url: 'https://mock.local/audio/voice1.wav' });
    const planSpy = jest.spyOn(planApi, 'planTrip').mockResolvedValueOnce({
      ...(planClarifyFixture as PlanResponse),
      transcript: 'मला दगडूशेठला जायचे आहे',
    });

    const { getByTestId } = await render(withQueryClient(<PlanScreen />));

    await fireEvent.press(getByTestId('plan-voice-sample-btn'));

    await waitFor(() => {
      expect(uploadSpy).toHaveBeenCalledTimes(1);
      expect(planSpy).toHaveBeenCalledTimes(1);
    });
    expect(planSpy.mock.calls[0][0].input_type).toBe('voice');
    expect(planSpy.mock.calls[0][0].audio_url).toBe('https://mock.local/audio/voice1.wav');
    await waitFor(() => {
      expect(getByTestId('plan-transcript-echo').props.value).toBe('मला दगडूशेठला जायचे आहे');
    });
  });

  it('S05 Voice: disables Voice tab with settings link when microphone is denied', async () => {
    (ExpoAudio.getRecordingPermissionsAsync as jest.Mock).mockResolvedValueOnce({
      status: 'denied',
    });
    const settingsSpy = jest.spyOn(Linking, 'openSettings').mockResolvedValueOnce();
    usePlanStore.setState({ inputMode: 'voice' });

    const { getByTestId, getByText } = await render(withQueryClient(<PlanScreen />));

    await waitFor(() => {
      expect(getByTestId('voice-mic-denied-card')).toBeTruthy();
    });
    expect(getByTestId('plan-tab-voice').props.accessibilityState.disabled).toBe(true);
    await fireEvent.press(getByText('Open settings'));
    expect(settingsSpy).toHaveBeenCalledTimes(1);
  });

  it('S05 Voice: shows friendly disabled state instead of crashing when expo-audio native module is missing', async () => {
    (ExpoAudio.getRecordingPermissionsAsync as jest.Mock).mockRejectedValueOnce(
      new Error("Cannot find native module 'ExpoAudio'")
    );
    usePlanStore.setState({ inputMode: 'voice' });

    const { getByTestId, getByText } = await render(withQueryClient(<PlanScreen />));

    await waitFor(() => {
      expect(getByTestId('plan-voice-device-unavailable')).toBeTruthy();
    });
    expect(getByText('Voice is not available on this device.')).toBeTruthy();
  });

  it('S05 Error handling: 429 shows rate-limit message; status=error shows Retry (same request_id) & Use sliders', async () => {
    jest
      .spyOn(planApi, 'planTrip')
      .mockRejectedValueOnce(new ApiError('Rate limited', 429, 'RATE_LIMITED'))
      .mockResolvedValueOnce(planErrorFixture as PlanResponse);

    const { getByTestId, getByText } = await render(withQueryClient(<PlanScreen />));

    await fireEvent.changeText(getByTestId('plan-chat-input'), 'COEP');
    await fireEvent.press(getByTestId('plan-chat-send'));

    await waitFor(() => {
      expect(getByText('Please wait a moment and try again.')).toBeTruthy();
    });

    await fireEvent.press(getByText('Retry'));
    await waitFor(() => {
      expect(getByText(/Routing engine temporarily unavailable/)).toBeTruthy();
      expect(getByText('Use sliders instead')).toBeTruthy();
    });
  });

  it('WarningsBanner ignores estimate warnings and shows actionable warnings cleanly', async () => {
    const debugSpy = jest.spyOn(console, 'debug').mockImplementation(() => {});
    const { getByText, queryByText } = await render(
      <WarningsBanner
        warnings={['crowd_is_estimate', 'llm_parse_failed', 'brand_new_code_77']}
      />
    );
    expect(queryByText('Some values are estimates.')).toBeNull();
    expect(getByText('We could not fully understand. Please check the chips.')).toBeTruthy();
    expect(getByText('Some live details may be limited.')).toBeTruthy();
    expect(queryByText('brand_new_code_77')).toBeNull();
    expect(debugSpy).toHaveBeenCalledWith(
      '[WarningsBanner] Unknown warning code:',
      'brand_new_code_77'
    );
  });

  it('S09 Next-bus advisor: shows 4 buses, decision banner, and softer schedule-based wording without Estimate pills', async () => {
    usePlanStore.setState({ lastResponse: planOkFixture as PlanResponse });
    const okView = await render(<NextBusScreen />);
    expect(okView.getByText('Wait 8 more minutes')).toBeTruthy();
    expect(okView.getByText('91% on time if you wait')).toBeTruthy();
    expect(okView.getByTestId('nextbus-item-0')).toBeTruthy();
    expect(okView.getByTestId('nextbus-item-3')).toBeTruthy();
    await cleanup();

    const baseOk = planOkFixture as PlanResponse;
    usePlanStore.setState({
      lastResponse: {
        ...baseOk,
        warnings: ['live_bus_missing'],
        next_bus_advice: {
          ...baseOk.next_bus_advice!,
          reason_code: 'estimate_from_schedule',
        },
      },
    });
    const schedView = await render(<NextBusPanel />);
    expect(schedView.queryByTestId('nextbus-schedule-tag')).toBeNull();
    expect(schedView.getByText(/Schedule suggests waiting/)).toBeTruthy();
  });

  it('S10 What-if simulator: switches tabs and Use this time dispatches form POST /v1/plan with new depart_after', async () => {
    const planSpy = jest
      .spyOn(planApi, 'planTrip')
      .mockResolvedValueOnce(planOkFixture as PlanResponse);
    usePlanStore.setState({
      lastResponse: planOkFixture as PlanResponse,
      origin: { name: 'Swargate', lat: 18.5018, lon: 73.8636 },
      destination: { name: 'COEP', lat: 18.5293, lon: 73.8565 },
    });

    const { getByTestId, getByText } = await render(<WhatIfScreen />);
    expect(getByTestId('whatif-latest-safe')).toBeTruthy();

    await fireEvent.press(getByTestId('whatif-tab-after_peak'));
    expect(getByText('38 min')).toBeTruthy();

    await fireEvent.press(getByTestId('whatif-use-this-time'));
    await waitFor(() => {
      expect(planSpy).toHaveBeenCalledTimes(1);
    });
    const sent = planSpy.mock.calls[0][0];
    expect(sent.input_type).toBe('form');
    expect(sent.form?.depart_after).toBe('2026-11-26T10:30:00+05:30');
    expect(router.replace).toHaveBeenCalledWith('/results');
  });
});
