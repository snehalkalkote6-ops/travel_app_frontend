import { router } from 'expo-router';
import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Modal, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { ApiError, planTrip } from '@/api';
import { CrowdBadge } from '@/components/CrowdBadge';
import { EmptyOrErrorState } from '@/components/EmptyOrErrorState';
import { EstimateTag } from '@/components/EstimateTag';
import { usePlanStore } from '@/store/plan';
import { usePrefsStore } from '@/store/prefs';
import { useAppTheme } from '@/theme';
import type { WhatIfOption } from '@/types';
import { DEFAULT_CITY_LOCATION } from '@/utils/cities';
import { formatInr, formatProbabilityPct } from '@/utils/format';
import { buildFormPlanRequest } from '@/utils/planRequest';
import { formatDurationMin, formatIstTime } from '@/utils/time';

const SCENARIO_LABEL_KEYS: Record<WhatIfOption['scenario'], string> = {
  leave_now: 'whatif.leaveNow',
  leave_plus_20: 'whatif.leavePlus20',
  peak: 'whatif.peak',
  after_peak: 'whatif.afterPeak',
};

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
      <EmptyOrErrorState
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
  const showPOnTime = config?.feature_flags.show_p_on_time ?? true;
  const warnings = lastResponse.warnings;

  const handleUseTime = async (isRetry = false) => {
    const activeOrigin = origin ?? {
      name: t('plan.myLocation'),
      lat: DEFAULT_CITY_LOCATION.lat,
      lon: DEFAULT_CITY_LOCATION.lon,
    };
    const activeDestination = destination ?? {
      name: 'COEP Technological University',
      lat: 18.5293,
      lon: 73.8565,
    };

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
        setErrorMsg(err instanceof Error ? err.message : t('errors.generic'));
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  if (isSubmitting) {
    return <EmptyOrErrorState variant="loading" message={t('results.replanning')} />;
  }

  if (errorMsg) {
    return (
      <EmptyOrErrorState
        variant="error"
        title={t('screens.S10')}
        message={errorMsg}
        actionLabel={t('common.retry')}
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
            <Pressable
              key={item.scenario}
              testID={`whatif-tab-${item.scenario}`}
              accessibilityRole="tab"
              onPress={() => setSelectedScenario(item.scenario)}
              style={[
                styles.tabPill,
                {
                  backgroundColor: active
                    ? theme.colors.primary
                    : theme.colors.surfaceElevated,
                  borderColor: active ? theme.colors.primary : theme.colors.border,
                  borderRadius: theme.radii.pill,
                },
              ]}
            >
              <Text
                style={[
                  theme.typography.label,
                  { color: active ? theme.colors.primaryText : theme.colors.text },
                ]}
              >
                {t(SCENARIO_LABEL_KEYS[item.scenario])}
              </Text>
            </Pressable>
          );
        })}
      </View>

      <View
        testID="whatif-detail-card"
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
        <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
          {t('whatif.departAt', { time: formatIstTime(activeItem.depart_time, language) })}
        </Text>

        <View style={styles.rowInline}>
          <Text style={[theme.typography.body, { color: theme.colors.text }]}>
            {formatDurationMin(activeItem.time_min)}
          </Text>
          {warnings.includes('delay_is_estimate') || warnings.includes('traffic_unavailable') ? (
            <EstimateTag testID="whatif-delay-estimate-tag" />
          ) : null}
          <Text style={[theme.typography.body, { color: theme.colors.primary }]}>
            {formatInr(
              activeItem.cost_inr,
              warnings.includes('fare_is_estimate'),
              language
            )}
          </Text>
          {warnings.includes('fare_is_estimate') ? (
            <EstimateTag testID="whatif-fare-estimate-tag" />
          ) : null}
        </View>

        <View style={styles.rowInline}>
          <CrowdBadge
            level={activeItem.crowd_level}
            isEstimate={warnings.includes('crowd_is_estimate')}
          />
          {showPOnTime ? (
            <View style={styles.rowInline}>
              <Text style={[theme.typography.caption, { color: theme.colors.text }]}>
                {t('results.onTime', { pct: formatProbabilityPct(activeItem.p_on_time) })}
              </Text>
              <EstimateTag testID="whatif-ontime-estimate-tag" />
            </View>
          ) : null}
        </View>
      </View>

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

      <Pressable
        testID="whatif-use-this-time"
        accessibilityRole="button"
        onPress={() => void handleUseTime(false)}
        style={[
          styles.useBtn,
          { backgroundColor: theme.colors.primary, borderRadius: theme.radii.md },
        ]}
      >
        <Text style={[theme.typography.heading, { color: theme.colors.primaryText }]}>
          {t('whatif.useThisTime')}
        </Text>
      </Pressable>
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
      <View style={styles.backdrop}>
        <View
          style={[
            styles.sheet,
            {
              backgroundColor: theme.colors.background,
              borderColor: theme.colors.border,
              borderTopLeftRadius: theme.radii.lg,
              borderTopRightRadius: theme.radii.lg,
              padding: theme.spacing.lg,
            },
          ]}
        >
          <View style={styles.sheetHeader}>
            <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
              {t('screens.S10')}
            </Text>
            <Pressable accessibilityRole="button" onPress={onClose}>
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
  tabPill: {
    borderWidth: 1,
    paddingHorizontal: 12,
    paddingVertical: 8,
  },
  card: {
    borderWidth: 1,
    gap: 10,
  },
  rowInline: {
    flexDirection: 'row',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: 8,
  },
  useBtn: {
    paddingVertical: 14,
    alignItems: 'center',
    justifyContent: 'center',
  },
  backdrop: {
    flex: 1,
    backgroundColor: 'rgba(0,0,0,0.45)',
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

