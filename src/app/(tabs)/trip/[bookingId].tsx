import { useLocalSearchParams } from 'expo-router';
import React from 'react';
import { PlaceholderScreen } from '@/components/PlaceholderScreen';

export default function ActiveTripScreen() {
  const { bookingId } = useLocalSearchParams<{ bookingId?: string }>();
  return <PlaceholderScreen screenId="S13" routePath={`/trip/${bookingId ?? '[bookingId]'}`} />;
}

