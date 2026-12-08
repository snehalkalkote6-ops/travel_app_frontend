import { useQueryClient } from '@tanstack/react-query';
import { router } from 'expo-router';
import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Modal, Pressable, ScrollView, StyleSheet, Switch, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { deleteAccount, updatePreferences } from '@/api';
import { PermissionDialogs } from '@/components/PermissionDialogs';
import { WeightsSheet } from '@/components/WeightsSheet';
import { env } from '@/config/env';
import {
  usePrefsStore,
  type DistanceUnitPref,
  type NightModePref,
} from '@/store/prefs';
import { useSessionStore } from '@/store/session';
import { useAppTheme } from '@/theme';
import type { Language } from '@/types';
import { deleteAllLocalData } from '@/utils/localData';
import { formatDistance, formatProbabilityPct } from '@/utils/format';

const LANGUAGES: Array<{ code: Language; labelKey: string }> = [
  { code: 'en', labelKey: 'language.english' },
  { code: 'hi', labelKey: 'language.hindi' },
  { code: 'mr', labelKey: 'language.marathi' },
];

const NIGHT_MODES: Array<{ value: NightModePref; labelKey: string }> = [
  { value: 'auto', labelKey: 'setup.nightAuto' },
  { value: 'on', labelKey: 'setup.nightOn' },
  { value: 'off', labelKey: 'setup.nightOff' },
];

const WALK_PRESETS = [400, 800, 1200, 1500];

export default function ProfileScreen() {
  const { t } = useTranslation();
  const theme = useAppTheme();
  const queryClient = useQueryClient();

  const language = usePrefsStore((s) => s.language);
  const weights = usePrefsStore((s) => s.weights);
  const maxWalkM = usePrefsStore((s) => s.maxWalkM);
  const nightMode = usePrefsStore((s) => s.nightMode);
  const voiceReplies = usePrefsStore((s) => s.voiceReplies);
  const units = usePrefsStore((s) => s.units);
  const notificationsEnabled = usePrefsStore((s) => s.notificationsEnabled);

  const setLanguage = usePrefsStore((s) => s.setLanguage);
  const setWeights = usePrefsStore((s) => s.setWeights);
  const setMaxWalkM = usePrefsStore((s) => s.setMaxWalkM);
  const setNightMode = usePrefsStore((s) => s.setNightMode);
  const setVoiceReplies = usePrefsStore((s) => s.setVoiceReplies);
  const setUnits = usePrefsStore((s) => s.setUnits);
  const setNotificationsEnabled = usePrefsStore((s) => s.setNotificationsEnabled);
  const applyRemotePreferences = usePrefsStore((s) => s.applyRemotePreferences);

  const clearSession = useSessionStore((s) => s.clearSession);

  const [weightsOpen, setWeightsOpen] = useState(false);
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);
  const [syncState, setSyncState] = useState<'idle' | 'saving' | 'saved' | 'error'>('idle');

  const syncPreferences = async () => {
    setSyncState('saving');
    try {
      const payload = usePrefsStore.getState().toPreferencesPayload();
      const saved = await updatePreferences(payload);
      await applyRemotePreferences(saved);
      setSyncState('saved');
    } catch {
      setSyncState('error');
    }
  };

  const handleLanguageChange = async (code: Language) => {
    await setLanguage(code);
    await syncPreferences();
  };

  const handleWalkChange = async (metres: number) => {
    setMaxWalkM(metres);
    await syncPreferences();
  };

  const handleNightModeChange = async (mode: NightModePref) => {
    setNightMode(mode);
    await syncPreferences();
  };

  const handleVoiceRepliesChange = async (val: boolean) => {
    await setVoiceReplies(val);
    await syncPreferences();
  };

  const handleUnitsChange = async (nextUnits: DistanceUnitPref) => {
    await setUnits(nextUnits);
  };

  const handleLogout = async () => {
    await clearSession();
    router.replace('/login');
  };

  const handleDeleteAllData = async () => {
    setConfirmDeleteOpen(false);
    if (!env.USE_MOCK) {
      try {
        await deleteAccount();
      } catch {
        // Proceed with clearing local data even if token already expired
      }
    }
    await deleteAllLocalData();
    queryClient.clear();
    router.replace('/onboarding');
  };

  return (
    <SafeAreaView
      edges={['bottom']}
      style={[styles.safe, { backgroundColor: theme.colors.background }]}
    >
      <ScrollView
        contentContainerStyle={[
          styles.content,
          { padding: theme.spacing.md, gap: theme.spacing.md },
        ]}
      >
        <Text style={[theme.typography.title, { color: theme.colors.text }]}>
          {t('profile.title')}
        </Text>

        {syncState !== 'idle' ? (
          <View
            style={[
              styles.banner,
              {
                backgroundColor:
                  syncState === 'error' ? theme.colors.warningBg : theme.colors.surfaceElevated,
                borderColor: syncState === 'error' ? theme.colors.danger : theme.colors.primary,
                borderRadius: theme.radii.sm,
                padding: theme.spacing.sm,
              },
            ]}
          >
            <Text style={[theme.typography.caption, { color: theme.colors.text }]}>
              {syncState === 'saving'
                ? t('profile.saving')
                : syncState === 'saved'
                  ? t('profile.saved')
                  : t('profile.saveError')}
            </Text>
          </View>
        ) : null}

        {/* Travel Preferences */}
        <View
          style={[
            styles.card,
            {
              backgroundColor: theme.colors.surface,
              borderColor: theme.colors.border,
              borderRadius: theme.radii.md,
              padding: theme.spacing.md,
            },
          ]}
        >
          <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
            {t('profile.preferencesSection')}
          </Text>

          <Text style={[theme.typography.label, { color: theme.colors.text }]}>
            {t('profile.languageLabel')}
          </Text>
          <View style={styles.chipRow}>
            {LANGUAGES.map((lang) => {
              const selected = language === lang.code;
              return (
                <Pressable
                  key={lang.code}
                  testID={`profile-lang-${lang.code}`}
                  accessibilityRole="button"
                  onPress={() => void handleLanguageChange(lang.code)}
                  style={[
                    styles.chip,
                    {
                      borderColor: selected ? theme.colors.primary : theme.colors.border,
                      backgroundColor: selected
                        ? theme.colors.surfaceElevated
                        : theme.colors.surface,
                      borderRadius: theme.radii.md,
                    },
                  ]}
                >
                  <Text
                    style={[
                      theme.typography.label,
                      { color: selected ? theme.colors.primary : theme.colors.text },
                    ]}
                  >
                    {t(lang.labelKey)}
                  </Text>
                </Pressable>
              );
            })}
          </View>

          <View style={styles.rowBetween}>
            <Text style={[theme.typography.label, { color: theme.colors.text, flex: 1 }]}>
              {t('profile.weightsLabel')}
            </Text>
            <Pressable
              testID="profile-edit-weights"
              accessibilityRole="button"
              onPress={() => setWeightsOpen(true)}
              style={[
                styles.smallBtn,
                {
                  borderColor: theme.colors.primary,
                  backgroundColor: theme.colors.surfaceElevated,
                  borderRadius: theme.radii.sm,
                },
              ]}
            >
              <Text style={[theme.typography.caption, { color: theme.colors.primary }]}>
                {t('profile.editWeights')}
              </Text>
            </Pressable>
          </View>
          <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
            {t('weights.time')} {formatProbabilityPct(weights.time, language)} · {t('weights.cost')}{' '}
            {formatProbabilityPct(weights.cost, language)} · {t('weights.safety')}{' '}
            {formatProbabilityPct(weights.safety, language)}
          </Text>

          <Text style={[theme.typography.label, { color: theme.colors.text }]}>
            {t('profile.maxWalkLabel')}: {formatDistance(maxWalkM, { units, lang: language })}
          </Text>
          <View style={styles.chipRow}>
            {WALK_PRESETS.map((metres) => {
              const selected = maxWalkM === metres;
              return (
                <Pressable
                  key={metres}
                  accessibilityRole="button"
                  onPress={() => void handleWalkChange(metres)}
                  style={[
                    styles.chip,
                    {
                      borderColor: selected ? theme.colors.primary : theme.colors.border,
                      backgroundColor: selected
                        ? theme.colors.surfaceElevated
                        : theme.colors.surface,
                      borderRadius: theme.radii.md,
                    },
                  ]}
                >
                  <Text
                    style={[
                      theme.typography.caption,
                      { color: selected ? theme.colors.primary : theme.colors.text },
                    ]}
                  >
                    {formatDistance(metres, { units, lang: language })}
                  </Text>
                </Pressable>
              );
            })}
          </View>

          <Text style={[theme.typography.label, { color: theme.colors.text }]}>
            {t('profile.nightModeLabel')}
          </Text>
          <View style={styles.chipRow}>
            {NIGHT_MODES.map((item) => {
              const selected = nightMode === item.value;
              return (
                <Pressable
                  key={item.value}
                  accessibilityRole="button"
                  onPress={() => void handleNightModeChange(item.value)}
                  style={[
                    styles.chip,
                    {
                      borderColor: selected ? theme.colors.primary : theme.colors.border,
                      backgroundColor: selected
                        ? theme.colors.surfaceElevated
                        : theme.colors.surface,
                      borderRadius: theme.radii.md,
                    },
                  ]}
                >
                  <Text
                    style={[
                      theme.typography.caption,
                      { color: selected ? theme.colors.primary : theme.colors.text },
                    ]}
                  >
                    {t(item.labelKey)}
                  </Text>
                </Pressable>
              );
            })}
          </View>
        </View>

        {/* App settings */}
        <View
          style={[
            styles.card,
            {
              backgroundColor: theme.colors.surface,
              borderColor: theme.colors.border,
              borderRadius: theme.radii.md,
              padding: theme.spacing.md,
            },
          ]}
        >
          <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
            {t('profile.appSettingsSection')}
          </Text>

          <View style={styles.rowBetween}>
            <Text style={[theme.typography.body, { color: theme.colors.text, flex: 1 }]}>
              {t('profile.voiceRepliesLabel')}
            </Text>
            <Switch
              testID="switch-voice-replies"
              value={voiceReplies}
              onValueChange={(val) => void handleVoiceRepliesChange(val)}
            />
          </View>

          <View style={styles.rowBetween}>
            <Text style={[theme.typography.body, { color: theme.colors.text, flex: 1 }]}>
              {t('profile.notificationsLabel')}
            </Text>
            <Switch
              testID="switch-notifications"
              value={notificationsEnabled}
              onValueChange={(val) => void setNotificationsEnabled(val)}
            />
          </View>

          <Text style={[theme.typography.label, { color: theme.colors.text }]}>
            {t('profile.unitsLabel')}
          </Text>
          <View style={styles.chipRow}>
            <Pressable
              accessibilityRole="button"
              onPress={() => void handleUnitsChange('auto_km_m')}
              style={[
                styles.chip,
                {
                  borderColor:
                    units === 'auto_km_m' ? theme.colors.primary : theme.colors.border,
                  backgroundColor:
                    units === 'auto_km_m' ? theme.colors.surfaceElevated : theme.colors.surface,
                  borderRadius: theme.radii.md,
                },
              ]}
            >
              <Text
                style={[
                  theme.typography.caption,
                  { color: units === 'auto_km_m' ? theme.colors.primary : theme.colors.text },
                ]}
              >
                {t('profile.unitsAuto')}
              </Text>
            </Pressable>
            <Pressable
              accessibilityRole="button"
              onPress={() => void handleUnitsChange('metres_only')}
              style={[
                styles.chip,
                {
                  borderColor:
                    units === 'metres_only' ? theme.colors.primary : theme.colors.border,
                  backgroundColor:
                    units === 'metres_only' ? theme.colors.surfaceElevated : theme.colors.surface,
                  borderRadius: theme.radii.md,
                },
              ]}
            >
              <Text
                style={[
                  theme.typography.caption,
                  { color: units === 'metres_only' ? theme.colors.primary : theme.colors.text },
                ]}
              >
                {t('profile.unitsMetres')}
              </Text>
            </Pressable>
          </View>

          <PermissionDialogs />
        </View>

        {/* Account & Data */}
        <View
          style={[
            styles.card,
            {
              backgroundColor: theme.colors.surface,
              borderColor: theme.colors.border,
              borderRadius: theme.radii.md,
              padding: theme.spacing.md,
            },
          ]}
        >
          <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
            {t('profile.accountSection')}
          </Text>

          <Pressable
            testID="profile-logout-button"
            accessibilityRole="button"
            onPress={() => void handleLogout()}
            style={[
              styles.secondaryBtn,
              {
                borderColor: theme.colors.border,
                backgroundColor: theme.colors.surface,
                borderRadius: theme.radii.md,
              },
            ]}
          >
            <Text style={[theme.typography.label, { color: theme.colors.text }]}>
              {t('profile.logOutButton')}
            </Text>
          </Pressable>

          <Pressable
            testID="profile-delete-data-button"
            accessibilityRole="button"
            onPress={() => setConfirmDeleteOpen(true)}
            style={[
              styles.secondaryBtn,
              {
                borderColor: theme.colors.danger,
                backgroundColor: theme.colors.warningBg,
                borderRadius: theme.radii.md,
              },
            ]}
          >
            <Text style={[theme.typography.label, { color: theme.colors.danger }]}>
              {t('profile.deleteDataButton')}
            </Text>
          </Pressable>
        </View>

        {/* About */}
        <View
          testID="profile-about-card"
          style={[
            styles.card,
            {
              backgroundColor: theme.colors.surface,
              borderColor: theme.colors.border,
              borderRadius: theme.radii.md,
              padding: theme.spacing.md,
            },
          ]}
        >
          <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
            {t('profile.aboutSection')}
          </Text>
          <Text style={[theme.typography.body, { color: theme.colors.text }]}>
            {t('profile.aboutDisclaimer')}
          </Text>
          <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
            {t('profile.aboutCoverage')}
          </Text>
        </View>
      </ScrollView>

      <WeightsSheet
        visible={weightsOpen}
        weights={weights}
        onChange={setWeights}
        onClose={() => setWeightsOpen(false)}
        onApply={() => {
          setWeightsOpen(false);
          void syncPreferences();
        }}
      />

      <Modal
        visible={confirmDeleteOpen}
        transparent
        animationType="fade"
        onRequestClose={() => setConfirmDeleteOpen(false)}
      >
        <View style={[styles.modalBackdrop, { backgroundColor: 'rgba(0,0,0,0.45)' }]}>
          <View
            style={[
              styles.modalCard,
              {
                backgroundColor: theme.colors.surface,
                borderColor: theme.colors.border,
                borderRadius: theme.radii.lg,
                padding: theme.spacing.lg,
              },
            ]}
          >
            <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
              {t('profile.deleteConfirmTitle')}
            </Text>
            <Text style={[theme.typography.body, { color: theme.colors.textMuted }]}>
              {t('profile.deleteConfirmMessage')}
            </Text>
            <View style={styles.modalActions}>
              <Pressable
                accessibilityRole="button"
                onPress={() => setConfirmDeleteOpen(false)}
                style={[
                  styles.smallBtn,
                  {
                    borderColor: theme.colors.border,
                    borderRadius: theme.radii.sm,
                    flex: 1,
                    alignItems: 'center',
                  },
                ]}
              >
                <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                  {t('common.cancel')}
                </Text>
              </Pressable>
              <Pressable
                testID="confirm-delete-data-button"
                accessibilityRole="button"
                onPress={() => void handleDeleteAllData()}
                style={[
                  styles.smallBtn,
                  {
                    borderColor: theme.colors.danger,
                    backgroundColor: theme.colors.danger,
                    borderRadius: theme.radii.sm,
                    flex: 1,
                    alignItems: 'center',
                  },
                ]}
              >
                <Text style={[theme.typography.label, { color: theme.colors.primaryText }]}>
                  {t('profile.deleteConfirmButton')}
                </Text>
              </Pressable>
            </View>
          </View>
        </View>
      </Modal>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: {
    flex: 1,
  },
  content: {
    paddingBottom: 32,
  },
  banner: {
    borderWidth: 1,
  },
  card: {
    borderWidth: 1,
    gap: 10,
  },
  rowBetween: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: 10,
  },
  chipRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 8,
  },
  chip: {
    borderWidth: 1,
    paddingHorizontal: 12,
    paddingVertical: 8,
    minHeight: 40,
    justifyContent: 'center',
  },
  smallBtn: {
    borderWidth: 1,
    paddingHorizontal: 12,
    paddingVertical: 8,
    minHeight: 40,
    justifyContent: 'center',
  },
  secondaryBtn: {
    borderWidth: 1,
    minHeight: 46,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 14,
  },
  modalBackdrop: {
    flex: 1,
    justifyContent: 'center',
    padding: 20,
  },
  modalCard: {
    borderWidth: 1,
    gap: 12,
  },
  modalActions: {
    flexDirection: 'row',
    gap: 10,
    marginTop: 4,
  },
});
