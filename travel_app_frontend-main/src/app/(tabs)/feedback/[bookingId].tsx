import { useQuery, useQueryClient } from '@tanstack/react-query';
import { router, useLocalSearchParams } from 'expo-router';
import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { getBooking, submitFeedback } from '@/api';
import { Badge } from '@/components/Badge';
import { Card } from '@/components/Card';
import { Chip } from '@/components/Chip';
import { EmptyState } from '@/components/EmptyState';
import { LoadingSkeleton } from '@/components/LoadingSkeleton';
import { PrimaryButton } from '@/components/PrimaryButton';
import { ScreenHeader } from '@/components/ScreenHeader';
import { useAppTheme } from '@/theme';
import {
  buildFeedbackPayload,
  type FeedbackCrowdChoice,
} from '@/utils/feedbackPayload';
import { getFriendlyErrorMessage } from '@/utils/friendlyError';

const CROWD_BUTTONS: Array<{ value: FeedbackCrowdChoice; labelKey: string }> = [
  { value: 'Empty', labelKey: 'feedback.crowdEmpty' },
  { value: 'Seats', labelKey: 'feedback.crowdSeats' },
  { value: 'Standing', labelKey: 'feedback.crowdStanding' },
  { value: 'Packed', labelKey: 'feedback.crowdPacked' },
];

export default function FeedbackScreen() {
  const { t } = useTranslation();
  const theme = useAppTheme();
  const queryClient = useQueryClient();
  const { bookingId } = useLocalSearchParams<{ bookingId?: string }>();
  const resolvedBookingId = bookingId ?? 'b_pun_001';

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['booking', resolvedBookingId],
    queryFn: () => getBooking(resolvedBookingId),
    retry: false,
  });

  const [selectedCrowdByLeg, setSelectedCrowdByLeg] = useState<
    Record<number, FeedbackCrowdChoice>
  >({});
  const [submittedByLeg, setSubmittedByLeg] = useState<Record<number, boolean>>({});
  const [ratingSent, setRatingSent] = useState(false);
  const [stars, setStars] = useState<number | undefined>(undefined);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitted, setSubmitted] = useState(false);

  if (isLoading) {
    return <LoadingSkeleton variant="screen" message={t('feedback.loading')} />;
  }

  if (isError) {
    return (
      <EmptyState
        variant="error"
        title={t('feedback.errorTitle')}
        message={getFriendlyErrorMessage(error, t)}
        actionLabel={t('common.tryAgain')}
        onAction={() => void refetch()}
      />
    );
  }

  if (isSubmitting) {
    return <LoadingSkeleton variant="screen" message={t('feedback.submitting')} />;
  }

  if (submitError) {
    return (
      <EmptyState
        variant="error"
        title={t('feedback.submitErrorTitle')}
        message={submitError}
        actionLabel={t('common.tryAgain')}
        onAction={() => setSubmitError(null)}
      />
    );
  }

  if (submitted) {
    return (
      <EmptyState
        testID="feedback-thank-you"
        variant="empty"
        title={t('feedback.thankYouTitle')}
        message={t('feedback.thankYouBody')}
        actionLabel={t('feedback.backToPlan')}
        onAction={() => router.replace('/plan')}
      />
    );
  }

  const busLegs = (data?.legs ?? []).filter((leg) => leg.mode === 'bus');

  if (busLegs.length === 0) {
    return (
      <EmptyState
        variant="empty"
        title={t('feedback.emptyTitle')}
        message={t('feedback.emptyBody')}
        actionLabel={t('feedback.backToPlan')}
        onAction={() => router.replace('/plan')}
      />
    );
  }

  const handleTwoTapSubmit = async (legIndex: number, couldBoard: boolean) => {
    const leg = busLegs[legIndex];
    const crowd = selectedCrowdByLeg[legIndex];
    if (!leg || !crowd || submittedByLeg[legIndex]) return;

    const includeRating = !ratingSent && stars !== undefined;
    const payload = buildFeedbackPayload({
      routeId: leg.route_id ?? 'PUN:route_unknown',
      stopId: leg.stop_id ?? 'PUN:stop_unknown',
      time: leg.depart_time,
      crowd,
      couldBoard,
      bookingId: includeRating ? resolvedBookingId : undefined,
      stars: includeRating ? stars : undefined,
    });

    setIsSubmitting(true);
    setSubmitError(null);
    try {
      await submitFeedback(payload);
      if (includeRating) {
        setRatingSent(true);
      }
      const nextSubmittedByLeg = { ...submittedByLeg, [legIndex]: true };
      setSubmittedByLeg(nextSubmittedByLeg);
      const allLegsSubmitted = busLegs.every((_, idx) => Boolean(nextSubmittedByLeg[idx]));
      if (allLegsSubmitted) {
        await queryClient.invalidateQueries({ queryKey: ['bookings'] });
        setSubmitted(true);
      }
    } catch (err) {
      setSubmitError(getFriendlyErrorMessage(err, t));
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <SafeAreaView style={[styles.safe, { backgroundColor: theme.colors.background }]}>
      <ScrollView contentContainerStyle={[styles.scroll, { padding: theme.spacing.lg }]}>
        <View style={styles.inner}>
          <ScreenHeader title={t('feedback.title')} subtitle={t('feedback.subtitle')} />

          <View style={{ gap: theme.spacing.xs }}>
            <Text style={[theme.typography.label, { color: theme.colors.textSecondary }]}>
              {t('feedback.ratingLabel')}
            </Text>
            <View style={styles.starsRow}>
              {[1, 2, 3, 4, 5].map((n) => {
                const active = stars === n;
                return (
                  <Chip
                    key={n}
                    testID={`feedback-star-${n}`}
                    label={`${n} ★`}
                    selected={active}
                    onPress={() => setStars(active ? undefined : n)}
                  />
                );
              })}
            </View>
          </View>

          {busLegs.map((leg, index) => {
            const selectedCrowd = selectedCrowdByLeg[index];
            const legSubmitted = Boolean(submittedByLeg[index]);
            return (
              <Card
                key={`${leg.route_id ?? 'bus'}-${index}`}
                variant={legSubmitted ? 'success' : 'default'}
                padding="lg"
                style={styles.legCard}
              >
                <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
                  {t('feedback.busLegLabel', {
                    route: leg.route_short_name ?? leg.route_id ?? 'Bus',
                  })}
                </Text>
                <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
                  {t('feedback.stopLabel', { stop: leg.stop_name ?? leg.stop_id ?? '' })}
                </Text>

                {legSubmitted ? (
                  <Badge
                    testID={`feedback-leg-submitted-${index}`}
                    label={t('trips.feedbackDone')}
                    variant="success"
                  />
                ) : (
                  <>
                    {/* Tap 1: Choose crowd level */}
                    <View style={styles.crowdGrid}>
                      {CROWD_BUTTONS.map((btn) => {
                        const active = selectedCrowd === btn.value;
                        return (
                          <Pressable
                            key={btn.value}
                            testID={`feedback-crowd-${index}-${btn.value}`}
                            accessibilityRole="button"
                            onPress={() =>
                              setSelectedCrowdByLeg((prev) => ({
                                ...prev,
                                [index]: btn.value,
                              }))
                            }
                            style={[
                              styles.crowdBtn,
                              {
                                minHeight: theme.minTapTarget,
                                backgroundColor: active
                                  ? theme.colors.primary
                                  : theme.colors.surfaceElevated,
                                borderColor: active ? theme.colors.primary : theme.colors.border,
                                borderRadius: theme.radii.card,
                              },
                            ]}
                          >
                            <Text
                              style={[
                                theme.typography.heading,
                                {
                                  color: active ? theme.colors.primaryText : theme.colors.text,
                                  textAlign: 'center',
                                },
                              ]}
                            >
                              {t(btn.labelKey)}
                            </Text>
                          </Pressable>
                        );
                      })}
                    </View>

                    {/* Tap 2: Could you board? Yes/No immediately submits */}
                    <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                      {t('feedback.couldBoardQuestion')}
                    </Text>
                    <View style={styles.boardRow}>
                      <PrimaryButton
                        testID={`feedback-board-yes-${index}`}
                        label={t('common.yes')}
                        variant="success"
                        disabled={!selectedCrowd}
                        onPress={() => void handleTwoTapSubmit(index, true)}
                        style={{ flex: 1 }}
                      />

                      <PrimaryButton
                        testID={`feedback-board-no-${index}`}
                        label={t('common.no')}
                        variant="danger"
                        disabled={!selectedCrowd}
                        onPress={() => void handleTwoTapSubmit(index, false)}
                        style={{ flex: 1 }}
                      />
                    </View>
                  </>
                )}
              </Card>
            );
          })}
        </View>
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: {
    flex: 1,
  },
  scroll: {
    flexGrow: 1,
  },
  inner: {
    maxWidth: 540,
    width: '100%',
    alignSelf: 'center',
    gap: 16,
    paddingBottom: 24,
  },
  starsRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 8,
  },
  legCard: {
    gap: 12,
  },
  crowdGrid: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 10,
  },
  crowdBtn: {
    flexGrow: 1,
    minWidth: '45%',
    maxWidth: '49%',
    borderWidth: 1,
    paddingVertical: 18,
    paddingHorizontal: 10,
    alignItems: 'center',
    justifyContent: 'center',
  },
  boardRow: {
    flexDirection: 'row',
    gap: 10,
  },
});
