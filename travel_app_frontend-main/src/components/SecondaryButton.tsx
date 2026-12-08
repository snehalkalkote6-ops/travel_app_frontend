import React from 'react';
import {
  Pressable,
  StyleSheet,
  Text,
  type GestureResponderEvent,
  type PressableProps,
  type StyleProp,
  type TextStyle,
  type ViewStyle,
} from 'react-native';
import { useAppTheme } from '@/theme';
import { triggerTapFeedback } from '@/utils/haptics';

export interface SecondaryButtonProps extends Omit<PressableProps, 'style' | 'children'> {
  label?: string;
  children?: React.ReactNode;
  variant?: 'default' | 'primary' | 'danger';
  size?: 'md' | 'lg';
  style?: StyleProp<ViewStyle>;
  textStyle?: StyleProp<TextStyle>;
}

/**
 * Outlined secondary pill button with a 48px minimum tap target.
 */
export function SecondaryButton({
  label,
  children,
  variant = 'default',
  size = 'md',
  disabled = false,
  style,
  textStyle,
  accessibilityLabel,
  accessibilityState,
  onPress,
  ...rest
}: SecondaryButtonProps) {
  const theme = useAppTheme();

  const handlePress = (event: GestureResponderEvent) => {
    triggerTapFeedback();
    onPress?.(event);
  };

  const borderColor =
    variant === 'danger'
      ? theme.colors.danger
      : variant === 'primary'
        ? theme.colors.primary
        : theme.colors.border;

  const backgroundColor =
    variant === 'danger'
      ? theme.colors.warningBg
      : variant === 'primary'
        ? theme.colors.surfaceElevated
        : theme.colors.surface;

  const textColor =
    variant === 'danger'
      ? theme.colors.danger
      : variant === 'primary'
        ? theme.colors.primary
        : theme.colors.text;

  const typographyStyle = size === 'lg' ? theme.typography.heading : theme.typography.label;

  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel ?? label}
      accessibilityState={{ ...accessibilityState, disabled: Boolean(disabled) }}
      disabled={disabled}
      onPress={onPress ? handlePress : undefined}
      style={({ pressed }) => [
        styles.base,
        {
          minHeight: theme.minTapTarget,
          backgroundColor,
          borderColor,
          borderRadius: theme.radii.button,
          paddingVertical: size === 'md' ? theme.spacing.sm : theme.spacing.md,
          paddingHorizontal: theme.spacing.lg,
          opacity: disabled ? 0.5 : pressed ? 0.84 : 1,
          transform: [{ scale: !disabled && pressed ? 0.98 : 1 }],
        },
        style,
      ]}
      {...rest}
    >
      {children !== undefined ? (
        children
      ) : (
        <Text style={[typographyStyle, { color: textColor, textAlign: 'center' }, textStyle]}>
          {label}
        </Text>
      )}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  base: {
    borderWidth: 1,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
  },
});
