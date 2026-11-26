import React from 'react';
import { useTranslation } from 'react-i18next';
import { Text, View } from 'react-native';

export interface SafetyChipProps {
  score: number;
}

export function SafetyChip({ score }: SafetyChipProps) {
  const { t } = useTranslation();
  return (
    <View>
      <Text>
        {score.toFixed(2)} ({t('common.estimate')})
      </Text>
    </View>
  );
}

