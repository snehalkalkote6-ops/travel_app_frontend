import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, cleanup, fireEvent, render, waitFor } from '@testing-library/react-native';
import { router, useLocalSearchParams } from 'expo-router';
import React from 'react';
import * as authApi from '@/api/auth';
import IndexRedirect from '@/app/index';
import LoginScreen from '@/app/(auth)/login';
import SetupScreen from '@/app/(auth)/setup';
import PlanScreen from '@/app/(tabs)/plan/index';
import ProfileScreen from '@/app/(tabs)/profile';
import i18n from '@/i18n';
import { usePlanStore } from '@/store/plan';
import { usePrefsStore } from '@/store/prefs';
import { useSessionStore } from '@/store/session';
import { DEFAULT_WEIGHTS } from '@/utils/weights';

let mockLastRedirectHref: string | null = null;

jest.mock('expo-router', () => ({
  router: {
    push: jest.fn(),
    navigate: jest.fn(),
    replace: jest.fn(),
    back: jest.fn(),
    canGoBack: jest.fn(() => false),
  },
  useLocalSearchParams: jest.fn(() => ({})),
  Redirect: function MockRedirect(props: { href: string }) {
    mockLastRedirectHref = props.href;
    return null;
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

describe('First-launch Setup screen, Settings entry, and Home quick-chip pre-fill', () => {
  beforeEach(async () => {
    mockLastRedirectHref = null;
    (useLocalSearchParams as jest.Mock).mockReturnValue({});
    await usePrefsStore.getState().resetPrefs();
    await useSessionStore.getState().clearSession();
    useSessionStore.setState({ isHydrated: true });
    usePrefsStore.setState({ isHydrated: true });
    usePlanStore.setState({
      requestId: 'r_setup_test',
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
    await act(async () => {
      await i18n.changeLanguage('en');
    });
    (router.replace as jest.Mock).mockClear();
    (router.push as jest.Mock).mockClear();
  });

  afterEach(async () => {
    await cleanup();
    jest.restoreAllMocks();
  });

  it('shows /setup only on first launch and routes straight to /plan on every subsequent start', async () => {
    // Choosing language during first-launch onboarding writes PREFS_KEY but must not mark setup seen
    await usePrefsStore.getState().setLanguage('hi');
    await usePrefsStore.getState().hydrate();
    expect(usePrefsStore.getState().hasSeenPreferencesSetup).toBe(false);

    useSessionStore.setState({
      accessToken: 'tok_first',
      refreshToken: 'ref_first',
      isHydrated: true,
      hasCompletedOnboarding: false,
    });

    await render(<IndexRedirect />);
    expect(mockLastRedirectHref).toBe('/setup');
    await cleanup();

    // After SetupScreen has been seen, cold start must go directly to /plan
    await usePrefsStore.getState().setPreferencesSetupSeen(true);
    await render(<IndexRedirect />);
    expect(mockLastRedirectHref).toBe('/plan');
  });

  it('login goes to /setup on first launch and straight to /plan once setup has been seen', async () => {
    jest
      .spyOn(authApi, 'requestOtp')
      .mockResolvedValue({ request_sent: true, is_demo: true, expires_in_sec: 300 });
    jest.spyOn(authApi, 'verifyOtp').mockResolvedValue({
      access_token: 'tok_1',
      refresh_token: 'ref_1',
      token_type: 'bearer',
      expires_in_sec: 900,
    });

    // First launch -> /setup
    const loginView1 = await render(withQueryClient(<LoginScreen />));
    await fireEvent.press(loginView1.getByTestId('login-use-demo'));
    await fireEvent.press(loginView1.getByTestId('login-verify-otp'));
    await waitFor(() => {
      expect(router.replace).toHaveBeenCalledWith('/setup');
    });
    await cleanup();
    (router.replace as jest.Mock).mockClear();

    // Subsequent login -> /plan
    await usePrefsStore.getState().setPreferencesSetupSeen(true);
    const loginView2 = await render(withQueryClient(<LoginScreen />));
    await fireEvent.press(loginView2.getByTestId('login-use-demo'));
    await fireEvent.press(loginView2.getByTestId('login-verify-otp'));
    await waitFor(() => {
      expect(router.replace).toHaveBeenCalledWith('/plan');
    });
  });

  it('SetupScreen has sensible defaults (Balanced, Any, No limit), shows app language, and supports Skip', async () => {
    await usePrefsStore.getState().setLanguage('hi');

    const setupView = await render(withQueryClient(<SetupScreen />));

    expect(setupView.getByTestId('setup-language-badge')).toBeTruthy();
    expect(setupView.getByText('भाषा: हिन्दी')).toBeTruthy();
    expect(setupView.getByTestId('setup-priority-balanced').props.accessibilityState.selected).toBe(
      true
    );
    expect(setupView.getByTestId('setup-transport-any').props.accessibilityState.selected).toBe(
      true
    );
    expect(setupView.getByTestId('setup-budget-no-limit').props.accessibilityState.selected).toBe(
      true
    );

    await fireEvent.press(setupView.getByTestId('setup-skip'));

    await waitFor(() => {
      expect(router.replace).toHaveBeenCalledWith('/plan');
    });
    expect(usePrefsStore.getState().hasSeenPreferencesSetup).toBe(true);
    expect(useSessionStore.getState().hasCompletedOnboarding).toBe(true);
    expect(usePrefsStore.getState().weights).toEqual(DEFAULT_WEIGHTS);
  });

  it('saving SetupScreen choices updates prefs store and pre-fills Home quick chips', async () => {
    jest
      .spyOn(authApi, 'updatePreferences')
      .mockImplementation(async (payload) => payload);

    const setupView = await render(withQueryClient(<SetupScreen />));

    await fireEvent.press(setupView.getByTestId('setup-priority-cheapest'));
    await fireEvent.press(setupView.getByTestId('setup-transport-bus'));
    await fireEvent.press(setupView.getByTestId('setup-budget-100'));
    await fireEvent.press(setupView.getByTestId('setup-save'));

    await waitFor(() => {
      expect(router.replace).toHaveBeenCalledWith('/plan');
    });
    expect(usePrefsStore.getState().preferredTransport).toBe('bus');
    expect(usePrefsStore.getState().defaultBudgetInr).toBe(100);
    await cleanup();

    const planView = await render(withQueryClient(<PlanScreen />));
    expect(planView.getByTestId('plan-priority-cheapest').props.accessibilityState.selected).toBe(
      true
    );
    expect(planView.getByTestId('plan-transport-bus').props.accessibilityState.selected).toBe(true);
    await waitFor(() => {
      expect(planView.getByTestId('plan-budget-chip-100').props.accessibilityState.selected).toBe(
        true
      );
    });
  });

  it('allows reopening SetupScreen from Settings (Profile -> Travel preferences)', async () => {
    const profileView = await render(withQueryClient(<ProfileScreen />));
    await fireEvent.press(profileView.getByTestId('profile-open-setup'));
    expect(router.push).toHaveBeenCalledWith('/setup?from=settings');
  });
});
