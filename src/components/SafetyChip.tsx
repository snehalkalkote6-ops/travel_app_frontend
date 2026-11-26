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

  return (
    <View style={styles.wrapper} testID="safety-chip">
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
          <Text style={[theme.typography.caption, { color: theme.colors.text }]}>
            {t('results.safetyLabel', { score: score.toFixed(2) })}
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
    borderWidth: 1,
    paddingHorizontal: 8,
    paddingVertical: 2,
  },
});
