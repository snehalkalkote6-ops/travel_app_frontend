import React from 'react';
import { useTranslation } from 'react-i18next';
import { StyleSheet, View } from 'react-native';
import { Badge, type BadgeVariant } from '@/components/Badge';
import type { CrowdLevel } from '@/types';

export interface CrowdBadgeProps {
  level: CrowdLevel;
  isEstimate?: boolean;
}

const CROWD_ICONS: Record<CrowdLevel, string> = {
  Low: '○',
  Medium: '◐',
  High: '●',
};

const CROWD_VARIANT: Record<CrowdLevel, BadgeVariant> = {
  Low: 'success',
  Medium: 'warning',
  High: 'danger',
};

export function CrowdBadge({ level }: CrowdBadgeProps) {
  const { t } = useTranslation();

  return (
    <View
      style={styles.row}
      testID={`crowd-badge-${level}`}
      accessible
      accessibilityLabel={t('results.crowdA11y', { level: t(`crowd.${level}`) })}
    >
      <Badge
        icon={CROWD_ICONS[level]}
        label={t(`crowd.${level}`)}
        variant={CROWD_VARIANT[level]}
      />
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
});
