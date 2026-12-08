import { useQuery } from '@tanstack/react-query';
import { router } from 'expo-router';
import React from 'react';
import { useTranslation } from 'react-i18next';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { listBookings } from '@/api';
import { Badge } from '@/components/Badge';
import { Card } from '@/components/Card';
import { EmptyState } from '@/components/EmptyState';
import { LoadingSkeleton } from '@/components/LoadingSkeleton';
import { PrimaryButton } from '@/components/PrimaryButton';
import { ScreenHeader } from '@/components/ScreenHeader';
import { SecondaryButton } from '@/components/SecondaryButton';
import { usePrefsStore } from '@/store/prefs';
import { useAppTheme } from '@/theme';
import type { BookingDetail } from '@/types';
import { formatInr } from '@/utils/format';
import { getFriendlyErrorMessage } from '@/utils/friendlyError';
import { cacheBookingsList, getCachedBookingsList } from '@/utils/ticketCache';
import { formatIstTime } from '@/utils/time';

interface TripsQueryResult {
  bookings: BookingDetail[];
  fromCache: boolean;
}

function isUpcomingStatus(status: string): boolean {
  const s = status.toLowerCase();
  return s === 'upcoming' || s === 'confirmed' || s === 'active';
}

export default function TripsScreen() {
  const { t } = useTranslation();
  const theme = useAppTheme();
  const language = usePrefsStore((s) => s.language);

  const { data, isLoading, isError, error, refetch } = useQuery<TripsQueryResult>({
    queryKey: ['bookings'],
    networkMode: 'always',
    queryFn: async () => {
      try {
        const res = await listBookings();
        await cacheBookingsList(res.bookings);
        return { bookings: res.bookings, fromCache: false };
      } catch (err) {
        const cached = await getCachedBookingsList();
        if (cached.length > 0) {
          return { bookings: cached, fromCache: true };
        }
        throw err;
      }
    },
    retry: false,
  });

  if (isLoading) {
    return <LoadingSkeleton variant="list" message={t('trips.loading')} />;
  }

  if (isError) {
    return (
      <EmptyState
        variant="error"
        title={t('trips.errorTitle')}
        message={getFriendlyErrorMessage(error, t)}
        actionLabel={t('common.tryAgain')}
        onAction={() => void refetch()}
      />
    );
  }

  const bookings = data?.bookings ?? [];
  if (bookings.length === 0) {
    return (
      <EmptyState
        variant="empty"
        title={t('trips.emptyTitle')}
        message={t('trips.emptyMessage')}
        actionLabel={t('trips.planTripButton')}
        onAction={() => router.navigate('/plan')}
      />
    );
  }

  const upcoming = bookings.filter((b) => isUpcomingStatus(b.status));
  const past = bookings.filter((b) => !isUpcomingStatus(b.status));

  const renderStatusLabel = (status: string) => {
    const s = status.toLowerCase();
    if (s === 'upcoming') return t('trips.statusUpcoming');
    if (s === 'confirmed') return t('trips.statusConfirmed');
    if (s === 'completed') return t('trips.statusCompleted');
    return status;
  };

  const renderBookingCard = (booking: BookingDetail, allowLiveTrip: boolean) => (
    <Card key={booking.booking_id} padding="md" style={styles.card}>
      <Pressable
        testID={`trip-card-${booking.booking_id}`}
        accessibilityRole="button"
        onPress={() => router.push(`/ticket/${booking.booking_id}`)}
        style={styles.cardBodyPressable}
      >
        <View style={styles.rowBetween}>
          <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
            {booking.booking_id}
          </Text>
          <Badge
            label={renderStatusLabel(booking.status)}
            variant={allowLiveTrip ? 'primary' : 'neutral'}
          />
        </View>

        <Text style={[theme.typography.heading, { color: theme.colors.text, flexShrink: 1 }]}>
          {booking.route_summary}
        </Text>

        <View style={styles.rowBetween}>
          <Text
            style={[
              theme.typography.caption,
              { color: theme.colors.textSecondary, flexShrink: 1 },
            ]}
          >
            {formatIstTime(booking.depart_time, language)}
          </Text>
          <Text style={[theme.typography.label, { color: theme.colors.text }]}>
            {formatInr(booking.total_cost_inr, false, language)}
          </Text>
        </View>
      </Pressable>

      <View style={styles.actionsRow}>
        <SecondaryButton
          label={t('trips.openTicket')}
          onPress={() => router.push(`/ticket/${booking.booking_id}`)}
        />

        {allowLiveTrip ? (
          <SecondaryButton
            label={t('trips.openActiveTrip')}
            variant="primary"
            onPress={() => router.push(`/trip/${booking.booking_id}`)}
          />
        ) : null}

        {!booking.has_feedback ? (
          <PrimaryButton
            testID={`rate-ride-${booking.booking_id}`}
            label={t('trips.rateThisRide')}
            size="md"
            onPress={() => router.push(`/feedback/${booking.booking_id}`)}
          />
        ) : (
          <Badge label={t('trips.feedbackDone')} variant="success" />
        )}
      </View>
    </Card>
  );

  return (
    <SafeAreaView
      edges={['bottom']}
      style={[styles.safe, { backgroundColor: theme.colors.background }]}
    >
      <ScrollView
        contentContainerStyle={[styles.content, { padding: theme.spacing.lg }]}
      >
        <View style={[styles.inner, { gap: theme.spacing.md }]}>
          <ScreenHeader title={t('trips.title')} />

          {data?.fromCache ? (
            <Card variant="warning" padding="sm">
              <Text style={[theme.typography.caption, { color: theme.colors.warningText }]}>
                {t('trips.offlineBanner')}
              </Text>
            </Card>
          ) : null}

          {upcoming.length > 0 ? (
            <View style={{ gap: theme.spacing.sm }}>
              <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
                {t('trips.upcomingSection')}
              </Text>
              {upcoming.map((item) => renderBookingCard(item, true))}
            </View>
          ) : null}

          {past.length > 0 ? (
            <View style={{ gap: theme.spacing.sm }}>
              <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
                {t('trips.pastSection')}
              </Text>
              {past.map((item) => renderBookingCard(item, false))}
            </View>
          ) : null}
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
  },
  card: {
    gap: 8,
  },
  cardBodyPressable: {
    gap: 6,
    minHeight: 48,
    justifyContent: 'center',
  },
  rowBetween: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: 8,
  },
  actionsRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: 8,
    marginTop: 4,
  },
});
