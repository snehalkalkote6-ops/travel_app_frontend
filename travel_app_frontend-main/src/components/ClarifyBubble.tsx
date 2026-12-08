import React from 'react';
import { useTranslation } from 'react-i18next';
import { StyleSheet, Text } from 'react-native';
import { Badge } from '@/components/Badge';
import { Card } from '@/components/Card';
import { useAppTheme } from '@/theme';

export interface ClarifyBubbleProps {
  question: string;
}

export function ClarifyBubble({ question }: ClarifyBubbleProps) {
  const { t } = useTranslation();
  const theme = useAppTheme();

  return (
    <Card
      testID="clarify-bubble"
      variant="elevated"
      padding="md"
      style={[
        styles.bubble,
        {
          borderColor: theme.colors.primary,
        },
      ]}
    >
      <Badge label={t('plan.clarifyBadge')} variant="primary" />
      <Text testID="clarify-question-text" style={[theme.typography.body, { color: theme.colors.text }]}>
        {question}
      </Text>
      <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
        {t('plan.clarifyReplyHint')}
      </Text>
    </Card>
  );
}

const styles = StyleSheet.create({
  bubble: {
    alignSelf: 'stretch',
    gap: 6,
  },
});
