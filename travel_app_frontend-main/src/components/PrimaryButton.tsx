import React from 'react';
import {
  ActivityIndicator,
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

export interface PrimaryButtonProps extends Omit<PressableProps, 'style' | 'children'> {
  label?: string;
  children?: React.ReactNode;
  variant?: 'primary' | 'danger' | 'success';
  size?: 'md' | 'lg';
  loading?: boolean;
  style?: StyleProp<ViewStyle>;
  textStyle?: StyleProp<TextStyle>;
}

/**
 * High-emphasis pill action button with a 48px minimum tap target.
 */
export function PrimaryButton({
  label,
  children,
  variant = 'primary',
  size = 'lg',
  loading = false,
  disabled = false,
  style,
  textStyle,
  accessibilityLabel,
  accessibilityState,
  onPress,
  ...rest
}: PrimaryButtonProps) {
  const theme = useAppTheme();

  const handlePress = (event: GestureResponderEvent) => {
    triggerTapFeedback();
    onPress?.(event);
  };

  const backgroundColor =
    variant === 'danger'
      ? theme.colors.danger
      : variant === 'success'
        ? theme.colors.success
        : theme.colors.primary;

  const textColor =
    variant === 'danger'
      ? theme.colors.onDanger
      : variant === 'success'
        ? theme.colors.onSuccess
        : theme.colors.primaryText;

  const isDisabled = Boolean(disabled || loading);
  const typographyStyle = size === 'md' ? theme.typography.label : theme.typography.heading;

  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel ?? label}
      accessibilityState={{ ...accessibilityState, disabled: isDisabled }}
      disabled={isDisabled}
      onPress={onPress ? handlePress : undefined}
      style={({ pressed }) => [
        styles.base,
        {
          minHeight: theme.minTapTarget,
          backgroundColor,
          borderRadius: theme.radii.button,
          paddingVertical: size === 'md' ? theme.spacing.sm : theme.spacing.md,
          paddingHorizontal: theme.spacing.lg,
          opacity: isDisabled ? 0.5 : pressed ? 0.88 : 1,
          transform: [{ scale: !isDisabled && pressed ? 0.98 : 1 }],
        },
        style,
      ]}
      {...rest}
    >
      {loading ? (
        <ActivityIndicator size="small" color={textColor} />
      ) : children !== undefined ? (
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
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
  },
});
