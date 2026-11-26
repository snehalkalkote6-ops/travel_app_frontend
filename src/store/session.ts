import * as SecureStore from 'expo-secure-store';
import { Platform } from 'react-native';
import { create } from 'zustand';
import { configureApiAuth, refreshTokens } from '@/api';
import { storage } from '@/utils/storage';

const ACCESS_TOKEN_KEY = 'auth.access_token';
const REFRESH_TOKEN_KEY = 'auth.refresh_token';
const ONBOARDING_COMPLETE_KEY = 'auth.onboarding_complete';

async function readSecret(key: string): Promise<string | null> {
  if (Platform.OS === 'web') {
    return storage.getItem(key);
  }
  return SecureStore.getItemAsync(key);
}

async function writeSecret(key: string, value: string): Promise<void> {
  if (Platform.OS === 'web') {
    await storage.setItem(key, value);
    return;
  }
  await SecureStore.setItemAsync(key, value);
}

async function deleteSecret(key: string): Promise<void> {
  if (Platform.OS === 'web') {
    await storage.removeItem(key);
    return;
  }
  await SecureStore.deleteItemAsync(key);
}

export interface SessionState {
  accessToken: string | null;
  refreshToken: string | null;
  isHydrated: boolean;
  hasCompletedOnboarding: boolean;
  authFailed: boolean;
  hydrate: () => Promise<void>;
  setTokens: (accessToken: string, refreshToken: string) => Promise<void>;
  clearSession: () => Promise<void>;
  markAuthFailed: () => Promise<void>;
  setOnboardingComplete: (done: boolean) => Promise<void>;
}

export const useSessionStore = create<SessionState>((set) => ({
  accessToken: null,
  refreshToken: null,
  isHydrated: false,
  hasCompletedOnboarding: false,
  authFailed: false,

  hydrate: async () => {
    const [accessToken, refreshToken, onboardingFlag] = await Promise.all([
      readSecret(ACCESS_TOKEN_KEY),
      readSecret(REFRESH_TOKEN_KEY),
      storage.getItem(ONBOARDING_COMPLETE_KEY),
    ]);
    set({
      accessToken,
      refreshToken,
      hasCompletedOnboarding: onboardingFlag === 'true',
      authFailed: false,
      isHydrated: true,
    });
  },

  setTokens: async (accessToken, refreshToken) => {
    await Promise.all([
      writeSecret(ACCESS_TOKEN_KEY, accessToken),
      writeSecret(REFRESH_TOKEN_KEY, refreshToken),
    ]);
    set({ accessToken, refreshToken, authFailed: false });
  },

  clearSession: async () => {
    await Promise.all([
      deleteSecret(ACCESS_TOKEN_KEY),
      deleteSecret(REFRESH_TOKEN_KEY),
      storage.removeItem(ONBOARDING_COMPLETE_KEY),
    ]);
    set({ accessToken: null, refreshToken: null, hasCompletedOnboarding: false });
  },

  markAuthFailed: async () => {
    await Promise.all([deleteSecret(ACCESS_TOKEN_KEY), deleteSecret(REFRESH_TOKEN_KEY)]);
    set({ accessToken: null, refreshToken: null, authFailed: true });
  },

  setOnboardingComplete: async (done) => {
    await storage.setItem(ONBOARDING_COMPLETE_KEY, done ? 'true' : 'false');
    set({ hasCompletedOnboarding: done });
  },
}));

configureApiAuth({
  getAccessToken: () => useSessionStore.getState().accessToken,
  refreshAccessToken: async () => {
    const { refreshToken, setTokens } = useSessionStore.getState();
    if (!refreshToken) return null;
    try {
      const res = await refreshTokens(refreshToken);
      if (!res) return null;
      await setTokens(res.access_token, res.refresh_token);
      return res.access_token;
    } catch {
      return null;
    }
  },
  onAuthFailure: async () => {
    await useSessionStore.getState().markAuthFailed();
  },
});
