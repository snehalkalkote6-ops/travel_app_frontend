import { Redirect, Tabs } from 'expo-router';
import React from 'react';
import { useTranslation } from 'react-i18next';
import { useSessionStore } from '@/store/session';
import { useAppTheme } from '@/theme';

const HIDDEN_TAB_OPTIONS = {
  tabBarItemStyle: { display: 'none' as const },
  tabBarButton: () => null,
};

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
        tabBarInactiveTintColor: theme.colors.textSecondary,
        tabBarLabelStyle: {
          fontFamily: theme.typography.label.fontFamily,
        },
      }}
    >
      <Tabs.Screen name="plan/index" options={{ title: t('tabs.plan') }} />
      <Tabs.Screen name="trips/index" options={{ title: t('tabs.trips') }} />
      <Tabs.Screen name="profile" options={{ title: t('tabs.profile') }} />

      <Tabs.Screen name="places" options={HIDDEN_TAB_OPTIONS} />
      <Tabs.Screen name="results" options={HIDDEN_TAB_OPTIONS} />
      <Tabs.Screen name="route/[journeyId]" options={HIDDEN_TAB_OPTIONS} />
      <Tabs.Screen name="nextbus" options={HIDDEN_TAB_OPTIONS} />
      <Tabs.Screen name="whatif" options={HIDDEN_TAB_OPTIONS} />
      <Tabs.Screen name="booking/[journeyId]" options={HIDDEN_TAB_OPTIONS} />
      <Tabs.Screen name="ticket/[bookingId]" options={HIDDEN_TAB_OPTIONS} />
      <Tabs.Screen name="trip/[bookingId]" options={HIDDEN_TAB_OPTIONS} />
      <Tabs.Screen name="feedback/[bookingId]" options={HIDDEN_TAB_OPTIONS} />
    </Tabs>
  );
}
