import { Redirect, Stack } from 'expo-router';
import React from 'react';
import { useSessionStore } from '@/store/session';

export default function AuthLayout() {
  const isHydrated = useSessionStore((s) => s.isHydrated);
  const accessToken = useSessionStore((s) => s.accessToken);
  const hasCompletedOnboarding = useSessionStore((s) => s.hasCompletedOnboarding);

  if (isHydrated && accessToken && hasCompletedOnboarding) {
    return <Redirect href="/plan" />;
  }

  return (
    <Stack screenOptions={{ headerShown: false }}>
      <Stack.Screen name="onboarding" />
      <Stack.Screen name="language" />
      <Stack.Screen name="login" />
      <Stack.Screen name="setup" />
    </Stack>
  );
}
