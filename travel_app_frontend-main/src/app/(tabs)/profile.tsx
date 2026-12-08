import { useQueryClient } from '@tanstack/react-query';
import { router } from 'expo-router';
import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Modal, Pressable, ScrollView, StyleSheet, Switch, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { deleteAccount, updatePreferences } from '@/api';
import { Card } from '@/components/Card';
import { Chip } from '@/components/Chip';
import { PermissionDialogs } from '@/components/PermissionDialogs';
import { PrimaryButton } from '@/components/PrimaryButton';
import { ScreenHeader } from '@/components/ScreenHeader';
import { SecondaryButton } from '@/components/SecondaryButton';
import { WeightsSheet } from '@/components/WeightsSheet';
import { env } from '@/config/env';
import {
  usePrefsStore,
  type DistanceUnitPref,
  type NightModePref,
} from '@/store/prefs';
import { usePlanStore } from '@/store/plan';
import { useSessionStore } from '@/store/session';
import { useAppTheme } from '@/theme';
import type { Language } from '@/types';
import { formatDistance, formatProbabilityPct } from '@/utils/format';
import { deleteAllLocalData } from '@/utils/localData';
import { clearTicketCache } from '@/utils/ticketCache';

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
  const [demoResetDone, setDemoResetDone] = useState(false);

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

  const handleResetDemo = async () => {
    await Promise.all([
      clearTicketCache(),
      usePlanStore.getState().resetPlanState(),
    ]);
    queryClient.removeQueries({ queryKey: ['bookings'] });
    queryClient.removeQueries({ queryKey: ['ticket'] });
    queryClient.removeQueries({ queryKey: ['booking'] });
    setDemoResetDone(true);
  };

  return (
    <SafeAreaView
      edges={['bottom']}
      style={[styles.safe, { backgroundColor: theme.colors.background }]}
    >
      <ScrollView
        contentContainerStyle={[styles.content, { padding: theme.spacing.lg }]}
      >
        <View style={[styles.inner, { gap: theme.spacing.md }]}>
          <ScreenHeader title={t('profile.title')} />

        {syncState !== 'idle' ? (
          <Card
            variant={syncState === 'error' ? 'danger' : 'elevated'}
            padding="sm"
            style={
              syncState !== 'error' ? { borderColor: theme.colors.primary } : undefined
            }
          >
            <Text style={[theme.typography.caption, { color: theme.colors.text }]}>
              {syncState === 'saving'
                ? t('profile.saving')
                : syncState === 'saved'
                  ? t('profile.saved')
                  : t('profile.saveError')}
            </Text>
          </Card>
        ) : null}

        {/* Travel Preferences */}
        <Card padding="md" style={styles.card}>
          <View style={styles.rowBetween}>
            <Text style={[theme.typography.heading, { color: theme.colors.text, flex: 1 }]}>
              {t('profile.preferencesSection')}
            </Text>
            <SecondaryButton
              testID="profile-open-setup"
              label={t('profile.quickSetupButton')}
              variant="primary"
              onPress={() => router.push('/setup?from=settings')}
            />
          </View>

          <Text style={[theme.typography.label, { color: theme.colors.text }]}>
            {t('profile.languageLabel')}
          </Text>
          <View style={styles.chipRow}>
            {LANGUAGES.map((lang) => {
              const selected = language === lang.code;
              return (
                <Chip
                  key={lang.code}
                  testID={`profile-lang-${lang.code}`}
                  label={t(lang.labelKey)}
                  selected={selected}
                  onPress={() => void handleLanguageChange(lang.code)}
                />
              );
            })}
          </View>

          <View style={styles.rowBetween}>
            <Text style={[theme.typography.label, { color: theme.colors.text, flex: 1 }]}>
              {t('profile.weightsLabel')}
            </Text>
            <SecondaryButton
              testID="profile-edit-weights"
              label={t('profile.editWeights')}
              variant="primary"
              onPress={() => setWeightsOpen(true)}
            />
          </View>
          <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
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
                <Chip
                  key={metres}
                  label={formatDistance(metres, { units, lang: language })}
                  selected={selected}
                  onPress={() => void handleWalkChange(metres)}
                />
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
                <Chip
                  key={item.value}
                  label={t(item.labelKey)}
                  selected={selected}
                  onPress={() => void handleNightModeChange(item.value)}
                />
              );
            })}
          </View>
        </Card>

        {/* App settings */}
        <Card padding="md" style={styles.card}>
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
            <Chip
              label={t('profile.unitsAuto')}
              selected={units === 'auto_km_m'}
              onPress={() => void handleUnitsChange('auto_km_m')}
            />
            <Chip
              label={t('profile.unitsMetres')}
              selected={units === 'metres_only'}
              onPress={() => void handleUnitsChange('metres_only')}
            />
          </View>

          <PermissionDialogs />
        </Card>

        {/* Account & Data */}
        <Card padding="md" style={styles.card}>
          <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
            {t('profile.accountSection')}
          </Text>

          <SecondaryButton
            testID="profile-logout-button"
            label={t('profile.logOutButton')}
            onPress={() => void handleLogout()}
          />

          <SecondaryButton
            testID="profile-delete-data-button"
            label={t('profile.deleteDataButton')}
            variant="danger"
            onPress={() => setConfirmDeleteOpen(true)}
          />
        </Card>

        {/* About */}
        <Card testID="profile-about-card" padding="md" style={styles.card}>
          <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
            {t('profile.aboutSection')}
          </Text>
          <Text style={[theme.typography.body, { color: theme.colors.text }]}>
            {t('profile.aboutDisclaimer')}
          </Text>
          <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
            {t('profile.aboutCoverage')}
          </Text>
        </Card>

        {env.SHOW_DEMO_HELPERS ? (
          <View style={styles.hiddenDemoFooter}>
            <Pressable
              testID="profile-reset-demo-button"
              accessibilityRole="button"
              onPress={() => void handleResetDemo()}
              style={styles.hiddenDemoBtn}
            >
              <Text style={[theme.typography.caption, { color: theme.colors.textSecondary, opacity: 0.7 }]}>
                {t('profile.resetDemoButton')}
              </Text>
            </Pressable>
            {demoResetDone ? (
              <Text
                testID="profile-reset-demo-done"
                style={[theme.typography.caption, { color: theme.colors.success }]}
              >
                {t('profile.resetDemoDone')}
              </Text>
            ) : null}
          </View>
        ) : null}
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
        <View style={[styles.modalBackdrop, { backgroundColor: theme.colors.backdrop }]}>
          <Card padding="lg" style={styles.modalCard}>
            <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
              {t('profile.deleteConfirmTitle')}
            </Text>
            <Text style={[theme.typography.body, { color: theme.colors.textSecondary }]}>
              {t('profile.deleteConfirmMessage')}
            </Text>
            <View style={styles.modalActions}>
              <SecondaryButton
                label={t('common.cancel')}
                onPress={() => setConfirmDeleteOpen(false)}
                style={{ flex: 1 }}
              />
              <PrimaryButton
                testID="confirm-delete-data-button"
                label={t('profile.deleteConfirmButton')}
                variant="danger"
                size="md"
                onPress={() => void handleDeleteAllData()}
                style={{ flex: 1 }}
              />
            </View>
          </Card>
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
    flexGrow: 1,
    paddingBottom: 32,
  },
  inner: {
    maxWidth: 560,
    width: '100%',
    alignSelf: 'center',
  },
  card: {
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
  modalBackdrop: {
    flex: 1,
    justifyContent: 'center',
    alignItems: 'center',
    padding: 20,
  },
  modalCard: {
    width: '100%',
    maxWidth: 420,
    gap: 12,
  },
  modalActions: {
    flexDirection: 'row',
    gap: 10,
    marginTop: 4,
  },
  hiddenDemoFooter: {
    alignItems: 'center',
    gap: 4,
    paddingTop: 4,
  },
  hiddenDemoBtn: {
    minHeight: 48,
    paddingHorizontal: 16,
    justifyContent: 'center',
    alignItems: 'center',
  },
});
