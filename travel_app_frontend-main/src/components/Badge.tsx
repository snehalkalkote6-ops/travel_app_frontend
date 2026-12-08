import React from 'react';
import {
  StyleSheet,
  Text,
  View,
  type AccessibilityProps,
  type StyleProp,
  type TextStyle,
  type ViewStyle,
} from 'react-native';
import { useAppTheme } from '@/theme';

export type BadgeVariant = 'neutral' | 'primary' | 'accent' | 'success' | 'warning' | 'danger';

export interface BadgeProps extends AccessibilityProps {
  label: string;
  icon?: string;
  variant?: BadgeVariant;
  solid?: boolean;
  style?: StyleProp<ViewStyle>;
  textStyle?: StyleProp<TextStyle>;
  testID?: string;
}

/**
 * Compact status indicator pill using semantic theme colors.
 */
export function Badge({
  label,
  icon,
  variant = 'neutral',
  solid = false,
  style,
  textStyle,
  testID,
  ...a11y
}: BadgeProps) {
  const theme = useAppTheme();

  let backgroundColor = theme.colors.surfaceElevated;
  let borderColor = theme.colors.border;
  let textColor = theme.colors.text;

  if (variant === 'primary') {
    backgroundColor = solid ? theme.colors.primary : theme.colors.primarySubtle;
    borderColor = theme.colors.primary;
    textColor = solid ? theme.colors.primaryText : theme.colors.primary;
  } else if (variant === 'accent') {
    backgroundColor = theme.colors.warningBg;
    borderColor = theme.colors.accent;
    textColor = theme.colors.warningText;
  } else if (variant === 'success') {
    backgroundColor = solid ? theme.colors.success : theme.colors.successBg;
    borderColor = theme.colors.success;
    textColor = solid ? theme.colors.onSuccess : theme.colors.successText;
  } else if (variant === 'warning') {
    backgroundColor = theme.colors.warningBg;
    borderColor = theme.colors.warningBorder;
    textColor = theme.colors.warningText;
  } else if (variant === 'danger') {
    backgroundColor = solid ? theme.colors.danger : theme.colors.dangerBg;
    borderColor = theme.colors.danger;
    textColor = solid ? theme.colors.onDanger : theme.colors.dangerText;
  }

  return (
    <View
      testID={testID}
      style={[
        styles.badge,
        {
          backgroundColor,
          borderColor,
          borderRadius: theme.radii.pill,
          paddingHorizontal: theme.spacing.sm,
          paddingVertical: theme.spacing.xs,
        },
        style,
      ]}
      {...a11y}
    >
      {icon ? (
        <Text
          accessibilityElementsHidden
          style={[theme.typography.caption, { color: textColor }, textStyle]}
        >
          {icon}
        </Text>
      ) : null}
      <Text style={[theme.typography.caption, { color: textColor }, textStyle]}>{label}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  badge: {
    flexDirection: 'row',
    alignItems: 'center',
    alignSelf: 'flex-start',
    borderWidth: 1,
    gap: 4,
  },
});
