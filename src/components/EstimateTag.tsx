import React from 'react';
import { useTranslation } from 'react-i18next';
import { Text, View } from 'react-native';

export interface EstimateTagProps {
  variant?: 'estimate' | 'schedule_based';
}

export function EstimateTag({ variant = 'estimate' }: EstimateTagProps) {
  const { t } = useTranslation();
  return (
    <View>
      <Text>{variant === 'schedule_based' ? t('common.scheduleBased') : t('common.estimate')}</Text>
    </View>
  );
}

