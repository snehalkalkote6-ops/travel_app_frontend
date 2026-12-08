import React from 'react';
import { useTranslation } from 'react-i18next';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';
import { useAppTheme } from '@/theme';

export interface EmptyOrErrorStateProps {
  variant?: 'loading' | 'empty' | 'error';
  title?: string;
  message?: string;
  actionLabel?: string;
  onAction?: () => void;
  secondaryLabel?: string;
  onSecondaryAction?: () => void;
  testID?: string;
}

export function EmptyOrErrorState({
  variant = 'empty',
  title,
  message,
  actionLabel,
  onAction,
  secondaryLabel,
  onSecondaryAction,
  testID,
}: EmptyOrErrorStateProps) {
  const { t } = useTranslation();
  const theme = useAppTheme();

  if (variant === 'loading') {
    return (
      <View
        testID={testID ?? 'state-loading'}
        style={[
          styles.centered,
          { backgroundColor: theme.colors.background, padding: theme.spacing.xl },
        ]}
      >
        <ActivityIndicator size="large" color={theme.colors.primary} />
        <Text
          style={[
            theme.typography.body,
            { color: theme.colors.textMuted, marginTop: theme.spacing.md, textAlign: 'center' },
          ]}
        >
          {message ?? t('common.loading')}
        </Text>
      </View>
    );
  }

  const isError = variant === 'error';

  return (
    <View
      testID={testID ?? (isError ? 'state-error' : 'state-empty')}
      style={[
        styles.centered,
        { backgroundColor: theme.colors.background, padding: theme.spacing.lg },
      ]}
    >
      <View
        style={[
          styles.card,
          {
            backgroundColor: theme.colors.surface,
            borderColor: isError ? theme.colors.danger : theme.colors.border,
            borderRadius: theme.radii.lg,
            padding: theme.spacing.xl,
          },
        ]}
      >
        {title ? (
          <Text
            style={[
              theme.typography.heading,
              { color: isError ? theme.colors.danger : theme.colors.text, marginBottom: 8 },
            ]}
          >
            {title}
          </Text>
        ) : null}

        <Text style={[theme.typography.body, { color: theme.colors.textMuted }]}>
          {message ?? t('errors.generic')}
        </Text>

        {(actionLabel && onAction) || (secondaryLabel && onSecondaryAction) ? (
          <View style={[styles.actions, { marginTop: theme.spacing.lg, gap: theme.spacing.sm }]}>
            {actionLabel && onAction ? (
              <Pressable
                accessibilityRole="button"
                onPress={onAction}
                style={[
                  styles.primaryBtn,
                  {
                    backgroundColor: theme.colors.primary,
                    borderRadius: theme.radii.md,
                    paddingVertical: theme.spacing.md,
                    paddingHorizontal: theme.spacing.lg,
                  },
                ]}
              >
                <Text style={[theme.typography.label, { color: theme.colors.primaryText }]}>
                  {actionLabel}
                </Text>
              </Pressable>
            ) : null}

            {secondaryLabel && onSecondaryAction ? (
              <Pressable
                accessibilityRole="button"
                onPress={onSecondaryAction}
                style={[
                  styles.secondaryBtn,
                  {
                    borderColor: theme.colors.border,
                    borderRadius: theme.radii.md,
                    paddingVertical: theme.spacing.md,
                    paddingHorizontal: theme.spacing.lg,
                  },
                ]}
              >
                <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                  {secondaryLabel}
                </Text>
              </Pressable>
            ) : null}
          </View>
        ) : null}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  centered: {
    flex: 1,
    justifyContent: 'center',
    alignItems: 'center',
  },
  card: {
    width: '100%',
    maxWidth: 440,
    borderWidth: 1,
  },
  actions: {
    flexDirection: 'row',
    flexWrap: 'wrap',
  },
  primaryBtn: {
    alignItems: 'center',
    justifyContent: 'center',
  },
  secondaryBtn: {
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
