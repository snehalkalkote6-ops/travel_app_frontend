import { useQuery } from '@tanstack/react-query';
import { router } from 'expo-router';
import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  Linking,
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
import { ApiError, listBookings, planTrip, suggestPlaces, uploadVoiceAudio } from '@/api';
import { ClarifyBubble } from '@/components/ClarifyBubble';
import { ConstraintChips, type ConstraintValues } from '@/components/ConstraintChips';
import { EmptyOrErrorState } from '@/components/EmptyOrErrorState';
import { VoiceButton } from '@/components/VoiceButton';
import { WeightsSheet } from '@/components/WeightsSheet';
import { env } from '@/config/env';
import { usePlanStore, type PlanInputMode, type PlanLoadingStage } from '@/store/plan';
import { usePrefsStore } from '@/store/prefs';
import { useAppTheme } from '@/theme';
import type { LatLon, PlaceRef, PlanRequest } from '@/types';
import { getMicPermissionStatus } from '@/utils/audio';
import { DEFAULT_CITY_LOCATION, isInsideSupportedCities } from '@/utils/cities';
import {
  detectCurrentGps,
  haversineDistanceM,
  mentionsCurrentLocation,
} from '@/utils/location';
import {
  buildFormPlanRequest,
  buildTextPlanRequest,
  buildVoicePlanRequest,
} from '@/utils/planRequest';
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
  const config = usePrefsStore((s) => s.config);
  const setWeights = usePrefsStore((s) => s.setWeights);
  const setNightMode = usePrefsStore((s) => s.setNightMode);

  const requestId = usePlanStore((s) => s.requestId);
  const inputMode = usePlanStore((s) => s.inputMode);
  const origin = usePlanStore((s) => s.origin);
  const destination = usePlanStore((s) => s.destination);
  const constraints = usePlanStore((s) => s.constraints);
  const slidersModified = usePlanStore((s) => s.slidersModified);
  const lastResponse = usePlanStore((s) => s.lastResponse);
  const clarifyQuestion = usePlanStore((s) => s.clarifyQuestion);
  const transcriptEcho = usePlanStore((s) => s.transcriptEcho);
  const loadingStage = usePlanStore((s) => s.loadingStage);
  const errorMessage = usePlanStore((s) => s.errorMessage);
  const startNewRequestId = usePlanStore((s) => s.startNewRequestId);
  const setInputMode = usePlanStore((s) => s.setInputMode);
  const setOrigin = usePlanStore((s) => s.setOrigin);
  const setDestination = usePlanStore((s) => s.setDestination);
  const setConstraints = usePlanStore((s) => s.setConstraints);
  const setSlidersModified = usePlanStore((s) => s.setSlidersModified);
  const setClarifyQuestion = usePlanStore((s) => s.setClarifyQuestion);
  const setTranscriptEcho = usePlanStore((s) => s.setTranscriptEcho);
  const setLoadingStage = usePlanStore((s) => s.setLoadingStage);
  const setErrorMessage = usePlanStore((s) => s.setErrorMessage);
  const setLastResponse = usePlanStore((s) => s.setLastResponse);

  const [isOffline, setIsOffline] = useState(() =>
    typeof navigator !== 'undefined' ? navigator.onLine === false : false
  );
  const [micDenied, setMicDenied] = useState(false);
  const [audioUnavailable, setAudioUnavailable] = useState(false);
  const [isRecording, setIsRecording] = useState(false);
  const [userLocation, setUserLocation] = useState<LatLon>({ ...DEFAULT_CITY_LOCATION });
  const [hasLiveGps, setHasLiveGps] = useState(false);
  const [weightsOpen, setWeightsOpen] = useState(false);
  const [formValidation, setFormValidation] = useState<string | null>(null);
  const [chatText, setChatText] = useState('');
  const [transcriptDraft, setTranscriptDraft] = useState(transcriptEcho ?? '');
  const [lastFailedPayload, setLastFailedPayload] = useState<PlanRequest | null>(null);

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
  const voiceFeatureEnabled = config?.feature_flags.voice_enabled ?? true;
  const voiceDisabled = micDenied || !voiceFeatureEnabled;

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
    async function detectLocationAndMic() {
      const gps = await detectCurrentGps(false);
      if (active && gps.coords) {
        setUserLocation(gps.coords);
        setHasLiveGps(true);
      }

      try {
        const mic = await getMicPermissionStatus();
        if (active) {
          if (!mic.available) {
            setAudioUnavailable(true);
          } else if (mic.status === 'denied') {
            setMicDenied(true);
          }
        }
      } catch {
        // Keep mic enabled on fallback
      }
    }
    void detectLocationAndMic();
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    setOriginDraft(origin?.name ?? '');
    if (origin && origin.name === t('plan.myLocation')) {
      setUserLocation({ lat: origin.lat, lon: origin.lon });
      setHasLiveGps(true);
    }
  }, [origin, t]);

  useEffect(() => {
    setDestinationDraft(destination?.name ?? '');
  }, [destination]);

  useEffect(() => {
    setTranscriptDraft(transcriptEcho ?? '');
  }, [transcriptEcho]);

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

  const executePlanRequest = async (payload: PlanRequest) => {
    setLastFailedPayload(payload);
    setLoadingStage('understanding');
    try {
      const response = await planTrip(payload);
      if (response.status === 'error') {
        setErrorMessage(response.error_message ?? t('errors.generic'));
        return;
      }

      await setLastResponse(response);
      if (response.status === 'clarify') {
        setClarifyQuestion(response.clarification_question ?? null);
        if (response.transcript) {
          setTranscriptEcho(response.transcript);
        }
        setChatText('');
        return;
      }

      setClarifyQuestion(null);
      setLastFailedPayload(null);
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

  const handleSendForm = async (isRetry = false) => {
    setFormValidation(null);
    setErrorMessage(null);

    if (isRetry && lastFailedPayload) {
      await executePlanRequest(lastFailedPayload);
      return;
    }

    if (!effectiveDestination) {
      setFormValidation(t('plan.missingDestination'));
      return;
    }

    let activeUserLocation = userLocation;
    let resolvedOrigin = effectiveOrigin;
    let resolvedDestination = effectiveDestination;
    const originIsMyLocation =
      resolvedOrigin.name === t('plan.myLocation') || (!origin && !originDraft.trim());

    if (!env.USE_MOCK && originIsMyLocation && !hasLiveGps) {
      const gps = await detectCurrentGps(true);
      if (!gps.coords) {
        setFormValidation(t('places.locationDenied'));
        return;
      }
      activeUserLocation = gps.coords;
      setUserLocation(gps.coords);
      setHasLiveGps(true);
      resolvedOrigin = {
        name: t('plan.myLocation'),
        lat: gps.coords.lat,
        lon: gps.coords.lon,
      };
    }

    if (!env.USE_MOCK) {
      const resolveTypedPlace = async (
        place: PlaceRef
      ): Promise<{ place?: PlaceRef; error?: string }> => {
        if (place.place_id || place.name === t('plan.myLocation') || place.name.trim().length < 2) {
          return { place };
        }
        try {
          const found = await suggestPlaces({
            q: place.name.trim(),
            lang: language,
            lat: activeUserLocation.lat,
            lon: activeUserLocation.lon,
          });
          if (found.suggestions.length >= 2) {
            const first = found.suggestions[0];
            const second = found.suggestions[1];
            const distM = haversineDistanceM(
              { lat: first.lat, lon: first.lon },
              { lat: second.lat, lon: second.lon }
            );
            const firstHead = first.name.split(',')[0].trim().toLowerCase();
            const secondHead = second.name.split(',')[0].trim().toLowerCase();
            if (distM > 3000 && firstHead !== secondHead) {
              return { error: `${t('places.ambiguousMatches')} (${first.name} / ${second.name})` };
            }
          }
          const best = found.suggestions[0];
          if (best) {
            return {
              place: {
                place_id: best.place_id,
                name: best.name,
                lat: best.lat,
                lon: best.lon,
              },
            };
          }
          return { error: t('places.addressNotFound', { address: place.name }) };
        } catch {
          return { place };
        }
      };

      const [nextO, nextD] = await Promise.all([
        resolveTypedPlace(resolvedOrigin),
        resolveTypedPlace(resolvedDestination),
      ]);
      if (nextO.error) {
        setFormValidation(nextO.error);
        return;
      }
      if (nextD.error) {
        setFormValidation(nextD.error);
        return;
      }
      if (nextO.place) resolvedOrigin = nextO.place;
      if (nextD.place) resolvedDestination = nextD.place;
    }

    if (!isInsideSupportedCities(resolvedOrigin.lat, resolvedOrigin.lon)) {
      setFormValidation(t('errors.outsideCities'));
      return;
    }

    const activeConstraints = syncConstraintsFromInputs();
    const activeRequestId = isRetry ? requestId : startNewRequestId();

    const payload = buildFormPlanRequest({
      requestId: activeRequestId,
      origin: resolvedOrigin,
      destination: resolvedDestination,
      departAfter: activeConstraints.depart_after ?? null,
      arriveByHhmm: activeConstraints.arrive_by,
      maxCostInr: activeConstraints.max_cost_inr,
      maxWalkM: activeConstraints.max_walk_m ?? defaultMaxWalkM,
      languageHint: language,
      userLocation: activeUserLocation,
      weights,
      nightMode,
    });

    await executePlanRequest(payload);
  };

  const handleSendChat = async (textOverride?: string) => {
    setFormValidation(null);
    setErrorMessage(null);

    const text = (textOverride ?? chatText).trim();
    if (!text) {
      setFormValidation(t('plan.missingText'));
      return;
    }

    let activeUserLocation = userLocation;
    if (!env.USE_MOCK && mentionsCurrentLocation(text) && !hasLiveGps) {
      const gps = await detectCurrentGps(true);
      if (!gps.coords) {
        setFormValidation(t('places.locationDenied'));
        return;
      }
      activeUserLocation = gps.coords;
      setUserLocation(gps.coords);
      setHasLiveGps(true);
    }

    if (!isInsideSupportedCities(activeUserLocation.lat, activeUserLocation.lon)) {
      setFormValidation(t('errors.outsideCities'));
      return;
    }

    // Reuse same request_id when answering a clarification question
    const activeRequestId = clarifyQuestion ? requestId : startNewRequestId();
    const payload = buildTextPlanRequest({
      requestId: activeRequestId,
      text,
      languageHint: language,
      userLocation: activeUserLocation,
      weights,
      includeSliderWeights: slidersModified,
      nightMode,
    });

    await executePlanRequest(payload);
  };

  const handleVoiceUploadAndPlan = async (formData: FormData) => {
    setFormValidation(null);
    setErrorMessage(null);

    if (!isInsideSupportedCities(effectiveOrigin.lat, effectiveOrigin.lon)) {
      setFormValidation(t('errors.outsideCities'));
      return;
    }

    const activeRequestId = startNewRequestId();
    setLoadingStage('understanding');
    try {
      const uploadRes = await uploadVoiceAudio(formData);
      const payload = buildVoicePlanRequest({
        requestId: activeRequestId,
        audioUrl: uploadRes.audio_url,
        languageHint: language,
        userLocation,
        weights,
        includeSliderWeights: slidersModified,
        nightMode,
      });
      await executePlanRequest(payload);
    } catch (err) {
      setLoadingStage('idle');
      if (err instanceof ApiError && err.status === 429) {
        setErrorMessage(t('errors.rateLimited'));
      } else {
        setErrorMessage(err instanceof Error ? err.message : t('errors.generic'));
      }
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
        onAction={() => {
          if (lastFailedPayload) {
            void executePlanRequest(lastFailedPayload);
          } else {
            void handleSendForm(true);
          }
        }}
        secondaryLabel={t('plan.useSliders')}
        onSecondaryAction={() => {
          setErrorMessage(null);
          setWeightsOpen(true);
        }}
      />
    );
  }

  const tabs: Array<{ key: PlanInputMode; label: string; disabled?: boolean }> = [
    { key: 'chat', label: t('plan.tabChat') },
    { key: 'voice', label: t('plan.tabVoice'), disabled: voiceDisabled },
    { key: 'form', label: t('plan.tabForm') },
  ];

  const examplePrompts = [
    { key: 'en', text: t('plan.examplePromptEn') },
    { key: 'hi', text: t('plan.examplePromptHi') },
    { key: 'mr', text: t('plan.examplePromptMr') },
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
                <Pressable
                  testID="plan-view-cached-results"
                  accessibilityRole="button"
                  onPress={() => router.push('/results')}
                >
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
                  accessibilityState={{ selected: active, disabled: Boolean(tab.disabled) }}
                  onPress={() => setInputMode(tab.key)}
                  style={[
                    styles.tabItem,
                    {
                      backgroundColor: active ? theme.colors.surface : 'transparent',
                      borderRadius: theme.radii.sm,
                      opacity: tab.disabled ? 0.5 : 1,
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

          {inputMode === 'chat' ? (
            <View style={{ gap: theme.spacing.md }}>
              {clarifyQuestion ? <ClarifyBubble question={clarifyQuestion} /> : null}

              <TextInput
                testID="plan-chat-input"
                value={chatText}
                onChangeText={setChatText}
                multiline
                placeholder={t('plan.chatPlaceholder')}
                placeholderTextColor={theme.colors.textMuted}
                style={[
                  styles.chatBox,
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

              <View style={{ gap: theme.spacing.xs }}>
                <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
                  {t('plan.examplePromptsTitle')}
                </Text>
                {examplePrompts.map((p) => (
                  <Pressable
                    key={p.key}
                    testID={`plan-example-${p.key}`}
                    accessibilityRole="button"
                    onPress={() => setChatText(p.text)}
                    style={[
                      styles.exampleChip,
                      {
                        backgroundColor: theme.colors.surface,
                        borderColor: theme.colors.border,
                        borderRadius: theme.radii.md,
                        padding: theme.spacing.sm,
                      },
                    ]}
                  >
                    <Text style={[theme.typography.caption, { color: theme.colors.text }]}>
                      {p.text}
                    </Text>
                  </Pressable>
                ))}
              </View>

              <ConstraintChips constraints={constraints} onChange={setConstraints} />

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
                <Text style={[theme.typography.caption, { color: theme.colors.danger }]}>
                  {formValidation}
                </Text>
              ) : null}

              <Pressable
                testID="plan-chat-send"
                accessibilityRole="button"
                disabled={isOffline}
                onPress={() => void handleSendChat()}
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
          ) : inputMode === 'voice' ? (
            <View style={{ gap: theme.spacing.md }}>
              {voiceDisabled ? (
                <EmptyOrErrorState
                  testID="voice-mic-denied-card"
                  variant="error"
                  title={t('plan.voiceMicDeniedTitle')}
                  message={t('plan.voiceMicDeniedBody')}
                  actionLabel={t('plan.openSettings')}
                  onAction={() => void Linking.openSettings()}
                />
              ) : (
                <>
                  {clarifyQuestion ? <ClarifyBubble question={clarifyQuestion} /> : null}

                  {audioUnavailable ? (
                    <Text
                      testID="plan-voice-device-unavailable"
                      style={[
                        theme.typography.label,
                        { color: theme.colors.textMuted, textAlign: 'center' },
                      ]}
                    >
                      {t('plan.voiceDeviceUnavailable')}
                    </Text>
                  ) : null}

                  <VoiceButton
                    disabled={isOffline || voiceDisabled || audioUnavailable}
                    onRecordingStateChange={setIsRecording}
                    onRecorded={(formData) => void handleVoiceUploadAndPlan(formData)}
                    onError={(msg) => setFormValidation(msg)}
                  />

                  {isRecording ? (
                    <Text
                      testID="voice-recording-state"
                      style={[theme.typography.label, { color: theme.colors.danger, textAlign: 'center' }]}
                    >
                      {t('plan.voiceReleaseToSend')}
                    </Text>
                  ) : null}

                  {env.USE_MOCK ? (
                    <Pressable
                      testID="plan-voice-sample-btn"
                      accessibilityRole="button"
                      disabled={isOffline}
                      onPress={() => void handleVoiceUploadAndPlan(new FormData())}
                      style={[
                        styles.secondaryBtn,
                        {
                          backgroundColor: theme.colors.surface,
                          borderColor: theme.colors.border,
                          borderRadius: theme.radii.md,
                          paddingVertical: theme.spacing.sm,
                          alignItems: 'center',
                        },
                      ]}
                    >
                      <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
                        {t('plan.voiceSampleFallback')}
                      </Text>
                    </Pressable>
                  ) : null}

                  {transcriptEcho ? (
                    <View style={{ gap: theme.spacing.sm }}>
                      <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                        {t('plan.transcriptEchoLabel')}
                      </Text>
                      <TextInput
                        testID="plan-transcript-echo"
                        value={transcriptDraft}
                        onChangeText={setTranscriptDraft}
                        style={[
                          styles.input,
                          theme.typography.body,
                          {
                            color: theme.colors.text,
                            backgroundColor: theme.colors.surface,
                            borderColor: theme.colors.primary,
                            borderRadius: theme.radii.md,
                            padding: theme.spacing.md,
                          },
                        ]}
                      />
                      <Pressable
                        testID="plan-transcript-resend"
                        accessibilityRole="button"
                        disabled={isOffline}
                        onPress={() => void handleSendChat(transcriptDraft)}
                        style={[
                          styles.sendBtn,
                          {
                            backgroundColor: theme.colors.primary,
                            borderRadius: theme.radii.md,
                            paddingVertical: theme.spacing.md,
                          },
                        ]}
                      >
                        <Text style={[theme.typography.label, { color: theme.colors.primaryText }]}>
                          {t('plan.resendTranscript')}
                        </Text>
                      </Pressable>
                    </View>
                  ) : null}
                </>
              )}

              <ConstraintChips constraints={constraints} onChange={setConstraints} />

              {formValidation ? (
                <Text style={[theme.typography.caption, { color: theme.colors.danger }]}>
                  {formValidation}
                </Text>
              ) : null}
            </View>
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

              <ConstraintChips constraints={constraints} onChange={setConstraints} />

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
                onPress={() => void handleSendForm(false)}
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
  chatBox: {
    borderWidth: 1,
    minHeight: 88,
    textAlignVertical: 'top',
  },
  exampleChip: {
    borderWidth: 1,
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
