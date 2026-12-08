import { router } from 'expo-router';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { FlatList, Pressable, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { ApiError, planTrip, updatePreferences } from '@/api';
import { deriveEndpointsFromPlan } from '@/api/adapter';
import { EmptyOrErrorState } from '@/components/EmptyOrErrorState';
import { JourneyCard } from '@/components/JourneyCard';
import { NextBusSheet } from '@/components/NextBusSheet';
import { WarningsBanner } from '@/components/WarningsBanner';
import { WeightsSheet } from '@/components/WeightsSheet';
import { WhatIfSheet } from '@/components/WhatIfSheet';
import { env } from '@/config/env';
import { usePlanStore } from '@/store/plan';
import { usePrefsStore } from '@/store/prefs';
import { useAppTheme } from '@/theme';
import type { Language, Recommendation, Weights } from '@/types';
import { playRemoteAudio, type SafeAudioPlayer } from '@/utils/audio';
import { DEFAULT_CITY_LOCATION } from '@/utils/cities';
import { formatInr, mapRemovedReasonCode } from '@/utils/format';
import { buildFormPlanRequest } from '@/utils/planRequest';
import { formatDurationMin } from '@/utils/time';

type ResultsTab = 'ranked' | 'removed';

const LANGUAGES: Array<{ code: Language; label: string }> = [
  { code: 'en', label: 'EN' },
  { code: 'hi', label: 'हिं' },
  { code: 'mr', label: 'मर' },
];

export default function ResultsScreen() {
  const { t } = useTranslation();
  const theme = useAppTheme();

  const language = usePrefsStore((s) => s.language);
  const weights = usePrefsStore((s) => s.weights);
  const maxWalkM = usePrefsStore((s) => s.maxWalkM);
  const nightMode = usePrefsStore((s) => s.nightMode);
  const config = usePrefsStore((s) => s.config);
  const setLanguage = usePrefsStore((s) => s.setLanguage);
  const setWeights = usePrefsStore((s) => s.setWeights);

  const requestId = usePlanStore((s) => s.requestId);
  const origin = usePlanStore((s) => s.origin);
  const destination = usePlanStore((s) => s.destination);
  const constraints = usePlanStore((s) => s.constraints);
  const lastResponse = usePlanStore((s) => s.lastResponse);
  const startNewRequestId = usePlanStore((s) => s.startNewRequestId);
  const setConstraints = usePlanStore((s) => s.setConstraints);
  const setSelectedJourneyId = usePlanStore((s) => s.setSelectedJourneyId);
  const setLastResponse = usePlanStore((s) => s.setLastResponse);

  const [activeTab, setActiveTab] = useState<ResultsTab>('ranked');
  const [weightsOpen, setWeightsOpen] = useState(false);
  const [nextBusOpen, setNextBusOpen] = useState(false);
  const [whatIfOpen, setWhatIfOpen] = useState(false);
  const [isReplanning, setIsReplanning] = useState(false);
  const [replanError, setReplanError] = useState<string | null>(null);
  const [isPlayingAudio, setIsPlayingAudio] = useState(false);
  const soundRef = useRef<SafeAudioPlayer | null>(null);

  useEffect(() => {
    return () => {
      if (soundRef.current) {
        soundRef.current.stop();
        soundRef.current = null;
      }
    };
  }, []);

  const showPOnTime = config?.feature_flags.show_p_on_time ?? true;

  const handleSelectJourney = useCallback(
    (journeyId: string) => {
      setSelectedJourneyId(journeyId);
      router.push(`/route/${journeyId}`);
    },
    [setSelectedJourneyId]
  );

  const renderRankedItem = useCallback(
    ({ item }: { item: Recommendation }) => (
      <JourneyCard
        recommendation={item}
        warnings={lastResponse?.warnings ?? []}
        showPOnTime={showPOnTime}
        latestSafeDeparture={lastResponse?.latest_safe_departure ?? null}
        language={language}
        originLabel={origin?.name}
        destinationLabel={destination?.name}
        onSelect={handleSelectJourney}
      />
    ),
    [
      lastResponse?.warnings,
      lastResponse?.latest_safe_departure,
      showPOnTime,
      language,
      origin?.name,
      destination?.name,
      handleSelectJourney,
    ]
  );

  const replanWithOverrides = async (
    nextWeights: Weights,
    nextBudget?: number,
    isRetry = false
  ) => {
    const { origin: activeOrigin, destination: activeDestination } = deriveEndpointsFromPlan(
      origin,
      destination,
      lastResponse,
      t('plan.myLocation'),
      DEFAULT_CITY_LOCATION
    );

    const reqId = isRetry ? requestId : startNewRequestId();
    const payload = buildFormPlanRequest({
      requestId: reqId,
      origin: activeOrigin,
      destination: activeDestination,
      departAfter: constraints.depart_after ?? null,
      arriveByHhmm: constraints.arrive_by,
      maxCostInr: nextBudget ?? constraints.max_cost_inr,
      maxWalkM: constraints.max_walk_m ?? maxWalkM,
      languageHint: language,
      userLocation: { lat: activeOrigin.lat, lon: activeOrigin.lon },
      weights: nextWeights,
      nightMode,
    });

    setIsReplanning(true);
    setReplanError(null);
    try {
      const res = await planTrip(payload);
      if (res.status === 'error') {
        setReplanError(res.error_message ?? t('errors.generic'));
        return;
      }
      await setLastResponse(res);
    } catch (err) {
      if (err instanceof ApiError && err.status === 429) {
        setReplanError(t('errors.rateLimited'));
      } else {
        setReplanError(err instanceof Error ? err.message : t('errors.generic'));
      }
    } finally {
      setIsReplanning(false);
    }
  };

  const handleToggleAudio = async (audioUrl: string) => {
    if (isPlayingAudio && soundRef.current) {
      soundRef.current.stop();
      soundRef.current = null;
      setIsPlayingAudio(false);
      return;
    }

    try {
      const player = await playRemoteAudio(audioUrl, () => {
        soundRef.current = null;
        setIsPlayingAudio(false);
      });
      if (!player) {
        setIsPlayingAudio(false);
        return;
      }
      soundRef.current = player;
      setIsPlayingAudio(true);
    } catch {
      setIsPlayingAudio(false);
    }
  };

  if (isReplanning) {
    return <EmptyOrErrorState variant="loading" message={t('results.replanning')} />;
  }

  if (replanError) {
    return (
      <EmptyOrErrorState
        variant="error"
        title={t('screens.S07')}
        message={replanError}
        actionLabel={t('common.retry')}
        onAction={() => void replanWithOverrides(weights, undefined, true)}
        secondaryLabel={t('results.editWeights')}
        onSecondaryAction={() => {
          setReplanError(null);
          setWeightsOpen(true);
        }}
      />
    );
  }

  if (!lastResponse) {
    return (
      <EmptyOrErrorState
        variant="empty"
        title={t('results.emptyTitle')}
        message={t('results.emptyMessage')}
        actionLabel={t('results.goToPlan')}
        onAction={() => router.navigate('/plan')}
      />
    );
  }

  if (lastResponse.status === 'error') {
    return (
      <EmptyOrErrorState
        variant="error"
        title={t('screens.S07')}
        message={lastResponse.error_message ?? t('errors.generic')}
        actionLabel={t('common.retry')}
        onAction={() => void replanWithOverrides(weights, undefined, true)}
        secondaryLabel={t('plan.useSliders')}
        onSecondaryAction={() => setWeightsOpen(true)}
      />
    );
  }

  const recommendations = lastResponse.recommendations;
  const removed = lastResponse.removed;
  const bestRec = recommendations[0];
  const cheapestRec =
    recommendations.length > 0
      ? recommendations.reduce((best, r) =>
          r.metrics.total_cost_inr < best.metrics.total_cost_inr ? r : best
        )
      : undefined;
  const fastestRec =
    recommendations.length > 0
      ? recommendations.reduce((best, r) =>
          r.metrics.time_min_p50 < best.metrics.time_min_p50 ? r : best
        )
      : undefined;
  const quickModeLabel = (rec: Recommendation) =>
    rec.journey.legs
      .filter((l) => l.mode !== 'walk')
      .map((l) =>
        l.route_short_name
          ? `${t(`modes.${l.mode}`, { defaultValue: l.mode })} ${l.route_short_name}`
          : t(`modes.${l.mode}`, { defaultValue: l.mode })
      )
      .join(' + ') || t('modes.walk');
  const isNoRouteState =
    recommendations.length === 0 ||
    recommendations.some((rec) =>
      removed.some((rem) => rem.journey_id === rec.journey.journey_id)
    );

  const summaryChips: string[] = [];
  if (constraints.max_cost_inr !== undefined) {
    summaryChips.push(t('plan.chips.budget', { amount: constraints.max_cost_inr }));
  }
  if (constraints.arrive_by) {
    summaryChips.push(t('plan.chips.arriveBy', { time: constraints.arrive_by }));
  }
  if (constraints.max_walk_m !== undefined) {
    summaryChips.push(t('plan.chips.maxWalk', { metres: constraints.max_walk_m }));
  }

  const renderHeader = () => (
    <View style={{ gap: theme.spacing.md, marginBottom: theme.spacing.md }}>
      {/* Header: summary chips, language switch, WeightsSheet button */}
      <View style={styles.headerRow}>
        <View style={styles.chipsWrap}>
          {summaryChips.map((chip) => (
            <View
              key={chip}
              style={[
                styles.summaryChip,
                {
                  backgroundColor: theme.colors.surfaceElevated,
                  borderColor: theme.colors.border,
                  borderRadius: theme.radii.pill,
                },
              ]}
            >
              <Text style={[theme.typography.caption, { color: theme.colors.text }]}>{chip}</Text>
            </View>
          ))}
        </View>

        <View style={styles.headerActions}>
          <View style={styles.langRow}>
            {LANGUAGES.map((lang) => {
              const active = language === lang.code;
              return (
                <Pressable
                  key={lang.code}
                  testID={`results-lang-${lang.code}`}
                  accessibilityRole="button"
                  onPress={() => {
                    void setLanguage(lang.code).then(() => {
                      if (!env.USE_MOCK) {
                        void updatePreferences(usePrefsStore.getState().toPreferencesPayload()).catch(() => { });
                      }
                    });
                  }}
                  style={[
                    styles.langPill,
                    {
                      backgroundColor: active
                        ? theme.colors.primary
                        : theme.colors.surfaceElevated,
                      borderColor: active ? theme.colors.primary : theme.colors.border,
                      borderRadius: theme.radii.sm,
                    },
                  ]}
                >
                  <Text
                    style={[
                      theme.typography.caption,
                      { color: active ? theme.colors.primaryText : theme.colors.text },
                    ]}
                  >
                    {lang.label}
                  </Text>
                </Pressable>
              );
            })}
          </View>

          <Pressable
            testID="results-weights-button"
            accessibilityRole="button"
            onPress={() => setWeightsOpen(true)}
            style={[
              styles.weightsBtn,
              {
                backgroundColor: theme.colors.surface,
                borderColor: theme.colors.border,
                borderRadius: theme.radii.md,
              },
            ]}
          >
            <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
              {t('plan.weightsButton')}
            </Text>
          </Pressable>
        </View>
      </View>

      {/* WarningsBanner at top of list */}
      <WarningsBanner warnings={lastResponse.warnings} />

      {/* Explanation card */}
      {lastResponse.explanation_text ? (
        <View
          testID="results-explanation-card"
          style={[
            styles.explanationCard,
            {
              backgroundColor: theme.colors.surface,
              borderColor: theme.colors.border,
              borderRadius: theme.radii.md,
              padding: theme.spacing.md,
            },
          ]}
        >
          <Text style={[theme.typography.body, { color: theme.colors.text, flex: 1 }]}>
            {lastResponse.explanation_text}
          </Text>

          {lastResponse.audio_url ? (
            <Pressable
              testID="results-audio-button"
              accessibilityRole="button"
              onPress={() => void handleToggleAudio(lastResponse.audio_url!)}
              style={[
                styles.audioBtn,
                {
                  backgroundColor: theme.colors.primary,
                  borderRadius: theme.radii.md,
                },
              ]}
            >
              <Text style={[theme.typography.caption, { color: theme.colors.primaryText }]}>
                {isPlayingAudio ? t('results.stopAudio') : t('results.playAudio')}
              </Text>
            </Pressable>
          ) : null}
        </View>
      ) : null}

      {/* No-route actions */}
      {isNoRouteState ? (
        <View
          testID="results-no-route-actions"
          style={[
            styles.noRouteActions,
            {
              backgroundColor: theme.colors.surfaceElevated,
              borderColor: theme.colors.warningBorder,
              borderRadius: theme.radii.md,
              padding: theme.spacing.md,
            },
          ]}
        >
          <Pressable
            testID="results-raise-budget"
            accessibilityRole="button"
            onPress={() => {
              const raised = (constraints.max_cost_inr ?? 100) + 50;
              setConstraints({ ...constraints, max_cost_inr: raised });
              void replanWithOverrides(weights, raised);
            }}
            style={[
              styles.actionBtn,
              { backgroundColor: theme.colors.primary, borderRadius: theme.radii.md },
            ]}
          >
            <Text style={[theme.typography.label, { color: theme.colors.primaryText }]}>
              {t('results.raiseBudget')}
            </Text>
          </Pressable>

          <Pressable
            testID="results-edit-weights"
            accessibilityRole="button"
            onPress={() => setWeightsOpen(true)}
            style={[
              styles.actionBtn,
              {
                backgroundColor: theme.colors.surface,
                borderColor: theme.colors.border,
                borderWidth: 1,
                borderRadius: theme.radii.md,
              },
            ]}
          >
            <Text style={[theme.typography.label, { color: theme.colors.text }]}>
              {t('results.editWeights')}
            </Text>
          </Pressable>
        </View>
      ) : null}

      {/* Quick comparison strip: Best overall, Cheapest, Fastest */}
      {bestRec && cheapestRec && fastestRec ? (
        <View
          testID="results-quick-picks"
          style={[
            styles.explanationCard,
            {
              flexDirection: 'column',
              alignItems: 'stretch',
              backgroundColor: theme.colors.surface,
              borderColor: theme.colors.border,
              borderRadius: theme.radii.md,
              padding: theme.spacing.md,
              gap: 6,
            },
          ]}
        >
          <Pressable
            accessibilityRole="button"
            onPress={() => handleSelectJourney(bestRec.journey.journey_id)}
          >
            <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
              {t('results.summaryBest', {
                label: `#${bestRec.rank} ${quickModeLabel(bestRec)}`,
                time: formatDurationMin(bestRec.metrics.time_min_p50, language),
                cost: formatInr(bestRec.metrics.total_cost_inr, false, language),
              })}
            </Text>
          </Pressable>
          <Pressable
            accessibilityRole="button"
            onPress={() => handleSelectJourney(cheapestRec.journey.journey_id)}
          >
            <Text style={[theme.typography.caption, { color: theme.colors.success }]}>
              {t('results.summaryCheapest', {
                label: `#${cheapestRec.rank} ${quickModeLabel(cheapestRec)}`,
                cost: formatInr(cheapestRec.metrics.total_cost_inr, false, language),
                time: formatDurationMin(cheapestRec.metrics.time_min_p50, language),
              })}
            </Text>
          </Pressable>
          <Pressable
            accessibilityRole="button"
            onPress={() => handleSelectJourney(fastestRec.journey.journey_id)}
          >
            <Text style={[theme.typography.caption, { color: theme.colors.text }]}>
              {t('results.summaryFastest', {
                label: `#${fastestRec.rank} ${quickModeLabel(fastestRec)}`,
                time: formatDurationMin(fastestRec.metrics.time_min_p50, language),
                cost: formatInr(fastestRec.metrics.total_cost_inr, false, language),
              })}
            </Text>
          </Pressable>
        </View>
      ) : null}

      {/* Next-bus strip when next_bus_advice exists */}
      {lastResponse.next_bus_advice ? (
        <Pressable
          testID="results-next-bus-strip"
          accessibilityRole="button"
          onPress={() => setNextBusOpen(true)}
          style={[
            styles.nextBusStrip,
            {
              backgroundColor: theme.colors.surfaceElevated,
              borderColor: theme.colors.primary,
              borderRadius: theme.radii.md,
              padding: theme.spacing.md,
            },
          ]}
        >
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, flex: 1 }}>
            <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
              {lastResponse.next_bus_advice.decision === 'wait'
                ? t('results.nextBusWait', { min: lastResponse.next_bus_advice.wait_min ?? 0 })
                : t('results.nextBusTakeNow')}
            </Text>
          </View>
          <Text style={[theme.typography.caption, { color: theme.colors.primary }]}>
            {t('results.nextBusView')} →
          </Text>
        </Pressable>
      ) : null}
    </View>
  );

  return (
    <SafeAreaView style={[styles.safe, { backgroundColor: theme.colors.background }]}>
      <View style={styles.container}>
        {activeTab === 'ranked' ? (
          <FlatList<Recommendation>
            testID="results-ranked-list"
            data={recommendations}
            keyExtractor={(item) => `${item.rank}-${item.journey.journey_id}`}
            ListHeaderComponent={renderHeader}
            ListEmptyComponent={<EmptyOrErrorState variant="empty" message={t('results.noRanked')} />}
            contentContainerStyle={{ padding: theme.spacing.lg, gap: theme.spacing.md }}
            initialNumToRender={8}
            maxToRenderPerBatch={10}
            windowSize={5}
            removeClippedSubviews
            renderItem={renderRankedItem}
          />
        ) : (
          <FlatList
            testID="results-removed-list"
            data={removed}
            keyExtractor={(item) => item.journey_id}
            ListHeaderComponent={renderHeader}
            ListEmptyComponent={
              <EmptyOrErrorState variant="empty" message={t('results.noRemoved')} />
            }
            contentContainerStyle={{ padding: theme.spacing.lg, gap: theme.spacing.sm }}
            renderItem={({ item }) => (
              <View
                style={[
                  styles.removedCard,
                  {
                    backgroundColor: theme.colors.surface,
                    borderColor: theme.colors.border,
                    borderRadius: theme.radii.md,
                    padding: theme.spacing.md,
                  },
                ]}
              >
                <Text style={[theme.typography.body, { color: theme.colors.text }]}>
                  {item.summary ?? item.journey_id}
                </Text>
                <Text style={[theme.typography.label, { color: theme.colors.danger }]}>
                  {mapRemovedReasonCode(item.reason, t)}
                </Text>
              </View>
            )}
          />
        )}

        {/* Bottom tabs: Ranked, Removed, What-if */}
        <View
          style={[
            styles.bottomSubTabs,
            {
              backgroundColor: theme.colors.surface,
              borderTopColor: theme.colors.border,
            },
          ]}
        >
          <Pressable
            testID="results-tab-ranked"
            accessibilityRole="tab"
            onPress={() => setActiveTab('ranked')}
            style={styles.subTabBtn}
          >
            <Text
              style={[
                theme.typography.label,
                {
                  color:
                    activeTab === 'ranked' ? theme.colors.primary : theme.colors.textMuted,
                },
              ]}
            >
              {t('results.tabRanked')} ({recommendations.length})
            </Text>
          </Pressable>

          <Pressable
            testID="results-tab-removed"
            accessibilityRole="tab"
            onPress={() => setActiveTab('removed')}
            style={styles.subTabBtn}
          >
            <Text
              style={[
                theme.typography.label,
                {
                  color:
                    activeTab === 'removed' ? theme.colors.primary : theme.colors.textMuted,
                },
              ]}
            >
              {t('results.tabRemoved')} ({removed.length})
            </Text>
          </Pressable>

          <Pressable
            testID="results-tab-whatif"
            accessibilityRole="tab"
            onPress={() => setWhatIfOpen(true)}
            style={styles.subTabBtn}
          >
            <Text style={[theme.typography.label, { color: theme.colors.textMuted }]}>
              {t('results.tabWhatIf')}
            </Text>
          </Pressable>
        </View>
      </View>

      <WeightsSheet
        visible={weightsOpen}
        weights={weights}
        onChange={setWeights}
        onApply={(appliedWeights) => {
          setWeights(appliedWeights);
          void replanWithOverrides(appliedWeights);
        }}
        onClose={() => setWeightsOpen(false)}
      />

      <NextBusSheet visible={nextBusOpen} onClose={() => setNextBusOpen(false)} />
      <WhatIfSheet visible={whatIfOpen} onClose={() => setWhatIfOpen(false)} />
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: {
    flex: 1,
  },
  container: {
    flex: 1,
    maxWidth: 640,
    width: '100%',
    alignSelf: 'center',
  },
  headerRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: 8,
  },
  chipsWrap: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 6,
    flex: 1,
  },
  summaryChip: {
    borderWidth: 1,
    paddingHorizontal: 10,
    paddingVertical: 4,
  },
  headerActions: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  langRow: {
    flexDirection: 'row',
    gap: 4,
  },
  langPill: {
    borderWidth: 1,
    paddingHorizontal: 10,
    minHeight: 44,
    justifyContent: 'center',
  },
  weightsBtn: {
    borderWidth: 1,
    paddingHorizontal: 12,
    minHeight: 44,
    justifyContent: 'center',
  },
  explanationCard: {
    borderWidth: 1,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
  },
  audioBtn: {
    paddingHorizontal: 14,
    minHeight: 44,
    justifyContent: 'center',
  },
  noRouteActions: {
    borderWidth: 1,
    flexDirection: 'row',
    gap: 10,
  },
  actionBtn: {
    flex: 1,
    minHeight: 48,
    paddingVertical: 10,
    alignItems: 'center',
    justifyContent: 'center',
  },
  nextBusStrip: {
    borderWidth: 1,
    minHeight: 48,
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  removedCard: {
    borderWidth: 1,
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  bottomSubTabs: {
    flexDirection: 'row',
    borderTopWidth: 1,
    paddingVertical: 6,
  },
  subTabBtn: {
    flex: 1,
    minHeight: 48,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
