import { useQuery } from '@tanstack/react-query';
import * as Location from 'expo-location';
import { router } from 'expo-router';
import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  TextInput,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { ApiError, listBookings, planTrip } from '@/api';
import { ConstraintChips, type ConstraintValues } from '@/components/ConstraintChips';
import { EmptyOrErrorState } from '@/components/EmptyOrErrorState';
import { WeightsSheet } from '@/components/WeightsSheet';
import { usePlanStore, type PlanInputMode, type PlanLoadingStage } from '@/store/plan';
import { usePrefsStore } from '@/store/prefs';
import { useAppTheme } from '@/theme';
import type { LatLon, PlaceRef } from '@/types';
import { DEFAULT_CITY_LOCATION, isInsideSupportedCities } from '@/utils/cities';
import { buildFormPlanRequest } from '@/utils/planRequest';
import { isAfterSunsetIst } from '@/utils/time';

const STAGE_ORDER: Array<Exclude<PlanLoadingStage, 'idle'>> = [
  'understanding',
  'finding_routes',
  'scoring',
  'ranking',
];

export default function PlanScreen() {
  const { t } = useTranslation();
  const theme = useAppTheme();

  const language = usePrefsStore((s) => s.language);
  const weights = usePrefsStore((s) => s.weights);
  const defaultMaxWalkM = usePrefsStore((s) => s.maxWalkM);
  const nightMode = usePrefsStore((s) => s.nightMode);
  const setWeights = usePrefsStore((s) => s.setWeights);
  const setNightMode = usePrefsStore((s) => s.setNightMode);

  const requestId = usePlanStore((s) => s.requestId);
  const inputMode = usePlanStore((s) => s.inputMode);
  const origin = usePlanStore((s) => s.origin);
  const destination = usePlanStore((s) => s.destination);
  const constraints = usePlanStore((s) => s.constraints);
  const loadingStage = usePlanStore((s) => s.loadingStage);
  const errorMessage = usePlanStore((s) => s.errorMessage);
  const startNewRequestId = usePlanStore((s) => s.startNewRequestId);
  const setInputMode = usePlanStore((s) => s.setInputMode);
  const setOrigin = usePlanStore((s) => s.setOrigin);
  const setDestination = usePlanStore((s) => s.setDestination);
  const setConstraints = usePlanStore((s) => s.setConstraints);
  const setSlidersModified = usePlanStore((s) => s.setSlidersModified);
  const setLoadingStage = usePlanStore((s) => s.setLoadingStage);
  const setErrorMessage = usePlanStore((s) => s.setErrorMessage);
  const setLastResponse = usePlanStore((s) => s.setLastResponse);
  const lastResponse = usePlanStore((s) => s.lastResponse);

  const [isOffline, setIsOffline] = useState(() =>
    Platform.OS === 'web' && typeof navigator !== 'undefined' ? navigator.onLine === false : false
  );
  const [userLocation, setUserLocation] = useState<LatLon>({ ...DEFAULT_CITY_LOCATION });
  const [weightsOpen, setWeightsOpen] = useState(false);
  const [formValidation, setFormValidation] = useState<string | null>(null);
  const [originDraft, setOriginDraft] = useState(origin?.name ?? '');
  const [destinationDraft, setDestinationDraft] = useState(destination?.name ?? '');
  const [departDraft, setDepartDraft] = useState(constraints.depart_after ?? '');
  const [arriveDraft, setArriveDraft] = useState(constraints.arrive_by ?? '');
  const [budgetDraft, setBudgetDraft] = useState(
    constraints.max_cost_inr !== undefined ? String(constraints.max_cost_inr) : ''
  );
  const [maxWalkDraft, setMaxWalkDraft] = useState(
    String(constraints.max_walk_m ?? defaultMaxWalkM)
  );

  const afterSunset = isAfterSunsetIst();

  const bookingsQuery = useQuery({
    queryKey: ['bookings'],
    queryFn: listBookings,
    retry: false,
  });

  const pendingFeedbackBooking = bookingsQuery.data?.bookings.find(
    (b) => b.status === 'completed' && !b.has_feedback
  );

  useEffect(() => {
    if (Platform.OS !== 'web' || typeof window === 'undefined') return;
    const goOnline = () => setIsOffline(false);
    const goOffline = () => setIsOffline(true);
    window.addEventListener('online', goOnline);
    window.addEventListener('offline', goOffline);
    return () => {
      window.removeEventListener('online', goOnline);
      window.removeEventListener('offline', goOffline);
    };
  }, []);

  useEffect(() => {
    let active = true;
    async function detectLocation() {
      try {
        const perm = await Location.getForegroundPermissionsAsync();
        if (perm.status === 'granted') {
          const pos = await Location.getCurrentPositionAsync({});
          if (active) {
            setUserLocation({
              lat: pos.coords.latitude,
              lon: pos.coords.longitude,
            });
          }
        }
      } catch {
        // Keep Pune fallback coordinates
      }
    }
    void detectLocation();
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    setOriginDraft(origin?.name ?? '');
  }, [origin]);

  useEffect(() => {
    setDestinationDraft(destination?.name ?? '');
  }, [destination]);

  useEffect(() => {
    setDepartDraft(constraints.depart_after ?? '');
    setArriveDraft(constraints.arrive_by ?? '');
    setBudgetDraft(constraints.max_cost_inr !== undefined ? String(constraints.max_cost_inr) : '');
    setMaxWalkDraft(String(constraints.max_walk_m ?? defaultMaxWalkM));
  }, [constraints, defaultMaxWalkM]);

  useEffect(() => {
    if (loadingStage === 'idle') return;
    const timer = setInterval(() => {
      const current = usePlanStore.getState().loadingStage;
      if (current === 'idle') return;
      const idx = STAGE_ORDER.indexOf(current);
      const next = STAGE_ORDER[Math.min(STAGE_ORDER.length - 1, idx + 1)];
      setLoadingStage(next);
    }, 450);
    return () => clearInterval(timer);
  }, [loadingStage, setLoadingStage]);

  const effectiveOrigin: PlaceRef = origin ??
    (originDraft.trim()
      ? { name: originDraft.trim(), lat: userLocation.lat, lon: userLocation.lon }
      : {
          name: t('plan.myLocation'),
          lat: userLocation.lat,
          lon: userLocation.lon,
        });

  const effectiveDestination: PlaceRef | null =
    destination ??
    (destinationDraft.trim()
      ? {
          name: destinationDraft.trim(),
          lat: DEFAULT_CITY_LOCATION.lat,
          lon: DEFAULT_CITY_LOCATION.lon,
        }
      : null);

  const syncConstraintsFromInputs = (
    overrides?: Partial<{
      depart: string;
      arrive: string;
      budget: string;
      maxWalk: string;
    }>
  ): ConstraintValues => {
    const d = (overrides?.depart ?? departDraft).trim();
    const a = (overrides?.arrive ?? arriveDraft).trim();
    const b = (overrides?.budget ?? budgetDraft).trim();
    const w = (overrides?.maxWalk ?? maxWalkDraft).trim();

    const parsedBudget = b ? Number(b.replace(/\D/g, '')) : undefined;
    const parsedWalk = w ? Number(w.replace(/\D/g, '')) : undefined;

    const next: ConstraintValues = {
      ...(d ? { depart_after: d } : {}),
      ...(a ? { arrive_by: a } : {}),
      ...(parsedBudget && Number.isFinite(parsedBudget) ? { max_cost_inr: parsedBudget } : {}),
      ...(parsedWalk !== undefined && Number.isFinite(parsedWalk)
        ? { max_walk_m: parsedWalk }
        : {}),
    };
    setConstraints(next);
    return next;
  };

  const handleSend = async (isRetry = false) => {
    setFormValidation(null);
    setErrorMessage(null);

    if (!effectiveDestination) {
      setFormValidation(t('plan.missingDestination'));
      return;
    }

    if (!isInsideSupportedCities(effectiveOrigin.lat, effectiveOrigin.lon)) {
      setFormValidation(t('errors.outsideCities'));
      return;
    }

    const activeConstraints = syncConstraintsFromInputs();
    const activeRequestId = isRetry ? requestId : startNewRequestId();

    const payload = buildFormPlanRequest({
      requestId: activeRequestId,
      origin: effectiveOrigin,
      destination: effectiveDestination,
      departAfter: activeConstraints.depart_after ?? null,
      arriveByHhmm: activeConstraints.arrive_by,
      maxCostInr: activeConstraints.max_cost_inr,
      maxWalkM: activeConstraints.max_walk_m ?? defaultMaxWalkM,
      languageHint: language,
      userLocation,
      weights,
      nightMode,
    });

    setLoadingStage('understanding');
    try {
      const response = await planTrip(payload);
      if (response.status === 'error') {
        setErrorMessage(response.error_message ?? t('errors.generic'));
        return;
      }
      await setLastResponse(response);
      router.push('/results');
    } catch (err) {
      if (err instanceof ApiError && err.status === 429) {
        setErrorMessage(t('errors.rateLimited'));
      } else {
        setErrorMessage(err instanceof Error ? err.message : t('errors.generic'));
      }
    } finally {
      setLoadingStage('idle');
    }
  };

  if (loadingStage !== 'idle') {
    return (
      <EmptyOrErrorState
        testID="plan-loading-stages"
        variant="loading"
        message={t(`plan.stages.${loadingStage}`)}
      />
    );
  }

  if (errorMessage) {
    return (
      <EmptyOrErrorState
        variant="error"
        title={t('screens.S05')}
        message={errorMessage}
        actionLabel={t('common.retry')}
        onAction={() => void handleSend(true)}
        secondaryLabel={t('plan.useSliders')}
        onSecondaryAction={() => {
          setErrorMessage(null);
          setWeightsOpen(true);
        }}
      />
    );
  }

  const tabs: Array<{ key: PlanInputMode; label: string }> = [
    { key: 'chat', label: t('plan.tabChat') },
    { key: 'voice', label: t('plan.tabVoice') },
    { key: 'form', label: t('plan.tabForm') },
  ];

  return (
    <SafeAreaView style={[styles.safe, { backgroundColor: theme.colors.background }]}>
      <ScrollView contentContainerStyle={[styles.scroll, { padding: theme.spacing.lg }]}>
        <View style={styles.inner}>
          {isOffline ? (
            <View
              testID="plan-offline-banner"
              style={[
                styles.banner,
                {
                  backgroundColor: theme.colors.warningBg,
                  borderColor: theme.colors.warningBorder,
                  borderRadius: theme.radii.md,
                  padding: theme.spacing.md,
                },
              ]}
            >
              <Text style={[theme.typography.label, { color: theme.colors.warningText, flex: 1 }]}>
                {t('errors.offline')}
              </Text>
              {lastResponse ? (
                <Pressable accessibilityRole="button" onPress={() => router.push('/results')}>
                  <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
                    {t('errors.viewCachedResults')}
                  </Text>
                </Pressable>
              ) : null}
            </View>
          ) : null}

          {pendingFeedbackBooking ? (
            <Pressable
              testID="plan-rate-last-ride-banner"
              accessibilityRole="button"
              onPress={() => router.push(`/feedback/${pendingFeedbackBooking.booking_id}`)}
              style={[
                styles.banner,
                {
                  backgroundColor: theme.colors.warningBg,
                  borderColor: theme.colors.warningBorder,
                  borderRadius: theme.radii.md,
                  padding: theme.spacing.md,
                },
              ]}
            >
              <View style={{ flex: 1 }}>
                <Text style={[theme.typography.label, { color: theme.colors.warningText }]}>
                  {t('plan.rateLastRideTitle')}
                </Text>
                <Text style={[theme.typography.caption, { color: theme.colors.warningText }]}>
                  {t('plan.rateLastRideBody', { route: pendingFeedbackBooking.route_summary })}
                </Text>
              </View>
              <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
                {t('plan.rateNow')}
              </Text>
            </Pressable>
          ) : null}

          <View style={styles.placeChipsRow}>
            <Pressable
              testID="plan-origin-chip"
              accessibilityRole="button"
              onPress={() => router.push('/places?target=origin')}
              style={[
                styles.placeChip,
                {
                  backgroundColor: theme.colors.surface,
                  borderColor: theme.colors.border,
                  borderRadius: theme.radii.md,
                  padding: theme.spacing.md,
                },
              ]}
            >
              <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
                {t('plan.originLabel')}
              </Text>
              <Text
                numberOfLines={1}
                style={[theme.typography.label, { color: theme.colors.text }]}
              >
                {effectiveOrigin.name}
              </Text>
            </Pressable>

            <Pressable
              testID="plan-destination-chip"
              accessibilityRole="button"
              onPress={() => router.push('/places?target=destination')}
              style={[
                styles.placeChip,
                {
                  backgroundColor: theme.colors.surface,
                  borderColor: destination ? theme.colors.primary : theme.colors.border,
                  borderRadius: theme.radii.md,
                  padding: theme.spacing.md,
                },
              ]}
            >
              <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
                {t('plan.destinationLabel')}
              </Text>
              <Text
                numberOfLines={1}
                style={[
                  theme.typography.label,
                  { color: destination ? theme.colors.text : theme.colors.primary },
                ]}
              >
                {destination ? destination.name : t('plan.pickDestination')}
              </Text>
            </Pressable>
          </View>

          <View
            style={[
              styles.tabBar,
              {
                backgroundColor: theme.colors.surfaceElevated,
                borderRadius: theme.radii.md,
                padding: 4,
              },
            ]}
          >
            {tabs.map((tab) => {
              const active = inputMode === tab.key;
              return (
                <Pressable
                  key={tab.key}
                  testID={`plan-tab-${tab.key}`}
                  accessibilityRole="tab"
                  onPress={() => setInputMode(tab.key)}
                  style={[
                    styles.tabItem,
                    {
                      backgroundColor: active ? theme.colors.surface : 'transparent',
                      borderRadius: theme.radii.sm,
                    },
                  ]}
                >
                  <Text
                    style={[
                      theme.typography.label,
                      { color: active ? theme.colors.primary : theme.colors.textMuted },
                    ]}
                  >
                    {tab.label}
                  </Text>
                </Pressable>
              );
            })}
          </View>

          {inputMode !== 'form' ? (
            <EmptyOrErrorState
              variant="empty"
              title={t('plan.comingNextTitle', {
                tab: inputMode === 'chat' ? t('plan.tabChat') : t('plan.tabVoice'),
              })}
              message={t('plan.comingNextBody')}
              actionLabel={t('plan.tabForm')}
              onAction={() => setInputMode('form')}
            />
          ) : (
            <View style={{ gap: theme.spacing.md }}>
              <View style={styles.fieldGroup}>
                <View style={styles.labelRow}>
                  <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                    {t('plan.originLabel')}
                  </Text>
                  <Pressable
                    testID="plan-swap-places"
                    accessibilityRole="button"
                    onPress={() => {
                      const prevOrigin = effectiveOrigin;
                      const prevDest = effectiveDestination;
                      setOrigin(prevDest);
                      setDestination(prevOrigin);
                    }}
                  >
                    <Text style={[theme.typography.caption, { color: theme.colors.primary }]}>
                      ⇅ {t('plan.swapPlaces')}
                    </Text>
                  </Pressable>
                </View>
                <View style={styles.inlineRow}>
                  <TextInput
                    testID="plan-from-input"
                    value={originDraft}
                    onChangeText={(val) => {
                      setOriginDraft(val);
                      if (!val.trim()) {
                        setOrigin(null);
                      } else {
                        setOrigin({
                          name: val,
                          lat: origin?.lat ?? userLocation.lat,
                          lon: origin?.lon ?? userLocation.lon,
                        });
                      }
                    }}
                    placeholder={t('plan.pickOrigin')}
                    placeholderTextColor={theme.colors.textMuted}
                    style={[
                      styles.input,
                      styles.flex1,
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
                  <Pressable
                    testID="plan-from-picker-btn"
                    accessibilityRole="button"
                    onPress={() => router.push('/places?target=origin')}
                    style={[
                      styles.pickerBtn,
                      {
                        backgroundColor: theme.colors.surfaceElevated,
                        borderColor: theme.colors.border,
                        borderRadius: theme.radii.md,
                      },
                    ]}
                  >
                    <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
                      {t('places.title')}
                    </Text>
                  </Pressable>
                </View>
              </View>

              <View style={styles.fieldGroup}>
                <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                  {t('plan.destinationLabel')}
                </Text>
                <View style={styles.inlineRow}>
                  <TextInput
                    testID="plan-to-input"
                    value={destinationDraft}
                    onChangeText={(val) => {
                      setDestinationDraft(val);
                      if (!val.trim()) {
                        setDestination(null);
                      } else {
                        setDestination({
                          name: val,
                          lat: destination?.lat ?? DEFAULT_CITY_LOCATION.lat,
                          lon: destination?.lon ?? DEFAULT_CITY_LOCATION.lon,
                        });
                      }
                    }}
                    placeholder={t('plan.pickDestination')}
                    placeholderTextColor={theme.colors.textMuted}
                    style={[
                      styles.input,
                      styles.flex1,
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
                  <Pressable
                    testID="plan-to-picker-btn"
                    accessibilityRole="button"
                    onPress={() => router.push('/places?target=destination')}
                    style={[
                      styles.pickerBtn,
                      {
                        backgroundColor: theme.colors.surfaceElevated,
                        borderColor: theme.colors.border,
                        borderRadius: theme.radii.md,
                      },
                    ]}
                  >
                    <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
                      {t('places.title')}
                    </Text>
                  </Pressable>
                </View>
              </View>

              <View style={styles.fieldGroup}>
                <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                  {t('plan.departLabel')}
                </Text>
                <View style={styles.inlineRow}>
                  <Pressable
                    accessibilityRole="button"
                    onPress={() => {
                      setDepartDraft('');
                      syncConstraintsFromInputs({ depart: '' });
                    }}
                    style={[
                      styles.nowChip,
                      {
                        backgroundColor: !departDraft
                          ? theme.colors.primary
                          : theme.colors.surfaceElevated,
                        borderRadius: theme.radii.pill,
                      },
                    ]}
                  >
                    <Text
                      style={[
                        theme.typography.label,
                        {
                          color: !departDraft ? theme.colors.primaryText : theme.colors.text,
                        },
                      ]}
                    >
                      {t('plan.departNow')}
                    </Text>
                  </Pressable>
                  <TextInput
                    testID="plan-depart-input"
                    value={departDraft}
                    onChangeText={setDepartDraft}
                    onBlur={() => syncConstraintsFromInputs()}
                    placeholder={t('plan.departPlaceholder')}
                    placeholderTextColor={theme.colors.textMuted}
                    style={[
                      styles.input,
                      styles.flex1,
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
              </View>

              <View style={styles.twoCol}>
                <View style={[styles.fieldGroup, styles.flex1]}>
                  <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                    {t('plan.arriveByLabel')}
                  </Text>
                  <TextInput
                    testID="plan-arrive-input"
                    value={arriveDraft}
                    onChangeText={setArriveDraft}
                    onBlur={() => syncConstraintsFromInputs()}
                    placeholder={t('plan.arriveByPlaceholder')}
                    placeholderTextColor={theme.colors.textMuted}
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

                <View style={[styles.fieldGroup, styles.flex1]}>
                  <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                    {t('plan.budgetLabel')}
                  </Text>
                  <TextInput
                    testID="plan-budget-input"
                    value={budgetDraft}
                    onChangeText={setBudgetDraft}
                    onBlur={() => syncConstraintsFromInputs()}
                    keyboardType="number-pad"
                    placeholder={t('plan.budgetPlaceholder')}
                    placeholderTextColor={theme.colors.textMuted}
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
              </View>

              <View style={styles.fieldGroup}>
                <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                  {t('plan.maxWalkLabel')}
                </Text>
                <TextInput
                  testID="plan-maxwalk-input"
                  value={maxWalkDraft}
                  onChangeText={setMaxWalkDraft}
                  onBlur={() => syncConstraintsFromInputs()}
                  keyboardType="number-pad"
                  placeholder={t('plan.maxWalkPlaceholder')}
                  placeholderTextColor={theme.colors.textMuted}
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

              <ConstraintChips
                constraints={constraints}
                onChange={(next) => {
                  setConstraints(next);
                }}
              />

              <View style={styles.controlsRow}>
                <Pressable
                  testID="plan-weights-button"
                  accessibilityRole="button"
                  onPress={() => setWeightsOpen(true)}
                  style={[
                    styles.secondaryBtn,
                    {
                      backgroundColor: theme.colors.surface,
                      borderColor: theme.colors.border,
                      borderRadius: theme.radii.md,
                      paddingVertical: theme.spacing.sm,
                      paddingHorizontal: theme.spacing.md,
                    },
                  ]}
                >
                  <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                    {t('plan.weightsButton')}
                  </Text>
                </Pressable>

                {afterSunset ? (
                  <View style={styles.nightRow}>
                    <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                      {t('plan.nightToggle')}
                    </Text>
                    <Switch
                      testID="plan-night-switch"
                      value={nightMode === 'on'}
                      onValueChange={(val) => setNightMode(val ? 'on' : 'off')}
                    />
                  </View>
                ) : null}
              </View>

              {formValidation ? (
                <Text
                  testID="plan-validation-error"
                  style={[theme.typography.caption, { color: theme.colors.danger }]}
                >
                  {formValidation}
                </Text>
              ) : null}

              <Pressable
                testID="plan-send-button"
                accessibilityRole="button"
                disabled={isOffline}
                onPress={() => void handleSend(false)}
                style={[
                  styles.sendBtn,
                  {
                    backgroundColor: theme.colors.primary,
                    borderRadius: theme.radii.md,
                    paddingVertical: theme.spacing.md,
                    opacity: isOffline ? 0.5 : 1,
                  },
                ]}
              >
                <Text style={[theme.typography.heading, { color: theme.colors.primaryText }]}>
                  {t('plan.sendButton')}
                </Text>
              </Pressable>
            </View>
          )}
        </View>
      </ScrollView>

      <WeightsSheet
        visible={weightsOpen}
        weights={weights}
        onChange={(next) => {
          setWeights(next);
          setSlidersModified(true);
        }}
        onClose={() => setWeightsOpen(false)}
      />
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
    maxWidth: 560,
    width: '100%',
    alignSelf: 'center',
    gap: 16,
  },
  banner: {
    borderWidth: 1,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
  },
  placeChipsRow: {
    flexDirection: 'row',
    gap: 10,
  },
  placeChip: {
    flex: 1,
    borderWidth: 1,
    gap: 2,
  },
  tabBar: {
    flexDirection: 'row',
  },
  tabItem: {
    flex: 1,
    paddingVertical: 10,
    alignItems: 'center',
  },
  fieldGroup: {
    gap: 6,
  },
  labelRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  pickerBtn: {
    borderWidth: 1,
    paddingHorizontal: 12,
    paddingVertical: 12,
    justifyContent: 'center',
    alignItems: 'center',
  },
  inlineRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  twoCol: {
    flexDirection: 'row',
    gap: 10,
  },
  flex1: {
    flex: 1,
  },
  nowChip: {
    paddingVertical: 10,
    paddingHorizontal: 14,
  },
  input: {
    borderWidth: 1,
  },
  controlsRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    flexWrap: 'wrap',
    gap: 12,
  },
  secondaryBtn: {
    borderWidth: 1,
  },
  nightRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  sendBtn: {
    alignItems: 'center',
    justifyContent: 'center',
  },
});
