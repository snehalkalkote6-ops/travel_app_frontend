import React from 'react';
import { useTranslation } from 'react-i18next';
import { StyleSheet, Text, View } from 'react-native';
import { useAppTheme } from '@/theme';
import type { Language, Leg, Recommendation } from '@/types';
import { formatInr, formatProbabilityPct, mapReasonCode } from '@/utils/format';
import { formatDurationMin, formatIstTime } from '@/utils/time';
import { Card } from './Card';
import { CrowdBadge } from './CrowdBadge';
import { SafetyChip } from './SafetyChip';
import type { BadgeVariant } from './Badge';

export interface JourneyCardProps {
  recommendation: Recommendation;
  warnings?: string[];
  showPOnTime?: boolean;
  latestSafeDeparture?: string | null;
  language?: Language;
  originLabel?: string;
  destinationLabel?: string;
  isTopPick?: boolean;
  topReason?: string;
  onPress?: () => void;
  onSelect?: (journeyId: string) => void;
}

const MODE_ICONS: Record<Leg['mode'], string> = {
  walk: '🚶',
  bus: '🚌',
  metro: '🚇',
  train: '🚆',
  auto: '🛺',
  cab: '🚕',
};

function getDelayRiskMeta(pOnTime: number): { key: string; variant: BadgeVariant } {
  if (pOnTime >= 0.85) {
    return { key: 'results.delayRiskLow', variant: 'success' };
  }
  if (pOnTime >= 0.7) {
    return { key: 'results.delayRiskMedium', variant: 'warning' };
  }
  return { key: 'results.delayRiskHigh', variant: 'danger' };
}

function JourneyCardComponent({
  recommendation,
  showPOnTime = true,
  latestSafeDeparture = null,
  language = 'en',
  originLabel,
  destinationLabel,
  isTopPick,
  topReason,
  onPress,
  onSelect,
}: JourneyCardProps) {
  const { t } = useTranslation();
  const theme = useAppTheme();

  const { rank, score, journey, metrics, reasons } = recommendation;
  const showBestBadge = isTopPick ?? rank === 1;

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

  const motorizedLegs = journey.legs.filter((leg) => leg.mode !== 'walk');
  const changesCount = Math.max(0, motorizedLegs.length - 1);
  const changesLabel =
    changesCount === 0
      ? t('results.changesZero')
      : changesCount === 1
        ? t('results.changesOne')
        : t('results.changesMany', { count: changesCount });

  const delayMeta = getDelayRiskMeta(metrics.p_on_time);
  const delayColor =
    delayMeta.variant === 'success'
      ? theme.colors.successText
      : delayMeta.variant === 'warning'
        ? theme.colors.warningText
        : theme.colors.dangerText;
  const delayBg =
    delayMeta.variant === 'success'
      ? theme.colors.successBg
      : delayMeta.variant === 'warning'
        ? theme.colors.warningBg
        : theme.colors.dangerBg;
  const delayBorder =
    delayMeta.variant === 'success'
      ? theme.colors.success
      : delayMeta.variant === 'warning'
        ? theme.colors.warningBorder
        : theme.colors.danger;

  const summaryLabel = `#${rank}, ${formatDurationMin(
    metrics.time_min_p50,
    language
  )}, ${formatInr(metrics.total_cost_inr, false, language)}, ${changesLabel}, ${t(
    `crowd.${metrics.crowd_level}`
  )}, ${t('results.safetyLabel', { score: metrics.safety_score.toFixed(2) })}`;

  const handlePress = onPress ?? (onSelect ? () => onSelect(journey.journey_id) : undefined);

  return (
    <Card
      testID={`journey-card-${journey.journey_id}`}
      accessibilityLabel={summaryLabel}
      accessibilityHint={handlePress ? t('results.openRouteHint') : undefined}
      onPress={handlePress}
      padding="lg"
      style={[
        styles.card,
        showBestBadge ? { borderColor: theme.colors.accent, borderWidth: 1.5 } : undefined,
      ]}
    >
      {/* Top row: Best for you amber badge + rank & score */}
      <View style={styles.topRow}>
        <View style={styles.rankScore}>
          {showBestBadge ? (
            <View
              testID="journey-best-for-you-badge"
              style={[
                styles.pillBadge,
                {
                  backgroundColor: theme.colors.warningBg,
                  borderColor: theme.colors.accent,
                  borderRadius: theme.radii.pill,
                },
              ]}
            >
              <Text accessibilityElementsHidden style={[theme.typography.label, { color: theme.colors.warningText }]}>
                ★
              </Text>
              <Text style={[theme.typography.label, { color: theme.colors.warningText }]}>
                {t('results.bestForYou')}
              </Text>
            </View>
          ) : null}
          <View
            style={[
              styles.pillBadge,
              {
                backgroundColor: rank === 1 ? theme.colors.primary : theme.colors.surfaceElevated,
                borderColor: rank === 1 ? theme.colors.primary : theme.colors.border,
                borderRadius: theme.radii.pill,
              },
            ]}
          >
            <Text
              style={[
                theme.typography.caption,
                { color: rank === 1 ? theme.colors.primaryText : theme.colors.textSecondary },
              ]}
            >
              #{rank}
              {rank === 1 ? ` · ${t('results.bestOverall')}` : ''}
            </Text>
          </View>
          <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
            {t('results.scoreLabel', { score: score.toFixed(2) })}
          </Text>
        </View>
      </View>

      {/* One-sentence reason on top result */}
      {showBestBadge && topReason ? (
        <View
          testID="journey-top-reason"
          style={[
            styles.reasonBanner,
            {
              backgroundColor: theme.colors.warningBg,
              borderColor: theme.colors.accent,
              borderRadius: theme.radii.sm,
              padding: theme.spacing.sm,
            },
          ]}
        >
          <Text style={[theme.typography.caption, { color: theme.colors.warningText }]}>
            {topReason}
          </Text>
        </View>
      ) : null}

      {/* Big hero metrics: total time, cost in Rs, number of changes */}
      <View style={styles.heroMetricsRow}>
        <Text style={[theme.typography.title, { color: theme.colors.text }]}>
          {formatDurationMin(metrics.time_min_p50)}
        </Text>
        <Text style={[theme.typography.heading, { color: theme.colors.textSecondary }]}>·</Text>
        <Text
          testID={`journey-cost-${journey.journey_id}`}
          style={[theme.typography.title, { color: theme.colors.primary }]}
        >
          {formatInr(metrics.total_cost_inr, false, language)}
        </Text>
        <Text style={[theme.typography.heading, { color: theme.colors.textSecondary }]}>·</Text>
        <Text style={[theme.typography.heading, { color: theme.colors.textSecondary }]}>
          {changesLabel}
        </Text>
      </View>

      {/* Route endpoints & Leave -> Reach clock time */}
      {fromPlace || toPlace || departTimeStr ? (
        <View style={{ gap: theme.spacing.xs }}>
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

      {/* Horizontal leg timeline with bus/walk icons and bus numbers */}
      <View style={styles.timelineRow} testID={`journey-timeline-${journey.journey_id}`}>
        {journey.legs.map((leg, idx) => {
          const icon = MODE_ICONS[leg.mode] ?? '🚌';
          const modeName = t(`modes.${leg.mode}`, { defaultValue: leg.mode });
          const nodeLabel = leg.route_short_name
            ? `${icon} ${leg.route_short_name}`
            : leg.mode === 'walk'
              ? `${icon} ${formatDurationMin(leg.duration_min)}`
              : `${icon} ${modeName}`;
          return (
            <React.Fragment key={`${leg.mode}-${idx}`}>
              {idx > 0 ? (
                <Text
                  accessibilityElementsHidden
                  style={[theme.typography.caption, { color: theme.colors.textSecondary }]}
                >
                  →
                </Text>
              ) : null}
              <View
                style={[
                  styles.timelineNode,
                  {
                    backgroundColor: theme.colors.surfaceElevated,
                    borderColor: theme.colors.border,
                    borderRadius: theme.radii.pill,
                  },
                ]}
              >
                <Text style={[theme.typography.caption, { color: theme.colors.text }]}>
                  {nodeLabel}
                </Text>
              </View>
            </React.Fragment>
          );
        })}
      </View>

      {/* Small icon chips: crowd (green/amber/red with text), safety, delay risk */}
      <View style={styles.metricsWrap}>
        <CrowdBadge level={metrics.crowd_level} />

        <SafetyChip score={metrics.safety_score} factors={metrics.safety_factors} />

        {showPOnTime ? (
          <View
            testID="on-time-metric"
            style={[
              styles.pillBadge,
              {
                backgroundColor: delayBg,
                borderColor: delayBorder,
                borderRadius: theme.radii.pill,
              },
            ]}
          >
            <Text accessibilityElementsHidden style={[theme.typography.caption, { color: delayColor }]}>
              ⏱
            </Text>
            <Text style={[theme.typography.caption, { color: delayColor }]}>
              {t(delayMeta.key, { pct: formatProbabilityPct(metrics.p_on_time) })}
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
                styles.pillBadge,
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
    </Card>
  );
}

export const JourneyCard = React.memo(JourneyCardComponent);

const styles = StyleSheet.create({
  card: {
    gap: 10,
  },
  topRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: 8,
  },
  rankScore: {
    flexDirection: 'row',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: 8,
  },
  reasonBanner: {
    borderWidth: 1,
  },
  heroMetricsRow: {
    flexDirection: 'row',
    alignItems: 'baseline',
    flexWrap: 'wrap',
    gap: 8,
  },
  timelineRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: 6,
  },
  timelineNode: {
    borderWidth: 1,
    paddingHorizontal: 10,
    paddingVertical: 4,
    flexShrink: 1,
  },
  metricsWrap: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: 8,
  },
  reasonsWrap: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 6,
  },
  pillBadge: {
    flexDirection: 'row',
    alignItems: 'center',
    alignSelf: 'flex-start',
    borderWidth: 1,
    paddingHorizontal: 8,
    paddingVertical: 4,
    gap: 4,
  },
});
