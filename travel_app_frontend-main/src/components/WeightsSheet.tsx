import Slider from '@react-native-community/slider';
import React from 'react';
import { useTranslation } from 'react-i18next';
import { Modal, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useAppTheme } from '@/theme';
import type { Weights } from '@/types';
import {
  WEIGHT_KEYS,
  WEIGHT_PRESETS,
  adjustWeight,
  normaliseWeights,
  type WeightKey,
} from '@/utils/weights';

export interface WeightsSlidersPanelProps {
  weights: Weights;
  onChange: (next: Weights) => void;
}

const PRESET_LIST: Array<{
  key: keyof typeof WEIGHT_PRESETS;
  i18nKey: string;
}> = [
  { key: 'cheapest', i18nKey: 'weights.presetCheapest' },
  { key: 'fastest', i18nKey: 'weights.presetFastest' },
  { key: 'most_comfortable', i18nKey: 'weights.presetMostComfortable' },
  { key: 'safest', i18nKey: 'weights.presetSafest' },
];

function isPresetActive(current: Weights, preset: Weights): boolean {
  return WEIGHT_KEYS.every((k) => Math.abs(current[k] - preset[k]) < 0.015);
}

export function WeightsSlidersPanel({ weights, onChange }: WeightsSlidersPanelProps) {
  const { t } = useTranslation();
  const theme = useAppTheme();
  const safeWeights = normaliseWeights(weights);

  const totalPct = Math.round(
    WEIGHT_KEYS.reduce((sum, key) => sum + safeWeights[key], 0) * 100
  );

  const handleSliderChange = (key: WeightKey, value: number) => {
    onChange(adjustWeight(safeWeights, key, value));
  };

  return (
    <View style={{ gap: theme.spacing.md }}>
      <View style={styles.headerRow}>
        <Text style={[theme.typography.label, { color: theme.colors.textMuted }]}>
          {t('weights.presetsLabel')}
        </Text>
        <Text
          testID="weights-total-pct"
          style={[theme.typography.label, { color: theme.colors.primary }]}
        >
          {t('weights.totalLabel', { total: totalPct })}
        </Text>
      </View>

      <View style={[styles.presetWrap, { gap: theme.spacing.sm }]}>
        {PRESET_LIST.map((preset) => {
          const presetWeights = WEIGHT_PRESETS[preset.key];
          const active = isPresetActive(safeWeights, presetWeights);
          return (
            <Pressable
              key={preset.key}
              testID={`preset-${preset.key}`}
              accessibilityRole="button"
              onPress={() => onChange(normaliseWeights(presetWeights))}
              style={[
                styles.presetChip,
                {
                  backgroundColor: active ? theme.colors.primary : theme.colors.surfaceElevated,
                  borderColor: active ? theme.colors.primary : theme.colors.border,
                  borderRadius: theme.radii.pill,
                  paddingVertical: theme.spacing.sm,
                  paddingHorizontal: theme.spacing.md,
                },
              ]}
            >
              <Text
                style={[
                  theme.typography.label,
                  { color: active ? theme.colors.primaryText : theme.colors.text },
                ]}
              >
                {t(preset.i18nKey)}
              </Text>
            </Pressable>
          );
        })}
      </View>

      <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
        {t('weights.subtitle')}
      </Text>

      <View style={{ gap: theme.spacing.md }}>
        {WEIGHT_KEYS.map((key) => {
          const label = t(`weights.${key}`);
          const pct = Math.round(safeWeights[key] * 100);
          return (
            <View
              key={key}
              style={[
                styles.sliderCard,
                {
                  backgroundColor: theme.colors.surface,
                  borderColor: theme.colors.border,
                  borderRadius: theme.radii.md,
                  padding: theme.spacing.md,
                },
              ]}
            >
              <View style={styles.sliderHeader}>
                <Text style={[theme.typography.body, { color: theme.colors.text }]}>{label}</Text>
                <Text
                  testID={`weight-pct-${key}`}
                  style={[theme.typography.heading, { color: theme.colors.primary }]}
                >
                  {pct}%
                </Text>
              </View>

              <View style={styles.sliderRow}>
                <Pressable
                  testID={`weight-dec-${key}`}
                  accessibilityRole="button"
                  accessibilityLabel={t('weights.decrease', { label })}
                  onPress={() => handleSliderChange(key, Math.max(0, safeWeights[key] - 0.05))}
                  style={[
                    styles.stepBtn,
                    {
                      borderColor: theme.colors.border,
                      backgroundColor: theme.colors.surfaceElevated,
                      borderRadius: theme.radii.sm,
                    },
                  ]}
                >
                  <Text style={[theme.typography.label, { color: theme.colors.text }]}>-</Text>
                </Pressable>

                <Slider
                  testID={`weight-slider-${key}`}
                  style={styles.slider}
                  minimumValue={0}
                  maximumValue={1}
                  step={0.05}
                  value={safeWeights[key]}
                  minimumTrackTintColor={theme.colors.primary}
                  maximumTrackTintColor={theme.colors.border}
                  thumbTintColor={theme.colors.primary}
                  onValueChange={(val) => handleSliderChange(key, val)}
                  accessibilityLabel={label}
                />

                <Pressable
                  testID={`weight-inc-${key}`}
                  accessibilityRole="button"
                  accessibilityLabel={t('weights.increase', { label })}
                  onPress={() => handleSliderChange(key, Math.min(1, safeWeights[key] + 0.05))}
                  style={[
                    styles.stepBtn,
                    {
                      borderColor: theme.colors.border,
                      backgroundColor: theme.colors.surfaceElevated,
                      borderRadius: theme.radii.sm,
                    },
                  ]}
                >
                  <Text style={[theme.typography.label, { color: theme.colors.text }]}>+</Text>
                </Pressable>
              </View>
            </View>
          );
        })}
      </View>
    </View>
  );
}

export interface WeightsSheetProps {
  visible: boolean;
  weights: Weights;
  onChange: (next: Weights) => void;
  onClose: () => void;
  onApply?: (next: Weights) => void;
}

export function WeightsSheet({
  visible,
  weights,
  onChange,
  onClose,
  onApply,
}: WeightsSheetProps) {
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
              {t('weights.title')}
            </Text>
            <Pressable
              testID="weights-sheet-done"
              accessibilityRole="button"
              onPress={() => {
                onApply?.(normaliseWeights(weights));
                onClose();
              }}
              style={[
                styles.doneBtn,
                {
                  backgroundColor: theme.colors.primary,
                  borderRadius: theme.radii.md,
                  paddingHorizontal: theme.spacing.md,
                  paddingVertical: theme.spacing.sm,
                },
              ]}
            >
              <Text style={[theme.typography.label, { color: theme.colors.primaryText }]}>
                {t('common.done')}
              </Text>
            </Pressable>
          </View>

          <ScrollView contentContainerStyle={{ paddingBottom: theme.spacing.xl }}>
            <WeightsSlidersPanel weights={weights} onChange={onChange} />
          </ScrollView>
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  headerRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  presetWrap: {
    flexDirection: 'row',
    flexWrap: 'wrap',
  },
  presetChip: {
    borderWidth: 1,
  },
  sliderCard: {
    borderWidth: 1,
    gap: 8,
  },
  sliderHeader: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  sliderRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  slider: {
    flex: 1,
    height: 36,
  },
  stepBtn: {
    width: 34,
    height: 34,
    borderWidth: 1,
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
  doneBtn: {
    alignItems: 'center',
    justifyContent: 'center',
  },
});
