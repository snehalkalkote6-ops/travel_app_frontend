import Slider from '@react-native-community/slider';
import React from 'react';
import { useTranslation } from 'react-i18next';
import { Modal, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { Card } from '@/components/Card';
import { Chip } from '@/components/Chip';
import { PrimaryButton } from '@/components/PrimaryButton';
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
        <Text style={[theme.typography.label, { color: theme.colors.textSecondary }]}>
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
            <Chip
              key={preset.key}
              testID={`preset-${preset.key}`}
              label={t(preset.i18nKey)}
              selected={active}
              onPress={() => onChange(normaliseWeights(presetWeights))}
            />
          );
        })}
      </View>

      <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
        {t('weights.subtitle')}
      </Text>

      <View style={{ gap: theme.spacing.md }}>
        {WEIGHT_KEYS.map((key) => {
          const label = t(`weights.${key}`);
          const pct = Math.round(safeWeights[key] * 100);
          return (
            <Card key={key} padding="md" style={styles.sliderCard}>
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
                      borderRadius: theme.radii.pill,
                      minWidth: theme.minTapTarget,
                      minHeight: theme.minTapTarget,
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
                      borderRadius: theme.radii.pill,
                      minWidth: theme.minTapTarget,
                      minHeight: theme.minTapTarget,
                    },
                  ]}
                >
                  <Text style={[theme.typography.label, { color: theme.colors.text }]}>+</Text>
                </Pressable>
              </View>
            </Card>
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
              {t('weights.title')}
            </Text>
            <PrimaryButton
              testID="weights-sheet-done"
              label={t('common.done')}
              size="md"
              onPress={() => {
                onApply?.(normaliseWeights(weights));
                onClose();
              }}
            />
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
  sliderCard: {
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
    height: 40,
  },
  stepBtn: {
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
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
