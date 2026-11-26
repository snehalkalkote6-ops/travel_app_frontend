import { Redirect, Tabs } from 'expo-router';
import React from 'react';
import { useTranslation } from 'react-i18next';
import { useSessionStore } from '@/store/session';
import { useAppTheme } from '@/theme';

export default function TabsLayout() {
  const { t } = useTranslation();
  const theme = useAppTheme();
  const authFailed = useSessionStore((s) => s.authFailed);

  if (authFailed) {
    return <Redirect href="/login" />;
  }

  return (
    <Tabs
      screenOptions={{
        headerStyle: { backgroundColor: theme.colors.surface },
        headerTitleStyle: {
          color: theme.colors.text,
          fontFamily: theme.typography.heading.fontFamily,
        },
        tabBarStyle: {
          backgroundColor: theme.colors.surface,
          borderTopColor: theme.colors.border,
        },
        tabBarActiveTintColor: theme.colors.primary,
        tabBarInactiveTintColor: theme.colors.textMuted,
        tabBarLabelStyle: {
          fontFamily: theme.typography.label.fontFamily,
        },
      }}
    >
      <Tabs.Screen name="plan/index" options={{ title: t('tabs.plan') }} />
      <Tabs.Screen name="trips/index" options={{ title: t('tabs.trips') }} />
      <Tabs.Screen name="profile" options={{ title: t('tabs.profile') }} />

      <Tabs.Screen name="places" options={{ href: null }} />
      <Tabs.Screen name="results" options={{ href: null }} />
      <Tabs.Screen name="route/[journeyId]" options={{ href: null }} />
      <Tabs.Screen name="nextbus" options={{ href: null }} />
      <Tabs.Screen name="whatif" options={{ href: null }} />
      <Tabs.Screen name="booking/[journeyId]" options={{ href: null }} />
      <Tabs.Screen name="ticket/[bookingId]" options={{ href: null }} />
      <Tabs.Screen name="trip/[bookingId]" options={{ href: null }} />
      <Tabs.Screen name="feedback/[bookingId]" options={{ href: null }} />
    </Tabs>
  );
}
