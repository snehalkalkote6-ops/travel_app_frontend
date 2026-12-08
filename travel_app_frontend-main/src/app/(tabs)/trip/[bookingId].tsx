import { useQuery, useQueryClient } from '@tanstack/react-query';
import * as Location from 'expo-location';
import { router, useFocusEffect, useLocalSearchParams } from 'expo-router';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Platform, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { getBooking, getBookingAlerts, markAlertRead, planTrip } from '@/api';
import { deriveEndpointsFromPlan } from '@/api/adapter';
import { EmptyOrErrorState } from '@/components/EmptyOrErrorState';
import { LegTimeline } from '@/components/LegTimeline';
import { usePlanStore } from '@/store/plan';
import { usePrefsStore } from '@/store/prefs';
import { useAppTheme } from '@/theme';
import type { AlertItem, BookingDetail, PlaceRef } from '@/types';
import { buildFormPlanRequest } from '@/utils/planRequest';
import {
  registerForPushNotificationsAsync,
  scheduleDelayAlertNotification,
} from '@/utils/pushNotifications';
import { cacheBookingDetail, getCachedBooking } from '@/utils/ticketCache';
import { formatIstTime } from '@/utils/time';

export const ALERTS_POLL_INTERVAL_MS = 30_000;

const PUNE_FALLBACK: PlaceRef = {
  name: 'My location',
  lat: 18.5204,
  lon: 73.8567,
};

export default function ActiveTripScreen() {
  const { t } = useTranslation();
  const theme = useAppTheme();
  const queryClient = useQueryClient();
  const { bookingId } = useLocalSearchParams<{ bookingId?: string }>();
  const resolvedBookingId = bookingId ?? 'b_pun_001';

  const language = usePrefsStore((s) => s.language);
  const weights = usePrefsStore((s) => s.weights);
  const maxWalkM = usePrefsStore((s) => s.maxWalkM);
  const nightMode = usePrefsStore((s) => s.nightMode);
  const notificationsEnabled = usePrefsStore((s) => s.notificationsEnabled);

  const origin = usePlanStore((s) => s.origin);
  const destination = usePlanStore((s) => s.destination);
  const lastResponse = usePlanStore((s) => s.lastResponse);
  const constraints = usePlanStore((s) => s.constraints);
  const startNewRequestId = usePlanStore((s) => s.startNewRequestId);
  const setOrigin = usePlanStore((s) => s.setOrigin);
  const setDestination = usePlanStore((s) => s.setDestination);
  const setLastResponse = usePlanStore((s) => s.setLastResponse);

  const [isFocused, setIsFocused] = useState(true);
  const [nowDate, setNowDate] = useState(() => new Date());
  const [notifReady, setNotifReady] = useState(false);
  const [rebooking, setRebooking] = useState(false);
  const [rebookError, setRebookError] = useState<string | null>(null);
  const notifiedAlertIdsRef = useRef<Set<string>>(new Set());

  useFocusEffect(
    useCallback(() => {
      setIsFocused(true);
      setNowDate(new Date());
      const clockId = setInterval(() => setNowDate(new Date()), ALERTS_POLL_INTERVAL_MS);
      return () => {
        setIsFocused(false);
        clearInterval(clockId);
      };
    }, [])
  );

  // Register push/local alert notifications for when the app is closed or backgrounded.
  useEffect(() => {
    let mounted = true;
    async function setupNotifications() {
      if (Platform.OS === 'web' || !notificationsEnabled) {
        if (mounted) setNotifReady(false);
        return;
      }
      try {
        const registration = await registerForPushNotificationsAsync();
        if (mounted) setNotifReady(registration.status === 'granted');
      } catch {
        if (mounted) setNotifReady(false);
      }
    }
    void setupNotifications();
    return () => {
      mounted = false;
    };
  }, [notificationsEnabled]);

  const bookingQuery = useQuery<BookingDetail>({
    queryKey: ['booking', resolvedBookingId],
    networkMode: 'always',
    queryFn: async () => {
      try {
        const detail = await getBooking(resolvedBookingId);
        await cacheBookingDetail(detail);
        return detail;
      } catch (err) {
        const cached = await getCachedBooking(resolvedBookingId);
        if (cached) return cached;
        throw err;
      }
    },
    retry: false,
  });

  const alertsQuery = useQuery({
    queryKey: ['booking-alerts', resolvedBookingId],
    queryFn: () => getBookingAlerts(resolvedBookingId),
    enabled: Boolean(resolvedBookingId),
    refetchInterval: isFocused ? ALERTS_POLL_INTERVAL_MS : false,
    retry: false,
  });

  useEffect(() => {
    if (Platform.OS === 'web' || !notificationsEnabled || !notifReady) return;
    const alerts = alertsQuery.data?.alerts ?? [];
    for (const alert of alerts) {
      if (notifiedAlertIdsRef.current.has(alert.alert_id)) continue;
      notifiedAlertIdsRef.current.add(alert.alert_id);
      void scheduleDelayAlertNotification(alert, resolvedBookingId).catch(() => {});
    }
  }, [alertsQuery.data, notificationsEnabled, notifReady, resolvedBookingId]);

  const handleRebookFromCurrentLocation = async () => {
    setRebooking(true);
    setRebookError(null);
    try {
      let currentOrigin: PlaceRef = origin ?? {
        name: t('plan.myLocation'),
        lat: PUNE_FALLBACK.lat,
        lon: PUNE_FALLBACK.lon,
      };
      try {
        const perm = await Location.getForegroundPermissionsAsync();
        if (perm.status === 'granted') {
          const pos = await Location.getCurrentPositionAsync({
            accuracy: Location.Accuracy.Balanced,
          });
          currentOrigin = {
            name: t('plan.myLocation'),
            lat: pos.coords.latitude,
            lon: pos.coords.longitude,
          };
        }
      } catch {
        // Keep current fallback origin when GPS is unavailable.
      }

      const derived = deriveEndpointsFromPlan(
        origin,
        destination,
        lastResponse,
        t('plan.myLocation'),
        PUNE_FALLBACK
      );
      const targetDestination: PlaceRef = destination ?? derived.destination;

      const nextRequestId = startNewRequestId();
      setOrigin(currentOrigin);
      setDestination(targetDestination);

      const request = buildFormPlanRequest({
        requestId: nextRequestId,
        origin: currentOrigin,
        destination: targetDestination,
        departAfter: constraints.depart_after,
        arriveByHhmm: constraints.arrive_by,
        maxCostInr: constraints.max_cost_inr,
        maxWalkM: constraints.max_walk_m ?? maxWalkM,
        languageHint: language,
        userLocation: { lat: currentOrigin.lat, lon: currentOrigin.lon },
        weights,
        nightMode,
      });

      const response = await planTrip(request);
      await setLastResponse(response);
      router.push('/results');
    } catch (err) {
      setRebookError(err instanceof Error ? err.message : t('errors.generic'));
    } finally {
      setRebooking(false);
    }
  };

  if (bookingQuery.isLoading) {
    return <EmptyOrErrorState variant="loading" message={t('activeTrip.loading')} />;
  }

  if (bookingQuery.isError || !bookingQuery.data) {
    return (
      <EmptyOrErrorState
        variant="empty"
        title={t('activeTrip.emptyTitle')}
        message={t('activeTrip.emptyMessage')}
        actionLabel={t('ticket.viewTripsButton')}
        onAction={() => router.navigate('/trips')}
      />
    );
  }

  if (rebooking) {
    return <EmptyOrErrorState variant="loading" message={t('activeTrip.rebooking')} />;
  }

  const booking = bookingQuery.data;
  const alerts: AlertItem[] = alertsQuery.data?.alerts ?? [];

  return (
    <SafeAreaView
      edges={['bottom']}
      style={[styles.safe, { backgroundColor: theme.colors.background }]}
    >
      <ScrollView
        contentContainerStyle={[
          styles.content,
          { padding: theme.spacing.md, gap: theme.spacing.md },
        ]}
      >
        <View style={styles.headerRow}>
          <Text style={[theme.typography.title, { color: theme.colors.text, flex: 1 }]}>
            {t('activeTrip.title')}
          </Text>
          <Pressable
            accessibilityRole="button"
            onPress={() => router.push(`/ticket/${booking.booking_id}`)}
            style={[
              styles.ticketBtn,
              {
                borderColor: theme.colors.border,
                backgroundColor: theme.colors.surface,
                borderRadius: theme.radii.sm,
                paddingHorizontal: theme.spacing.sm,
                paddingVertical: theme.spacing.xs,
              },
            ]}
          >
            <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
              {t('activeTrip.viewTicketButton')}
            </Text>
          </Pressable>
        </View>

        <View
          style={[
            styles.summaryCard,
            {
              backgroundColor: theme.colors.surface,
              borderColor: theme.colors.border,
              borderRadius: theme.radii.md,
              padding: theme.spacing.md,
            },
          ]}
        >
          <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
            {booking.route_summary}
          </Text>
          <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
            {booking.booking_id} · {booking.status} · {formatIstTime(booking.depart_time, language)}
          </Text>
          <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
            {t('activeTrip.pollNote')}
          </Text>
          <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
            {notifReady || notificationsEnabled
              ? t('activeTrip.notificationsActive')
              : t('activeTrip.notificationsOff')}
          </Text>
        </View>

        {booking.legs && booking.legs.length > 0 ? (
          <LegTimeline
            legs={booking.legs}
            language={language}
            highlightCurrentByTime
            nowDate={nowDate}
          />
        ) : null}

        <View style={{ gap: theme.spacing.sm }}>
          <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
            {t('activeTrip.alertsTitle')}
          </Text>

          {rebookError ? (
            <View
              style={[
                styles.alertCard,
                {
                  backgroundColor: theme.colors.warningBg,
                  borderColor: theme.colors.danger,
                  borderRadius: theme.radii.md,
                  padding: theme.spacing.md,
                },
              ]}
            >
              <Text style={[theme.typography.caption, { color: theme.colors.danger }]}>
                {rebookError}
              </Text>
            </View>
          ) : null}

          {alerts.length === 0 ? (
            <View
              style={[
                styles.alertCard,
                {
                  backgroundColor: theme.colors.surface,
                  borderColor: theme.colors.border,
                  borderRadius: theme.radii.md,
                  padding: theme.spacing.md,
                },
              ]}
            >
              <Text style={[theme.typography.body, { color: theme.colors.textMuted }]}>
                {t('activeTrip.noAlerts')}
              </Text>
            </View>
          ) : (
            alerts.map((alert) => {
              const isRebook = alert.suggested_action === 'rebook';
              return (
                <View
                  key={alert.alert_id}
                  testID={`alert-card-${alert.alert_id}`}
                  style={[
                    styles.alertCard,
                    {
                      backgroundColor: theme.colors.warningBg,
                      borderColor: theme.colors.warningBorder,
                      borderRadius: theme.radii.md,
                      padding: theme.spacing.md,
                    },
                  ]}
                >
                  <View style={styles.alertHeader}>
                    <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                      {alert.type}
                    </Text>
                    <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
                      {formatIstTime(alert.created_at, language)}
                    </Text>
                  </View>
                  <Text style={[theme.typography.body, { color: theme.colors.text }]}>
                    {alert.message}
                  </Text>
                  <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
                    {t('activeTrip.suggestedActionLabel', { action: alert.suggested_action })}
                  </Text>

                  <View style={styles.actionsWrap}>
                    {isRebook ? (
                      <Pressable
                        testID={`rebook-button-${alert.alert_id}`}
                        accessibilityRole="button"
                        onPress={() => void handleRebookFromCurrentLocation()}
                        style={[
                          styles.rebookBtn,
                          {
                            backgroundColor: theme.colors.primary,
                            borderRadius: theme.radii.md,
                            paddingVertical: theme.spacing.sm,
                            paddingHorizontal: theme.spacing.md,
                          },
                        ]}
                      >
                        <Text style={[theme.typography.label, { color: theme.colors.primaryText }]}>
                          {t('activeTrip.rebookButton')}
                        </Text>
                      </Pressable>
                    ) : null}
                    <Pressable
                      testID={`dismiss-alert-button-${alert.alert_id}`}
                      accessibilityRole="button"
                      onPress={() => {
                        void markAlertRead(alert.alert_id)
                          .then(() =>
                            queryClient.invalidateQueries({
                              queryKey: ['booking-alerts', resolvedBookingId],
                            })
                          )
                          .catch(() => {});
                      }}
                      style={[
                        styles.dismissBtn,
                        {
                          borderColor: theme.colors.border,
                          backgroundColor: theme.colors.surface,
                          borderRadius: theme.radii.md,
                          paddingVertical: theme.spacing.xs,
                          paddingHorizontal: theme.spacing.md,
                        },
                      ]}
                    >
                      <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
                        {t('common.done')}
                      </Text>
                    </Pressable>
                  </View>
                </View>
              );
            })
          )}
        </View>
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: {
    flex: 1,
  },
  content: {
    paddingBottom: 32,
  },
  headerRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 8,
  },
  ticketBtn: {
    borderWidth: 1,
    minHeight: 40,
    justifyContent: 'center',
  },
  summaryCard: {
    borderWidth: 1,
    gap: 4,
  },
  alertCard: {
    borderWidth: 1,
    gap: 6,
  },
  alertHeader: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: 8,
  },
  actionsWrap: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 8,
    marginTop: 4,
    alignItems: 'center',
  },
  rebookBtn: {
    minHeight: 44,
    alignItems: 'center',
    justifyContent: 'center',
  },
  dismissBtn: {
    minHeight: 36,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
