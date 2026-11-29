import React from 'react';
import { useTranslation } from 'react-i18next';
import { StyleSheet, Text, View } from 'react-native';
import { usePrefsStore } from '@/store/prefs';
import { useAppTheme } from '@/theme';
import type { BookingDetail, Language, Leg } from '@/types';
import { formatDistance, formatInr } from '@/utils/format';
import { formatDurationMin, formatIstTime } from '@/utils/time';
import { CrowdBadge } from './CrowdBadge';
import { EstimateTag } from './EstimateTag';

export type TimelineLeg = Omit<Partial<Leg>, 'mode'> &
  Pick<NonNullable<BookingDetail['legs']>[number], 'mode' | 'depart_time' | 'arrive_time'>;

export interface LegTimelineProps {
  legs: TimelineLeg[];
  language?: Language;
  warnings?: string[];
  highlightCurrentByTime?: boolean;
  nowDate?: Date;
}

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
  warnings = [],
  highlightCurrentByTime = false,
  nowDate,
}: LegTimelineProps) {
  const { t } = useTranslation();
  const theme = useAppTheme();
  const units = usePrefsStore((s) => s.units);
  const trafficUnavailable = warnings.includes('traffic_unavailable');
  const referenceNow = nowDate ?? new Date();

  return (
    <View style={{ gap: theme.spacing.sm }} testID="leg-timeline">
      {legs.map((leg, index) => {
        const modeLabel = t(`modes.${leg.mode}`, { defaultValue: leg.mode });
        const routeSuffix = leg.route_short_name ? ` ${leg.route_short_name}` : '';
        const fromLabel = leg.from_stop_name ?? leg.from_stop_id ?? leg.stop_name ?? leg.stop_id;
        const toLabel = leg.to_stop_name ?? leg.to_stop_id;
        const isRoadEtaEstimate =
          trafficUnavailable && (leg.mode === 'auto' || leg.mode === 'cab');
        const isCurrent = highlightCurrentByTime && isLegCurrentAtTime(leg, referenceNow);

        return (
          <View
            key={`${leg.mode}-${leg.depart_time}-${index}`}
            testID={isCurrent ? `current-leg-${index}` : `timeline-leg-${index}`}
            style={[
              styles.card,
              {
                backgroundColor: isCurrent ? theme.colors.surfaceElevated : theme.colors.surface,
                borderColor: isCurrent ? theme.colors.primary : theme.colors.border,
                borderWidth: isCurrent ? 2 : 1,
                borderRadius: theme.radii.md,
                padding: theme.spacing.md,
              },
            ]}
          >
            <View style={styles.topRow}>
              <View style={styles.topLeft}>
                <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
                  {modeLabel}
                  {routeSuffix}
                </Text>
                {isCurrent ? (
                  <View
                    style={[
                      styles.currentBadge,
                      {
                        backgroundColor: theme.colors.primary,
                        borderRadius: theme.radii.sm,
                      },
                    ]}
                  >
                    <Text style={[theme.typography.caption, { color: theme.colors.primaryText }]}>
                      {t('activeTrip.currentLeg')}
                    </Text>
                  </View>
                ) : null}
              </View>
              <View style={styles.topRight}>
                {leg.duration_min !== undefined ? (
                  <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                    {formatDurationMin(leg.duration_min, language)}
                  </Text>
                ) : null}
                {isRoadEtaEstimate ? (
                  <EstimateTag testID={`leg-traffic-estimate-${index}`} />
                ) : null}
              </View>
            </View>

            <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
              {formatIstTime(leg.depart_time, language)} → {formatIstTime(leg.arrive_time, language)}
            </Text>

            {fromLabel || toLabel ? (
              <Text style={[theme.typography.body, { color: theme.colors.text }]}>
                {toLabel ? `${fromLabel ?? '—'} → ${toLabel}` : fromLabel}
              </Text>
            ) : null}

            <View style={styles.metaRow}>
              {leg.stops_count !== undefined ? (
                <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
                  {t('routeDetail.stopsCount', { count: leg.stops_count })}
                </Text>
              ) : null}
              {leg.distance_m !== undefined ? (
                <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
                  {formatDistance(leg.distance_m, { units, lang: language })}
                </Text>
              ) : null}
              {leg.cost_inr !== undefined ? (
                <View style={styles.topRight}>
                  <Text style={[theme.typography.caption, { color: theme.colors.text }]}>
                    {formatInr(
                      leg.cost_inr,
                      leg.mode === 'auto' || leg.mode === 'cab' || warnings.includes('fare_is_estimate'),
                      language
                    )}
                  </Text>
                  {leg.mode === 'auto' || leg.mode === 'cab' || warnings.includes('fare_is_estimate') ? (
                    <EstimateTag testID={`leg-fare-estimate-${index}`} />
                  ) : null}
                </View>
              ) : null}
              {leg.crowd_level ? (
                <CrowdBadge
                  level={leg.crowd_level}
                  isEstimate={warnings.includes('crowd_is_estimate')}
                />
              ) : null}
            </View>
          </View>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    gap: 4,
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
  currentBadge: {
    paddingHorizontal: 6,
    paddingVertical: 2,
  },
  topRight: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  metaRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: 10,
    marginTop: 2,
  },
});
