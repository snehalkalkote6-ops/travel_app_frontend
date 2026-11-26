import React from 'react';
import { Text, View } from 'react-native';

export interface WarningsBannerProps {
  warnings: string[];
}

export function WarningsBanner({ warnings }: WarningsBannerProps) {
  if (warnings.length === 0) return null;
  return (
    <View>
      <Text>{warnings.join(', ')}</Text>
    </View>
  );
}

