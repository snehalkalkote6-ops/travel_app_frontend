import { useLocalSearchParams } from 'expo-router';
import React from 'react';
import { PlaceholderScreen } from '@/components/PlaceholderScreen';

export default function RouteDetailScreen() {
  const { journeyId } = useLocalSearchParams<{ journeyId?: string }>();
  return <PlaceholderScreen screenId="S08" routePath={`/route/${journeyId ?? '[journeyId]'}`} />;
}

