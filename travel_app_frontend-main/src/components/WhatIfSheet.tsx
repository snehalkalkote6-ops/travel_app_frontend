import { router } from 'expo-router';
import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Modal, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { ApiError, planTrip } from '@/api';
import { deriveEndpointsFromPlan } from '@/api/adapter';
import { Card } from '@/components/Card';
import { Chip } from '@/components/Chip';
import { CrowdBadge } from '@/components/CrowdBadge';
import { EmptyState } from '@/components/EmptyState';
import { LoadingSkeleton } from '@/components/LoadingSkeleton';
import { PrimaryButton } from '@/components/PrimaryButton';
import { usePlanStore } from '@/store/plan';
import { usePrefsStore } from '@/store/prefs';
import { useAppTheme } from '@/theme';
import type { CrowdLevel, WhatIfOption } from '@/types';
import { DEFAULT_CITY_LOCATION } from '@/utils/cities';
import { formatInr, formatProbabilityPct } from '@/utils/format';
import { getFriendlyErrorMessage } from '@/utils/friendlyError';
import { buildFormPlanRequest } from '@/utils/planRequest';
import { formatDurationMin, formatIstTime } from '@/utils/time';

const SCENARIO_LABEL_KEYS: Record<WhatIfOption['scenario'], string> = {
  leave_minus_20: 'whatif.leaveMinus20',
  leave_now: 'whatif.leaveNow',
  leave_plus_20: 'whatif.leavePlus20',
  peak: 'whatif.peak',
  after_peak: 'whatif.afterPeak',
};

const CROWD_ORDER: Record<CrowdLevel, number> = {
  Low: 0,
  Medium: 1,
  High: 2,
};

function computeReachIso(departIso: string, timeMin: number): string {
  const departMs = Date.parse(departIso);
  if (Number.isNaN(departMs)) return departIso;
  return new Date(departMs + Math.round(timeMin) * 60000).toISOString();
}

export interface WhatIfPanelProps {
  onApplied?: () => void;
}

export function WhatIfPanel({ onApplied }: WhatIfPanelProps) {
  const { t } = useTranslation();
  const theme = useAppTheme();

  const language = usePrefsStore((s) => s.language);
  const weights = usePrefsStore((s) => s.weights);
  const maxWalkM = usePrefsStore((s) => s.maxWalkM);
  const nightMode = usePrefsStore((s) => s.nightMode);
  const config = usePrefsStore((s) => s.config);

  const requestId = usePlanStore((s) => s.requestId);
  const origin = usePlanStore((s) => s.origin);
  const destination = usePlanStore((s) => s.destination);
  const constraints = usePlanStore((s) => s.constraints);
  const lastResponse = usePlanStore((s) => s.lastResponse);
  const startNewRequestId = usePlanStore((s) => s.startNewRequestId);
  const setConstraints = usePlanStore((s) => s.setConstraints);
  const setLastResponse = usePlanStore((s) => s.setLastResponse);

  const scenarios = lastResponse?.what_if ?? [];
  const [selectedScenario, setSelectedScenario] = useState<WhatIfOption['scenario']>(
    scenarios[0]?.scenario ?? 'leave_now'
  );
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  if (!lastResponse || scenarios.length === 0) {
    return (
      <EmptyState
        variant="empty"
        title={t('whatif.emptyTitle')}
        message={t('whatif.emptyMessage')}
        actionLabel={onApplied ? t('common.done') : undefined}
        onAction={onApplied}
      />
    );
  }

  const activeItem =
    scenarios.find((item) => item.scenario === selectedScenario) ?? scenarios[0];
  const baselineItem =
    scenarios.find((item) => item.scenario === 'leave_now') ?? scenarios[0];
  const showPOnTime = config?.feature_flags.show_p_on_time ?? true;

  const describeDeltas = (item: WhatIfOption) => {
    const timeDelta = Math.round(item.time_min - baselineItem.time_min);
    const costDelta = Math.round(item.cost_inr - baselineItem.cost_inr);
    const crowdDelta = CROWD_ORDER[item.crowd_level] - CROWD_ORDER[baselineItem.crowd_level];

    const timeText =
      timeDelta < 0
        ? t('whatif.saveTime', { min: Math.abs(timeDelta) })
        : timeDelta > 0
          ? t('whatif.longerTime', { min: timeDelta })
          : t('whatif.sameTime');

    const costText =
      costDelta < 0
        ? t('whatif.saveMoney', { amount: Math.abs(costDelta) })
        : costDelta > 0
          ? t('whatif.moreMoney', { amount: costDelta })
          : t('whatif.sameMoney');

    const crowdText =
      crowdDelta < 0
        ? t('whatif.lessCrowded', {
            from: t(`crowd.${baselineItem.crowd_level}`),
            to: t(`crowd.${item.crowd_level}`),
          })
        : crowdDelta > 0
          ? t('whatif.moreCrowded', {
              from: t(`crowd.${baselineItem.crowd_level}`),
              to: t(`crowd.${item.crowd_level}`),
            })
          : t('whatif.sameCrowd');

    return {
      timeDelta,
      costDelta,
      crowdDelta,
      timeText,
      costText,
      crowdText,
    };
  };

  const activeDeltas = describeDeltas(activeItem);
  const activeReachIso = computeReachIso(activeItem.depart_time, activeItem.time_min);

  const handleUseTime = async (isRetry = false) => {
    const { origin: activeOrigin, destination: activeDestination } = deriveEndpointsFromPlan(
      origin,
      destination,
      lastResponse,
      t('plan.myLocation'),
      DEFAULT_CITY_LOCATION
    );

    const reqId = isRetry ? requestId : startNewRequestId();
    const payload = buildFormPlanRequest({
      requestId: reqId,
      origin: activeOrigin,
      destination: activeDestination,
      departAfter: activeItem.depart_time,
      arriveByHhmm: constraints.arrive_by,
      maxCostInr: constraints.max_cost_inr,
      maxWalkM: constraints.max_walk_m ?? maxWalkM,
      languageHint: language,
      userLocation: { lat: activeOrigin.lat, lon: activeOrigin.lon },
      weights,
      nightMode,
    });

    setIsSubmitting(true);
    setErrorMsg(null);
    try {
      const res = await planTrip(payload);
      if (res.status === 'error') {
        setErrorMsg(res.error_message ?? t('errors.generic'));
        return;
      }
      setConstraints({ ...constraints, depart_after: activeItem.depart_time });
      await setLastResponse(res);
      onApplied?.();
      router.replace('/results');
    } catch (err) {
      if (err instanceof ApiError && err.status === 429) {
        setErrorMsg(t('errors.rateLimited'));
      } else {
        setErrorMsg(getFriendlyErrorMessage(err, t));
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  if (isSubmitting) {
    return <LoadingSkeleton variant="screen" message={t('results.replanning')} />;
  }

  if (errorMsg) {
    return (
      <EmptyState
        variant="error"
        title={t('screens.S10')}
        message={errorMsg}
        actionLabel={t('common.tryAgain')}
        onAction={() => void handleUseTime(true)}
      />
    );
  }

  return (
    <View style={{ gap: theme.spacing.md }}>
      <View style={styles.tabsWrap}>
        {scenarios.map((item) => {
          const active = item.scenario === activeItem.scenario;
          return (
            <Chip
              key={item.scenario}
              testID={`whatif-tab-${item.scenario}`}
              accessibilityRole="tab"
              label={t(SCENARIO_LABEL_KEYS[item.scenario])}
              selected={active}
              onPress={() => setSelectedScenario(item.scenario)}
            />
          );
        })}
      </View>

      <Card testID="whatif-detail-card" padding="lg" style={styles.card}>
        <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
          {t('whatif.departAt', { time: formatIstTime(activeItem.depart_time, language) })}
        </Text>
        <Text style={[theme.typography.caption, { color: theme.colors.primary }]}>
          {t('whatif.departReach', {
            depart: formatIstTime(activeItem.depart_time, language),
            arrive: formatIstTime(activeReachIso, language),
          })}
        </Text>

        <View style={styles.rowInline}>
          <Text style={[theme.typography.body, { color: theme.colors.text }]}>
            {formatDurationMin(activeItem.time_min)}
          </Text>
          <Text style={[theme.typography.body, { color: theme.colors.primary }]}>
            {formatInr(activeItem.cost_inr, false, language)}
          </Text>
        </View>

        <View style={styles.rowInline}>
          <CrowdBadge level={activeItem.crowd_level} />
          {showPOnTime ? (
            <View style={styles.rowInline}>
              <Text style={[theme.typography.caption, { color: theme.colors.text }]}>
                {t('results.onTime', { pct: formatProbabilityPct(activeItem.p_on_time) })}
              </Text>
            </View>
          ) : null}
        </View>

        {activeItem.scenario !== baselineItem.scenario ? (
          <View
            testID="whatif-savings-box"
            style={[
              styles.savingsBox,
              {
                backgroundColor: theme.colors.surfaceElevated,
                borderColor: theme.colors.border,
                borderRadius: theme.radii.card,
                padding: theme.spacing.sm,
              },
            ]}
          >
            <Text
              style={[
                theme.typography.label,
                {
                  color:
                    activeDeltas.timeDelta < 0
                      ? theme.colors.success
                      : activeDeltas.timeDelta > 0
                        ? theme.colors.warningText
                        : theme.colors.textSecondary,
                },
              ]}
            >
              {activeDeltas.timeText}
            </Text>
            <Text
              style={[
                theme.typography.label,
                {
                  color:
                    activeDeltas.costDelta < 0
                      ? theme.colors.success
                      : activeDeltas.costDelta > 0
                        ? theme.colors.warningText
                        : theme.colors.textSecondary,
                },
              ]}
            >
              {activeDeltas.costText}
            </Text>
            <Text
              style={[
                theme.typography.label,
                {
                  color:
                    activeDeltas.crowdDelta < 0
                      ? theme.colors.success
                      : activeDeltas.crowdDelta > 0
                        ? theme.colors.danger
                        : theme.colors.textSecondary,
                },
              ]}
            >
              {activeDeltas.crowdText}
            </Text>
          </View>
        ) : null}
      </Card>

      {scenarios.length > 1 ? (
        <Card testID="whatif-comparison-list" padding="md" style={styles.card}>
          <Text style={[theme.typography.label, { color: theme.colors.text }]}>
            {t('whatif.compareAllTitle')}
          </Text>
          {scenarios.map((item) => {
            const deltas = describeDeltas(item);
            const reachIso = computeReachIso(item.depart_time, item.time_min);
            const isSelected = item.scenario === activeItem.scenario;
            return (
              <Pressable
                key={`compare-${item.scenario}`}
                accessibilityRole="button"
                onPress={() => setSelectedScenario(item.scenario)}
                style={[
                  styles.compareRow,
                  {
                    minHeight: theme.minTapTarget,
                    backgroundColor: isSelected
                      ? theme.colors.surfaceElevated
                      : theme.colors.background,
                    borderColor: isSelected ? theme.colors.primary : theme.colors.border,
                    borderRadius: theme.radii.card,
                    padding: theme.spacing.sm,
                  },
                ]}
              >
                <View style={styles.compareRowTop}>
                  <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                    {t(SCENARIO_LABEL_KEYS[item.scenario])} ·{' '}
                    {formatIstTime(item.depart_time, language)} →{' '}
                    {formatIstTime(reachIso, language)}
                  </Text>
                  <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
                    {formatDurationMin(item.time_min)} · {formatInr(item.cost_inr, false, language)}
                  </Text>
                </View>
                <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
                  {t(`crowd.${item.crowd_level}`)} ·{' '}
                  {t('results.onTime', { pct: formatProbabilityPct(item.p_on_time) })}
                  {item.scenario !== baselineItem.scenario
                    ? ` · ${deltas.timeText} · ${deltas.costText}`
                    : ''}
                </Text>
              </Pressable>
            );
          })}
        </Card>
      ) : null}

      {lastResponse.latest_safe_departure ? (
        <Text
          testID="whatif-latest-safe"
          style={[theme.typography.label, { color: theme.colors.warningText }]}
        >
          {t('whatif.latestSafeDeparture', {
            time: formatIstTime(lastResponse.latest_safe_departure, language),
          })}
        </Text>
      ) : null}

      <PrimaryButton
        testID="whatif-use-this-time"
        label={t('whatif.useThisTime')}
        onPress={() => void handleUseTime(false)}
      />
    </View>
  );
}

export interface WhatIfSheetProps {
  visible: boolean;
  onClose: () => void;
}

export function WhatIfSheet({ visible, onClose }: WhatIfSheetProps) {
  const { t } = useTranslation();
  const theme = useAppTheme();

  return (
    <Modal visible={visible} animationType="slide" transparent onRequestClose={onClose}>
      <View style={[styles.backdrop, { backgroundColor: theme.colors.backdrop }]}>
        <View
          style={[
            styles.sheet,
            {
              backgroundColor: theme.colors.background,
              borderColor: theme.colors.border,
              borderTopLeftRadius: theme.radii.card,
              borderTopRightRadius: theme.radii.card,
              padding: theme.spacing.lg,
            },
          ]}
        >
          <View style={styles.sheetHeader}>
            <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
              {t('screens.S10')}
            </Text>
            <Pressable
              accessibilityRole="button"
              onPress={onClose}
              style={{ minHeight: theme.minTapTarget, justifyContent: 'center', paddingHorizontal: theme.spacing.sm }}
            >
              <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
                {t('common.done')}
              </Text>
            </Pressable>
          </View>

          <ScrollView contentContainerStyle={{ paddingBottom: theme.spacing.xl }}>
            <WhatIfPanel onApplied={onClose} />
          </ScrollView>
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  tabsWrap: {
    flexDirection: 'row',
    flexWrap: 'wrap',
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
  savingsBox: {
    borderWidth: 1,
    gap: 4,
  },
  compareRow: {
    borderWidth: 1,
    gap: 4,
    justifyContent: 'center',
  },
  compareRowTop: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: 6,
  },
  backdrop: {
    flex: 1,
    justifyContent: 'flex-end',
  },
  sheet: {
    maxHeight: '85%',
    borderTopWidth: 1,
    gap: 12,
  },
  sheetHeader: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
});
