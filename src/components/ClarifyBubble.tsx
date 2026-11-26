import React from 'react';
import { Text, View } from 'react-native';

export interface ClarifyBubbleProps {
  question: string;
}

export function ClarifyBubble({ question }: ClarifyBubbleProps) {
  return (
    <View>
      <Text>{question}</Text>
    </View>
  );
}

