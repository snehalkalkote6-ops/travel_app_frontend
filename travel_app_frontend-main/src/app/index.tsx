import { Redirect } from 'expo-router';
import React from 'react';
import { EmptyOrErrorState } from '@/components/EmptyOrErrorState';
import { useSessionStore } from '@/store/session';

export default function IndexRedirect() {
  const isHydrated = useSessionStore((s) => s.isHydrated);
  const accessToken = useSessionStore((s) => s.accessToken);
  const hasCompletedOnboarding = useSessionStore((s) => s.hasCompletedOnboarding);

  if (!isHydrated) {
    return <EmptyOrErrorState variant="loading" />;
  }

  if (accessToken && hasCompletedOnboarding) {
    return <Redirect href="/plan" />;
  }

  if (accessToken) {
    return <Redirect href="/setup" />;
  }

  return <Redirect href="/onboarding" />;
}
