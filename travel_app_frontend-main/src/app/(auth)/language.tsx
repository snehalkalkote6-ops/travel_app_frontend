import { router } from 'expo-router';
import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { Card } from '@/components/Card';
import { EmptyState } from '@/components/EmptyState';
import { LoadingSkeleton } from '@/components/LoadingSkeleton';
import { ScreenHeader } from '@/components/ScreenHeader';
import { usePrefsStore } from '@/store/prefs';
import { useAppTheme } from '@/theme';
import type { Language } from '@/types';

const LANGUAGES: Array<{ code: Language; labelKey: string }> = [
  { code: 'en', labelKey: 'language.english' },
  { code: 'hi', labelKey: 'language.hindi' },
  { code: 'mr', labelKey: 'language.marathi' },
];

export default function LanguageScreen() {
  const { t } = useTranslation();
  const theme = useAppTheme();
  const currentLang = usePrefsStore((s) => s.language);
  const setLanguage = usePrefsStore((s) => s.setLanguage);

  const [isSaving, setIsSaving] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleSelect = async (lang: Language) => {
    setIsSaving(true);
    setErrorMsg(null);
    try {
      await setLanguage(lang);
      router.push('/login');
    } catch {
      setErrorMsg(t('language.saveError'));
    } finally {
      setIsSaving(false);
    }
  };

  if (isSaving) {
    return <LoadingSkeleton variant="screen" message={t('language.saving')} />;
  }

  if (errorMsg) {
    return (
      <EmptyState
        variant="error"
        title={t('language.title')}
        message={errorMsg}
        actionLabel={t('common.retry')}
        onAction={() => setErrorMsg(null)}
      />
    );
  }

  if (LANGUAGES.length === 0) {
    return <EmptyState variant="empty" title={t('language.emptyTitle')} />;
  }

  return (
    <SafeAreaView style={[styles.safe, { backgroundColor: theme.colors.background }]}>
      <View style={[styles.container, { padding: theme.spacing.xl }]}>
        <ScreenHeader title={t('language.title')} subtitle={t('language.subtitle')} />

        <View style={{ gap: theme.spacing.md }}>
          {LANGUAGES.map((item) => {
            const active = currentLang === item.code;
            return (
              <Card
                key={item.code}
                testID={`language-btn-${item.code}`}
                padding="xl"
                onPress={() => void handleSelect(item.code)}
                style={[
                  styles.langBtn,
                  {
                    minHeight: theme.minTapTarget,
                    backgroundColor: active ? theme.colors.primary : theme.colors.surface,
                    borderColor: active ? theme.colors.primary : theme.colors.border,
                  },
                ]}
              >
                <Text
                  style={[
                    theme.typography.title,
                    { color: active ? theme.colors.primaryText : theme.colors.text },
                  ]}
                >
                  {t(item.labelKey)}
                </Text>
              </Card>
            );
          })}
        </View>

        <View />
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: {
    flex: 1,
  },
  container: {
    flex: 1,
    justifyContent: 'space-between',
    maxWidth: 480,
    width: '100%',
    alignSelf: 'center',
  },
  langBtn: {
    alignItems: 'center',
    justifyContent: 'center',
  },
});
