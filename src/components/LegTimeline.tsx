import React from 'react';
import { useTranslation } from 'react-i18next';
import { StyleSheet, Text, View } from 'react-native';
import { useAppTheme } from '@/theme';
import type { Language, Leg } from '@/types';
import { formatDistance, formatInr } from '@/utils/format';
import { formatDurationMin, formatIstTime } from '@/utils/time';
import { CrowdBadge } from './CrowdBadge';
import { EstimateTag } from './EstimateTag';

export interface LegTimelineProps {
  legs: Leg[];
  language?: Language;
  warnings?: string[];
}

export function LegTimeline({ legs, language = 'en', warnings = [] }: LegTimelineProps) {
  const { t } = useTranslation();
  const theme = useAppTheme();
  const trafficUnavailable = warnings.includes('traffic_unavailable');

  return (
    <View style={{ gap: theme.spacing.sm }} testID="leg-timeline">
      {legs.map((leg, index) => {
        const modeLabel = t(`modes.${leg.mode}`, { defaultValue: leg.mode });
        const routeSuffix = leg.route_short_name ? ` ${leg.route_short_name}` : '';
        const fromLabel = leg.from_stop_name ?? leg.from_stop_id ?? leg.stop_name ?? leg.stop_id;
        const toLabel = leg.to_stop_name ?? leg.to_stop_id;
        const isRoadEtaEstimate =
          trafficUnavailable && (leg.mode === 'auto' || leg.mode === 'cab');

        return (
          <View
            key={`${leg.mode}-${leg.depart_time}-${index}`}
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
            <View style={styles.topRow}>
              <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
                {modeLabel}
                {routeSuffix}
              </Text>
              <View style={styles.topRight}>
                <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                  {formatDurationMin(leg.duration_min)}
                </Text>
                {isRoadEtaEstimate ? <EstimateTag /> : null}
              </View>
            </View>

            <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
              {formatIstTime(leg.depart_time, language)} → {formatIstTime(leg.arrive_time, language)}
            </Text>

            {fromLabel || toLabel ? (
              <Text style={[theme.typography.body, { color: theme.colors.text }]}>
                {fromLabel ?? '—'} → {toLabel ?? '—'}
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
                  {formatDistance(leg.distance_m)}
                </Text>
              ) : null}
              {leg.cost_inr !== undefined ? (
                <Text style={[theme.typography.caption, { color: theme.colors.text }]}>
                  {formatInr(leg.cost_inr, false, language)}
                </Text>
              ) : null}
              {leg.crowd_level ? <CrowdBadge level={leg.crowd_level} /> : null}
            </View>
          </View>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    borderWidth: 1,
    gap: 4,
  },
  topRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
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
