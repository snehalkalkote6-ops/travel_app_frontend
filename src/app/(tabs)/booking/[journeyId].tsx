import { useLocalSearchParams } from 'expo-router';
import React from 'react';
import { PlaceholderScreen } from '@/components/PlaceholderScreen';

export default function BookingScreen() {
  const { journeyId } = useLocalSearchParams<{ journeyId?: string }>();
  return <PlaceholderScreen screenId="S11" routePath={`/booking/${journeyId ?? '[journeyId]'}`} />;
}

