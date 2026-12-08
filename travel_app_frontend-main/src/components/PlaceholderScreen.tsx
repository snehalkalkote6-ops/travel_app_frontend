import React from 'react';
import { useTranslation } from 'react-i18next';
import { StyleSheet, Text, View } from 'react-native';
import { useAppTheme } from '@/theme';

export interface PlaceholderScreenProps {
  screenId:
    | 'S01'
    | 'S02'
    | 'S03'
    | 'S04'
    | 'S05'
    | 'S06'
    | 'S07'
    | 'S08'
    | 'S09'
    | 'S10'
    | 'S11'
    | 'S12'
    | 'S13'
    | 'S14'
    | 'S15'
    | 'S16';
  routePath: string;
}

export function PlaceholderScreen({ screenId, routePath }: PlaceholderScreenProps) {
  const { t } = useTranslation();
  const theme = useAppTheme();

  return (
    <View
      style={[
        styles.container,
        { backgroundColor: theme.colors.background, padding: theme.spacing.lg },
      ]}
    >
      <View
        style={[
          styles.card,
          {
            backgroundColor: theme.colors.surface,
            borderColor: theme.colors.border,
            borderRadius: theme.radii.lg,
            padding: theme.spacing.xl,
          },
        ]}
      >
        <Text style={[theme.typography.title, { color: theme.colors.text }]}>
          {t(`screens.${screenId}`)}
        </Text>
        <Text style={[theme.typography.label, { color: theme.colors.primary, marginTop: 8 }]}>
          {routePath}
        </Text>
        <Text style={[theme.typography.body, { color: theme.colors.textMuted, marginTop: 12 }]}>
          {t('common.placeholderNotice')}
        </Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    justifyContent: 'center',
    alignItems: 'center',
  },
  card: {
    width: '100%',
    maxWidth: 420,
    borderWidth: 1,
  },
});
