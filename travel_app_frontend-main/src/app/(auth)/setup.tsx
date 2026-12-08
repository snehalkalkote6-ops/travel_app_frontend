import { router, useLocalSearchParams } from 'expo-router';
import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { updatePreferences } from '@/api';
import { Badge } from '@/components/Badge';
import { Card } from '@/components/Card';
import { Chip } from '@/components/Chip';
import { LoadingSkeleton } from '@/components/LoadingSkeleton';
import { PrimaryButton } from '@/components/PrimaryButton';
import { ScreenHeader } from '@/components/ScreenHeader';
import { usePrefsStore, type TransportPref } from '@/store/prefs';
import { useSessionStore } from '@/store/session';
import { useAppTheme } from '@/theme';
import type { Weights } from '@/types';
import { DEFAULT_WEIGHTS, WEIGHT_KEYS, WEIGHT_PRESETS } from '@/utils/weights';

const PRIORITY_OPTIONS: Array<{
  key: 'balanced' | 'cheapest' | 'fastest' | 'most_comfortable' | 'safest';
  labelKey: string;
  weights: Weights;
}> = [
  { key: 'balanced', labelKey: 'setup.priorityBalanced', weights: { ...DEFAULT_WEIGHTS } },
  { key: 'cheapest', labelKey: 'weights.presetCheapest', weights: { ...WEIGHT_PRESETS.cheapest } },
  { key: 'fastest', labelKey: 'weights.presetFastest', weights: { ...WEIGHT_PRESETS.fastest } },
  {
    key: 'most_comfortable',
    labelKey: 'plan.presetLeastCrowded',
    weights: { ...WEIGHT_PRESETS.most_comfortable },
  },
  { key: 'safest', labelKey: 'weights.presetSafest', weights: { ...WEIGHT_PRESETS.safest } },
];

const TRANSPORT_OPTIONS: Array<{ key: TransportPref; labelKey: string }> = [
  { key: 'any', labelKey: 'setup.transportAny' },
  { key: 'bus', labelKey: 'modes.bus' },
  { key: 'metro_train', labelKey: 'setup.transportMetroTrain' },
  { key: 'auto', labelKey: 'modes.auto' },
];

const BUDGET_OPTIONS: Array<number | null> = [null, 50, 100, 200];

function weightsMatch(a: Weights, b: Weights): boolean {
  return WEIGHT_KEYS.every((k) => Math.abs(a[k] - b[k]) < 0.015);
}

export default function SetupScreen() {
  const { t } = useTranslation();
  const theme = useAppTheme();
  const { from } = useLocalSearchParams<{ from?: string }>();
  const openedFromSettings = from === 'settings';

  const isHydrated = usePrefsStore((s) => s.isHydrated);
  const language = usePrefsStore((s) => s.language);
  const storedWeights = usePrefsStore((s) => s.weights);
  const storedTransport = usePrefsStore((s) => s.preferredTransport);
  const storedBudget = usePrefsStore((s) => s.defaultBudgetInr);
  const setQuickTravelDefaults = usePrefsStore((s) => s.setQuickTravelDefaults);
  const setPreferencesSetupSeen = usePrefsStore((s) => s.setPreferencesSetupSeen);
  const applyRemotePreferences = usePrefsStore((s) => s.applyRemotePreferences);
  const setOnboardingComplete = useSessionStore((s) => s.setOnboardingComplete);

  const [selectedWeights, setSelectedWeights] = useState<Weights>(() =>
    openedFromSettings ? { ...storedWeights } : { ...DEFAULT_WEIGHTS }
  );
  const [selectedTransport, setSelectedTransport] = useState<TransportPref>(() =>
    openedFromSettings ? storedTransport : 'any'
  );
  const [selectedBudget, setSelectedBudget] = useState<number | null>(() =>
    openedFromSettings ? storedBudget : null
  );
  const [isSaving, setIsSaving] = useState(false);

  // Mark setup as shown on first launch so closing/restarting never traps the user here
  useEffect(() => {
    if (!openedFromSettings) {
      void setPreferencesSetupSeen(true);
    }
  }, [openedFromSettings, setPreferencesSetupSeen]);

  if (!isHydrated) {
    return <LoadingSkeleton variant="screen" message={t('setup.loading')} />;
  }

  if (isSaving) {
    return <LoadingSkeleton variant="screen" message={t('setup.saving')} />;
  }

  const languageName =
    language === 'hi'
      ? t('language.hindi')
      : language === 'mr'
        ? t('language.marathi')
        : t('language.english');

  const navigateNext = () => {
    if (openedFromSettings) {
      if (typeof router.canGoBack === 'function' && router.canGoBack()) {
        router.back();
      } else {
        router.replace('/profile');
      }
      return;
    }
    router.replace('/plan');
  };

  const handleSkip = async () => {
    if (!openedFromSettings) {
      await setQuickTravelDefaults({
        weights: { ...DEFAULT_WEIGHTS },
        preferredTransport: 'any',
        defaultBudgetInr: null,
      });
      await setOnboardingComplete(true);
    }
    navigateNext();
  };

  const handleSave = async () => {
    setIsSaving(true);
    try {
      await setQuickTravelDefaults({
        weights: selectedWeights,
        preferredTransport: selectedTransport,
        defaultBudgetInr: selectedBudget,
      });
      try {
        const payload = usePrefsStore.getState().toPreferencesPayload();
        const saved = await updatePreferences(payload);
        await applyRemotePreferences(saved);
      } catch {
        // Local defaults are already saved; best-effort backend sync
      }
      if (!openedFromSettings) {
        await setOnboardingComplete(true);
      }
      navigateNext();
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <SafeAreaView style={[styles.safe, { backgroundColor: theme.colors.background }]}>
      <ScrollView contentContainerStyle={[styles.scroll, { padding: theme.spacing.lg }]}>
        <View style={styles.inner}>
          <ScreenHeader
            title={t('setup.title')}
            subtitle={t('setup.subtitle')}
            rightAction={
              <Pressable
                testID="setup-skip"
                accessibilityRole="button"
                onPress={() => void handleSkip()}
                style={styles.skipBtn}
              >
                <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
                  {t('common.skip')}
                </Text>
              </Pressable>
            }
          />

          <View style={styles.langBadgeRow}>
            <Badge
              testID="setup-language-badge"
              label={t('setup.languageBadge', { lang: languageName })}
              variant="neutral"
            />
          </View>

          {/* Question 1: Priority */}
          <Card padding="lg" style={styles.questionCard}>
            <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
              {t('setup.priorityQuestion')}
            </Text>
            <View style={styles.chipRow}>
              {PRIORITY_OPTIONS.map((opt) => {
                const selected = weightsMatch(selectedWeights, opt.weights);
                return (
                  <Chip
                    key={opt.key}
                    testID={`setup-priority-${opt.key}`}
                    label={t(opt.labelKey)}
                    selected={selected}
                    onPress={() => setSelectedWeights({ ...opt.weights })}
                    style={styles.bigChip}
                  />
                );
              })}
            </View>
          </Card>

          {/* Question 2: Preferred transport */}
          <Card padding="lg" style={styles.questionCard}>
            <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
              {t('setup.transportQuestion')}
            </Text>
            <View style={styles.chipRow}>
              {TRANSPORT_OPTIONS.map((opt) => {
                const selected = selectedTransport === opt.key;
                return (
                  <Chip
                    key={opt.key}
                    testID={`setup-transport-${opt.key}`}
                    label={t(opt.labelKey)}
                    selected={selected}
                    onPress={() => setSelectedTransport(opt.key)}
                    style={styles.bigChip}
                  />
                );
              })}
            </View>
          </Card>

          {/* Question 3: Typical budget */}
          <Card padding="lg" style={styles.questionCard}>
            <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
              {t('setup.budgetQuestion')}
            </Text>
            <View style={styles.chipRow}>
              {BUDGET_OPTIONS.map((amount) => {
                const selected = selectedBudget === amount;
                const label =
                  amount === null ? t('plan.budgetNoLimit') : t('plan.budgetRs', { amount });
                return (
                  <Chip
                    key={amount ?? 'no_limit'}
                    testID={`setup-budget-${amount ?? 'no-limit'}`}
                    label={label}
                    selected={selected}
                    onPress={() => setSelectedBudget(amount)}
                    style={styles.bigChip}
                  />
                );
              })}
            </View>
          </Card>

          <PrimaryButton
            testID="setup-save"
            label={openedFromSettings ? t('setup.saveSettingsButton') : t('setup.saveButton')}
            onPress={() => void handleSave()}
          />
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
    gap: 16,
    paddingBottom: 32,
  },
  skipBtn: {
    minHeight: 48,
    paddingHorizontal: 12,
    justifyContent: 'center',
    alignItems: 'center',
  },
  langBadgeRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
  },
  questionCard: {
    gap: 12,
  },
  chipRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 10,
  },
  bigChip: {
    minHeight: 48,
    paddingHorizontal: 18,
    paddingVertical: 10,
  },
});
