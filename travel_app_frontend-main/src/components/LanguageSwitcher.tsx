import React from 'react';
import { useTranslation } from 'react-i18next';
import { StyleSheet, View, type StyleProp, type ViewStyle } from 'react-native';
import { updatePreferences } from '@/api';
import { Chip } from '@/components/Chip';
import { env } from '@/config/env';
import { usePrefsStore } from '@/store/prefs';
import { useSessionStore } from '@/store/session';
import type { Language } from '@/types';

const LANGUAGES: Array<{ code: Language; labelKey: string }> = [
  { code: 'en', labelKey: 'language.english' },
  { code: 'hi', labelKey: 'language.hindi' },
  { code: 'mr', labelKey: 'language.marathi' },
];

export interface LanguageSwitcherProps {
  testIDPrefix?: string;
  style?: StyleProp<ViewStyle>;
}

/**
 * Compact trilingual language switcher (English / हिन्दी / मराठी).
 */
export function LanguageSwitcher({ testIDPrefix = 'lang', style }: LanguageSwitcherProps) {
  const { t } = useTranslation();
  const language = usePrefsStore((s) => s.language);
  const setLanguage = usePrefsStore((s) => s.setLanguage);
  const accessToken = useSessionStore((s) => s.accessToken);

  const handleSelect = (code: Language) => {
    void setLanguage(code).then(() => {
      if (accessToken && !env.USE_MOCK) {
        void updatePreferences(usePrefsStore.getState().toPreferencesPayload()).catch(() => {});
      }
    });
  };

  return (
    <View style={[styles.row, style]} testID={`${testIDPrefix}-switcher`}>
      {LANGUAGES.map((lang) => (
        <Chip
          key={lang.code}
          testID={`${testIDPrefix}-${lang.code}`}
          compact
          label={t(lang.labelKey)}
          selected={language === lang.code}
          onPress={() => handleSelect(lang.code)}
        />
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  row: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 8,
  },
});
