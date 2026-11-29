import React from 'react';
import { useTranslation } from 'react-i18next';
import { StyleSheet, Text, View } from 'react-native';
import { useAppTheme } from '@/theme';
import { EstimateTag } from './EstimateTag';

export interface SafetyChipProps {
  score: number;
  factors?: string[];
}

export function SafetyChip({ score, factors }: SafetyChipProps) {
  const { t } = useTranslation();
  const theme = useAppTheme();
  const iconGlyph = score >= 0.75 ? '◆' : score >= 0.5 ? '◇' : '▲';
  const labelText = t('results.safetyLabel', { score: score.toFixed(2) });

  return (
    <View
      style={styles.wrapper}
      testID="safety-chip"
      accessible
      accessibilityLabel={`${labelText}, ${t('common.estimate')}${
        factors && factors.length > 0 ? `, ${factors.map((f) => f.replace(/_/g, ' ')).join(', ')}` : ''
      }`}
    >
      <View style={styles.row}>
        <View
          style={[
            styles.chip,
            {
              borderColor: theme.colors.border,
              backgroundColor: theme.colors.surfaceElevated,
              borderRadius: theme.radii.pill,
            },
          ]}
        >
          <Text
            accessibilityElementsHidden
            style={[theme.typography.caption, { color: theme.colors.text }]}
          >
            {iconGlyph}
          </Text>
          <Text style={[theme.typography.caption, { color: theme.colors.text }]}>
            {labelText}
          </Text>
        </View>
        <EstimateTag testID="safety-estimate-tag" />
      </View>
      {factors && factors.length > 0 ? (
        <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
          {factors.map((f) => f.replace(/_/g, ' ')).join(' · ')}
        </Text>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  wrapper: {
    gap: 4,
  },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: 4,
  },
  chip: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    borderWidth: 1,
    paddingHorizontal: 8,
    paddingVertical: 2,
  },
});
