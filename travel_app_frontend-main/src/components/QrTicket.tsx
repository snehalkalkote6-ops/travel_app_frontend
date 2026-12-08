import React from 'react';
import { useTranslation } from 'react-i18next';
import { StyleSheet, Text, View } from 'react-native';
import QRCode from 'react-native-qrcode-svg';
import { Badge } from '@/components/Badge';
import { Card } from '@/components/Card';
import { useAppTheme } from '@/theme';
import type { Language, Ticket } from '@/types';
import { formatInr } from '@/utils/format';
import { formatIstTime } from '@/utils/time';
import type { PassengerInfo } from '@/utils/ticketCache';

export interface QrTicketProps {
  bookingId: string;
  ticket: Ticket;
  totalCostInr: number;
  unitCostInr?: number;
  language?: Language;
  routeSummary?: string;
  passengers?: number;
  passengerDetails?: PassengerInfo[];
  status?: string;
}

/**
 * Displays a ticket-style card with route, time, fare, passenger details,
 * ticket ID, QR block, and an unconditional, non-hideable "Demo ticket" watermark.
 */
export function QrTicket({
  bookingId,
  ticket,
  totalCostInr,
  unitCostInr,
  language = 'en',
  routeSummary,
  passengers,
  passengerDetails,
  status,
}: QrTicketProps) {
  const { t } = useTranslation();
  const theme = useAppTheme();

  const resolvedCount = passengers ?? (passengerDetails?.length || undefined);
  const roundedTotal = Math.round(totalCostInr);
  const inferredUnit =
    resolvedCount && resolvedCount >= 1
      ? unitCostInr !== undefined && unitCostInr > 0
        ? Math.round(unitCostInr)
        : Math.round(roundedTotal / resolvedCount)
      : undefined;

  const showFareBreakdown =
    resolvedCount !== undefined &&
    resolvedCount >= 1 &&
    inferredUnit !== undefined &&
    inferredUnit * resolvedCount === roundedTotal;

  const renderGenderLabel = (gender: PassengerInfo['gender']) => {
    if (gender === 'female') return t('booking.genderFemale');
    if (gender === 'other') return t('booking.genderOther');
    return t('booking.genderMale');
  };

  return (
    <Card testID="qr-ticket-card" padding="none" style={styles.card}>
      {/* Top ticket stub: ID, status, route, time, fare & passengers */}
      <View style={[styles.section, { padding: theme.spacing.lg }]}>
        <View style={styles.headerRow}>
          <View style={styles.headerText}>
            <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
              {t('ticket.bookingIdLabel')}
            </Text>
            <Text
              testID="ticket-booking-id"
              style={[theme.typography.heading, { color: theme.colors.text }]}
            >
              {bookingId}
            </Text>
          </View>
          <View style={styles.badgesCol}>
            {status ? <Badge label={status} variant="primary" /> : null}
            <Badge label={t('booking.paymentMethodDemo')} variant="danger" />
          </View>
        </View>

        {routeSummary ? (
          <View style={styles.routeBlock}>
            <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
              {t('ticket.routeLabel')}
            </Text>
            <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
              {routeSummary}
            </Text>
          </View>
        ) : null}

        <View style={styles.metaGrid}>
          <View style={styles.metaItem}>
            <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
              {t('ticket.validFromLabel')}
            </Text>
            <Text style={[theme.typography.label, { color: theme.colors.text }]}>
              {formatIstTime(ticket.valid_from, language)}
            </Text>
          </View>

          <View style={styles.metaItem}>
            <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
              {t('ticket.validToLabel')}
            </Text>
            <Text style={[theme.typography.label, { color: theme.colors.text }]}>
              {formatIstTime(ticket.valid_to, language)}
            </Text>
          </View>

          <View style={styles.metaItem}>
            <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
              {t('ticket.totalCostLabel')}
            </Text>
            <Text
              testID="ticket-total-cost"
              style={[theme.typography.heading, { color: theme.colors.primary }]}
            >
              {formatInr(totalCostInr, false, language)}
            </Text>
            {showFareBreakdown ? (
              <Text
                testID="ticket-fare-breakdown"
                style={[theme.typography.caption, { color: theme.colors.textSecondary }]}
              >
                {resolvedCount === 1
                  ? t('booking.fareBreakdownOne', { unit: inferredUnit, total: roundedTotal })
                  : t('booking.fareBreakdown', {
                      unit: inferredUnit,
                      count: resolvedCount,
                      total: roundedTotal,
                    })}
              </Text>
            ) : null}
          </View>

          {resolvedCount !== undefined ? (
            <View style={styles.metaItem}>
              <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
                {t('ticket.passengersLabel')}
              </Text>
              <Text
                testID="ticket-passenger-count"
                style={[theme.typography.label, { color: theme.colors.text }]}
              >
                {resolvedCount}
              </Text>
            </View>
          ) : null}
        </View>

        {passengerDetails && passengerDetails.length > 0 ? (
          <View
            testID="ticket-passenger-list"
            style={[
              styles.passengerListBox,
              {
                borderTopColor: theme.colors.border,
                paddingTop: theme.spacing.sm,
                gap: theme.spacing.xs,
              },
            ]}
          >
            <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
              {t('booking.passengerDetailsSection')}
            </Text>
            {passengerDetails.map((p, idx) => {
              const displayName =
                p.name && p.name.trim().length > 0
                  ? p.name.trim()
                  : t('booking.passengerItemTitle', { index: idx + 1 });
              const ageText =
                p.age !== undefined
                  ? t('ticket.passengerAgeYears', { age: p.age })
                  : t('ticket.passengerAgeNotSet');
              return (
                <View
                  key={`ticket-pax-${idx}`}
                  testID={`ticket-passenger-item-${idx + 1}`}
                  style={styles.passengerItemRow}
                >
                  <Text
                    style={[theme.typography.label, { color: theme.colors.text, flexShrink: 1 }]}
                  >
                    {idx + 1}. {displayName}
                  </Text>
                  <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
                    {renderGenderLabel(p.gender)} · {ageText}
                  </Text>
                </View>
              );
            })}
          </View>
        ) : null}
      </View>

      {/* Perforated ticket divider */}
      <View style={styles.dividerRow}>
        <View
          style={[
            styles.notchLeft,
            { backgroundColor: theme.colors.background, borderColor: theme.colors.border },
          ]}
        />
        <View style={[styles.dashedLine, { borderColor: theme.colors.border }]} />
        <View
          style={[
            styles.notchRight,
            { backgroundColor: theme.colors.background, borderColor: theme.colors.border },
          ]}
        />
      </View>

      {/* Bottom QR stub */}
      <View style={[styles.qrSection, { padding: theme.spacing.lg }]}>
        <View
          style={[
            styles.qrWrapper,
            {
              backgroundColor: theme.colors.qrBackground,
              borderColor: theme.colors.border,
              borderRadius: theme.radii.card,
              padding: theme.spacing.md,
            },
          ]}
        >
          <QRCode value={ticket.qr_payload || bookingId} size={184} />
        </View>

        <Text
          style={[
            theme.typography.caption,
            { color: theme.colors.textSecondary, textAlign: 'center' },
          ]}
        >
          {t('ticket.scanNote')}
        </Text>

        <Text
          selectable
          style={[
            theme.typography.caption,
            { color: theme.colors.textSecondary, textAlign: 'center' },
          ]}
        >
          {ticket.qr_payload}
        </Text>
      </View>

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
    </Card>
  );
}

const styles = StyleSheet.create({
  card: {
    gap: 0,
    overflow: 'hidden',
    position: 'relative',
  },
  section: {
    gap: 12,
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
  badgesCol: {
    alignItems: 'flex-end',
    gap: 4,
  },
  routeBlock: {
    gap: 2,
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
  passengerListBox: {
    borderTopWidth: 1,
  },
  passengerItemRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: 8,
  },
  dividerRow: {
    flexDirection: 'row',
    alignItems: 'center',
    height: 20,
    position: 'relative',
  },
  notchLeft: {
    width: 18,
    height: 18,
    borderRadius: 9,
    borderWidth: 1,
    marginLeft: -9,
  },
  dashedLine: {
    flex: 1,
    borderTopWidth: 1,
    borderStyle: 'dashed',
  },
  notchRight: {
    width: 18,
    height: 18,
    borderRadius: 9,
    borderWidth: 1,
    marginRight: -9,
  },
  qrSection: {
    gap: 8,
    alignItems: 'center',
  },
  qrWrapper: {
    alignSelf: 'center',
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 1,
  },
  watermarkLayer: {
    position: 'absolute',
    top: 0,
    right: 0,
    bottom: 0,
    left: 0,
    alignItems: 'center',
    justifyContent: 'center',
  },
  watermarkText: {
    opacity: 0.16,
    letterSpacing: 3,
    textTransform: 'uppercase',
    transform: [{ rotate: '-20deg' }],
  },
});
