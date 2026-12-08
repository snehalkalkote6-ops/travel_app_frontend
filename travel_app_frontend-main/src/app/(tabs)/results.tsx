import { router } from 'expo-router';
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { FlatList, Pressable, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { ApiError, planTrip, updatePreferences } from '@/api';
import { deriveEndpointsFromPlan } from '@/api/adapter';
import { Card } from '@/components/Card';
import { Chip } from '@/components/Chip';
import { EmptyState } from '@/components/EmptyState';
import { JourneyCard } from '@/components/JourneyCard';
import { LoadingSkeleton } from '@/components/LoadingSkeleton';
import { NextBusSheet } from '@/components/NextBusSheet';
import { PrimaryButton } from '@/components/PrimaryButton';
import { SecondaryButton } from '@/components/SecondaryButton';
import { WarningsBanner } from '@/components/WarningsBanner';
import { WeightsSheet } from '@/components/WeightsSheet';
import { WhatIfSheet } from '@/components/WhatIfSheet';
import { env } from '@/config/env';
import { usePlanStore } from '@/store/plan';
import { usePrefsStore } from '@/store/prefs';
import { useAppTheme } from '@/theme';
import type { CrowdLevel, Language, Recommendation, Weights } from '@/types';
import { playRemoteAudio, type SafeAudioPlayer } from '@/utils/audio';
import { DEFAULT_CITY_LOCATION } from '@/utils/cities';
import { formatInr, mapRemovedReasonCode } from '@/utils/format';
import { getFriendlyErrorMessage } from '@/utils/friendlyError';
import { buildFormPlanRequest } from '@/utils/planRequest';
import { formatDurationMin } from '@/utils/time';

type ResultsTab = 'ranked' | 'removed';
type SortKey = 'recommended' | 'cheapest' | 'fastest' | 'least_crowded';

const CROWD_RANK: Record<CrowdLevel, number> = {
  Low: 0,
  Medium: 1,
  High: 2,
};

const SORT_OPTIONS: Array<{ key: SortKey; labelKey: string }> = [
  { key: 'recommended', labelKey: 'results.sortRecommended' },
  { key: 'cheapest', labelKey: 'results.sortCheapest' },
  { key: 'fastest', labelKey: 'results.sortFastest' },
  { key: 'least_crowded', labelKey: 'results.sortLeastCrowded' },
];

const LANGUAGES: Array<{ code: Language; label: string }> = [
  { code: 'en', label: 'EN' },
  { code: 'hi', label: 'हिं' },
  { code: 'mr', label: 'मर' },
];

function extractFirstSentence(text?: string | null): string | undefined {
  if (!text) return undefined;
  const trimmed = text.trim();
  if (!trimmed) return undefined;
  const match = trimmed.match(/^.+?[.!?।](?=\s|$)/);
  return match ? match[0].trim() : trimmed;
}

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
  const [sortBy, setSortBy] = useState<SortKey>('recommended');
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
  const isNoRouteState = useMemo(() => {
    if (!lastResponse) return false;
    const recs = lastResponse.recommendations;
    const rem = lastResponse.removed;
    return (
      recs.length === 0 ||
      recs.some((rec) => rem.some((r) => r.journey_id === rec.journey.journey_id))
    );
  }, [lastResponse]);
  const topOneSentenceReason = useMemo(
    () => (isNoRouteState ? undefined : extractFirstSentence(lastResponse?.explanation_text)),
    [isNoRouteState, lastResponse?.explanation_text]
  );

  const sortedRecommendations = useMemo(() => {
    const recs = lastResponse?.recommendations ?? [];
    if (sortBy === 'recommended') return recs;
    const copy = [...recs];
    if (sortBy === 'cheapest') {
      return copy.sort((a, b) => a.metrics.total_cost_inr - b.metrics.total_cost_inr);
    }
    if (sortBy === 'fastest') {
      return copy.sort((a, b) => a.metrics.time_min_p50 - b.metrics.time_min_p50);
    }
    return copy.sort((a, b) => {
      const crowdA = a.metrics.crowd_score ?? CROWD_RANK[a.metrics.crowd_level];
      const crowdB = b.metrics.crowd_score ?? CROWD_RANK[b.metrics.crowd_level];
      return crowdA - crowdB;
    });
  }, [lastResponse?.recommendations, sortBy]);

  const handleSelectJourney = useCallback(
    (journeyId: string) => {
      setSelectedJourneyId(journeyId);
      router.push(`/route/${journeyId}`);
    },
    [setSelectedJourneyId]
  );

  const renderRankedItem = useCallback(
    ({ item }: { item: Recommendation }) => {
      const isTopPick = !isNoRouteState && item.rank === 1;
      return (
        <JourneyCard
          recommendation={item}
          warnings={lastResponse?.warnings ?? []}
          showPOnTime={showPOnTime}
          latestSafeDeparture={lastResponse?.latest_safe_departure ?? null}
          language={language}
          originLabel={origin?.name}
          destinationLabel={destination?.name}
          isTopPick={isTopPick}
          topReason={isTopPick ? topOneSentenceReason : undefined}
          onSelect={handleSelectJourney}
        />
      );
    },
    [
      isNoRouteState,
      lastResponse?.warnings,
      lastResponse?.latest_safe_departure,
      showPOnTime,
      language,
      origin?.name,
      destination?.name,
      topOneSentenceReason,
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
        setReplanError(getFriendlyErrorMessage(err, t));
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
    return <LoadingSkeleton variant="list" count={3} message={t('results.replanning')} />;
  }

  if (replanError) {
    return (
      <EmptyState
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
      <EmptyState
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
      <EmptyState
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
            <Chip key={chip} label={chip} />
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
                        void updatePreferences(usePrefsStore.getState().toPreferencesPayload()).catch(() => {});
                      }
                    });
                  }}
                  style={[
                    styles.langPill,
                    {
                      minHeight: theme.minTapTarget,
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

          <SecondaryButton
            testID="results-weights-button"
            label={t('plan.weightsButton')}
            variant="primary"
            onPress={() => setWeightsOpen(true)}
          />
        </View>
      </View>

      {/* Client-side sort/filter chip row */}
      {activeTab === 'ranked' && recommendations.length > 1 ? (
        <View testID="results-sort-row" style={styles.sortRow}>
          {SORT_OPTIONS.map((opt) => (
            <Chip
              key={opt.key}
              testID={`results-sort-${opt.key}`}
              compact
              label={t(opt.labelKey)}
              selected={sortBy === opt.key}
              onPress={() => setSortBy(opt.key)}
            />
          ))}
        </View>
      ) : null}

      {/* WarningsBanner at top of list */}
      <WarningsBanner warnings={lastResponse.warnings} />

      {/* Explanation card */}
      {lastResponse.explanation_text ? (
        <Card testID="results-explanation-card" padding="md" style={styles.explanationCard}>
          <Text style={[theme.typography.body, { color: theme.colors.text, flex: 1 }]}>
            {lastResponse.explanation_text}
          </Text>

          {lastResponse.audio_url ? (
            <PrimaryButton
              testID="results-audio-button"
              label={isPlayingAudio ? t('results.stopAudio') : t('results.playAudio')}
              size="md"
              onPress={() => void handleToggleAudio(lastResponse.audio_url!)}
            />
          ) : null}
        </Card>
      ) : null}

      {/* No-route actions */}
      {isNoRouteState ? (
        <Card
          testID="results-no-route-actions"
          variant="elevated"
          padding="md"
          style={[styles.noRouteActions, { borderColor: theme.colors.warningBorder }]}
        >
          <PrimaryButton
            testID="results-raise-budget"
            label={t('results.raiseBudget')}
            size="md"
            onPress={() => {
              const raised = (constraints.max_cost_inr ?? 100) + 50;
              setConstraints({ ...constraints, max_cost_inr: raised });
              void replanWithOverrides(weights, raised);
            }}
            style={{ flex: 1 }}
          />

          <SecondaryButton
            testID="results-edit-weights"
            label={t('results.editWeights')}
            onPress={() => setWeightsOpen(true)}
            style={{ flex: 1 }}
          />
        </Card>
      ) : null}

      {/* Quick comparison strip: Best overall, Cheapest, Fastest */}
      {bestRec && cheapestRec && fastestRec ? (
        <Card testID="results-quick-picks" padding="md" style={styles.quickPicksCard}>
          <Pressable
            accessibilityRole="button"
            style={styles.quickPickRow}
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
            style={styles.quickPickRow}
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
            style={styles.quickPickRow}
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
        </Card>
      ) : null}

      {/* Next-bus strip when next_bus_advice exists */}
      {lastResponse.next_bus_advice ? (
        <Card
          testID="results-next-bus-strip"
          variant="elevated"
          padding="md"
          onPress={() => setNextBusOpen(true)}
          style={[styles.nextBusStrip, { borderColor: theme.colors.primary }]}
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
        </Card>
      ) : null}
    </View>
  );

  const renderFooter = () =>
    env.SHOW_DEMO_HELPERS ? (
      <Text
        testID="results-sample-data-footer"
        style={[
          theme.typography.caption,
          {
            color: theme.colors.textSecondary,
            textAlign: 'center',
            paddingVertical: theme.spacing.sm,
          },
        ]}
      >
        {t('results.sampleTransitData')}
      </Text>
    ) : null;

  return (
    <SafeAreaView style={[styles.safe, { backgroundColor: theme.colors.background }]}>
      <View style={styles.container}>
        {activeTab === 'ranked' ? (
          <FlatList<Recommendation>
            testID="results-ranked-list"
            data={sortedRecommendations}
            keyExtractor={(item) => `${item.rank}-${item.journey.journey_id}`}
            ListHeaderComponent={renderHeader}
            ListFooterComponent={renderFooter}
            ListEmptyComponent={
              <EmptyState
                variant="empty"
                title={t('results.emptyTitle')}
                message={t('results.noRanked')}
                actionLabel={t('results.goToPlan')}
                onAction={() => router.navigate('/plan')}
              />
            }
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
            ListFooterComponent={renderFooter}
            ListEmptyComponent={
              <EmptyState variant="empty" message={t('results.noRemoved')} />
            }
            contentContainerStyle={{ padding: theme.spacing.lg, gap: theme.spacing.sm }}
            renderItem={({ item }) => (
              <Card padding="md" style={styles.removedCard}>
                <Text
                  style={[theme.typography.body, { color: theme.colors.text, flexShrink: 1 }]}
                >
                  {item.summary ?? item.journey_id}
                </Text>
                <Text style={[theme.typography.label, { color: theme.colors.danger }]}>
                  {mapRemovedReasonCode(item.reason, t)}
                </Text>
              </Card>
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
                    activeTab === 'ranked' ? theme.colors.primary : theme.colors.textSecondary,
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
                    activeTab === 'removed' ? theme.colors.primary : theme.colors.textSecondary,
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
            <Text style={[theme.typography.label, { color: theme.colors.textSecondary }]}>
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
    minWidth: 0,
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
    paddingHorizontal: 12,
    justifyContent: 'center',
  },
  sortRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 8,
  },
  explanationCard: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
  },
  noRouteActions: {
    flexDirection: 'row',
    gap: 10,
  },
  quickPicksCard: {
    gap: 4,
  },
  quickPickRow: {
    minHeight: 48,
    justifyContent: 'center',
  },
  nextBusStrip: {
    minHeight: 48,
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  removedCard: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: 8,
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
