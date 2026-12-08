import React from 'react';
import { useTranslation } from 'react-i18next';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { useAppTheme } from '@/theme';
import type { Language, Recommendation } from '@/types';
import { formatInr, formatProbabilityPct, mapReasonCode } from '@/utils/format';
import { formatDurationMin, formatIstTime } from '@/utils/time';
import { CrowdBadge } from './CrowdBadge';
import { SafetyChip } from './SafetyChip';

export interface JourneyCardProps {
  recommendation: Recommendation;
  warnings?: string[];
  showPOnTime?: boolean;
  latestSafeDeparture?: string | null;
  language?: Language;
  originLabel?: string;
  destinationLabel?: string;
  onPress?: () => void;
  onSelect?: (journeyId: string) => void;
}

function JourneyCardComponent({
  recommendation,
  showPOnTime = true,
  latestSafeDeparture = null,
  language = 'en',
  originLabel,
  destinationLabel,
  onPress,
  onSelect,
}: JourneyCardProps) {
  const { t } = useTranslation();
  const theme = useAppTheme();

  const { rank, score, journey, metrics, reasons } = recommendation;

  const translatedReasons = reasons
    .map((code) => ({ code, label: mapReasonCode(code, t) }))
    .filter((item) => item.label.length > 0);

  const firstLeg = journey.legs[0];
  const lastLeg = journey.legs[journey.legs.length - 1];
  const fromPlace =
    firstLeg?.from_stop_name ?? firstLeg?.stop_name ?? originLabel ?? firstLeg?.from_stop_id ?? '';
  const toPlace =
    lastLeg?.to_stop_name ?? lastLeg?.stop_name ?? destinationLabel ?? lastLeg?.to_stop_id ?? '';
  const departTimeStr = firstLeg ? formatIstTime(firstLeg.depart_time, language) : '';
  const arriveTimeStr = lastLeg ? formatIstTime(lastLeg.arrive_time, language) : '';
  const transitLegs = journey.legs.filter(
    (leg) => leg.mode === 'bus' || leg.mode === 'metro' || leg.mode === 'train'
  );

  const summaryLabel = `#${rank}, ${formatDurationMin(
    metrics.time_min_p50,
    language
  )}, ${formatInr(metrics.total_cost_inr, false, language)}, ${t(
    `crowd.${metrics.crowd_level}`
  )}, ${t('results.safetyLabel', { score: metrics.safety_score.toFixed(2) })}`;

  const handlePress = onPress ?? (onSelect ? () => onSelect(journey.journey_id) : undefined);

  return (
    <Pressable
      testID={`journey-card-${journey.journey_id}`}
      accessibilityRole={handlePress ? 'button' : undefined}
      accessibilityLabel={summaryLabel}
      accessibilityHint={handlePress ? t('results.openRouteHint') : undefined}
      onPress={handlePress}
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
      {/* Rank, score, time p50, cost */}
      <View style={styles.topRow}>
        <View style={styles.rankScore}>
          <View
            style={[
              styles.rankPill,
              { backgroundColor: theme.colors.primary, borderRadius: theme.radii.pill },
            ]}
          >
            <Text style={[theme.typography.label, { color: theme.colors.primaryText }]}>
              #{rank}
              {rank === 1 ? ` · ${t('results.bestOverall')}` : ''}
            </Text>
          </View>
          <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
            {t('results.scoreLabel', { score: score.toFixed(2) })}
          </Text>
        </View>

        <View style={styles.timeCostRow}>
          <View style={styles.inlineEstimate}>
            <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
              {formatDurationMin(metrics.time_min_p50)}
            </Text>
          </View>

          <View style={styles.inlineEstimate}>
            <Text
              testID={`journey-cost-${journey.journey_id}`}
              style={[theme.typography.heading, { color: theme.colors.primary }]}
            >
              {formatInr(metrics.total_cost_inr, false, language)}
            </Text>
          </View>
        </View>
      </View>

      {/* Route endpoints & Leave -> Reach clock time */}
      {(fromPlace || toPlace || departTimeStr) ? (
        <View style={{ gap: 2 }}>
          {fromPlace || toPlace ? (
            <Text style={[theme.typography.label, { color: theme.colors.text }]}>
              {fromPlace || '—'} → {toPlace || '—'}
            </Text>
          ) : null}
          {departTimeStr && arriveTimeStr ? (
            <Text style={[theme.typography.caption, { color: theme.colors.primary }]}>
              {t('results.departReach', { depart: departTimeStr, arrive: arriveTimeStr })}
            </Text>
          ) : null}
        </View>
      ) : null}

      {/* Per-transit leg bus numbers, boarding stops, times & crowding */}
      {transitLegs.length > 0 ? (
        <View style={{ gap: 4 }}>
          {transitLegs.map((leg, idx) => {
            const modeName = t(`modes.${leg.mode}`, { defaultValue: leg.mode });
            const routeNum = leg.route_short_name ? ` ${leg.route_short_name}` : '';
            const legFrom = leg.from_stop_name ?? leg.stop_name ?? leg.from_stop_id ?? 'Stop';
            const legTo = leg.to_stop_name ?? leg.to_stop_id ?? 'Stop';
            const legCrowd = leg.crowd_level
              ? t(`crowd.${leg.crowd_level}`)
              : t(`crowd.${metrics.crowd_level}`);
            return (
              <Text
                key={`transit-summary-${idx}`}
                style={[theme.typography.caption, { color: theme.colors.textMuted }]}
              >
                {`${modeName}${routeNum} · ${legFrom} (${formatIstTime(
                  leg.depart_time,
                  language
                )}) → ${legTo} (${formatIstTime(leg.arrive_time, language)}) · ${legCrowd}`}
              </Text>
            );
          })}
        </View>
      ) : null}

      {/* Mode strip with durations */}
      <View style={styles.modeStrip}>
        {journey.legs.map((leg, idx) => {
          const modeName = t(`modes.${leg.mode}`, { defaultValue: leg.mode });
          const routeLabel = leg.route_short_name ? ` ${leg.route_short_name}` : '';
          const costSuffix =
            leg.cost_inr !== undefined && leg.cost_inr > 0
              ? ` · ${formatInr(leg.cost_inr, false, language)}`
              : '';
          return (
            <View
              key={`${leg.mode}-${idx}`}
              style={[
                styles.modeChip,
                {
                  backgroundColor: theme.colors.surfaceElevated,
                  borderColor: theme.colors.border,
                  borderRadius: theme.radii.sm,
                },
              ]}
            >
              <Text style={[theme.typography.caption, { color: theme.colors.text }]}>
                {modeName}
                {routeLabel} · {formatDurationMin(leg.duration_min)}
                {costSuffix}
              </Text>
            </View>
          );
        })}
      </View>

      {/* Metrics row: crowd, seat chance, walk, safety, on-time or leave-by */}
      <View style={styles.metricsWrap}>
        <CrowdBadge level={metrics.crowd_level} />

        <View style={styles.inlineEstimate}>
          <Text style={[theme.typography.caption, { color: theme.colors.text }]}>
            {t('results.seatChance', { pct: formatProbabilityPct(metrics.seat_chance) })}
          </Text>
        </View>

        <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
          {t('results.walkDistance', { metres: Math.round(metrics.walk_m) })}
        </Text>

        <SafetyChip score={metrics.safety_score} factors={metrics.safety_factors} />

        {showPOnTime ? (
          <View style={styles.inlineEstimate} testID="on-time-metric">
            <Text style={[theme.typography.caption, { color: theme.colors.text }]}>
              {t('results.onTime', { pct: formatProbabilityPct(metrics.p_on_time) })}
            </Text>
          </View>
        ) : latestSafeDeparture ? (
          <Text
            testID="leave-by-fallback"
            style={[theme.typography.caption, { color: theme.colors.primary }]}
          >
            {t('results.leaveBy', { time: formatIstTime(latestSafeDeparture, language) })}
          </Text>
        ) : null}
      </View>

      {/* Reason chips */}
      {translatedReasons.length > 0 ? (
        <View style={styles.reasonsWrap}>
          {translatedReasons.map((r) => (
            <View
              key={r.code}
              style={[
                styles.reasonChip,
                {
                  backgroundColor: theme.colors.surfaceElevated,
                  borderColor: theme.colors.primary,
                  borderRadius: theme.radii.pill,
                },
              ]}
            >
              <Text style={[theme.typography.caption, { color: theme.colors.primary }]}>
                {r.label}
              </Text>
            </View>
          ))}
        </View>
      ) : null}

      {handlePress ? (
        <Text style={[theme.typography.caption, { color: theme.colors.primary, textAlign: 'right' }]}>
          {t('results.tapForDetails')}
        </Text>
      ) : null}
    </Pressable>
  );
}

export const JourneyCard = React.memo(JourneyCardComponent);

const styles = StyleSheet.create({
  card: {
    borderWidth: 1,
    gap: 10,
  },
  topRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'flex-start',
    flexWrap: 'wrap',
    gap: 8,
  },
  rankScore: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  rankPill: {
    paddingHorizontal: 10,
    paddingVertical: 3,
  },
  timeCostRow: {
    flexDirection: 'row',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: 10,
  },
  inlineEstimate: {
    flexDirection: 'row',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: 4,
  },
  modeStrip: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 6,
  },
  modeChip: {
    borderWidth: 1,
    paddingHorizontal: 8,
    paddingVertical: 4,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
  },
  metricsWrap: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: 10,
  },
  reasonsWrap: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 6,
  },
  reasonChip: {
    borderWidth: 1,
    paddingHorizontal: 10,
    paddingVertical: 3,
  },
});
