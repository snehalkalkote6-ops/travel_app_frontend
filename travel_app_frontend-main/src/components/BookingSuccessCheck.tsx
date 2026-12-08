import React, { useEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { Animated, StyleSheet, Text, View } from 'react-native';
import { Card } from '@/components/Card';
import { useAppTheme } from '@/theme';

export interface BookingSuccessCheckProps {
  title?: string;
  subtitle?: string;
  testID?: string;
}

/**
 * Confirmation banner with an animated check circle shown when a demo booking succeeds.
 */
export function BookingSuccessCheck({
  title,
  subtitle,
  testID = 'booking-success-check',
}: BookingSuccessCheckProps) {
  const { t } = useTranslation();
  const theme = useAppTheme();
  const isTest = process.env.JEST_WORKER_ID !== undefined;
  const scaleAnim = useRef(new Animated.Value(isTest ? 1 : 0.4)).current;

  useEffect(() => {
    if (isTest) return;
    Animated.spring(scaleAnim, {
      toValue: 1,
      friction: 5,
      tension: 80,
      useNativeDriver: false,
    }).start();
  }, [isTest, scaleAnim]);

  return (
    <Card testID={testID} variant="success" padding="md" style={styles.card}>
      <View style={styles.row}>
        <Animated.View
          style={[
            styles.checkCircle,
            {
              backgroundColor: theme.colors.success,
              borderRadius: theme.radii.pill,
              transform: [{ scale: scaleAnim }],
            },
          ]}
        >
          <Text
            accessibilityElementsHidden
            style={[theme.typography.heading, { color: theme.colors.onSuccess }]}
          >
            ✓
          </Text>
        </Animated.View>
        <View style={styles.textCol}>
          <Text style={[theme.typography.heading, { color: theme.colors.success }]}>
            {title ?? t('booking.confirmedTitle')}
          </Text>
          <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
            {subtitle ?? t('booking.confirmedSubtitle')}
          </Text>
        </View>
      </View>
    </Card>
  );
}

const styles = StyleSheet.create({
  card: {
    gap: 4,
  },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
  },
  checkCircle: {
    width: 44,
    height: 44,
    alignItems: 'center',
    justifyContent: 'center',
  },
  textCol: {
    flex: 1,
    gap: 2,
  },
});
