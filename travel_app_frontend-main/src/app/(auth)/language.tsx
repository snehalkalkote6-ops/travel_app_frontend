import { router } from 'expo-router';
import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { EmptyOrErrorState } from '@/components/EmptyOrErrorState';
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
    return <EmptyOrErrorState variant="loading" message={t('language.saving')} />;
  }

  if (errorMsg) {
    return (
      <EmptyOrErrorState
        variant="error"
        title={t('language.title')}
        message={errorMsg}
        actionLabel={t('common.retry')}
        onAction={() => setErrorMsg(null)}
      />
    );
  }

  if (LANGUAGES.length === 0) {
    return <EmptyOrErrorState variant="empty" title={t('language.emptyTitle')} />;
  }

  return (
    <SafeAreaView style={[styles.safe, { backgroundColor: theme.colors.background }]}>
      <View style={[styles.container, { padding: theme.spacing.xl }]}>
        <View>
          <Text style={[theme.typography.title, { color: theme.colors.text }]}>
            {t('language.title')}
          </Text>
          <Text
            style={[
              theme.typography.body,
              { color: theme.colors.textMuted, marginTop: theme.spacing.sm },
            ]}
          >
            {t('language.subtitle')}
          </Text>
        </View>

        <View style={{ gap: theme.spacing.md }}>
          {LANGUAGES.map((item) => {
            const active = currentLang === item.code;
            return (
              <Pressable
                key={item.code}
                testID={`language-btn-${item.code}`}
                accessibilityRole="button"
                onPress={() => void handleSelect(item.code)}
                style={[
                  styles.langBtn,
                  {
                    backgroundColor: active ? theme.colors.primary : theme.colors.surface,
                    borderColor: active ? theme.colors.primary : theme.colors.border,
                    borderRadius: theme.radii.lg,
                    paddingVertical: theme.spacing.xl,
                    paddingHorizontal: theme.spacing.lg,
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
              </Pressable>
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
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
