import React from 'react';
import { useTranslation } from 'react-i18next';
import { StyleSheet, Text, View } from 'react-native';
import { usePrefsStore } from '@/store/prefs';
import { useAppTheme } from '@/theme';
import type { BookingDetail, Language, Leg } from '@/types';
import { formatDistance, formatInr } from '@/utils/format';
import { formatDurationMin, formatIstTime } from '@/utils/time';
import { Badge } from './Badge';
import { Card } from './Card';
import { CrowdBadge } from './CrowdBadge';

export type TimelineLeg = Omit<Partial<Leg>, 'mode'> &
  Pick<NonNullable<BookingDetail['legs']>[number], 'mode' | 'depart_time' | 'arrive_time'>;

export interface LegTimelineProps {
  legs: TimelineLeg[];
  language?: Language;
  warnings?: string[];
  highlightCurrentByTime?: boolean;
  nowDate?: Date;
}

const MODE_ICONS: Record<string, string> = {
  walk: '🚶',
  bus: '🚌',
  metro: '🚇',
  train: '🚆',
  auto: '🛺',
  cab: '🚕',
};

export function isLegCurrentAtTime(
  leg: Pick<TimelineLeg, 'depart_time' | 'arrive_time'>,
  now: Date
): boolean {
  const departMs = Date.parse(leg.depart_time);
  const arriveMs = Date.parse(leg.arrive_time);
  const nowMs = now.getTime();
  if (Number.isNaN(departMs) || Number.isNaN(arriveMs)) return false;
  return nowMs >= departMs && nowMs <= arriveMs;
}

export function LegTimeline({
  legs,
  language = 'en',
  highlightCurrentByTime = false,
  nowDate,
}: LegTimelineProps) {
  const { t } = useTranslation();
  const theme = useAppTheme();
  const units = usePrefsStore((s) => s.units);
  const referenceNow = nowDate ?? new Date();

  return (
    <View style={styles.timelineContainer} testID="leg-timeline">
      {legs.map((leg, index) => {
        const modeLabel = t(`modes.${leg.mode}`, { defaultValue: leg.mode });
        const modeIcon = MODE_ICONS[leg.mode] ?? '🚌';
        const routeSuffix = leg.route_short_name ? ` ${leg.route_short_name}` : '';
        const fromLabel = leg.from_stop_name ?? leg.from_stop_id ?? leg.stop_name ?? leg.stop_id;
        const toLabel = leg.to_stop_name ?? leg.to_stop_id;
        const isCurrent = highlightCurrentByTime && isLegCurrentAtTime(leg, referenceNow);
        const isLast = index === legs.length - 1;

        return (
          <View key={`${leg.mode}-${leg.depart_time}-${index}`} style={styles.stepRow}>
            {/* Left vertical stepper rail */}
            <View style={styles.railCol}>
              <View
                style={[
                  styles.stepNode,
                  {
                    backgroundColor: isCurrent
                      ? theme.colors.primary
                      : theme.colors.surfaceElevated,
                    borderColor: isCurrent ? theme.colors.primary : theme.colors.border,
                    borderRadius: theme.radii.pill,
                  },
                ]}
              >
                <Text accessibilityElementsHidden style={theme.typography.caption}>
                  {modeIcon}
                </Text>
              </View>
              {!isLast ? (
                <View
                  style={[
                    styles.railLine,
                    {
                      backgroundColor: isCurrent ? theme.colors.primary : theme.colors.border,
                    },
                  ]}
                />
              ) : null}
            </View>

            {/* Right step detail card */}
            <View style={[styles.stepBody, { paddingBottom: isLast ? 0 : theme.spacing.sm }]}>
              <Card
                testID={isCurrent ? `current-leg-${index}` : `timeline-leg-${index}`}
                variant={isCurrent ? 'elevated' : 'default'}
                padding="md"
                style={[
                  styles.card,
                  {
                    borderColor: isCurrent ? theme.colors.primary : theme.colors.border,
                    borderWidth: isCurrent ? 2 : 1,
                  },
                ]}
              >
                <View style={styles.topRow}>
                  <View style={styles.topLeft}>
                    <Text style={[theme.typography.heading, { color: theme.colors.primary }]}>
                      {modeLabel}
                      {routeSuffix}
                    </Text>
                    {isCurrent ? (
                      <Badge label={t('activeTrip.currentLeg')} variant="primary" solid />
                    ) : null}
                  </View>
                  {leg.duration_min !== undefined ? (
                    <Badge
                      label={formatDurationMin(leg.duration_min, language)}
                      variant="neutral"
                    />
                  ) : null}
                </View>

                <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                  {formatIstTime(leg.depart_time, language)} →{' '}
                  {formatIstTime(leg.arrive_time, language)}
                </Text>

                {fromLabel || toLabel ? (
                  <Text style={[theme.typography.body, { color: theme.colors.text }]}>
                    {toLabel
                      ? `${t('routeDetail.boardAt', { stop: fromLabel ?? '—' })} → ${t(
                          'routeDetail.alightAt',
                          { stop: toLabel }
                        )}`
                      : fromLabel}
                  </Text>
                ) : null}

                <View style={styles.metaRow}>
                  {leg.stops_count !== undefined ? (
                    <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
                      {t('routeDetail.stopsCount', { count: leg.stops_count })}
                    </Text>
                  ) : null}
                  {leg.distance_m !== undefined ? (
                    <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
                      {formatDistance(leg.distance_m, { units, lang: language })}
                    </Text>
                  ) : null}
                  {leg.cost_inr !== undefined ? (
                    <Text style={[theme.typography.caption, { color: theme.colors.text }]}>
                      {formatInr(leg.cost_inr, false, language)}
                    </Text>
                  ) : null}
                  {leg.crowd_level ? <CrowdBadge level={leg.crowd_level} /> : null}
                </View>
              </Card>
            </View>
          </View>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  timelineContainer: {
    width: '100%',
  },
  stepRow: {
    flexDirection: 'row',
    alignItems: 'stretch',
    gap: 12,
  },
  railCol: {
    width: 34,
    alignItems: 'center',
  },
  stepNode: {
    width: 34,
    height: 34,
    borderWidth: 1.5,
    alignItems: 'center',
    justifyContent: 'center',
  },
  railLine: {
    width: 2,
    flex: 1,
    marginVertical: 4,
  },
  stepBody: {
    flex: 1,
  },
  card: {
    gap: 6,
  },
  topRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: 8,
  },
  topLeft: {
    flexDirection: 'row',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: 6,
    flex: 1,
  },
  metaRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: 10,
    marginTop: 2,
  },
});
