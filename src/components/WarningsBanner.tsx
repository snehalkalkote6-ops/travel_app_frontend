import React, { useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { StyleSheet, Text, View } from 'react-native';
import { useAppTheme } from '@/theme';

export const ESTIMATE_WARNING_CODES = new Set([
  'crowd_is_estimate',
  'delay_is_estimate',
  'safety_is_estimate',
  'fare_is_estimate',
]);

const KNOWN_WARNING_CODES = new Set([
  ...ESTIMATE_WARNING_CODES,
  'live_bus_missing',
  'traffic_unavailable',
  'llm_parse_failed',
]);

export interface WarningsBannerProps {
  warnings: string[];
}

export function WarningsBanner({ warnings }: WarningsBannerProps) {
  const { t } = useTranslation();
  const theme = useAppTheme();

  const unknownCodes = warnings.filter((code) => !KNOWN_WARNING_CODES.has(code));

  useEffect(() => {
    for (const code of unknownCodes) {
      console.debug('[WarningsBanner] Unknown warning code:', code);
    }
  }, [unknownCodes]);

  const messages: string[] = [];
  if (warnings.some((w) => ESTIMATE_WARNING_CODES.has(w))) {
    messages.push(t('warnings.estimates'));
  }
  if (warnings.includes('llm_parse_failed')) {
    messages.push(t('warnings.llm_parse_failed'));
  }
  if (unknownCodes.length > 0) {
    messages.push(t('warnings.generic'));
  }

  if (messages.length === 0) return null;

  return (
    <View
      testID="warnings-banner"
      style={[
        styles.banner,
        {
          backgroundColor: theme.colors.warningBg,
          borderColor: theme.colors.warningBorder,
          borderRadius: theme.radii.md,
          padding: theme.spacing.md,
        },
      ]}
    >
      {messages.map((msg) => (
        <Text key={msg} style={[theme.typography.label, { color: theme.colors.warningText }]}>
          {msg}
        </Text>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  banner: {
    borderWidth: 1,
    gap: 4,
  },
});
