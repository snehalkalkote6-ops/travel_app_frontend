import { useQueryClient } from '@tanstack/react-query';
import { router, useLocalSearchParams } from 'expo-router';
import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { createDemoBooking } from '@/api';
import { Card } from '@/components/Card';
import { EmptyState } from '@/components/EmptyState';
import { LoadingSkeleton } from '@/components/LoadingSkeleton';
import { PrimaryButton } from '@/components/PrimaryButton';
import { ScreenHeader } from '@/components/ScreenHeader';
import { env } from '@/config/env';
import { usePlanStore } from '@/store/plan';
import { usePrefsStore } from '@/store/prefs';
import { useAppTheme } from '@/theme';
import { formatInr } from '@/utils/format';
import { getFriendlyErrorMessage } from '@/utils/friendlyError';
import { triggerTapFeedback } from '@/utils/haptics';
import { scheduleFeedbackReminderNotification } from '@/utils/pushNotifications';
import { formatDurationMin, formatIstTime } from '@/utils/time';
import {
  saveBookingTicket,
  type PassengerGender,
  type PassengerInfo,
} from '@/utils/ticketCache';

const MIN_PASSENGERS = 1;
const MAX_PASSENGERS = 6;
const GENDERS: PassengerGender[] = ['male', 'female', 'other'];

interface PassengerFormEntry {
  name: string;
  age: string;
  gender: PassengerGender;
}

function createDefaultPassenger(): PassengerFormEntry {
  return { name: '', age: '', gender: 'male' };
}

function validateAgeString(raw: string): number | undefined | 'invalid' {
  const trimmed = raw.trim();
  if (!trimmed) return undefined;
  if (!/^\d+$/.test(trimmed)) return 'invalid';
  const num = Number(trimmed);
  if (!Number.isInteger(num) || num < 1 || num > 120) return 'invalid';
  return num;
}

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
  const [passengerForms, setPassengerForms] = useState<PassengerFormEntry[]>([
    createDefaultPassenger(),
  ]);
  const [ageErrors, setAgeErrors] = useState<Record<number, string>>({});
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  if (!lastResponse || !recommendation) {
    return (
      <EmptyState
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

  const unitFareInr = Math.round(metrics.total_cost_inr);
  const totalFareInr = unitFareInr * passengers;

  const updatePassengerCount = (nextCount: number) => {
    const clamped = Math.max(MIN_PASSENGERS, Math.min(MAX_PASSENGERS, nextCount));
    triggerTapFeedback();
    setPassengers(clamped);
    setPassengerForms((prev) => {
      const next = prev.slice(0, clamped);
      while (next.length < clamped) {
        next.push(createDefaultPassenger());
      }
      return next;
    });
    setAgeErrors((prev) => {
      const next: Record<number, string> = {};
      for (const [k, v] of Object.entries(prev)) {
        const idx = Number(k);
        if (idx < clamped) next[idx] = v;
      }
      return next;
    });
  };

  const updatePassengerField = (
    index: number,
    patch: Partial<PassengerFormEntry>
  ) => {
    setPassengerForms((prev) =>
      prev.map((item, i) => (i === index ? { ...item, ...patch } : item))
    );
    if (patch.age !== undefined) {
      const check = validateAgeString(patch.age);
      setAgeErrors((prev) => {
        const next = { ...prev };
        if (check === 'invalid') {
          next[index] = t('booking.passengerAgeInvalid', { index: index + 1 });
        } else {
          delete next[index];
        }
        return next;
      });
    }
  };

  const handleConfirm = async () => {
    const nextAgeErrors: Record<number, string> = {};
    const parsedDetails: PassengerInfo[] = [];

    for (let i = 0; i < passengers; i += 1) {
      const entry = passengerForms[i] ?? createDefaultPassenger();
      const parsedAge = validateAgeString(entry.age);
      if (parsedAge === 'invalid') {
        nextAgeErrors[i] = t('booking.passengerAgeInvalid', { index: i + 1 });
      } else {
        parsedDetails.push({
          ...(entry.name.trim() ? { name: entry.name.trim() } : {}),
          ...(parsedAge !== undefined ? { age: parsedAge } : {}),
          gender: entry.gender,
        });
      }
    }

    if (Object.keys(nextAgeErrors).length > 0) {
      setAgeErrors(nextAgeErrors);
      return;
    }

    setIsSubmitting(true);
    setErrorMessage(null);
    try {
      const response = await createDemoBooking({
        journey_id: journey.journey_id,
        request_id: lastResponse.request_id || requestId,
        passengers,
        payment_mode: 'demo',
      });

      const resolvedTotalCost = env.USE_MOCK
        ? totalFareInr
        : response.total_cost_inr || totalFareInr;

      await saveBookingTicket(response, {
        routeSummary,
        departTime: firstLeg?.depart_time ?? response.ticket.valid_from,
        passengers,
        passengerDetails: parsedDetails,
        unitCostInr: unitFareInr,
        totalCostInr: resolvedTotalCost,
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
      setErrorMessage(getFriendlyErrorMessage(err, t));
    } finally {
      setIsSubmitting(false);
    }
  };

  if (isSubmitting) {
    return <LoadingSkeleton variant="screen" message={t('booking.confirming')} />;
  }

  return (
    <SafeAreaView
      edges={['bottom']}
      style={[styles.safe, { backgroundColor: theme.colors.background }]}
    >
      <ScrollView
        contentContainerStyle={[
          styles.content,
          { padding: theme.spacing.lg, gap: theme.spacing.md },
        ]}
      >
        <View style={styles.inner}>
          <ScreenHeader title={t('booking.title')} />

          {/* Permanent red demo payment warning — never hideable */}
          <Card
            testID="demo-payment-warning"
            variant="danger"
            padding="md"
            style={styles.demoBanner}
          >
            <Text style={[theme.typography.heading, { color: theme.colors.danger }]}>
              {t('app.demoPayment')}
            </Text>
          </Card>

          {/* Summary card */}
          <Card padding="lg" style={styles.summaryCard}>
            <Text style={[theme.typography.label, { color: theme.colors.textSecondary }]}>
              {t('booking.summaryTitle')}
            </Text>
            <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
              {routeSummary}
            </Text>
            {firstLeg ? (
              <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
                {formatIstTime(firstLeg.depart_time, language)} →{' '}
                {formatIstTime(lastLeg?.arrive_time ?? firstLeg.arrive_time, language)} ·{' '}
                {formatDurationMin(metrics.time_min_p50, language)}
              </Text>
            ) : null}

            <View style={[styles.divider, { backgroundColor: theme.colors.border }]} />

            <View style={styles.rowBetween}>
              <Text style={[theme.typography.label, { color: theme.colors.text, flex: 1 }]}>
                {t('booking.passengersLabel')}
              </Text>
              <View style={styles.stepper}>
                <Pressable
                  testID="passenger-minus"
                  accessibilityRole="button"
                  accessibilityLabel={t('booking.decreasePassengers')}
                  disabled={passengers <= MIN_PASSENGERS}
                  onPress={() => updatePassengerCount(passengers - 1)}
                  style={[
                    styles.stepBtn,
                    {
                      borderColor: theme.colors.border,
                      backgroundColor:
                        passengers <= MIN_PASSENGERS
                          ? theme.colors.surfaceElevated
                          : theme.colors.surface,
                      borderRadius: theme.radii.pill,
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
                  onPress={() => updatePassengerCount(passengers + 1)}
                  style={[
                    styles.stepBtn,
                    {
                      borderColor: theme.colors.border,
                      backgroundColor:
                        passengers >= MAX_PASSENGERS
                          ? theme.colors.surfaceElevated
                          : theme.colors.surface,
                      borderRadius: theme.radii.pill,
                    },
                  ]}
                >
                  <Text style={[theme.typography.heading, { color: theme.colors.text }]}>+</Text>
                </Pressable>
              </View>
            </View>

            <View style={[styles.divider, { backgroundColor: theme.colors.border }]} />

            <View style={styles.rowBetween}>
              <View style={{ flex: 1, gap: 2 }}>
                <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                  {t('booking.costLabel')}
                </Text>
                <Text
                  testID="booking-fare-breakdown"
                  style={[theme.typography.caption, { color: theme.colors.textSecondary }]}
                >
                  {passengers === 1
                    ? t('booking.fareBreakdownOne', { unit: unitFareInr, total: totalFareInr })
                    : t('booking.fareBreakdown', {
                        unit: unitFareInr,
                        count: passengers,
                        total: totalFareInr,
                      })}
                </Text>
              </View>
              <Text
                testID="booking-total-fare"
                style={[theme.typography.title, { color: theme.colors.primary }]}
              >
                {formatInr(totalFareInr, metrics.cost_is_estimate, language)}
              </Text>
            </View>

            <View style={[styles.rowBetween, { flexWrap: 'wrap' }]}>
              <Text
                style={[
                  theme.typography.caption,
                  { color: theme.colors.textSecondary, flexShrink: 1 },
                ]}
              >
                {t('booking.paymentTitle')}
              </Text>
              <Text style={[theme.typography.caption, { color: theme.colors.danger }]}>
                {t('booking.paymentMethodDemo')}
              </Text>
            </View>
          </Card>

          {/* Passenger details cards */}
          <Card testID="booking-passenger-details-card" padding="lg" style={styles.summaryCard}>
            <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
              {t('booking.passengerDetailsSection')}
            </Text>

            {Array.from({ length: passengers }, (_, idx) => {
              const entry = passengerForms[idx] ?? createDefaultPassenger();
              const ageErr = ageErrors[idx];
              const pNum = idx + 1;
              return (
                <View
                  key={`pax-${pNum}`}
                  testID={`booking-passenger-form-${pNum}`}
                  style={[
                    styles.passengerBox,
                    {
                      borderColor: theme.colors.border,
                      backgroundColor: theme.colors.background,
                      borderRadius: theme.radii.card,
                      padding: theme.spacing.md,
                    },
                  ]}
                >
                  <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                    {t('booking.passengerItemTitle', { index: pNum })}
                  </Text>

                  <View style={styles.nameAgeRow}>
                    <TextInput
                      testID={`booking-passenger-name-${pNum}`}
                      value={entry.name}
                      onChangeText={(val) => updatePassengerField(idx, { name: val })}
                      placeholder={t('booking.passengerNamePlaceholder')}
                      placeholderTextColor={theme.colors.textSecondary}
                      style={[
                        styles.nameInput,
                        theme.typography.body,
                        {
                          color: theme.colors.text,
                          backgroundColor: theme.colors.surface,
                          borderColor: theme.colors.border,
                          borderRadius: theme.radii.card,
                          paddingHorizontal: theme.spacing.md,
                        },
                      ]}
                    />
                    <TextInput
                      testID={`booking-passenger-age-${pNum}`}
                      value={entry.age}
                      onChangeText={(val) => updatePassengerField(idx, { age: val })}
                      keyboardType="number-pad"
                      placeholder={t('booking.passengerAgePlaceholder')}
                      placeholderTextColor={theme.colors.textSecondary}
                      style={[
                        styles.ageInput,
                        theme.typography.body,
                        {
                          color: theme.colors.text,
                          backgroundColor: theme.colors.surface,
                          borderColor: ageErr ? theme.colors.danger : theme.colors.border,
                          borderRadius: theme.radii.card,
                          paddingHorizontal: theme.spacing.md,
                        },
                      ]}
                    />
                  </View>

                  {ageErr ? (
                    <Text
                      testID={`booking-passenger-age-error-${pNum}`}
                      style={[theme.typography.caption, { color: theme.colors.danger }]}
                    >
                      {ageErr}
                    </Text>
                  ) : null}

                  <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
                    {t('booking.genderLabel')}
                  </Text>
                  <View
                    testID={`booking-passenger-gender-${pNum}`}
                    style={[
                      styles.segmentedRow,
                      {
                        backgroundColor: theme.colors.surfaceElevated,
                        borderColor: theme.colors.border,
                        borderRadius: theme.radii.pill,
                      },
                    ]}
                  >
                    {GENDERS.map((g) => {
                      const active = entry.gender === g;
                      const genderKey =
                        g === 'male'
                          ? 'booking.genderMale'
                          : g === 'female'
                            ? 'booking.genderFemale'
                            : 'booking.genderOther';
                      return (
                        <Pressable
                          key={g}
                          testID={`booking-passenger-gender-${pNum}-${g}`}
                          accessibilityRole="button"
                          accessibilityState={{ selected: active }}
                          onPress={() => {
                            triggerTapFeedback();
                            updatePassengerField(idx, { gender: g });
                          }}
                          style={[
                            styles.segmentBtn,
                            {
                              minHeight: theme.minTapTarget,
                              backgroundColor: active ? theme.colors.primary : 'transparent',
                              borderRadius: theme.radii.pill,
                            },
                          ]}
                        >
                          <Text
                            numberOfLines={1}
                            style={[
                              theme.typography.caption,
                              {
                                color: active ? theme.colors.primaryText : theme.colors.text,
                                textAlign: 'center',
                              },
                            ]}
                          >
                            {t(genderKey)}
                          </Text>
                        </Pressable>
                      );
                    })}
                  </View>
                </View>
              );
            })}
          </Card>

          {errorMessage ? (
            <Card variant="danger" padding="md" style={styles.errorCard}>
              <Text style={[theme.typography.label, { color: theme.colors.danger }]}>
                {t('booking.errorTitle')}
              </Text>
              <Text style={[theme.typography.caption, { color: theme.colors.text }]}>
                {errorMessage}
              </Text>
            </Card>
          ) : null}

          <PrimaryButton
            testID="confirm-demo-booking"
            label={t('booking.confirmButton')}
            onPress={() => void handleConfirm()}
          />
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
    flexGrow: 1,
    paddingBottom: 32,
  },
  inner: {
    maxWidth: 560,
    width: '100%',
    alignSelf: 'center',
    gap: 16,
  },
  demoBanner: {
    borderWidth: 2,
    alignItems: 'center',
  },
  summaryCard: {
    gap: 10,
  },
  divider: {
    height: 1,
    width: '100%',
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
    width: 48,
    height: 48,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
  passengerBox: {
    borderWidth: 1,
    gap: 8,
  },
  nameAgeRow: {
    flexDirection: 'row',
    gap: 8,
  },
  nameInput: {
    flex: 1,
    minWidth: 0,
    minHeight: 48,
    borderWidth: 1,
  },
  ageInput: {
    width: 88,
    minHeight: 48,
    borderWidth: 1,
  },
  segmentedRow: {
    flexDirection: 'row',
    borderWidth: 1,
    padding: 4,
    gap: 4,
  },
  segmentBtn: {
    flex: 1,
    minWidth: 0,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 6,
  },
  errorCard: {
    gap: 4,
  },
});
