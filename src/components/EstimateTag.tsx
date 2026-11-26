import React from 'react';
import { useTranslation } from 'react-i18next';
import { StyleSheet, Text, View } from 'react-native';
import { useAppTheme } from '@/theme';

export interface EstimateTagProps {
  variant?: 'estimate' | 'schedule_based';
  testID?: string;
}

export function EstimateTag({ variant = 'estimate', testID }: EstimateTagProps) {
  const { t } = useTranslation();
  const theme = useAppTheme();

  return (
    <View
      testID={testID ?? `estimate-tag-${variant}`}
      style={[
        styles.tag,
        {
          backgroundColor: theme.colors.warningBg,
          borderColor: theme.colors.warningBorder,
          borderRadius: theme.radii.sm,
        },
      ]}
    >
      <Text style={[theme.typography.caption, { color: theme.colors.warningText }]}>
        {variant === 'schedule_based' ? t('common.scheduleBased') : t('common.estimate')}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  tag: {
    borderWidth: 1,
    paddingHorizontal: 6,
    paddingVertical: 1,
    alignSelf: 'flex-start',
  },
});
