import React from 'react';
import {
  Pressable,
  StyleSheet,
  Text,
  View,
  type GestureResponderEvent,
  type PressableProps,
  type StyleProp,
  type TextStyle,
  type ViewStyle,
} from 'react-native';
import { useAppTheme } from '@/theme';
import { triggerTapFeedback } from '@/utils/haptics';

export interface ChipProps extends Omit<PressableProps, 'style'> {
  label: string;
  selected?: boolean;
  compact?: boolean;
  style?: StyleProp<ViewStyle>;
  textStyle?: StyleProp<TextStyle>;
}

/**
 * Pill-shaped interactive filter or selection chip with a 48px minimum tap target when clickable.
 */
export function Chip({
  label,
  selected = false,
  compact = false,
  onPress,
  disabled = false,
  style,
  textStyle,
  accessibilityRole,
  accessibilityLabel,
  accessibilityState,
  ...rest
}: ChipProps) {
  const theme = useAppTheme();

  const backgroundColor = selected ? theme.colors.primary : theme.colors.surfaceElevated;
  const borderColor = selected ? theme.colors.primary : theme.colors.border;
  const textColor = selected ? theme.colors.primaryText : theme.colors.text;

  if (!onPress) {
    return (
      <View
        accessibilityLabel={accessibilityLabel ?? label}
        style={[
          styles.base,
          {
            backgroundColor,
            borderColor,
            borderRadius: theme.radii.chip,
            paddingHorizontal: theme.spacing.md,
            paddingVertical: theme.spacing.xs,
          },
          style,
        ]}
        testID={rest.testID}
      >
        <Text style={[theme.typography.caption, { color: textColor }, textStyle]}>{label}</Text>
      </View>
    );
  }

  const handlePress = (event: GestureResponderEvent) => {
    triggerTapFeedback();
    onPress?.(event);
  };

  return (
    <Pressable
      accessibilityRole={accessibilityRole ?? 'button'}
      accessibilityLabel={accessibilityLabel ?? label}
      accessibilityState={{ ...accessibilityState, selected, disabled: Boolean(disabled) }}
      disabled={disabled}
      onPress={handlePress}
      style={({ pressed }) => [
        styles.base,
        {
          minHeight: compact ? 40 : theme.minTapTarget,
          backgroundColor,
          borderColor,
          borderRadius: theme.radii.chip,
          paddingHorizontal: theme.spacing.lg,
          paddingVertical: theme.spacing.sm,
          opacity: disabled ? 0.5 : pressed ? 0.85 : 1,
          transform: [{ scale: !disabled && pressed ? 0.97 : 1 }],
        },
        style,
      ]}
      {...rest}
    >
      <Text style={[theme.typography.label, { color: textColor }, textStyle]}>{label}</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  base: {
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
    flexDirection: 'row',
    gap: 4,
  },
});
