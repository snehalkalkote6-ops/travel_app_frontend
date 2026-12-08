import { useQuery } from '@tanstack/react-query';
import { router, useLocalSearchParams } from 'expo-router';
import React from 'react';
import { useTranslation } from 'react-i18next';
import { ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { getBooking } from '@/api';
import { BookingSuccessCheck } from '@/components/BookingSuccessCheck';
import { Card } from '@/components/Card';
import { EmptyState } from '@/components/EmptyState';
import { LoadingSkeleton } from '@/components/LoadingSkeleton';
import { PrimaryButton } from '@/components/PrimaryButton';
import { QrTicket } from '@/components/QrTicket';
import { ScreenHeader } from '@/components/ScreenHeader';
import { SecondaryButton } from '@/components/SecondaryButton';
import { usePrefsStore } from '@/store/prefs';
import { useAppTheme } from '@/theme';
import type { BookingDetail } from '@/types';
import {
  cacheBookingDetail,
  getBookingClientMeta,
  getCachedBooking,
  getCachedBookingsList,
  mergeBookingWithClientMeta,
  type PassengerInfo,
} from '@/utils/ticketCache';

interface TicketQueryResult {
  detail: BookingDetail;
  passengerDetails: PassengerInfo[];
  unitCostInr?: number;
  fromCache: boolean;
}

export default function TicketScreen() {
  const { t } = useTranslation();
  const theme = useAppTheme();
  const language = usePrefsStore((s) => s.language);
  const { bookingId } = useLocalSearchParams<{ bookingId?: string }>();
  const resolvedBookingId = bookingId ?? 'b_pun_001';

  const { data, isLoading, isError, refetch } = useQuery<TicketQueryResult>({
    queryKey: ['ticket', resolvedBookingId],
    networkMode: 'always',
    queryFn: async () => {
      const [clientMeta, cachedList] = await Promise.all([
        getBookingClientMeta(resolvedBookingId),
        getCachedBookingsList(),
      ]);
      const summaryMatch = cachedList.find((b) => b.booking_id === resolvedBookingId);

      if (typeof navigator !== 'undefined' && navigator.onLine === false) {
        const cachedOffline = await getCachedBooking(resolvedBookingId);
        if (cachedOffline) {
          const merged = mergeBookingWithClientMeta(
            cachedOffline,
            clientMeta,
            summaryMatch?.passengers
          );
          return { ...merged, fromCache: true };
        }
      }
      try {
        const detail = await getBooking(resolvedBookingId);
        await cacheBookingDetail(detail);
        const merged = mergeBookingWithClientMeta(
          detail,
          clientMeta,
          summaryMatch?.passengers
        );
        return { ...merged, fromCache: false };
      } catch (err) {
        const cached = await getCachedBooking(resolvedBookingId);
        if (cached) {
          const merged = mergeBookingWithClientMeta(
            cached,
            clientMeta,
            summaryMatch?.passengers
          );
          return { ...merged, fromCache: true };
        }
        throw err;
      }
    },
    retry: false,
  });

  if (isLoading) {
    return <LoadingSkeleton variant="screen" message={t('ticket.loading')} />;
  }

  if (isError || !data) {
    return (
      <EmptyState
        variant="error"
        title={t('ticket.notFoundTitle')}
        message={t('ticket.notFoundMessage')}
        actionLabel={t('common.tryAgain')}
        onAction={() => void refetch()}
      />
    );
  }

  const { detail, passengerDetails, unitCostInr, fromCache } = data;
  const isConfirmedStatus =
    detail.status.toLowerCase() === 'confirmed' ||
    detail.status.toLowerCase() === 'upcoming';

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
          <ScreenHeader title={t('ticket.title')} />

          {isConfirmedStatus && !fromCache ? <BookingSuccessCheck /> : null}

          {fromCache ? (
            <Card testID="ticket-offline-banner" variant="warning" padding="sm">
              <Text style={[theme.typography.caption, { color: theme.colors.warningText }]}>
                {t('ticket.offlineNotice')}
              </Text>
            </Card>
          ) : null}

          <QrTicket
            bookingId={detail.booking_id}
            ticket={detail.ticket}
            totalCostInr={detail.total_cost_inr}
            unitCostInr={unitCostInr}
            language={language}
            routeSummary={detail.route_summary}
            passengers={detail.passengers}
            passengerDetails={passengerDetails}
            status={detail.status}
          />

          <View style={{ gap: theme.spacing.sm }}>
            <PrimaryButton
              label={t('ticket.trackTripButton')}
              onPress={() => router.push(`/trip/${detail.booking_id}`)}
            />

            <SecondaryButton
              label={t('ticket.viewTripsButton')}
              size="lg"
              onPress={() => router.navigate('/trips')}
            />

            <SecondaryButton
              label={t('ticket.planAnotherButton')}
              size="lg"
              onPress={() => router.navigate('/plan')}
            />
          </View>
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
});
