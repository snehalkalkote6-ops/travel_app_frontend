import React, { useEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { Animated, StyleSheet, Text, View, type StyleProp, type ViewStyle } from 'react-native';
import { Card } from '@/components/Card';
import { useAppTheme } from '@/theme';

export interface LoadingSkeletonProps {
  variant?: 'screen' | 'list' | 'card' | 'inline';
  count?: number;
  message?: string;
  style?: StyleProp<ViewStyle>;
  testID?: string;
}

/**
 * Placeholder loading skeleton with subtle pulse animation and optional status message.
 */
export function LoadingSkeleton({
  variant = 'screen',
  count = 3,
  message,
  style,
  testID,
}: LoadingSkeletonProps) {
  const { t } = useTranslation();
  const theme = useAppTheme();
  const opacity = useRef(new Animated.Value(0.65)).current;

  useEffect(() => {
    // Skip continuous loop under Jest so fake timers and test cleanup remain deterministic.
    if (process.env.JEST_WORKER_ID !== undefined) return;
    const animation = Animated.loop(
      Animated.sequence([
        Animated.timing(opacity, { toValue: 1, duration: 750, useNativeDriver: false }),
        Animated.timing(opacity, { toValue: 0.55, duration: 750, useNativeDriver: false }),
      ])
    );
    animation.start();
    return () => {
      animation.stop();
    };
  }, [opacity]);

  const blocks = Array.from({ length: variant === 'card' || variant === 'inline' ? 1 : count });

  const renderSkeletonCard = (index: number) => (
    <Card key={index} padding="lg" style={{ gap: theme.spacing.sm }}>
      <View style={styles.rowBetween}>
        <Animated.View
          style={[
            styles.pillBar,
            {
              width: 84,
              height: 22,
              borderRadius: theme.radii.pill,
              backgroundColor: theme.colors.skeletonBase,
              opacity,
            },
          ]}
        />
        <Animated.View
          style={[
            styles.pillBar,
            {
              width: 64,
              height: 22,
              borderRadius: theme.radii.pill,
              backgroundColor: theme.colors.skeletonBase,
              opacity,
            },
          ]}
        />
      </View>
      <Animated.View
        style={{
          width: '78%',
          height: 18,
          borderRadius: theme.radii.sm,
          backgroundColor: theme.colors.skeletonBase,
          opacity,
        }}
      />
      <Animated.View
        style={{
          width: '52%',
          height: 14,
          borderRadius: theme.radii.sm,
          backgroundColor: theme.colors.skeletonHighlight,
          opacity,
        }}
      />
    </Card>
  );

  if (variant === 'inline' || variant === 'card') {
    return (
      <View testID={testID ?? 'state-loading'} style={[styles.inlineWrap, { gap: theme.spacing.sm }, style]}>
        {renderSkeletonCard(0)}
        {message ? (
          <Text style={[theme.typography.caption, { color: theme.colors.textSecondary, textAlign: 'center' }]}>
            {message}
          </Text>
        ) : null}
      </View>
    );
  }

  return (
    <View
      testID={testID ?? 'state-loading'}
      style={[
        styles.screenWrap,
        { backgroundColor: theme.colors.background, padding: theme.spacing.lg, gap: theme.spacing.md },
        style,
      ]}
    >
      <View style={[styles.inner, { gap: theme.spacing.md }]}>
        <Text style={[theme.typography.body, { color: theme.colors.textSecondary, textAlign: 'center' }]}>
          {message ?? t('common.loading')}
        </Text>
        {blocks.map((_, idx) => renderSkeletonCard(idx))}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  screenWrap: {
    flex: 1,
    justifyContent: 'center',
    alignItems: 'center',
  },
  inner: {
    width: '100%',
    maxWidth: 480,
  },
  inlineWrap: {
    width: '100%',
  },
  rowBetween: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  pillBar: {},
});
