import { router } from 'expo-router';
import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { updatePreferences } from '@/api';
import { EmptyOrErrorState } from '@/components/EmptyOrErrorState';
import { PermissionDialogs } from '@/components/PermissionDialogs';
import { WeightsSlidersPanel } from '@/components/WeightsSheet';
import { usePrefsStore, type NightModePref } from '@/store/prefs';
import { useSessionStore } from '@/store/session';
import { useAppTheme } from '@/theme';

const WALK_PRESETS = [400, 800, 1200] as const;
const NIGHT_MODES: Array<{ value: NightModePref; labelKey: string }> = [
  { value: 'auto', labelKey: 'setup.nightAuto' },
  { value: 'on', labelKey: 'setup.nightOn' },
  { value: 'off', labelKey: 'setup.nightOff' },
];

export default function SetupScreen() {
  const { t } = useTranslation();
  const theme = useAppTheme();

  const isHydrated = usePrefsStore((s) => s.isHydrated);
  const config = usePrefsStore((s) => s.config);
  const weights = usePrefsStore((s) => s.weights);
  const maxWalkM = usePrefsStore((s) => s.maxWalkM);
  const nightMode = usePrefsStore((s) => s.nightMode);
  const setWeights = usePrefsStore((s) => s.setWeights);
  const setMaxWalkM = usePrefsStore((s) => s.setMaxWalkM);
  const setNightMode = usePrefsStore((s) => s.setNightMode);
  const applyRemotePreferences = usePrefsStore((s) => s.applyRemotePreferences);
  const toPreferencesPayload = usePrefsStore((s) => s.toPreferencesPayload);
  const setOnboardingComplete = useSessionStore((s) => s.setOnboardingComplete);

  const [isSaving, setIsSaving] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  if (!isHydrated) {
    return <EmptyOrErrorState variant="loading" message={t('setup.loading')} />;
  }

  if (isSaving) {
    return <EmptyOrErrorState variant="loading" message={t('setup.saving')} />;
  }

  const handleSave = async () => {
    setIsSaving(true);
    setErrorMsg(null);
    try {
      const payload = toPreferencesPayload();
      const saved = await updatePreferences(payload);
      await applyRemotePreferences(saved);
      await setOnboardingComplete(true);
      router.replace('/plan');
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : t('errors.generic'));
    } finally {
      setIsSaving(false);
    }
  };

  if (errorMsg) {
    return (
      <EmptyOrErrorState
        variant="error"
        title={t('setup.saveErrorTitle')}
        message={errorMsg}
        actionLabel={t('common.retry')}
        onAction={() => void handleSave()}
      />
    );
  }

  return (
    <SafeAreaView style={[styles.safe, { backgroundColor: theme.colors.background }]}>
      <ScrollView contentContainerStyle={[styles.scroll, { padding: theme.spacing.lg }]}>
        <View style={styles.inner}>
          <Text style={[theme.typography.title, { color: theme.colors.text }]}>
            {t('setup.title')}
          </Text>
          <Text style={[theme.typography.body, { color: theme.colors.textMuted }]}>
            {t('setup.subtitle')}
          </Text>

          {!config ? (
            <View
              style={[
                styles.notice,
                {
                  backgroundColor: theme.colors.surfaceElevated,
                  borderColor: theme.colors.border,
                  borderRadius: theme.radii.md,
                  padding: theme.spacing.md,
                },
              ]}
            >
              <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
                {t('setup.emptyConfigMessage')}
              </Text>
            </View>
          ) : null}

          <WeightsSlidersPanel weights={weights} onChange={setWeights} />

          <View style={{ gap: theme.spacing.sm }}>
            <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
              {t('setup.maxWalkTitle')}
            </Text>
            <View style={styles.chipRow}>
              {WALK_PRESETS.map((metres) => {
                const active = maxWalkM === metres;
                return (
                  <Pressable
                    key={metres}
                    testID={`walk-preset-${metres}`}
                    accessibilityRole="button"
                    onPress={() => setMaxWalkM(metres)}
                    style={[
                      styles.chip,
                      {
                        backgroundColor: active
                          ? theme.colors.primary
                          : theme.colors.surfaceElevated,
                        borderColor: active ? theme.colors.primary : theme.colors.border,
                        borderRadius: theme.radii.pill,
                      },
                    ]}
                  >
                    <Text
                      style={[
                        theme.typography.label,
                        { color: active ? theme.colors.primaryText : theme.colors.text },
                      ]}
                    >
                      {t('setup.maxWalkUnit', { metres })}
                    </Text>
                  </Pressable>
                );
              })}
            </View>
            <TextInput
              testID="setup-max-walk-input"
              value={String(maxWalkM)}
              onChangeText={(txt) => {
                const parsed = Number(txt.replace(/\D/g, ''));
                setMaxWalkM(Number.isFinite(parsed) ? parsed : 0);
              }}
              keyboardType="number-pad"
              style={[
                styles.input,
                theme.typography.body,
                {
                  color: theme.colors.text,
                  backgroundColor: theme.colors.surface,
                  borderColor: theme.colors.border,
                  borderRadius: theme.radii.md,
                  padding: theme.spacing.md,
                },
              ]}
            />
          </View>

          <View style={{ gap: theme.spacing.sm }}>
            <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
              {t('setup.nightModeTitle')}
            </Text>
            <View style={styles.chipRow}>
              {NIGHT_MODES.map((mode) => {
                const active = nightMode === mode.value;
                return (
                  <Pressable
                    key={mode.value}
                    testID={`night-mode-${mode.value}`}
                    accessibilityRole="button"
                    onPress={() => setNightMode(mode.value)}
                    style={[
                      styles.chip,
                      {
                        backgroundColor: active
                          ? theme.colors.primary
                          : theme.colors.surfaceElevated,
                        borderColor: active ? theme.colors.primary : theme.colors.border,
                        borderRadius: theme.radii.pill,
                      },
                    ]}
                  >
                    <Text
                      style={[
                        theme.typography.label,
                        { color: active ? theme.colors.primaryText : theme.colors.text },
                      ]}
                    >
                      {t(mode.labelKey)}
                    </Text>
                  </Pressable>
                );
              })}
            </View>
          </View>

          <View style={{ gap: theme.spacing.sm }}>
            <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
              {t('setup.permissionsTitle')}
            </Text>
            <PermissionDialogs />
          </View>

          <Pressable
            testID="setup-save"
            accessibilityRole="button"
            onPress={() => void handleSave()}
            style={[
              styles.saveBtn,
              {
                backgroundColor: theme.colors.primary,
                borderRadius: theme.radii.md,
                paddingVertical: theme.spacing.md,
              },
            ]}
          >
            <Text style={[theme.typography.heading, { color: theme.colors.primaryText }]}>
              {t('setup.saveButton')}
            </Text>
          </Pressable>
        </View>
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: {
    flex: 1,
  },
  scroll: {
    flexGrow: 1,
  },
  inner: {
    maxWidth: 540,
    width: '100%',
    alignSelf: 'center',
    gap: 20,
    paddingBottom: 32,
  },
  notice: {
    borderWidth: 1,
  },
  chipRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 8,
  },
  chip: {
    borderWidth: 1,
    paddingVertical: 8,
    paddingHorizontal: 14,
  },
  input: {
    borderWidth: 1,
  },
  saveBtn: {
    alignItems: 'center',
    justifyContent: 'center',
  },
});
