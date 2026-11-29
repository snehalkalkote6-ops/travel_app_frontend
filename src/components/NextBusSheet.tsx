import React, { useState } from 'react';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import { Modal, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { CrowdBadge } from '@/components/CrowdBadge';
import { EmptyOrErrorState } from '@/components/EmptyOrErrorState';
import { EstimateTag } from '@/components/EstimateTag';
import { usePlanStore } from '@/store/plan';
import { useAppTheme } from '@/theme';
import { formatProbabilityPct } from '@/utils/format';

function getReasonLabel(
  reasonCode: string,
  waitMin: number | undefined,
  t: TFunction
): string {
  if (reasonCode === 'estimate_from_schedule') {
    return t('nextbus.reasonEstimateFromSchedule', { min: waitMin ?? 0 });
  }
  if (reasonCode === 'lower_crowd_higher_on_time') {
    return t('nextbus.reasonLowerCrowd');
  }
  if (reasonCode === 'bus_arriving_now') {
    return t('nextbus.reasonArrivingNow');
  }
  return t('nextbus.reasonGeneric');
}

export interface NextBusPanelProps {
  onClose?: () => void;
}

export function NextBusPanel({ onClose }: NextBusPanelProps) {
  const { t } = useTranslation();
  const theme = useAppTheme();
  const lastResponse = usePlanStore((s) => s.lastResponse);
  const [selectedAction, setSelectedAction] = useState<'take' | 'wait' | null>(null);

  const advice = lastResponse?.next_bus_advice;
  const warnings = lastResponse?.warnings ?? [];

  if (!advice || advice.buses.length === 0) {
    return (
      <EmptyOrErrorState
        variant="empty"
        title={t('nextbus.emptyTitle')}
        message={t('nextbus.emptyMessage')}
        actionLabel={onClose ? t('common.done') : undefined}
        onAction={onClose}
      />
    );
  }

  const isScheduleBased =
    advice.reason_code === 'estimate_from_schedule' || warnings.includes('live_bus_missing');

  const headline = isScheduleBased
    ? advice.decision === 'wait'
      ? t('nextbus.waitSofter', { min: advice.wait_min ?? 0 })
      : t('nextbus.takeSofter')
    : advice.decision === 'wait'
      ? t('nextbus.waitBanner', { min: advice.wait_min ?? 0 })
      : t('nextbus.takeBanner');

  return (
    <View style={{ gap: theme.spacing.md }}>
      <View
        testID="nextbus-decision-banner"
        style={[
          styles.banner,
          {
            backgroundColor: theme.colors.surfaceElevated,
            borderColor: isScheduleBased ? theme.colors.warningBorder : theme.colors.primary,
            borderRadius: theme.radii.lg,
            padding: theme.spacing.lg,
          },
        ]}
      >
        <View style={styles.bannerTop}>
          <Text style={[theme.typography.heading, { color: theme.colors.text, flex: 1 }]}>
            {headline}
          </Text>
          {isScheduleBased ? (
            <EstimateTag testID="nextbus-schedule-tag" variant="schedule_based" />
          ) : null}
        </View>

        <Text style={[theme.typography.body, { color: theme.colors.textMuted }]}>
          {getReasonLabel(advice.reason_code, advice.wait_min, t)}
        </Text>

        {advice.p_on_time_if_wait !== undefined ? (
          <View style={styles.inlineRow}>
            <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
              {t('nextbus.onTimeIfWait', {
                pct: formatProbabilityPct(advice.p_on_time_if_wait),
              })}
            </Text>
            <EstimateTag testID="nextbus-ontime-estimate-tag" />
          </View>
        ) : null}
      </View>

      <View style={{ gap: theme.spacing.sm }}>
        {advice.buses.slice(0, 4).map((bus, idx) => (
          <View
            key={`${bus.route_id}-${bus.stop_id}-${idx}`}
            testID={`nextbus-item-${idx}`}
            style={[
              styles.busCard,
              {
                backgroundColor: theme.colors.surface,
                borderColor: theme.colors.border,
                borderRadius: theme.radii.md,
                padding: theme.spacing.md,
              },
            ]}
          >
            <View style={styles.busTop}>
              <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
                {t('feedback.busLegLabel', { route: bus.route_short_name })}
              </Text>
              <View style={styles.inlineRow}>
                <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
                  {t('nextbus.arrivesIn', { min: Math.round(bus.arrives_in_min) })}
                </Text>
                {isScheduleBased ? (
                  <EstimateTag testID={`nextbus-schedule-item-${idx}`} variant="schedule_based" />
                ) : null}
              </View>
            </View>

            <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
              {bus.stop_name ?? bus.stop_id}
            </Text>

            <View style={styles.busMetrics}>
              <CrowdBadge
                level={bus.crowd_level}
                isEstimate={warnings.includes('crowd_is_estimate')}
              />
              <View style={styles.inlineRow}>
                <Text style={[theme.typography.caption, { color: theme.colors.text }]}>
                  {t('results.seatChance', { pct: formatProbabilityPct(bus.seat_chance) })}
                </Text>
                <EstimateTag testID={`nextbus-seat-estimate-${idx}`} />
              </View>
            </View>
          </View>
        ))}
      </View>

      {selectedAction ? (
        <Text
          testID="nextbus-choice-feedback"
          style={[theme.typography.label, { color: theme.colors.success, textAlign: 'center' }]}
        >
          {selectedAction === 'take' ? t('nextbus.confirmedTake') : t('nextbus.confirmedWait')}
        </Text>
      ) : null}

      <View style={styles.actionsRow}>
        <Pressable
          testID="nextbus-take-btn"
          accessibilityRole="button"
          onPress={() => setSelectedAction('take')}
          style={[
            styles.actionBtn,
            {
              backgroundColor: theme.colors.surface,
              borderColor: theme.colors.border,
              borderWidth: 1,
              borderRadius: theme.radii.md,
            },
          ]}
        >
          <Text style={[theme.typography.label, { color: theme.colors.text }]}>
            {t('nextbus.takeThisBus')}
          </Text>
        </Pressable>

        <Pressable
          testID="nextbus-wait-btn"
          accessibilityRole="button"
          onPress={() => setSelectedAction('wait')}
          style={[
            styles.actionBtn,
            {
              backgroundColor: theme.colors.primary,
              borderRadius: theme.radii.md,
            },
          ]}
        >
          <Text style={[theme.typography.label, { color: theme.colors.primaryText }]}>
            {t('nextbus.waitForNext')}
          </Text>
        </Pressable>
      </View>
    </View>
  );
}

export interface NextBusSheetProps {
  visible: boolean;
  onClose: () => void;
}

export function NextBusSheet({ visible, onClose }: NextBusSheetProps) {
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
              {t('screens.S09')}
            </Text>
            <Pressable accessibilityRole="button" onPress={onClose}>
              <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
                {t('common.done')}
              </Text>
            </Pressable>
          </View>

          <ScrollView contentContainerStyle={{ paddingBottom: theme.spacing.xl }}>
            <NextBusPanel onClose={onClose} />
          </ScrollView>
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  banner: {
    borderWidth: 1,
    gap: 8,
  },
  bannerTop: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 8,
  },
  inlineRow: {
    flexDirection: 'row',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: 6,
  },
  busCard: {
    borderWidth: 1,
    gap: 6,
  },
  busTop: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: 6,
  },
  busMetrics: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: 10,
  },
  actionsRow: {
    flexDirection: 'row',
    gap: 10,
  },
  actionBtn: {
    flex: 1,
    paddingVertical: 12,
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
