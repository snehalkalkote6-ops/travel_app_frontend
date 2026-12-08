import { useQuery } from '@tanstack/react-query';
import { router, useLocalSearchParams } from 'expo-router';
import React from 'react';
import { useTranslation } from 'react-i18next';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { getBooking } from '@/api';
import { EmptyOrErrorState } from '@/components/EmptyOrErrorState';
import { QrTicket } from '@/components/QrTicket';
import { usePrefsStore } from '@/store/prefs';
import { useAppTheme } from '@/theme';
import type { BookingDetail } from '@/types';
import { cacheBookingDetail, getCachedBooking } from '@/utils/ticketCache';

interface TicketQueryResult {
  detail: BookingDetail;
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
      if (typeof navigator !== 'undefined' && navigator.onLine === false) {
        const cachedOffline = await getCachedBooking(resolvedBookingId);
        if (cachedOffline) {
          return { detail: cachedOffline, fromCache: true };
        }
      }
      try {
        const detail = await getBooking(resolvedBookingId);
        await cacheBookingDetail(detail);
        return { detail, fromCache: false };
      } catch (err) {
        const cached = await getCachedBooking(resolvedBookingId);
        if (cached) {
          return { detail: cached, fromCache: true };
        }
        throw err;
      }
    },
    retry: false,
  });

  if (isLoading) {
    return <EmptyOrErrorState variant="loading" message={t('ticket.loading')} />;
  }

  if (isError || !data) {
    return (
      <EmptyOrErrorState
        variant="error"
        title={t('ticket.notFoundTitle')}
        message={t('ticket.notFoundMessage')}
        actionLabel={t('common.retry')}
        onAction={() => void refetch()}
      />
    );
  }

  const { detail, fromCache } = data;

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
          {t('ticket.title')}
        </Text>

        {fromCache ? (
          <View
            testID="ticket-offline-banner"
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
              {t('ticket.offlineNotice')}
            </Text>
          </View>
        ) : null}

        <QrTicket
          bookingId={detail.booking_id}
          ticket={detail.ticket}
          totalCostInr={detail.total_cost_inr}
          language={language}
          routeSummary={detail.route_summary}
          passengers={detail.passengers}
          status={detail.status}
        />

        <View style={{ gap: theme.spacing.sm }}>
          <Pressable
            accessibilityRole="button"
            onPress={() => router.push(`/trip/${detail.booking_id}`)}
            style={[
              styles.primaryBtn,
              {
                backgroundColor: theme.colors.primary,
                borderRadius: theme.radii.md,
                paddingVertical: theme.spacing.md,
              },
            ]}
          >
            <Text style={[theme.typography.heading, { color: theme.colors.primaryText }]}>
              {t('ticket.trackTripButton')}
            </Text>
          </Pressable>

          <Pressable
            accessibilityRole="button"
            onPress={() => router.navigate('/trips')}
            style={[
              styles.secondaryBtn,
              {
                borderColor: theme.colors.border,
                backgroundColor: theme.colors.surface,
                borderRadius: theme.radii.md,
                paddingVertical: theme.spacing.md,
              },
            ]}
          >
            <Text style={[theme.typography.label, { color: theme.colors.text }]}>
              {t('ticket.viewTripsButton')}
            </Text>
          </Pressable>

          <Pressable
            accessibilityRole="button"
            onPress={() => router.navigate('/plan')}
            style={[
              styles.secondaryBtn,
              {
                borderColor: theme.colors.border,
                backgroundColor: theme.colors.surface,
                borderRadius: theme.radii.md,
                paddingVertical: theme.spacing.md,
              },
            ]}
          >
            <Text style={[theme.typography.label, { color: theme.colors.text }]}>
              {t('ticket.planAnotherButton')}
            </Text>
          </Pressable>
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
  offlineBanner: {
    borderWidth: 1,
  },
  primaryBtn: {
    minHeight: 48,
    alignItems: 'center',
    justifyContent: 'center',
  },
  secondaryBtn: {
    minHeight: 46,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
