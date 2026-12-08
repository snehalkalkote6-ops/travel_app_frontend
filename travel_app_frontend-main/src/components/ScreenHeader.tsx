import React from 'react';
import { StyleSheet, Text, View, type StyleProp, type ViewStyle } from 'react-native';
import { useAppTheme } from '@/theme';

export interface ScreenHeaderProps {
  title: string;
  subtitle?: string;
  leftAction?: React.ReactNode;
  rightAction?: React.ReactNode;
  style?: StyleProp<ViewStyle>;
  testID?: string;
}

/**
 * Consistent screen header with title, optional subtitle, and left/right action slots.
 */
export function ScreenHeader({
  title,
  subtitle,
  leftAction,
  rightAction,
  style,
  testID,
}: ScreenHeaderProps) {
  const theme = useAppTheme();

  return (
    <View testID={testID} style={[styles.container, { gap: theme.spacing.xs }, style]}>
      <View style={[styles.topRow, { gap: theme.spacing.md }]}>
        {leftAction ? <View style={styles.actionSlot}>{leftAction}</View> : null}
        <Text style={[theme.typography.title, { color: theme.colors.text, flex: 1 }]}>{title}</Text>
        {rightAction ? <View style={styles.actionSlot}>{rightAction}</View> : null}
      </View>
      {subtitle ? (
        <Text style={[theme.typography.body, { color: theme.colors.textSecondary }]}>
          {subtitle}
        </Text>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    width: '100%',
  },
  topRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  actionSlot: {
    flexShrink: 0,
  },
});
