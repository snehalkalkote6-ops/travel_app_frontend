import { router, useLocalSearchParams } from 'expo-router';
import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Modal, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { Badge } from '@/components/Badge';
import { Card } from '@/components/Card';
import { CrowdBadge } from '@/components/CrowdBadge';
import { EmptyState } from '@/components/EmptyState';
import { LegTimeline } from '@/components/LegTimeline';
import { MapView, type MapCoordinate } from '@/components/MapView';
import { ModelTransparencySheet } from '@/components/ModelTransparencySheet';
import { NextBusSheet } from '@/components/NextBusSheet';
import { PrimaryButton } from '@/components/PrimaryButton';
import { SafetyChip } from '@/components/SafetyChip';
import { SecondaryButton } from '@/components/SecondaryButton';
import { WhatIfSheet } from '@/components/WhatIfSheet';
import { usePlanStore } from '@/store/plan';
import { usePrefsStore } from '@/store/prefs';
import { useAppTheme } from '@/theme';
import type { LastMileSegment } from '@/types';
import { getDefaultCenterForCoords } from '@/utils/cities';
import { formatDistance, formatInr, formatProbabilityPct, mapReasonCode } from '@/utils/format';
import { classifyModelVersion } from '@/utils/model_labels';
import { formatDurationMin, formatIstTime } from '@/utils/time';

function renderAccessibilityLabel(
  value: string | undefined,
  t: (key: string) => string
): string {
  if (!value || value === 'unknown') return t('common.unknown');
  if (value === 'step_free') return t('routeDetail.accessibilityStepFree');
  if (value === 'partial') return t('routeDetail.accessibilityPartial');
  return value;
}

export default function RouteDetailScreen() {
  const { t } = useTranslation();
  const theme = useAppTheme();
  const { journeyId } = useLocalSearchParams<{ journeyId?: string }>();

  const language = usePrefsStore((s) => s.language);
  const config = usePrefsStore((s) => s.config);
  const lastResponse = usePlanStore((s) => s.lastResponse);
  const origin = usePlanStore((s) => s.origin);
  const destination = usePlanStore((s) => s.destination);
  const [compareOpen, setCompareOpen] = useState(false);
  const [nextBusOpen, setNextBusOpen] = useState(false);
  const [whatIfOpen, setWhatIfOpen] = useState(false);
  const [transparencyOpen, setTransparencyOpen] = useState(false);
  const showPOnTime = config?.feature_flags.show_p_on_time ?? true;

  const recommendation = lastResponse?.recommendations.find(
    (r) => r.journey.journey_id === journeyId
  );

  if (!lastResponse || !recommendation) {
    return (
      <EmptyState
        variant="empty"
        title={t('routeDetail.notFoundTitle')}
        message={t('routeDetail.notFoundMessage')}
        actionLabel={t('routeDetail.backToResults')}
        onAction={() => router.navigate('/results')}
      />
    );
  }

  const { journey, metrics, reasons, rank } = recommendation;
  const warnings = lastResponse.warnings;
  const firstLeg = journey.legs[0];
  const lastLeg = journey.legs[journey.legs.length - 1];
  const fromPlace =
    firstLeg?.from_stop_name ?? firstLeg?.stop_name ?? origin?.name ?? firstLeg?.from_stop_id ?? '';
  const toPlace =
    lastLeg?.to_stop_name ?? lastLeg?.stop_name ?? destination?.name ?? lastLeg?.to_stop_id ?? '';
  const translatedReasons = reasons
    .map((code) => ({ code, label: mapReasonCode(code, t) }))
    .filter((item) => item.label.length > 0);

  // Optional display fields (open item O3): degrade gracefully when missing
  const markers: MapCoordinate[] = journey.legs
    .filter((leg) => typeof leg.lat === 'number' && typeof leg.lon === 'number')
    .map((leg) => ({
      lat: leg.lat as number,
      lon: leg.lon as number,
      label: leg.stop_name ?? leg.from_stop_name ?? leg.to_stop_name,
    }));
  const finalLeg = journey.legs[journey.legs.length - 1];
  if (
    finalLeg &&
    typeof finalLeg.to_lat === 'number' &&
    typeof finalLeg.to_lon === 'number' &&
    (markers.length === 0 ||
      markers[markers.length - 1].lat !== finalLeg.to_lat ||
      markers[markers.length - 1].lon !== finalLeg.to_lon)
  ) {
    markers.push({
      lat: finalLeg.to_lat,
      lon: finalLeg.to_lon,
      label: finalLeg.to_stop_name ?? finalLeg.stop_name,
    });
  }
  const firstPolyline = journey.legs.find((leg) => Boolean(leg.polyline))?.polyline;

  const lastMileSegments: Array<{ title: string; segment: LastMileSegment }> = [];
  if (journey.first_mile) {
    lastMileSegments.push({ title: t('routeDetail.firstMileLabel'), segment: journey.first_mile });
  }
  if (journey.last_mile) {
    lastMileSegments.push({ title: t('routeDetail.lastMileLabel'), segment: journey.last_mile });
  }

  const walkVariant = lastResponse.recommendations.find(
    (r) => r.journey.last_mile?.mode === 'walk'
  );
  const autoVariant = lastResponse.recommendations.find(
    (r) => r.journey.last_mile?.mode === 'auto'
  );

  return (
    <SafeAreaView style={[styles.safe, { backgroundColor: theme.colors.background }]}>
      <ScrollView contentContainerStyle={[styles.scroll, { padding: theme.spacing.lg }]}>
        <View style={styles.inner}>
          <MapView
            center={markers[0] ?? getDefaultCenterForCoords(origin?.lat, origin?.lon)}
            markers={markers}
            polyline={firstPolyline}
          />

          {/* Route Overview Card */}
          <Card testID="route-overview-card" padding="lg" style={styles.card}>
            <View style={styles.rowInline}>
              <Badge
                label={`#${rank}${rank === 1 ? ` · ${t('results.bestOverall')}` : ''}`}
                variant="primary"
                solid
              />
              {translatedReasons.map((r) => (
                <Badge key={r.code} label={r.label} variant="primary" />
              ))}
            </View>
            {fromPlace || toPlace ? (
              <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                {fromPlace || '—'} → {toPlace || '—'}
              </Text>
            ) : null}
            {firstLeg && lastLeg ? (
              <Text style={[theme.typography.body, { color: theme.colors.primary }]}>
                {t('results.departReach', {
                  depart: formatIstTime(firstLeg.depart_time, language),
                  arrive: formatIstTime(lastLeg.arrive_time, language),
                })}{' '}
                ({formatDurationMin(metrics.time_min_p50, language)})
              </Text>
            ) : null}
            <View style={styles.rowInline}>
              <CrowdBadge level={metrics.crowd_level} />
              <Text style={[theme.typography.heading, { color: theme.colors.primary }]}>
                {formatInr(metrics.total_cost_inr, false, language)}
              </Text>
            </View>
          </Card>

          <View style={styles.section}>
            <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
              {t('routeDetail.timelineTitle')}
            </Text>
            <LegTimeline legs={journey.legs} language={language} warnings={warnings} />
          </View>

          {/* Metrics section */}
          <Card padding="lg" style={styles.card}>
            <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
              {t('routeDetail.metricsTitle')}
            </Text>

            <View style={styles.rowInline}>
              <Text style={[theme.typography.body, { color: theme.colors.text }]}>
                {t('routeDetail.timeRange', {
                  p50: Math.round(metrics.time_min_p50),
                  p90: Math.round(metrics.time_min_p90),
                })}
              </Text>
            </View>

            <View style={styles.rowInline}>
              <Text style={[theme.typography.body, { color: theme.colors.text }]}>
                {t('routeDetail.costTotal')}:{' '}
                {formatInr(metrics.total_cost_inr, false, language)}
              </Text>
            </View>

            {metrics.cost_breakdown ? (
              <View style={styles.breakdownRow}>
                {metrics.cost_breakdown.transit_inr !== undefined ? (
                  <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
                    {t('routeDetail.costTransit')}:{' '}
                    {formatInr(metrics.cost_breakdown.transit_inr, false, language)}
                  </Text>
                ) : null}
                {metrics.cost_breakdown.first_mile_inr !== undefined ? (
                  <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
                    {t('routeDetail.costFirstMile')}:{' '}
                    {formatInr(metrics.cost_breakdown.first_mile_inr, false, language)}
                  </Text>
                ) : null}
                {metrics.cost_breakdown.last_mile_inr !== undefined ? (
                  <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
                    {t('routeDetail.costLastMile')}:{' '}
                    {formatInr(metrics.cost_breakdown.last_mile_inr, false, language)}
                  </Text>
                ) : null}
              </View>
            ) : null}

            <View style={styles.rowInline}>
              <CrowdBadge level={metrics.crowd_level} />
              <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
                {t('results.seatChance', { pct: formatProbabilityPct(metrics.seat_chance) })}
              </Text>
            </View>

            <SafetyChip score={metrics.safety_score} factors={metrics.safety_factors} />

            <View style={styles.rowInline}>
              <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
                {t('results.walkDistance', { metres: Math.round(metrics.walk_m) })}
              </Text>
              {showPOnTime ? (
                <View style={styles.rowInline}>
                  <Text style={[theme.typography.caption, { color: theme.colors.text }]}>
                    {t('results.onTime', { pct: formatProbabilityPct(metrics.p_on_time) })}
                  </Text>
                </View>
              ) : lastResponse.latest_safe_departure ? (
                <Text style={[theme.typography.caption, { color: theme.colors.primary }]}>
                  {t('results.leaveBy', {
                    time: formatIstTime(lastResponse.latest_safe_departure, language),
                  })}
                </Text>
              ) : null}
            </View>

            <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
              {t('routeDetail.accessibilityLabel')}:{' '}
              {renderAccessibilityLabel(metrics.accessibility, t)}
            </Text>
          </Card>

          {/* Upcoming buses & crowd inline */}
          {lastResponse.next_bus_advice && lastResponse.next_bus_advice.buses.length > 0 ? (
            <Card testID="route-upcoming-buses-card" padding="lg" style={styles.card}>
              <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
                {t('routeDetail.upcomingBusesTitle')}
              </Text>
              {lastResponse.next_bus_advice.buses.slice(0, 4).map((bus, idx) => {
                const arrivalTime = new Date(
                  Date.now() + Math.round(bus.arrives_in_min) * 60000
                ).toISOString();
                return (
                  <View key={`detail-bus-${idx}`} style={{ gap: 4 }}>
                    <View style={styles.modelRow}>
                      <Text
                        style={[
                          theme.typography.label,
                          { color: theme.colors.text, flexShrink: 1 },
                        ]}
                      >
                        {t('feedback.busLegLabel', {
                          route: bus.route_short_name || bus.route_id,
                        })}{' '}
                        · {bus.stop_name ?? bus.stop_id}
                      </Text>
                      <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
                        {formatIstTime(arrivalTime, language)} (
                        {t('nextbus.arrivesIn', { min: Math.round(bus.arrives_in_min) })})
                      </Text>
                    </View>
                    <View style={styles.rowInline}>
                      <CrowdBadge level={bus.crowd_level} />
                      <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
                        {t('results.seatChance', { pct: formatProbabilityPct(bus.seat_chance) })}
                      </Text>
                    </View>
                  </View>
                );
              })}
            </Card>
          ) : null}

          {/* Last-mile card */}
          {lastMileSegments.length > 0 ? (
            <Card testID="route-last-mile-card" padding="lg" style={styles.card}>
              <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
                {t('routeDetail.lastMileTitle')}
              </Text>
              {lastMileSegments.map(({ title, segment }) => {
                return (
                  <View key={title} style={{ gap: 4 }}>
                    <View style={styles.rowInline}>
                      <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
                        {title}: {t(`modes.${segment.mode}`, { defaultValue: segment.mode })}
                      </Text>
                    </View>
                    <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
                      {formatDistance(segment.distance_m)} ·{' '}
                      {t('routeDetail.waitTime', { min: Math.round(segment.wait_min) })}
                      {segment.auto_availability_prob !== undefined
                        ? ` · ${t('routeDetail.autoAvail', {
                            pct: formatProbabilityPct(segment.auto_availability_prob),
                          })}`
                        : ''}
                      {segment.cost_inr !== undefined
                        ? ` · ${formatInr(segment.cost_inr, false, language)}`
                        : ''}
                    </Text>
                  </View>
                );
              })}
            </Card>
          ) : null}

          {/* How we estimated this */}
          <Card testID="route-how-estimated-card" padding="lg" style={styles.card}>
            <View style={styles.modelRow}>
              <Text style={[theme.typography.heading, { color: theme.colors.text, flex: 1 }]}>
                {t('routeDetail.howEstimatedTitle')}
              </Text>
              <SecondaryButton
                testID="route-model-transparency-btn"
                label={t('models.openTransparency')}
                variant="primary"
                accessibilityLabel={t('models.openTransparency')}
                onPress={() => setTransparencyOpen(true)}
              />
            </View>
            {Object.entries(metrics.model_versions).map(([modelKey, version]) => {
              if (!version) return null;
              const kind = classifyModelVersion(version);
              const label =
                kind === 'rule_based'
                  ? t('models.ruleBased')
                  : kind === 'learned'
                    ? t('models.learned')
                    : version;
              return (
                <View key={modelKey} style={styles.modelRow}>
                  <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                    {t(`models.names.${modelKey}`, {
                      defaultValue: modelKey.replace(/_/g, ' '),
                    })}
                  </Text>
                  <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
                    {label}
                  </Text>
                </View>
              );
            })}
          </Card>

          <View style={styles.actionsRow}>
            {lastResponse.next_bus_advice ? (
              <SecondaryButton
                label={t('results.nextBusView')}
                variant="primary"
                onPress={() => setNextBusOpen(true)}
                style={{ flex: 1 }}
              />
            ) : null}

            {lastResponse.what_if.length > 0 ? (
              <SecondaryButton
                label={t('results.tabWhatIf')}
                variant="primary"
                onPress={() => setWhatIfOpen(true)}
                style={{ flex: 1 }}
              />
            ) : null}
          </View>

            <SecondaryButton
              testID="route-compare-variants"
              label={t('routeDetail.compareButton')}
              onPress={() => setCompareOpen(true)}
            />
        </View>
      </ScrollView>

      {/* Sticky bottom bar with total price and Book button */}
      <View
        testID="route-sticky-book-bar"
        style={[
          styles.stickyBar,
          theme.shadows.card,
          {
            backgroundColor: theme.colors.surface,
            borderTopColor: theme.colors.border,
            paddingHorizontal: theme.spacing.lg,
            paddingVertical: theme.spacing.md,
          },
        ]}
      >
        <View style={styles.stickyBarInner}>
          <View style={styles.stickyPriceCol}>
            <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
              {t('routeDetail.totalFare')} · {formatDurationMin(metrics.time_min_p50, language)}
            </Text>
            <Text style={[theme.typography.title, { color: theme.colors.primary }]}>
              {formatInr(metrics.total_cost_inr, false, language)}
            </Text>
          </View>
          <PrimaryButton
            testID="route-book-button"
            label={t('routeDetail.bookButton')}
            onPress={() => router.push(`/booking/${journey.journey_id}`)}
            style={styles.stickyBookBtn}
          />
        </View>
      </View>

      <Modal
        visible={compareOpen}
        transparent
        animationType="fade"
        onRequestClose={() => setCompareOpen(false)}
      >
        <View style={[styles.modalBackdrop, { backgroundColor: theme.colors.backdrop }]}>
          <Card padding="xl" style={styles.modalCard}>
            <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
              {t('routeDetail.compareTitle')}
            </Text>

            <View style={{ gap: theme.spacing.sm, marginTop: theme.spacing.md }}>
              <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
                {t('routeDetail.compareWalkHeader')}
              </Text>
              <Text style={[theme.typography.body, { color: theme.colors.text }]}>
                {walkVariant
                  ? `${Math.round(walkVariant.metrics.time_min_p50)} min · ${formatInr(
                      walkVariant.metrics.total_cost_inr,
                      walkVariant.metrics.cost_is_estimate,
                      language
                    )} · ${t('results.walkDistance', {
                      metres: Math.round(walkVariant.metrics.walk_m),
                    })}`
                  : t('routeDetail.compareNone')}
              </Text>

              <Text style={[theme.typography.label, { color: theme.colors.primary, marginTop: 8 }]}>
                {t('routeDetail.compareAutoHeader')}
              </Text>
              <Text style={[theme.typography.body, { color: theme.colors.text }]}>
                {autoVariant
                  ? `${Math.round(autoVariant.metrics.time_min_p50)} min · ${formatInr(
                      autoVariant.metrics.total_cost_inr,
                      autoVariant.metrics.cost_is_estimate,
                      language
                    )} · ${t('results.walkDistance', {
                      metres: Math.round(autoVariant.metrics.walk_m),
                    })}`
                  : t('routeDetail.compareNone')}
              </Text>
            </View>

            <PrimaryButton
              label={t('routeDetail.close')}
              size="md"
              onPress={() => setCompareOpen(false)}
              style={{ marginTop: theme.spacing.lg }}
            />
          </Card>
        </View>
      </Modal>
      <NextBusSheet visible={nextBusOpen} onClose={() => setNextBusOpen(false)} />
      <WhatIfSheet visible={whatIfOpen} onClose={() => setWhatIfOpen(false)} />
      <ModelTransparencySheet
        visible={transparencyOpen}
        modelVersions={metrics.model_versions}
        onClose={() => setTransparencyOpen(false)}
      />
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: {
    flex: 1,
  },
  scroll: {
    flexGrow: 1,
  },
  inner: {
    maxWidth: 600,
    width: '100%',
    alignSelf: 'center',
    gap: 16,
    paddingBottom: 28,
  },
  section: {
    gap: 8,
  },
  card: {
    gap: 10,
  },
  rowInline: {
    flexDirection: 'row',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: 8,
  },
  breakdownRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 12,
  },
  modelRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: 8,
  },
  actionsRow: {
    flexDirection: 'row',
    gap: 10,
  },
  stickyBar: {
    borderTopWidth: 1,
  },
  stickyBarInner: {
    maxWidth: 600,
    width: '100%',
    alignSelf: 'center',
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 16,
  },
  stickyPriceCol: {
    flex: 1,
    minWidth: 0,
    gap: 2,
  },
  stickyBookBtn: {
    minWidth: 140,
  },
  modalBackdrop: {
    flex: 1,
    justifyContent: 'center',
    alignItems: 'center',
    padding: 20,
  },
  modalCard: {
    width: '100%',
    maxWidth: 420,
  },
});
