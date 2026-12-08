import {
  NotoSansDevanagari_400Regular,
  NotoSansDevanagari_500Medium,
  NotoSansDevanagari_700Bold,
  useFonts,
} from '@expo-google-fonts/noto-sans-devanagari';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Stack } from 'expo-router';
import * as SplashScreen from 'expo-splash-screen';
import React, { useEffect, useState } from 'react';
import '@/i18n';
import { getConfig, getPreferences, registerDeviceToken } from '@/api';
import { env } from '@/config/env';
import { usePlanStore } from '@/store/plan';
import { usePrefsStore } from '@/store/prefs';
import { useSessionStore } from '@/store/session';
import { registerForPushNotificationsAsync } from '@/utils/pushNotifications';

void SplashScreen.preventAutoHideAsync();

export default function RootLayout() {
  const [queryClient] = useState(() => new QueryClient());
  const [fontsLoaded] = useFonts({
    NotoSansDevanagari_400Regular,
    NotoSansDevanagari_500Medium,
    NotoSansDevanagari_700Bold,
  });

  const hydrateSession = useSessionStore((s) => s.hydrate);
  const isSessionHydrated = useSessionStore((s) => s.isHydrated);
  const accessToken = useSessionStore((s) => s.accessToken);
  const hydratePrefs = usePrefsStore((s) => s.hydrate);
  const isPrefsHydrated = usePrefsStore((s) => s.isHydrated);
  const applyConfig = usePrefsStore((s) => s.applyConfig);
  const applyRemotePreferences = usePrefsStore((s) => s.applyRemotePreferences);
  const hydratePlan = usePlanStore((s) => s.hydrate);

  useEffect(() => {
    void Promise.all([hydrateSession(), hydratePrefs(), hydratePlan()]);
  }, [hydrateSession, hydratePrefs, hydratePlan]);

  useEffect(() => {
    if (!isSessionHydrated || !isPrefsHydrated || env.USE_MOCK) return;
    let active = true;
    async function syncBackendState() {
      try {
        const cfg = await getConfig();
        if (active) applyConfig(cfg);
      } catch {
        // Offline / backend not reachable yet; onboarding & screens handle retries
      }
      if (!accessToken) return;
      try {
        const prefs = await getPreferences();
        if (active) await applyRemotePreferences(prefs);
      } catch {
        // Token refresh or local cached prefs handle temporary failure
      }
      try {
        const push = await registerForPushNotificationsAsync();
        if (active && push.fcmDeviceToken) {
          await registerDeviceToken(push.fcmDeviceToken);
        }
      } catch {
        // Push token sync is best-effort
      }
    }
    void syncBackendState();
    return () => {
      active = false;
    };
  }, [isSessionHydrated, isPrefsHydrated, accessToken, applyConfig, applyRemotePreferences]);

  useEffect(() => {
    if (fontsLoaded) {
      void SplashScreen.hideAsync();
    }
  }, [fontsLoaded]);

  if (!fontsLoaded) {
    return null;
  }

  return (
    <QueryClientProvider client={queryClient}>
      <Stack screenOptions={{ headerShown: false }}>
        <Stack.Screen name="index" />
        <Stack.Screen name="(auth)" />
        <Stack.Screen name="(tabs)" />
      </Stack>
    </QueryClientProvider>
  );
}

