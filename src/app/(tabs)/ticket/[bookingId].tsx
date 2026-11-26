import { useLocalSearchParams } from 'expo-router';
import React from 'react';
import { PlaceholderScreen } from '@/components/PlaceholderScreen';

export default function TicketScreen() {
  const { bookingId } = useLocalSearchParams<{ bookingId?: string }>();
  return <PlaceholderScreen screenId="S12" routePath={`/ticket/${bookingId ?? '[bookingId]'}`} />;
}

