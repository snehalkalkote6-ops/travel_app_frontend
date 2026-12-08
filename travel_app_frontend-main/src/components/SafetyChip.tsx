import React from 'react';
import { useTranslation } from 'react-i18next';
import { StyleSheet, Text, View } from 'react-native';
import { Badge } from '@/components/Badge';
import { useAppTheme } from '@/theme';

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
      accessibilityLabel={`${labelText}${
        factors && factors.length > 0 ? `, ${factors.map((f) => f.replace(/_/g, ' ')).join(', ')}` : ''
      }`}
    >
      <View style={styles.row}>
        <Badge
          icon={iconGlyph}
          label={labelText}
          variant={score >= 0.75 ? 'primary' : 'neutral'}
          textStyle={{ color: theme.colors.text }}
        />
      </View>
      {factors && factors.length > 0 ? (
        <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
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
});
