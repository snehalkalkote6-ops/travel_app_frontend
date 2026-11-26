import React from 'react';
import { Text, View } from 'react-native';
import type { Recommendation } from '@/types';

export interface JourneyCardProps {
  recommendation: Recommendation;
}

export function JourneyCard({ recommendation }: JourneyCardProps) {
  return (
    <View>
      <Text>
        #{recommendation.rank} — {recommendation.metrics.time_min_p50} min
      </Text>
    </View>
  );
}

