import { useQueryClient } from '@tanstack/react-query';
import { router, useLocalSearchParams } from 'expo-router';
import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { createDemoBooking } from '@/api';
import { EmptyOrErrorState } from '@/components/EmptyOrErrorState';
import { usePlanStore } from '@/store/plan';
import { usePrefsStore } from '@/store/prefs';
import { useAppTheme } from '@/theme';
import { formatInr } from '@/utils/format';
import { scheduleFeedbackReminderNotification } from '@/utils/pushNotifications';
import { formatDurationMin, formatIstTime } from '@/utils/time';
import { saveBookingTicket } from '@/utils/ticketCache';

const MIN_PASSENGERS = 1;
const MAX_PASSENGERS = 4;

export default function BookingReviewScreen() {
  const { t } = useTranslation();
  const theme = useAppTheme();
  const queryClient = useQueryClient();
  const { journeyId } = useLocalSearchParams<{ journeyId?: string }>();

  const language = usePrefsStore((s) => s.language);
  const notificationsEnabled = usePrefsStore((s) => s.notificationsEnabled);
  const lastResponse = usePlanStore((s) => s.lastResponse);
  const requestId = usePlanStore((s) => s.requestId);
  const selectedJourneyId = usePlanStore((s) => s.selectedJourneyId);

  const resolvedJourneyId = journeyId ?? selectedJourneyId ?? '';
  const recommendation = lastResponse?.recommendations.find(
    (item) => item.journey.journey_id === resolvedJourneyId
  );

  const [passengers, setPassengers] = useState(1);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  if (!lastResponse || !recommendation) {
    return (
      <EmptyOrErrorState
        variant="empty"
        title={t('booking.emptyTitle')}
        message={t('booking.emptyMessage')}
        actionLabel={t('booking.goToResults')}
        onAction={() => router.navigate('/results')}
      />
    );
  }

  const { journey, metrics } = recommendation;
  const firstLeg = journey.legs[0];
  const lastLeg = journey.legs[journey.legs.length - 1];
  const modeSummary = journey.legs
    .map((leg) =>
      leg.route_short_name
        ? `${t(`modes.${leg.mode}`, { defaultValue: leg.mode })} ${leg.route_short_name}`
        : t(`modes.${leg.mode}`, { defaultValue: leg.mode })
    )
    .join(' + ');

  const fromName = firstLeg?.from_stop_name ?? firstLeg?.stop_name ?? lastLeg?.from_stop_id ?? '';
  const toName = lastLeg?.to_stop_name ?? lastLeg?.stop_name ?? lastLeg?.to_stop_id ?? '';
  const routeSummary =
    fromName && toName ? `${fromName} → ${toName} (${modeSummary})` : modeSummary;

  const handleConfirm = async () => {
    setIsSubmitting(true);
    setErrorMessage(null);
    try {
      const response = await createDemoBooking({
        journey_id: journey.journey_id,
        request_id: lastResponse.request_id || requestId,
        passengers,
        payment_mode: 'demo',
      });

      await saveBookingTicket(response, {
        routeSummary,
        departTime: firstLeg?.depart_time ?? response.ticket.valid_from,
        passengers,
        legs: journey.legs.map((leg) => ({
          mode: leg.mode,
          route_id: leg.route_id,
          route_short_name: leg.route_short_name,
          stop_id: leg.from_stop_id ?? leg.stop_id,
          stop_name: leg.from_stop_name ?? leg.stop_name,
          depart_time: leg.depart_time,
          arrive_time: leg.arrive_time,
        })),
      });

      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['bookings'] }),
        queryClient.invalidateQueries({ queryKey: ['booking', response.booking_id] }),
        queryClient.invalidateQueries({ queryKey: ['ticket', response.booking_id] }),
      ]);

      if (notificationsEnabled) {
        void scheduleFeedbackReminderNotification({
          bookingId: response.booking_id,
          routeSummary,
          validToIso: response.ticket.valid_to,
        }).catch(() => {});
      }

      router.replace(`/ticket/${response.booking_id}`);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : t('errors.generic'));
    } finally {
      setIsSubmitting(false);
    }
  };

  if (isSubmitting) {
    return <EmptyOrErrorState variant="loading" message={t('booking.confirming')} />;
  }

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
        <Text style={[theme.typography.title, { color: theme.colors.text }]}>
          {t('booking.title')}
        </Text>

        {/* Permanent red demo payment warning — never hideable */}
        <View
          testID="demo-payment-warning"
          style={[
            styles.demoBanner,
            {
              backgroundColor: theme.colors.warningBg,
              borderColor: theme.colors.danger,
              borderRadius: theme.radii.md,
              padding: theme.spacing.md,
            },
          ]}
        >
          <Text style={[theme.typography.heading, { color: theme.colors.danger }]}>
            {t('app.demoPayment')}
          </Text>
        </View>

        <View
          style={[
            styles.card,
            {
              backgroundColor: theme.colors.surface,
              borderColor: theme.colors.border,
              borderRadius: theme.radii.md,
              padding: theme.spacing.md,
            },
          ]}
        >
          <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
            {t('booking.summaryTitle')}
          </Text>
          <Text style={[theme.typography.body, { color: theme.colors.text }]}>
            {routeSummary}
          </Text>
          {firstLeg ? (
            <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
              {formatIstTime(firstLeg.depart_time, language)} →{' '}
              {formatIstTime(lastLeg?.arrive_time ?? firstLeg.arrive_time, language)} ·{' '}
              {formatDurationMin(metrics.time_min_p50, language)}
            </Text>
          ) : null}
        </View>

        <View
          style={[
            styles.card,
            {
              backgroundColor: theme.colors.surface,
              borderColor: theme.colors.border,
              borderRadius: theme.radii.md,
              padding: theme.spacing.md,
            },
          ]}
        >
          <View style={styles.rowBetween}>
            <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
              {t('booking.passengersLabel')}
            </Text>
            <View style={styles.stepper}>
              <Pressable
                testID="passenger-minus"
                accessibilityRole="button"
                accessibilityLabel={t('booking.decreasePassengers')}
                disabled={passengers <= MIN_PASSENGERS}
                onPress={() => setPassengers((p) => Math.max(MIN_PASSENGERS, p - 1))}
                style={[
                  styles.stepBtn,
                  {
                    borderColor: theme.colors.border,
                    backgroundColor:
                      passengers <= MIN_PASSENGERS
                        ? theme.colors.surfaceElevated
                        : theme.colors.surface,
                    borderRadius: theme.radii.sm,
                  },
                ]}
              >
                <Text style={[theme.typography.heading, { color: theme.colors.text }]}>−</Text>
              </Pressable>
              <Text
                testID="passenger-count"
                style={[
                  theme.typography.heading,
                  { color: theme.colors.text, minWidth: 28, textAlign: 'center' },
                ]}
              >
                {passengers}
              </Text>
              <Pressable
                testID="passenger-plus"
                accessibilityRole="button"
                accessibilityLabel={t('booking.increasePassengers')}
                disabled={passengers >= MAX_PASSENGERS}
                onPress={() => setPassengers((p) => Math.min(MAX_PASSENGERS, p + 1))}
                style={[
                  styles.stepBtn,
                  {
                    borderColor: theme.colors.border,
                    backgroundColor:
                      passengers >= MAX_PASSENGERS
                        ? theme.colors.surfaceElevated
                        : theme.colors.surface,
                    borderRadius: theme.radii.sm,
                  },
                ]}
              >
                <Text style={[theme.typography.heading, { color: theme.colors.text }]}>+</Text>
              </Pressable>
            </View>
          </View>
        </View>

        <View
          style={[
            styles.card,
            {
              backgroundColor: theme.colors.surface,
              borderColor: theme.colors.border,
              borderRadius: theme.radii.md,
              padding: theme.spacing.md,
            },
          ]}
        >
          <View style={styles.rowBetween}>
            <Text style={[theme.typography.label, { color: theme.colors.text }]}>
              {t('booking.costLabel')}
            </Text>
            <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
              {formatInr(metrics.total_cost_inr, metrics.cost_is_estimate, language)}
            </Text>
          </View>
          <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
            {t('booking.fareEstimateNote')}
          </Text>
          <View style={[styles.rowBetween, { marginTop: theme.spacing.xs }]}>
            <Text style={[theme.typography.label, { color: theme.colors.text }]}>
              {t('booking.paymentTitle')}
            </Text>
            <Text style={[theme.typography.label, { color: theme.colors.danger }]}>
              {t('booking.paymentMethodDemo')}
            </Text>
          </View>
        </View>

        {errorMessage ? (
          <View
            style={[
              styles.errorCard,
              {
                backgroundColor: theme.colors.warningBg,
                borderColor: theme.colors.danger,
                borderRadius: theme.radii.md,
                padding: theme.spacing.md,
              },
            ]}
          >
            <Text style={[theme.typography.label, { color: theme.colors.danger }]}>
              {t('booking.errorTitle')}
            </Text>
            <Text style={[theme.typography.caption, { color: theme.colors.text }]}>
              {errorMessage}
            </Text>
          </View>
        ) : null}

        <Pressable
          testID="confirm-demo-booking"
          accessibilityRole="button"
          onPress={() => void handleConfirm()}
          style={[
            styles.confirmBtn,
            {
              backgroundColor: theme.colors.primary,
              borderRadius: theme.radii.md,
              paddingVertical: theme.spacing.md,
              paddingHorizontal: theme.spacing.lg,
            },
          ]}
        >
          <Text style={[theme.typography.heading, { color: theme.colors.primaryText }]}>
            {t('booking.confirmButton')}
          </Text>
        </Pressable>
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
  demoBanner: {
    borderWidth: 2,
    alignItems: 'center',
  },
  card: {
    borderWidth: 1,
    gap: 8,
  },
  rowBetween: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: 12,
  },
  stepper: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
  },
  stepBtn: {
    width: 44,
    height: 44,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
  errorCard: {
    borderWidth: 1,
    gap: 4,
  },
  confirmBtn: {
    minHeight: 48,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
