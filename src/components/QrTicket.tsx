import React from 'react';
import { useTranslation } from 'react-i18next';
import { StyleSheet, Text, View } from 'react-native';
import QRCode from 'react-native-qrcode-svg';
import { useAppTheme } from '@/theme';
import type { Language, Ticket } from '@/types';
import { formatInr } from '@/utils/format';
import { formatIstTime } from '@/utils/time';

export interface QrTicketProps {
  bookingId: string;
  ticket: Ticket;
  totalCostInr: number;
  language?: Language;
  routeSummary?: string;
  passengers?: number;
  status?: string;
}

/**
 * Displays the demo QR ticket with an unconditional, non-hideable diagonal
 * "Demo ticket" watermark rendered as an integral part of the ticket card.
 */
export function QrTicket({
  bookingId,
  ticket,
  totalCostInr,
  language = 'en',
  routeSummary,
  passengers,
  status,
}: QrTicketProps) {
  const { t } = useTranslation();
  const theme = useAppTheme();

  return (
    <View
      testID="qr-ticket-card"
      style={[
        styles.card,
        {
          backgroundColor: theme.colors.surface,
          borderColor: theme.colors.border,
          borderRadius: theme.radii.lg,
          padding: theme.spacing.lg,
        },
      ]}
    >
      <View style={styles.headerRow}>
        <View style={styles.headerText}>
          <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
            {t('ticket.bookingIdLabel')}
          </Text>
          <Text
            testID="ticket-booking-id"
            style={[theme.typography.heading, { color: theme.colors.text }]}
          >
            {bookingId}
          </Text>
        </View>
        {status ? (
          <View
            style={[
              styles.statusPill,
              {
                backgroundColor: theme.colors.surfaceElevated,
                borderRadius: theme.radii.sm,
                paddingHorizontal: theme.spacing.sm,
                paddingVertical: 4,
              },
            ]}
          >
            <Text style={[theme.typography.caption, { color: theme.colors.primary }]}>
              {status}
            </Text>
          </View>
        ) : null}
      </View>

      {routeSummary ? (
        <Text style={[theme.typography.body, { color: theme.colors.text }]}>{routeSummary}</Text>
      ) : null}

      <View
        style={[
          styles.qrWrapper,
          {
            backgroundColor: '#FFFFFF',
            borderColor: theme.colors.border,
            borderRadius: theme.radii.md,
            padding: theme.spacing.md,
          },
        ]}
      >
        <QRCode value={ticket.qr_payload || bookingId} size={184} />
      </View>

      <View style={styles.metaGrid}>
        <View style={styles.metaItem}>
          <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
            {t('ticket.validFromLabel')}
          </Text>
          <Text style={[theme.typography.label, { color: theme.colors.text }]}>
            {formatIstTime(ticket.valid_from, language)}
          </Text>
        </View>

        <View style={styles.metaItem}>
          <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
            {t('ticket.validToLabel')}
          </Text>
          <Text style={[theme.typography.label, { color: theme.colors.text }]}>
            {formatIstTime(ticket.valid_to, language)}
          </Text>
        </View>

        <View style={styles.metaItem}>
          <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
            {t('ticket.totalCostLabel')}
          </Text>
          <Text
            testID="ticket-total-cost"
            style={[theme.typography.label, { color: theme.colors.text }]}
          >
            {formatInr(totalCostInr, false, language)}
          </Text>
        </View>

        {passengers !== undefined ? (
          <View style={styles.metaItem}>
            <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
              {t('ticket.passengersLabel')}
            </Text>
            <Text style={[theme.typography.label, { color: theme.colors.text }]}>
              {passengers}
            </Text>
          </View>
        ) : null}
      </View>

      <Text
        selectable
        style={[
          theme.typography.caption,
          { color: theme.colors.textMuted, marginTop: theme.spacing.xs },
        ]}
      >
        {ticket.qr_payload}
      </Text>

      {/* Permanent diagonal "Demo ticket" watermark baked directly inside QrTicket */}
      <View
        pointerEvents="none"
        testID="demo-ticket-watermark"
        style={styles.watermarkLayer}
        accessibilityElementsHidden={false}
      >
        <Text
          style={[
            theme.typography.title,
            styles.watermarkText,
            { color: theme.colors.danger },
          ]}
        >
          {t('app.demoTicket')}
        </Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    borderWidth: 1,
    gap: 12,
    overflow: 'hidden',
    position: 'relative',
  },
  headerRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'flex-start',
    gap: 8,
  },
  headerText: {
    flex: 1,
    gap: 2,
  },
  statusPill: {
    alignSelf: 'flex-start',
  },
  qrWrapper: {
    alignSelf: 'center',
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 1,
  },
  metaGrid: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 16,
  },
  metaItem: {
    minWidth: '42%',
    gap: 2,
  },
  watermarkLayer: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    alignItems: 'center',
    justifyContent: 'center',
  },
  watermarkText: {
    opacity: 0.28,
    fontSize: 32,
    letterSpacing: 1,
    textTransform: 'uppercase',
    transform: [{ rotate: '-28deg' }],
    textAlign: 'center',
  },
});
