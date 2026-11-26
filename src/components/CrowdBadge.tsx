import React from 'react';
import { Text, View } from 'react-native';
import type { CrowdLevel } from '@/types';

export interface CrowdBadgeProps {
  level: CrowdLevel;
  isEstimate?: boolean;
}

export function CrowdBadge({ level }: CrowdBadgeProps) {
  return (
    <View>
      <Text>{level}</Text>
    </View>
  );
}

