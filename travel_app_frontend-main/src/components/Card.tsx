import React from 'react';
import {
  Pressable,
  StyleSheet,
  View,
  type AccessibilityProps,
  type StyleProp,
  type ViewStyle,
} from 'react-native';
import { useAppTheme } from '@/theme';

export interface CardProps extends AccessibilityProps {
  children: React.ReactNode;
  variant?: 'default' | 'elevated' | 'warning' | 'danger' | 'success';
  padding?: 'sm' | 'md' | 'lg' | 'xl' | 'none';
  onPress?: () => void;
  disabled?: boolean;
  style?: StyleProp<ViewStyle>;
  testID?: string;
}

/**
 * Surface container with standard 12px border radius, border, and soft elevation shadow.
 */
export function Card({
  children,
  variant = 'default',
  padding = 'lg',
  onPress,
  disabled = false,
  style,
  testID,
  ...a11y
}: CardProps) {
  const theme = useAppTheme();

  const backgroundColor =
    variant === 'elevated'
      ? theme.colors.surfaceElevated
      : variant === 'warning' || variant === 'danger'
        ? theme.colors.warningBg
        : theme.colors.surface;

  const borderColor =
    variant === 'danger'
      ? theme.colors.danger
      : variant === 'warning'
        ? theme.colors.warningBorder
        : variant === 'success'
          ? theme.colors.success
          : theme.colors.border;

  const padValue = padding === 'none' ? 0 : theme.spacing[padding];

  const cardStyle: ViewStyle = {
    backgroundColor,
    borderColor,
    borderRadius: theme.radii.card,
    padding: padValue,
  };

  if (onPress) {
    return (
      <Pressable
        testID={testID}
        accessibilityRole="button"
        disabled={disabled}
        onPress={onPress}
        style={({ pressed }) => [
          styles.base,
          theme.shadows.card,
          cardStyle,
          pressed && !disabled ? styles.pressed : null,
          style,
        ]}
        {...a11y}
      >
        {children}
      </Pressable>
    );
  }

  return (
    <View testID={testID} style={[styles.base, theme.shadows.card, cardStyle, style]} {...a11y}>
      {children}
    </View>
  );
}

const styles = StyleSheet.create({
  base: {
    borderWidth: 1,
    gap: 8,
  },
  pressed: {
    opacity: 0.92,
  },
});
