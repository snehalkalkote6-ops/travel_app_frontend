import React from 'react';
import { useTranslation } from 'react-i18next';
import { StyleSheet, Text, View } from 'react-native';
import { Card } from '@/components/Card';
import { PrimaryButton } from '@/components/PrimaryButton';
import { SecondaryButton } from '@/components/SecondaryButton';
import { useAppTheme } from '@/theme';

export interface EmptyStateProps {
  variant?: 'empty' | 'error';
  icon?: string;
  title?: string;
  message?: string;
  actionLabel?: string;
  onAction?: () => void;
  secondaryLabel?: string;
  onSecondaryAction?: () => void;
  testID?: string;
}

/**
 * Centered empty or error state card with optional primary and secondary actions.
 */
export function EmptyState({
  variant = 'empty',
  icon,
  title,
  message,
  actionLabel,
  onAction,
  secondaryLabel,
  onSecondaryAction,
  testID,
}: EmptyStateProps) {
  const { t } = useTranslation();
  const theme = useAppTheme();
  const isError = variant === 'error';

  return (
    <View
      testID={testID ?? (isError ? 'state-error' : 'state-empty')}
      style={[
        styles.centered,
        { backgroundColor: theme.colors.background, padding: theme.spacing.lg },
      ]}
    >
      <Card
        variant={isError ? 'danger' : 'default'}
        padding="xl"
        style={[
          styles.card,
          {
            backgroundColor: theme.colors.surface,
          },
        ]}
      >
        {icon ? (
          <Text
            accessibilityElementsHidden
            style={[theme.typography.title, { color: isError ? theme.colors.danger : theme.colors.primary }]}
          >
            {icon}
          </Text>
        ) : null}

        {title ? (
          <Text
            style={[
              theme.typography.heading,
              { color: isError ? theme.colors.danger : theme.colors.text },
            ]}
          >
            {title}
          </Text>
        ) : null}

        <Text style={[theme.typography.body, { color: theme.colors.textSecondary }]}>
          {message ?? t('errors.generic')}
        </Text>

        {(actionLabel && onAction) || (secondaryLabel && onSecondaryAction) ? (
          <View style={[styles.actions, { marginTop: theme.spacing.md, gap: theme.spacing.sm }]}>
            {actionLabel && onAction ? (
              <PrimaryButton label={actionLabel} size="md" onPress={onAction} />
            ) : null}
            {secondaryLabel && onSecondaryAction ? (
              <SecondaryButton label={secondaryLabel} size="md" onPress={onSecondaryAction} />
            ) : null}
          </View>
        ) : null}
      </Card>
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
  },
  actions: {
    flexDirection: 'row',
    flexWrap: 'wrap',
  },
});
