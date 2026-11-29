import React from 'react';
import { useTranslation } from 'react-i18next';
import { StyleSheet, Text, View } from 'react-native';
import { useAppTheme } from '@/theme';
import type { CrowdLevel } from '@/types';
import { EstimateTag } from './EstimateTag';

export interface CrowdBadgeProps {
  level: CrowdLevel;
  isEstimate?: boolean;
}

const CROWD_ICONS: Record<CrowdLevel, string> = {
  Low: '○',
  Medium: '◐',
  High: '●',
};

export function CrowdBadge({ level, isEstimate = false }: CrowdBadgeProps) {
  const { t } = useTranslation();
  const theme = useAppTheme();

  const color =
    level === 'Low'
      ? theme.colors.crowdLow
      : level === 'Medium'
        ? theme.colors.crowdMedium
        : theme.colors.crowdHigh;

  return (
    <View
      style={styles.row}
      testID={`crowd-badge-${level}`}
      accessible
      accessibilityLabel={`${t('results.crowdA11y', { level: t(`crowd.${level}`) })}${
        isEstimate ? `, ${t('common.estimate')}` : ''
      }`}
    >
      <View
        style={[
          styles.badge,
          {
            borderColor: color,
            backgroundColor: theme.colors.surfaceElevated,
            borderRadius: theme.radii.pill,
          },
        ]}
      >
        <Text style={[theme.typography.caption, { color }]} accessibilityElementsHidden>
          {CROWD_ICONS[level]}
        </Text>
        <Text style={[theme.typography.caption, { color }]}>{t(`crowd.${level}`)}</Text>
      </View>
      {isEstimate ? <EstimateTag testID="crowd-estimate-tag" /> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: 4,
  },
  badge: {
    flexDirection: 'row',
    alignItems: 'center',
    borderWidth: 1,
    paddingHorizontal: 8,
    paddingVertical: 2,
    gap: 4,
  },
});
