import React from 'react';
import { useTranslation } from 'react-i18next';
import { StyleSheet, Text, View } from 'react-native';
import { useAppTheme } from '@/theme';

export interface ClarifyBubbleProps {
  question: string;
}

export function ClarifyBubble({ question }: ClarifyBubbleProps) {
  const { t } = useTranslation();
  const theme = useAppTheme();

  return (
    <View
      testID="clarify-bubble"
      style={[
        styles.bubble,
        {
          backgroundColor: theme.colors.surfaceElevated,
          borderColor: theme.colors.primary,
          borderRadius: theme.radii.lg,
          padding: theme.spacing.md,
        },
      ]}
    >
      <Text style={[theme.typography.caption, { color: theme.colors.primary }]}>
        {t('plan.clarifyBadge')}
      </Text>
      <Text
        testID="clarify-question-text"
        style={[theme.typography.body, { color: theme.colors.text, marginTop: 4 }]}
      >
        {question}
      </Text>
      <Text style={[theme.typography.caption, { color: theme.colors.textMuted, marginTop: 4 }]}>
        {t('plan.clarifyReplyHint')}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  bubble: {
    borderWidth: 1,
    alignSelf: 'stretch',
  },
});
