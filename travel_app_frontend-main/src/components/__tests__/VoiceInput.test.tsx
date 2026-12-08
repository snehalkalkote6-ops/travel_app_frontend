import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, cleanup, fireEvent, render, waitFor } from '@testing-library/react-native';
import * as ExpoAudio from 'expo-audio';
import React from 'react';
import { Linking, Platform } from 'react-native';
import { ApiError } from '@/api/client';
import * as voiceApi from '@/api/voice';
import PlanScreen from '@/app/(tabs)/plan/index';
import { VoiceButton } from '@/components/VoiceButton';
import i18n from '@/i18n';
import { usePlanStore } from '@/store/plan';
import { usePrefsStore } from '@/store/prefs';
import { getSpeechLocale } from '@/utils/audio';
import { DEFAULT_WEIGHTS } from '@/utils/weights';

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

const originalPlatformOs = Platform.OS;

function setPlatformOs(os: 'ios' | 'android' | 'web') {
  Object.defineProperty(Platform, 'OS', {
    configurable: true,
    value: os,
  });
}

describe('Voice input across web (Chrome) and phone (Expo Go)', () => {
  beforeEach(async () => {
    setPlatformOs(originalPlatformOs as 'ios' | 'android' | 'web');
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
      requestId: 'r_voice_test',
      inputMode: 'form',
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
    (ExpoAudio.getRecordingPermissionsAsync as jest.Mock).mockResolvedValue({ status: 'granted' });
    (ExpoAudio.requestRecordingPermissionsAsync as jest.Mock).mockResolvedValue({ status: 'granted' });
  });

  afterEach(async () => {
    await cleanup();
    setPlatformOs(originalPlatformOs as 'ios' | 'android' | 'web');
    delete (window as unknown as Record<string, unknown>).webkitSpeechRecognition;
    delete (window as unknown as Record<string, unknown>).SpeechRecognition;
    jest.restoreAllMocks();
  });

  it('maps app language to en-IN, hi-IN, and mr-IN speech locales', () => {
    expect(getSpeechLocale('en')).toBe('en-IN');
    expect(getSpeechLocale('hi')).toBe('hi-IN');
    expect(getSpeechLocale('mr')).toBe('mr-IN');
  });

  it('on web: uses webkitSpeechRecognition with app language, shows listening + Stop, and puts text into trip box for editing', async () => {
    setPlatformOs('web');
    usePrefsStore.setState({ language: 'mr' });
    await act(async () => {
      await i18n.changeLanguage('en');
    });

    const getUserMediaMock = jest.fn(async () => ({
      getTracks: () => [{ stop: jest.fn() }],
    }));
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: { getUserMedia: getUserMediaMock },
    });

    let lastInstance: any = null;
    class MockWebkitSpeechRecognition {
      lang = '';
      interimResults = false;
      continuous = false;
      maxAlternatives = 1;
      onresult: ((e: any) => void) | null = null;
      onerror: ((e: any) => void) | null = null;
      onend: (() => void) | null = null;
      constructor() {
        // eslint-disable-next-line @typescript-eslint/no-this-alias
        lastInstance = this;
      }
      start = jest.fn();
      stop = jest.fn(() => {
        this.onend?.();
      });
      abort = jest.fn();
    }

    (window as unknown as Record<string, unknown>).webkitSpeechRecognition =
      MockWebkitSpeechRecognition;

    const { getByTestId, queryByTestId } = await render(withQueryClient(<PlanScreen />));

    await fireEvent.press(getByTestId('plan-quick-voice-start-button'));

    await waitFor(() => {
      expect(getUserMediaMock).toHaveBeenCalledWith({ audio: true });
      expect(lastInstance?.start).toHaveBeenCalledTimes(1);
    });
    expect(lastInstance.lang).toBe('mr-IN');
    expect(getByTestId('plan-quick-voice-listening-indicator')).toBeTruthy();
    expect(getByTestId('plan-quick-voice-stop-button')).toBeTruthy();

    await act(async () => {
      lastInstance.onresult?.({
        results: {
          length: 1,
          0: { 0: { transcript: 'Hinjewadi to COEP under 100' }, length: 1, isFinal: true },
        },
      });
    });

    await fireEvent.press(getByTestId('plan-quick-voice-stop-button'));

    await waitFor(() => {
      expect(queryByTestId('plan-quick-voice-stop-button')).toBeNull();
      expect(getByTestId('plan-quick-type-input').props.value).toBe(
        'Hinjewadi to COEP under 100'
      );
    });
  });

  it('on web when mic is denied: does not call Linking.openSettings and shows friendly retry + type options', async () => {
    setPlatformOs('web');
    usePlanStore.setState({ inputMode: 'voice' });

    Object.defineProperty(navigator, 'permissions', {
      configurable: true,
      value: {
        query: jest.fn(async () => ({ state: 'denied' })),
      },
    });
    (window as unknown as Record<string, unknown>).webkitSpeechRecognition = jest.fn();
    const originalOpenSettings = Linking.openSettings;
    Object.defineProperty(Linking, 'openSettings', {
      configurable: true,
      value: undefined,
    });

    try {
      const { getByTestId, getByText } = await render(withQueryClient(<PlanScreen />));

      await waitFor(() => {
        expect(getByTestId('voice-mic-denied-card')).toBeTruthy();
      });
      expect(getByText(/Allow the microphone in your browser address bar/i)).toBeTruthy();
      expect(getByText('Try again')).toBeTruthy();
      expect(() => fireEvent.press(getByText('Type instead'))).not.toThrow();
    } finally {
      Object.defineProperty(Linking, 'openSettings', {
        configurable: true,
        value: originalOpenSettings,
      });
    }
  });

  it('on web when browser does not support Web Speech API: shows clear unavailable message without crashing', async () => {
    setPlatformOs('web');
    usePlanStore.setState({ inputMode: 'voice' });

    const { getByTestId, getByText } = await render(withQueryClient(<PlanScreen />));

    await waitFor(() => {
      expect(getByTestId('plan-voice-unavailable-message')).toBeTruthy();
    });
    expect(getByText('Voice is not available here, please type')).toBeTruthy();
  });

  it('when backend has no speech endpoint (404 / voice_disabled): shows clear message instead of crashing', async () => {
    setPlatformOs('ios');
    usePlanStore.setState({ inputMode: 'voice' });

    jest
      .spyOn(voiceApi, 'uploadVoiceAudio')
      .mockRejectedValueOnce(new ApiError('Not Found', 404, 'not_implemented'));

    const { getByTestId, getByText } = await render(withQueryClient(<PlanScreen />));

    await fireEvent.press(getByTestId('plan-voice-sample-btn'));

    await waitFor(() => {
      expect(getByTestId('plan-voice-unavailable-message')).toBeTruthy();
    });
    expect(getByText('Voice is not available here, please type')).toBeTruthy();
  });

  it('on phone (native): requests runtime permission if undetermined, shows listening + Stop, and uploads on Stop', async () => {
    setPlatformOs('ios');
    (ExpoAudio.getRecordingPermissionsAsync as jest.Mock).mockResolvedValueOnce({
      status: 'undetermined',
    });
    (ExpoAudio.requestRecordingPermissionsAsync as jest.Mock).mockResolvedValueOnce({
      status: 'granted',
    });

    const onRecorded = jest.fn();
    const { getByTestId } = await render(<VoiceButton onRecorded={onRecorded} />);

    await fireEvent.press(getByTestId('voice-hold-button'));

    await waitFor(() => {
      expect(ExpoAudio.requestRecordingPermissionsAsync).toHaveBeenCalledTimes(1);
      expect(getByTestId('voice-listening-indicator')).toBeTruthy();
      expect(getByTestId('voice-stop-button')).toBeTruthy();
    });

    await fireEvent.press(getByTestId('voice-stop-button'));

    await waitFor(() => {
      expect(onRecorded).toHaveBeenCalledTimes(1);
    });
  });
});
