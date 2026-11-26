import React from 'react';
import { Text, View } from 'react-native';
import type { Leg } from '@/types';

export interface LegTimelineProps {
  legs: Leg[];
}

export function LegTimeline({ legs }: LegTimelineProps) {
  return (
    <View>
      <Text>{legs.length} legs</Text>
    </View>
  );
}

