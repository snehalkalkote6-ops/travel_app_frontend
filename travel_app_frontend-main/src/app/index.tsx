import { Redirect } from 'expo-router';
import React from 'react';
import { EmptyOrErrorState } from '@/components/EmptyOrErrorState';
import { usePrefsStore } from '@/store/prefs';
import { useSessionStore } from '@/store/session';

export default function IndexRedirect() {
  const isSessionHydrated = useSessionStore((s) => s.isHydrated);
  const accessToken = useSessionStore((s) => s.accessToken);
  const hasCompletedOnboarding = useSessionStore((s) => s.hasCompletedOnboarding);
  const isPrefsHydrated = usePrefsStore((s) => s.isHydrated);
  const hasSeenPreferencesSetup = usePrefsStore((s) => s.hasSeenPreferencesSetup);

  if (!isSessionHydrated || !isPrefsHydrated) {
    return <EmptyOrErrorState variant="loading" />;
  }

  if (accessToken && (hasCompletedOnboarding || hasSeenPreferencesSetup)) {
    return <Redirect href="/plan" />;
  }

  if (accessToken) {
    return <Redirect href="/setup" />;
  }

  return <Redirect href="/onboarding" />;
}
