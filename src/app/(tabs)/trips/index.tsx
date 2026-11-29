import { useQuery } from '@tanstack/react-query';
import { router } from 'expo-router';
import React from 'react';
import { useTranslation } from 'react-i18next';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { listBookings } from '@/api';
import { EmptyOrErrorState } from '@/components/EmptyOrErrorState';
import { usePrefsStore } from '@/store/prefs';
import { useAppTheme } from '@/theme';
import type { BookingDetail } from '@/types';
import { formatInr } from '@/utils/format';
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

  const { data, isLoading, isError, refetch } = useQuery<TripsQueryResult>({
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
    return <EmptyOrErrorState variant="loading" message={t('trips.loading')} />;
  }

  if (isError) {
    return (
      <EmptyOrErrorState
        variant="error"
        title={t('trips.errorTitle')}
        message={t('errors.generic')}
        actionLabel={t('common.retry')}
        onAction={() => void refetch()}
      />
    );
  }

  const bookings = data?.bookings ?? [];
  if (bookings.length === 0) {
    return (
      <EmptyOrErrorState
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
    <View
      key={booking.booking_id}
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
      <Pressable
        testID={`trip-card-${booking.booking_id}`}
        accessibilityRole="button"
        onPress={() => router.push(`/ticket/${booking.booking_id}`)}
        style={styles.cardBodyPressable}
      >
        <View style={styles.rowBetween}>
          <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
            {booking.booking_id}
          </Text>
          <View
            style={[
              styles.statusBadge,
              {
                backgroundColor: theme.colors.surfaceElevated,
                borderRadius: theme.radii.sm,
              },
            ]}
          >
            <Text
              style={[
                theme.typography.caption,
                { color: allowLiveTrip ? theme.colors.primary : theme.colors.textMuted },
              ]}
            >
              {renderStatusLabel(booking.status)}
            </Text>
          </View>
        </View>

        <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
          {booking.route_summary}
        </Text>

        <View style={styles.rowBetween}>
          <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
            {formatIstTime(booking.depart_time, language)}
          </Text>
          <Text style={[theme.typography.label, { color: theme.colors.text }]}>
            {formatInr(booking.total_cost_inr, false, language)}
          </Text>
        </View>
      </Pressable>

      <View style={styles.actionsRow}>
        <Pressable
          accessibilityRole="button"
          onPress={() => router.push(`/ticket/${booking.booking_id}`)}
          style={[
            styles.actionBtn,
            {
              borderColor: theme.colors.border,
              backgroundColor: theme.colors.surface,
              borderRadius: theme.radii.sm,
            },
          ]}
        >
          <Text style={[theme.typography.caption, { color: theme.colors.text }]}>
            {t('trips.openTicket')}
          </Text>
        </Pressable>

        {allowLiveTrip ? (
          <Pressable
            accessibilityRole="button"
            onPress={() => router.push(`/trip/${booking.booking_id}`)}
            style={[
              styles.actionBtn,
              {
                borderColor: theme.colors.primary,
                backgroundColor: theme.colors.surfaceElevated,
                borderRadius: theme.radii.sm,
              },
            ]}
          >
            <Text style={[theme.typography.caption, { color: theme.colors.primary }]}>
              {t('trips.openActiveTrip')}
            </Text>
          </Pressable>
        ) : null}

        {!booking.has_feedback ? (
          <Pressable
            testID={`rate-ride-${booking.booking_id}`}
            accessibilityRole="button"
            onPress={() => router.push(`/feedback/${booking.booking_id}`)}
            style={[
              styles.actionBtn,
              {
                borderColor: theme.colors.primary,
                backgroundColor: theme.colors.primary,
                borderRadius: theme.radii.sm,
              },
            ]}
          >
            <Text style={[theme.typography.caption, { color: theme.colors.primaryText }]}>
              {t('trips.rateThisRide')}
            </Text>
          </Pressable>
        ) : (
          <Text style={[theme.typography.caption, { color: theme.colors.success }]}>
            {t('trips.feedbackDone')}
          </Text>
        )}
      </View>
    </View>
  );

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
          {t('trips.title')}
        </Text>

        {data?.fromCache ? (
          <View
            style={[
              styles.offlineBanner,
              {
                backgroundColor: theme.colors.warningBg,
                borderColor: theme.colors.warningBorder,
                borderRadius: theme.radii.sm,
                padding: theme.spacing.sm,
              },
            ]}
          >
            <Text style={[theme.typography.caption, { color: theme.colors.warningText }]}>
              {t('trips.offlineBanner')}
            </Text>
          </View>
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
  offlineBanner: {
    borderWidth: 1,
  },
  card: {
    borderWidth: 1,
    gap: 8,
  },
  cardBodyPressable: {
    gap: 6,
  },
  rowBetween: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: 8,
  },
  statusBadge: {
    paddingHorizontal: 8,
    paddingVertical: 3,
  },
  actionsRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: 8,
    marginTop: 4,
  },
  actionBtn: {
    borderWidth: 1,
    minHeight: 36,
    paddingHorizontal: 10,
    justifyContent: 'center',
  },
});
