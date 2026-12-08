import { useQuery } from '@tanstack/react-query';
import { router } from 'expo-router';
import React, { useEffect, useRef, useState } from 'react';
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
import { ApiError, listBookings, planTrip, suggestPlaces, uploadVoiceAudio } from '@/api';
import { Badge } from '@/components/Badge';
import { Card } from '@/components/Card';
import { Chip } from '@/components/Chip';
import { ClarifyBubble } from '@/components/ClarifyBubble';
import { ConstraintChips, type ConstraintValues } from '@/components/ConstraintChips';
import { EmptyState } from '@/components/EmptyState';
import { LanguageSwitcher } from '@/components/LanguageSwitcher';
import { LoadingSkeleton } from '@/components/LoadingSkeleton';
import { LocationPermissionModal } from '@/components/LocationPermissionModal';
import { PrimaryButton } from '@/components/PrimaryButton';
import { ScreenHeader } from '@/components/ScreenHeader';
import { SecondaryButton } from '@/components/SecondaryButton';
import { VoiceButton } from '@/components/VoiceButton';
import { WeightsSheet } from '@/components/WeightsSheet';
import { env } from '@/config/env';
import { usePlanStore, type PlanInputMode, type PlanLoadingStage } from '@/store/plan';
import { usePrefsStore, type TransportPref } from '@/store/prefs';
import { useAppTheme } from '@/theme';
import type { LatLon, PlaceRef, PlanRequest, Weights } from '@/types';
import * as Location from 'expo-location';
import {
  getMicPermissionStatus,
  openAppSettings,
  requestMicPermissionStatus,
} from '@/utils/audio';
import { DEFAULT_CITY_LOCATION, isInsideSupportedCities } from '@/utils/cities';
import { formatInr } from '@/utils/format';
import { getFriendlyErrorMessage } from '@/utils/friendlyError';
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
import { formatIstTime, isAfterSunsetIst } from '@/utils/time';
import {
  DEFAULT_WEIGHTS,
  WEIGHT_KEYS,
  WEIGHT_PRESETS,
  normaliseWeights,
} from '@/utils/weights';

const STAGE_ORDER: Array<Exclude<PlanLoadingStage, 'idle'>> = [
  'understanding',
  'finding_routes',
  'scoring',
  'ranking',
];

const QUICK_PRIORITY_CHIPS: Array<{
  key: 'balanced' | keyof typeof WEIGHT_PRESETS;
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

const QUICK_TRANSPORT_CHIPS: Array<{ key: TransportPref; labelKey: string }> = [
  { key: 'any', labelKey: 'setup.transportAny' },
  { key: 'bus', labelKey: 'modes.bus' },
  { key: 'metro_train', labelKey: 'setup.transportMetroTrain' },
  { key: 'auto', labelKey: 'modes.auto' },
];

const BUDGET_PRESETS = [50, 100, 200] as const;

const MIN_CUSTOM_BUDGET = 1;
const MAX_CUSTOM_BUDGET = 10000;

function isBudgetPreset(value: number | undefined): boolean {
  return value !== undefined && (BUDGET_PRESETS as readonly number[]).includes(value);
}

export function validateCustomBudgetInput(raw: string): number | null {
  const trimmed = raw.trim();
  if (!/^\d+$/.test(trimmed)) return null;
  const num = Number(trimmed);
  if (!Number.isInteger(num) || num < MIN_CUSTOM_BUDGET || num > MAX_CUSTOM_BUDGET) {
    return null;
  }
  return num;
}

function isPresetSelected(current: Weights, preset: Weights): boolean {
  return WEIGHT_KEYS.every((k) => Math.abs(current[k] - preset[k]) < 0.015);
}

export default function PlanScreen() {
  const { t } = useTranslation();
  const theme = useAppTheme();

  const language = usePrefsStore((s) => s.language);
  const weights = usePrefsStore((s) => s.weights);
  const defaultMaxWalkM = usePrefsStore((s) => s.maxWalkM);
  const nightMode = usePrefsStore((s) => s.nightMode);
  const preferredTransport = usePrefsStore((s) => s.preferredTransport);
  const defaultBudgetInr = usePrefsStore((s) => s.defaultBudgetInr);
  const config = usePrefsStore((s) => s.config);
  const setWeights = usePrefsStore((s) => s.setWeights);
  const setNightMode = usePrefsStore((s) => s.setNightMode);
  const setPreferredTransport = usePrefsStore((s) => s.setPreferredTransport);

  const requestId = usePlanStore((s) => s.requestId);
  const inputMode = usePlanStore((s) => s.inputMode);
  const origin = usePlanStore((s) => s.origin);
  const destination = usePlanStore((s) => s.destination);
  const constraints = usePlanStore((s) => s.constraints);
  const recentPlaces = usePlanStore((s) => s.recentPlaces);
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
  const [backendVoiceUnavailable, setBackendVoiceUnavailable] = useState(false);
  const [voiceNotice, setVoiceNotice] = useState<string | null>(null);
  const [isRecording, setIsRecording] = useState(false);
  const [userLocation, setUserLocation] = useState<LatLon>({ ...DEFAULT_CITY_LOCATION });
  const [hasLiveGps, setHasLiveGps] = useState(false);
  const [weightsOpen, setWeightsOpen] = useState(false);
  const [formValidation, setFormValidation] = useState<string | null>(null);
  const [chatText, setChatText] = useState('');
  const [quickTypeText, setQuickTypeText] = useState('');
  const [showMoreOptions, setShowMoreOptions] = useState(false);
  const [showLocationExplain, setShowLocationExplain] = useState(false);
  const [transcriptDraft, setTranscriptDraft] = useState(transcriptEcho ?? '');
  const [lastFailedPayload, setLastFailedPayload] = useState<PlanRequest | null>(null);

  const quickTypeInputRef = useRef<React.ComponentRef<typeof TextInput>>(null);
  const transcriptInputRef = useRef<React.ComponentRef<typeof TextInput>>(null);
  const customBudgetInputRef = useRef<React.ComponentRef<typeof TextInput>>(null);

  const [originDraft, setOriginDraft] = useState(origin?.name ?? '');
  const [destinationDraft, setDestinationDraft] = useState(destination?.name ?? '');
  const [departDraft, setDepartDraft] = useState(constraints.depart_after ?? '');
  const [arriveDraft, setArriveDraft] = useState(constraints.arrive_by ?? '');
  const [budgetDraft, setBudgetDraft] = useState(
    constraints.max_cost_inr !== undefined
      ? String(constraints.max_cost_inr)
      : defaultBudgetInr !== null
        ? String(defaultBudgetInr)
        : ''
  );
  const prevDefaultBudgetRef = useRef<number | null>(defaultBudgetInr);
  const [lastCustomBudget, setLastCustomBudget] = useState<number | null>(() =>
    constraints.max_cost_inr !== undefined && !isBudgetPreset(constraints.max_cost_inr)
      ? constraints.max_cost_inr
      : null
  );
  const [customBudgetOpen, setCustomBudgetOpen] = useState<boolean>(() =>
    Boolean(constraints.max_cost_inr !== undefined && !isBudgetPreset(constraints.max_cost_inr))
  );
  const [customBudgetInput, setCustomBudgetInput] = useState<string>(() =>
    constraints.max_cost_inr !== undefined && !isBudgetPreset(constraints.max_cost_inr)
      ? String(constraints.max_cost_inr)
      : ''
  );
  const [customBudgetError, setCustomBudgetError] = useState<string | null>(null);
  const [maxWalkDraft, setMaxWalkDraft] = useState(
    String(constraints.max_walk_m ?? defaultMaxWalkM)
  );

  const afterSunset = isAfterSunsetIst();
  const voiceFeatureEnabled = config?.feature_flags.voice_enabled ?? true;
  const voicePlatformUnavailable =
    audioUnavailable || !voiceFeatureEnabled || backendVoiceUnavailable;
  const voiceDisabled = (Platform.OS !== 'web' && micDenied) || !voiceFeatureEnabled;

  const bookingsQuery = useQuery({
    queryKey: ['bookings'],
    queryFn: listBookings,
    retry: false,
  });

  const pendingFeedbackBooking = bookingsQuery.data?.bookings.find(
    (b) => b.status === 'completed' && !b.has_feedback
  );

  useEffect(() => {
    if (
      Platform.OS !== 'web' ||
      typeof window === 'undefined' ||
      typeof window.addEventListener !== 'function'
    ) {
      return;
    }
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
    const currentConstraints = usePlanStore.getState().constraints;
    if (prevDefaultBudgetRef.current !== defaultBudgetInr) {
      prevDefaultBudgetRef.current = defaultBudgetInr;
      setCustomBudgetOpen(false);
      setCustomBudgetError(null);
      if (defaultBudgetInr !== null) {
        const nextStr = String(defaultBudgetInr);
        setBudgetDraft(nextStr);
        setConstraints({ ...currentConstraints, max_cost_inr: defaultBudgetInr });
      } else {
        setBudgetDraft('');
        const { max_cost_inr: _removed, ...rest } = currentConstraints;
        setConstraints(rest);
      }
      return;
    }

    if (currentConstraints.max_cost_inr === undefined && defaultBudgetInr !== null && !budgetDraft) {
      setBudgetDraft(String(defaultBudgetInr));
      setConstraints({ ...currentConstraints, max_cost_inr: defaultBudgetInr });
    }
  }, [defaultBudgetInr, budgetDraft, setConstraints]);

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
          setQuickTypeText(response.transcript);
          setChatText(response.transcript);
        }
        if (inputMode === 'chat') {
          setChatText('');
        }
        return;
      }

      setClarifyQuestion(null);
      setLastFailedPayload(null);
      router.push('/results');
    } catch (err) {
      if (err instanceof ApiError && err.status === 429) {
        setErrorMessage(t('errors.rateLimited'));
      } else {
        setErrorMessage(getFriendlyErrorMessage(err, t));
      }
    } finally {
      setLoadingStage('idle');
    }
  };

  const handleTryDemoTrip = async () => {
    setFormValidation(null);
    setErrorMessage(null);

    const demoOrigin: PlaceRef = {
      name: 'Hinjewadi Phase 1',
      lat: 18.5913,
      lon: 73.7389,
    };
    const demoDestination: PlaceRef = {
      name: 'COEP',
      lat: 18.5293,
      lon: 73.8565,
    };
    const nextConstraints: ConstraintValues = {
      ...constraints,
      max_cost_inr: 100,
    };

    setOrigin(demoOrigin);
    setDestination(demoDestination);
    setOriginDraft(demoOrigin.name);
    setDestinationDraft(demoDestination.name);
    setBudgetDraft('100');
    setCustomBudgetOpen(false);
    setCustomBudgetError(null);
    setConstraints(nextConstraints);

    const activeRequestId = startNewRequestId();
    const payload = buildFormPlanRequest({
      requestId: activeRequestId,
      origin: demoOrigin,
      destination: demoDestination,
      departAfter: nextConstraints.depart_after ?? null,
      arriveByHhmm: nextConstraints.arrive_by,
      maxCostInr: 100,
      maxWalkM: nextConstraints.max_walk_m ?? defaultMaxWalkM,
      languageHint: language,
      userLocation: { lat: demoOrigin.lat, lon: demoOrigin.lon },
      weights,
      nightMode,
    });

    await executePlanRequest(payload);
  };

  const handleSendForm = async (isRetry = false) => {
    setFormValidation(null);
    setErrorMessage(null);

    if (isRetry && lastFailedPayload) {
      await executePlanRequest(lastFailedPayload);
      return;
    }

    if (customBudgetOpen) {
      const parsedCustom = validateCustomBudgetInput(customBudgetInput);
      if (parsedCustom === null) {
        setCustomBudgetError(t('plan.budgetCustomInvalid'));
        return;
      }
      setCustomBudgetError(null);
      setLastCustomBudget(parsedCustom);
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
      try {
        const perm = await Location.getForegroundPermissionsAsync();
        if (perm.status !== 'granted') {
          setShowLocationExplain(true);
          return;
        }
      } catch {
        setShowLocationExplain(true);
        return;
      }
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

  const handleRecognizedVoiceText = (text: string) => {
    const cleaned = text.trim();
    if (!cleaned) return;
    setVoiceNotice(null);
    setFormValidation(null);
    setQuickTypeText(cleaned);
    setChatText(cleaned);
    setTranscriptDraft(cleaned);
    setTranscriptEcho(cleaned);
  };

  const handleRetryMicPermission = async () => {
    setVoiceNotice(null);
    const perm = await requestMicPermissionStatus();
    if (!perm.available) {
      setMicDenied(false);
      setAudioUnavailable(true);
      setVoiceNotice(
        Platform.OS === 'web'
          ? t('plan.voiceUnavailablePleaseType')
          : t('plan.voiceDeviceUnavailable')
      );
      return;
    }
    if (perm.status === 'granted') {
      setMicDenied(false);
      setAudioUnavailable(false);
    } else if (perm.status === 'denied') {
      setMicDenied(true);
      setVoiceNotice(
        Platform.OS === 'web' ? t('plan.voiceMicDeniedWebBody') : t('plan.voiceMicDeniedBody')
      );
    }
  };

  const handleFocusTypeBox = () => {
    setInputMode('form');
    setTimeout(() => {
      quickTypeInputRef.current?.focus();
    }, 50);
  };

  const handleVoiceUploadAndPlan = async (formData: FormData) => {
    setFormValidation(null);
    setErrorMessage(null);
    setVoiceNotice(null);

    if (!voiceFeatureEnabled) {
      setBackendVoiceUnavailable(true);
      setVoiceNotice(t('plan.voiceUnavailablePleaseType'));
      return;
    }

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
      const isNoSpeechEndpoint =
        err instanceof ApiError &&
        (err.status === 403 ||
          err.status === 404 ||
          err.status === 405 ||
          err.status === 501 ||
          err.code === 'voice_disabled' ||
          err.code === 'not_implemented' ||
          err.code === 'asr_unavailable' ||
          err.code === 'speech_unavailable');
      if (isNoSpeechEndpoint) {
        setBackendVoiceUnavailable(true);
        setVoiceNotice(t('plan.voiceUnavailablePleaseType'));
      } else if (err instanceof ApiError && err.status === 429) {
        setErrorMessage(t('errors.rateLimited'));
      } else {
        setErrorMessage(getFriendlyErrorMessage(err, t));
      }
    }
  };

  if (loadingStage !== 'idle') {
    return (
      <LoadingSkeleton
        testID="plan-loading-stages"
        variant="list"
        message={t(`plan.stages.${loadingStage}`)}
      />
    );
  }

  if (errorMessage) {
    return (
      <EmptyState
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

  const recentTrips = (bookingsQuery.data?.bookings ?? []).slice(0, 3);

  return (
    <SafeAreaView style={[styles.safe, { backgroundColor: theme.colors.background }]}>
      <ScrollView contentContainerStyle={[styles.scroll, { padding: theme.spacing.lg }]}>
        <View style={styles.inner}>
          <View style={styles.greetingBlock}>
            <ScreenHeader title={t('plan.greetingTitle')} />
            <LanguageSwitcher testIDPrefix="plan-lang" />
            <View style={styles.locationChipRow}>
              <Chip
                testID="plan-current-location-chip"
                compact
                label={`📍 ${effectiveOrigin.name}`}
                onPress={() => router.push('/places?target=origin')}
                style={{
                  backgroundColor: theme.colors.surface,
                  borderColor: theme.colors.border,
                }}
              />
            </View>
          </View>

          {isOffline ? (
            <Card testID="plan-offline-banner" variant="warning" padding="md" style={styles.banner}>
              <Text style={[theme.typography.label, { color: theme.colors.warningText, flex: 1 }]}>
                {t('errors.offline')}
              </Text>
              {lastResponse ? (
                <Pressable
                  testID="plan-view-cached-results"
                  accessibilityRole="button"
                  style={{ minHeight: theme.minTapTarget, justifyContent: 'center' }}
                  onPress={() => router.push('/results')}
                >
                  <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
                    {t('errors.viewCachedResults')}
                  </Text>
                </Pressable>
              ) : null}
            </Card>
          ) : null}

          {pendingFeedbackBooking ? (
            <Card
              testID="plan-rate-last-ride-banner"
              variant="warning"
              padding="md"
              onPress={() => router.push(`/feedback/${pendingFeedbackBooking.booking_id}`)}
              style={styles.banner}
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
            </Card>
          ) : null}

          <View
            style={[
              styles.tabBar,
              {
                backgroundColor: theme.colors.surfaceElevated,
                borderRadius: theme.radii.pill,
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
                      minHeight: theme.minTapTarget,
                      backgroundColor: active ? theme.colors.surface : 'transparent',
                      borderRadius: theme.radii.pill,
                      opacity: tab.disabled ? 0.5 : 1,
                    },
                  ]}
                >
                  <Text
                    style={[
                      theme.typography.label,
                      { color: active ? theme.colors.primary : theme.colors.textSecondary },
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
                placeholderTextColor={theme.colors.textSecondary}
                style={[
                  styles.chatBox,
                  theme.typography.body,
                  {
                    color: theme.colors.text,
                    backgroundColor: theme.colors.surface,
                    borderColor: theme.colors.border,
                    borderRadius: theme.radii.card,
                    padding: theme.spacing.md,
                  },
                ]}
              />

              <View style={{ gap: theme.spacing.xs }}>
                <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
                  {t('plan.examplePromptsTitle')}
                </Text>
                {examplePrompts.map((p) => (
                  <Card
                    key={p.key}
                    testID={`plan-example-${p.key}`}
                    padding="sm"
                    onPress={() => setChatText(p.text)}
                    style={styles.exampleChip}
                  >
                    <Text style={[theme.typography.caption, { color: theme.colors.text }]}>
                      {p.text}
                    </Text>
                  </Card>
                ))}
              </View>

              <ConstraintChips constraints={constraints} onChange={setConstraints} />

              <View style={styles.controlsRow}>
                <SecondaryButton
                  testID="plan-weights-button"
                  label={t('plan.weightsButton')}
                  onPress={() => setWeightsOpen(true)}
                />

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

              <PrimaryButton
                testID="plan-chat-send"
                label={t('plan.sendButton')}
                disabled={isOffline}
                onPress={() => void handleSendChat()}
              />
            </View>
          ) : inputMode === 'voice' ? (
            <View style={{ gap: theme.spacing.md }}>
              {micDenied ? (
                <EmptyState
                  testID="voice-mic-denied-card"
                  variant="error"
                  title={t('plan.voiceMicDeniedTitle')}
                  message={
                    Platform.OS === 'web'
                      ? t('plan.voiceMicDeniedWebBody')
                      : t('plan.voiceMicDeniedBody')
                  }
                  actionLabel={
                    Platform.OS === 'web' ? t('common.tryAgain') : t('plan.openSettings')
                  }
                  onAction={() => {
                    if (Platform.OS === 'web') {
                      void handleRetryMicPermission();
                    } else {
                      void openAppSettings();
                    }
                  }}
                  secondaryLabel={t('plan.typeInstead')}
                  onSecondaryAction={handleFocusTypeBox}
                />
              ) : (
                <>
                  {clarifyQuestion ? <ClarifyBubble question={clarifyQuestion} /> : null}

                  {voicePlatformUnavailable ? (
                    <Card
                      variant="elevated"
                      padding="md"
                      style={{ gap: theme.spacing.sm, alignItems: 'center' }}
                    >
                      {Platform.OS !== 'web' && audioUnavailable ? (
                        <Text
                          testID="plan-voice-device-unavailable"
                          style={[
                            theme.typography.label,
                            { color: theme.colors.textSecondary, textAlign: 'center' },
                          ]}
                        >
                          {t('plan.voiceDeviceUnavailable')}
                        </Text>
                      ) : null}
                      <Text
                        testID="plan-voice-unavailable-message"
                        style={[
                          theme.typography.label,
                          { color: theme.colors.text, textAlign: 'center' },
                        ]}
                      >
                        {t('plan.voiceUnavailablePleaseType')}
                      </Text>
                      <SecondaryButton
                        testID="plan-voice-type-instead"
                        label={t('plan.typeInstead')}
                        variant="primary"
                        onPress={handleFocusTypeBox}
                      />
                    </Card>
                  ) : null}

                  <VoiceButton
                    language={language}
                    disabled={isOffline || micDenied || voicePlatformUnavailable}
                    hideUnavailableMessage={voicePlatformUnavailable}
                    onRecordingStateChange={setIsRecording}
                    onTranscript={handleRecognizedVoiceText}
                    onRecorded={(formData) => void handleVoiceUploadAndPlan(formData)}
                    onPermissionDenied={() => {
                      setMicDenied(true);
                      setVoiceNotice(
                        Platform.OS === 'web'
                          ? t('plan.voiceMicDeniedWebBody')
                          : t('plan.voiceMicDeniedBody')
                      );
                    }}
                    onUnavailable={(msg) => {
                      setAudioUnavailable(true);
                      setVoiceNotice(msg || t('plan.voiceUnavailablePleaseType'));
                    }}
                    onError={(msg) => setFormValidation(msg)}
                  />

                  {env.USE_MOCK ? (
                    <SecondaryButton
                      testID="plan-voice-sample-btn"
                      label={t('plan.voiceSampleFallback')}
                      variant="primary"
                      disabled={isOffline}
                      onPress={() => void handleVoiceUploadAndPlan(new FormData())}
                    />
                  ) : null}

                  {transcriptEcho ? (
                    <View style={{ gap: theme.spacing.sm }}>
                      <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                        {t('plan.transcriptEchoLabel')}
                      </Text>
                      <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
                        {t('plan.voiceTranscriptEditHint')}
                      </Text>
                      <TextInput
                        ref={transcriptInputRef}
                        testID="plan-transcript-echo"
                        value={transcriptDraft}
                        onChangeText={(val) => {
                          setTranscriptDraft(val);
                          setQuickTypeText(val);
                          setChatText(val);
                        }}
                        multiline
                        style={[
                          styles.input,
                          theme.typography.body,
                          {
                            color: theme.colors.text,
                            backgroundColor: theme.colors.surface,
                            borderColor: theme.colors.primary,
                            borderRadius: theme.radii.card,
                            padding: theme.spacing.md,
                          },
                        ]}
                      />
                      <PrimaryButton
                        testID="plan-transcript-resend"
                        label={t('plan.resendTranscript')}
                        size="md"
                        disabled={isOffline}
                        onPress={() => void handleSendChat(transcriptDraft)}
                      />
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
              {/* Main From/To Search Card */}
              <Card padding="lg" style={styles.searchCard}>
                <View style={styles.fieldGroup}>
                  <Text style={[theme.typography.label, { color: theme.colors.textSecondary }]}>
                    {t('plan.originLabel')}
                  </Text>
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
                      placeholder={t('plan.myLocation')}
                      placeholderTextColor={theme.colors.text}
                      style={[
                        styles.input,
                        styles.flex1,
                        theme.typography.body,
                        {
                          color: theme.colors.text,
                          backgroundColor: theme.colors.background,
                          borderColor: theme.colors.border,
                          borderRadius: theme.radii.card,
                          padding: theme.spacing.md,
                        },
                      ]}
                    />
                    <SecondaryButton
                      testID="plan-from-picker-btn"
                      label={t('places.title')}
                      variant="primary"
                      onPress={() => router.push('/places?target=origin')}
                      style={styles.compactPickerBtn}
                    />
                  </View>
                </View>

                <View style={styles.swapDividerRow}>
                  <View style={[styles.dividerLine, { backgroundColor: theme.colors.border }]} />
                  <Pressable
                    testID="plan-swap-places"
                    accessibilityRole="button"
                    accessibilityLabel={t('plan.swapPlaces')}
                    onPress={() => {
                      const prevOrigin = effectiveOrigin;
                      const prevDest = effectiveDestination;
                      setOrigin(prevDest);
                      setDestination(prevOrigin);
                    }}
                    style={[
                      styles.swapCircleBtn,
                      {
                        backgroundColor: theme.colors.surfaceElevated,
                        borderColor: theme.colors.border,
                        borderRadius: theme.radii.pill,
                      },
                    ]}
                  >
                    <Text style={[theme.typography.heading, { color: theme.colors.primary }]}>
                      ⇅
                    </Text>
                  </Pressable>
                  <View style={[styles.dividerLine, { backgroundColor: theme.colors.border }]} />
                </View>

                <View style={styles.fieldGroup}>
                  <Text style={[theme.typography.label, { color: theme.colors.textSecondary }]}>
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
                      placeholderTextColor={theme.colors.textSecondary}
                      style={[
                        styles.input,
                        styles.flex1,
                        theme.typography.body,
                        {
                          color: theme.colors.text,
                          backgroundColor: theme.colors.background,
                          borderColor: destination ? theme.colors.primary : theme.colors.border,
                          borderRadius: theme.radii.card,
                          padding: theme.spacing.md,
                        },
                      ]}
                    />
                    <SecondaryButton
                      testID="plan-to-picker-btn"
                      label={t('places.title')}
                      variant="primary"
                      onPress={() => router.push('/places?target=destination')}
                      style={styles.compactPickerBtn}
                    />
                  </View>
                </View>
              </Card>

              {/* Quick-pick priority chips */}
              <View style={styles.fieldGroup}>
                <View style={styles.labelRow}>
                  <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                    {t('plan.preferencesTitle')}
                  </Text>
                  <Pressable
                    testID="plan-weights-button"
                    accessibilityRole="button"
                    style={{ minHeight: theme.minTapTarget, justifyContent: 'center' }}
                    onPress={() => setWeightsOpen(true)}
                  >
                    <Text style={[theme.typography.caption, { color: theme.colors.primary }]}>
                      {t('plan.weightsButton')}
                    </Text>
                  </Pressable>
                </View>
                <View style={styles.chipWrapRow}>
                  {QUICK_PRIORITY_CHIPS.map((item) => {
                    const selected = isPresetSelected(weights, item.weights);
                    return (
                      <Chip
                        key={item.key}
                        testID={`plan-priority-${item.key}`}
                        label={t(item.labelKey)}
                        selected={selected}
                        onPress={() => {
                          setWeights(normaliseWeights(item.weights));
                          setSlidersModified(item.key !== 'balanced');
                        }}
                      />
                    );
                  })}
                </View>

                <View style={styles.chipWrapRow}>
                  {QUICK_TRANSPORT_CHIPS.map((opt) => (
                    <Chip
                      key={opt.key}
                      testID={`plan-transport-${opt.key}`}
                      compact
                      label={t(opt.labelKey)}
                      selected={preferredTransport === opt.key}
                      onPress={() => {
                        void setPreferredTransport(opt.key);
                      }}
                    />
                  ))}
                </View>
              </View>

              {/* Budget chips */}
              <View style={styles.fieldGroup}>
                <View style={styles.labelRow}>
                  <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                    {t('plan.budgetChipLabel')}
                  </Text>
                  <Chip
                    testID="plan-budget-no-limit"
                    compact
                    label={t('plan.budgetNoLimit')}
                    selected={
                      !customBudgetOpen &&
                      constraints.max_cost_inr === undefined &&
                      !budgetDraft.trim()
                    }
                    onPress={() => {
                      setCustomBudgetOpen(false);
                      setCustomBudgetError(null);
                      setBudgetDraft('');
                      syncConstraintsFromInputs({ budget: '' });
                    }}
                  />
                </View>

                <View style={styles.chipWrapRow}>
                  {BUDGET_PRESETS.map((amount) => {
                    const selected =
                      !customBudgetOpen &&
                      (constraints.max_cost_inr === amount ||
                        budgetDraft.trim() === String(amount));
                    return (
                      <Chip
                        key={amount}
                        testID={`plan-budget-chip-${amount}`}
                        label={t('plan.budgetRs', { amount })}
                        selected={selected}
                        onPress={() => {
                          const nextBudget = String(amount);
                          setCustomBudgetOpen(false);
                          setCustomBudgetError(null);
                          setBudgetDraft(nextBudget);
                          syncConstraintsFromInputs({ budget: nextBudget });
                        }}
                      />
                    );
                  })}

                  <Chip
                    testID="plan-budget-chip-custom"
                    label={
                      lastCustomBudget !== null
                        ? t('plan.budgetRs', { amount: lastCustomBudget })
                        : t('plan.budgetCustom')
                    }
                    selected={
                      customBudgetOpen ||
                      (constraints.max_cost_inr !== undefined &&
                        !isBudgetPreset(constraints.max_cost_inr))
                    }
                    onPress={() => {
                      setCustomBudgetOpen(true);
                      setCustomBudgetError(null);
                      if (lastCustomBudget !== null) {
                        const savedStr = String(lastCustomBudget);
                        setCustomBudgetInput(savedStr);
                        setBudgetDraft(savedStr);
                        syncConstraintsFromInputs({ budget: savedStr });
                      }
                      setTimeout(() => {
                        customBudgetInputRef.current?.focus();
                      }, 50);
                    }}
                  />
                </View>

                {customBudgetOpen ? (
                  <View style={{ gap: theme.spacing.xs }}>
                    <View
                      style={[
                        styles.prefixInputRow,
                        {
                          backgroundColor: theme.colors.surface,
                          borderColor: customBudgetError
                            ? theme.colors.danger
                            : theme.colors.primary,
                          borderRadius: theme.radii.card,
                        },
                      ]}
                    >
                      <Text
                        testID="plan-budget-custom-prefix"
                        style={[theme.typography.label, { color: theme.colors.textSecondary }]}
                      >
                        Rs
                      </Text>
                      <TextInput
                        ref={customBudgetInputRef}
                        testID="plan-budget-custom-input"
                        value={customBudgetInput}
                        onChangeText={(val) => {
                          setCustomBudgetInput(val);
                          const parsed = validateCustomBudgetInput(val);
                          if (parsed === null) {
                            setCustomBudgetError(t('plan.budgetCustomInvalid'));
                          } else {
                            setCustomBudgetError(null);
                            setLastCustomBudget(parsed);
                            const nextStr = String(parsed);
                            setBudgetDraft(nextStr);
                            syncConstraintsFromInputs({ budget: nextStr });
                          }
                        }}
                        keyboardType="number-pad"
                        placeholder={t('plan.budgetCustomPlaceholder')}
                        placeholderTextColor={theme.colors.textSecondary}
                        style={[
                          styles.prefixTextInput,
                          theme.typography.body,
                          { color: theme.colors.text },
                        ]}
                      />
                    </View>
                    {customBudgetError ? (
                      <Text
                        testID="plan-budget-custom-error"
                        style={[theme.typography.caption, { color: theme.colors.danger }]}
                      >
                        {customBudgetError}
                      </Text>
                    ) : null}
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

              <PrimaryButton
                testID="plan-send-button"
                label={t('plan.findBestRoute')}
                disabled={isOffline}
                onPress={() => void handleSendForm(false)}
              />

              {env.SHOW_DEMO_HELPERS ? (
                <SecondaryButton
                  testID="plan-try-demo-trip"
                  label={t('plan.tryDemoTrip')}
                  variant="primary"
                  disabled={isOffline}
                  onPress={() => void handleTryDemoTrip()}
                />
              ) : null}

              {/* Collapsible extra form options */}
              <Pressable
                accessibilityRole="button"
                onPress={() => setShowMoreOptions((prev) => !prev)}
                style={styles.moreOptionsBtn}
              >
                <Text style={[theme.typography.caption, { color: theme.colors.primary }]}>
                  {showMoreOptions ? '▾ ' : '▸ '}
                  {t('plan.moreOptions')}
                </Text>
              </Pressable>

              {showMoreOptions ? (
                <Card padding="md" style={{ gap: theme.spacing.md }}>
                  <View style={styles.fieldGroup}>
                    <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                      {t('plan.departLabel')}
                    </Text>
                    <View style={styles.inlineRow}>
                      <Chip
                        label={t('plan.departNow')}
                        selected={!departDraft}
                        onPress={() => {
                          setDepartDraft('');
                          syncConstraintsFromInputs({ depart: '' });
                        }}
                      />
                      <TextInput
                        testID="plan-depart-input"
                        value={departDraft}
                        onChangeText={setDepartDraft}
                        onBlur={() => syncConstraintsFromInputs()}
                        placeholder={t('plan.departPlaceholder')}
                        placeholderTextColor={theme.colors.textSecondary}
                        style={[
                          styles.input,
                          styles.flex1,
                          theme.typography.body,
                          {
                            color: theme.colors.text,
                            backgroundColor: theme.colors.background,
                            borderColor: theme.colors.border,
                            borderRadius: theme.radii.card,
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
                        placeholderTextColor={theme.colors.textSecondary}
                        style={[
                          styles.input,
                          theme.typography.body,
                          {
                            color: theme.colors.text,
                            backgroundColor: theme.colors.background,
                            borderColor: theme.colors.border,
                            borderRadius: theme.radii.card,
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
                        placeholderTextColor={theme.colors.textSecondary}
                        style={[
                          styles.input,
                          theme.typography.body,
                          {
                            color: theme.colors.text,
                            backgroundColor: theme.colors.background,
                            borderColor: theme.colors.border,
                            borderRadius: theme.radii.card,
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
                      placeholderTextColor={theme.colors.textSecondary}
                      style={[
                        styles.input,
                        theme.typography.body,
                        {
                          color: theme.colors.text,
                          backgroundColor: theme.colors.background,
                          borderColor: theme.colors.border,
                          borderRadius: theme.radii.card,
                          padding: theme.spacing.md,
                        },
                      ]}
                    />
                  </View>

                  <ConstraintChips constraints={constraints} onChange={setConstraints} />

                  {afterSunset ? (
                    <View style={styles.nightRow}>
                      <Text style={[theme.typography.label, { color: theme.colors.text, flex: 1 }]}>
                        {t('plan.nightToggle')}
                      </Text>
                      <Switch
                        testID="plan-night-switch"
                        value={nightMode === 'on'}
                        onValueChange={(val) => setNightMode(val ? 'on' : 'off')}
                      />
                    </View>
                  ) : null}
                </Card>
              ) : null}

              {/* Free-text box: Or just type your trip */}
              <Card padding="md" style={{ gap: theme.spacing.sm }}>
                <View style={[styles.labelRow, { flexWrap: 'wrap' }]}>
                  <Text
                    style={[
                      theme.typography.label,
                      { color: theme.colors.text, flexShrink: 1 },
                    ]}
                  >
                    {t('plan.orTypeTrip')}
                  </Text>
                  <VoiceButton
                    variant="compact"
                    testIDPrefix="plan-quick-voice"
                    language={language}
                    disabled={isOffline || micDenied || voicePlatformUnavailable}
                    onRecordingStateChange={setIsRecording}
                    onTranscript={handleRecognizedVoiceText}
                    onRecorded={(formData) => void handleVoiceUploadAndPlan(formData)}
                    onPermissionDenied={() => {
                      setMicDenied(true);
                      setVoiceNotice(
                        Platform.OS === 'web'
                          ? t('plan.voiceMicDeniedWebBody')
                          : t('plan.voiceMicDeniedBody')
                      );
                    }}
                    onUnavailable={(msg) => {
                      setAudioUnavailable(true);
                      setVoiceNotice(msg || t('plan.voiceUnavailablePleaseType'));
                    }}
                    onError={(msg) => setVoiceNotice(msg)}
                  />
                </View>
                {voicePlatformUnavailable ? (
                  <Text
                    testID="plan-quick-voice-unavailable"
                    style={[theme.typography.caption, { color: theme.colors.textSecondary }]}
                  >
                    {t('plan.voiceUnavailablePleaseType')}
                  </Text>
                ) : voiceNotice ? (
                  <Text
                    testID="plan-quick-voice-notice"
                    style={[theme.typography.caption, { color: theme.colors.danger }]}
                  >
                    {voiceNotice}
                  </Text>
                ) : null}
                {clarifyQuestion ? <ClarifyBubble question={clarifyQuestion} /> : null}
                <TextInput
                  ref={quickTypeInputRef}
                  testID="plan-quick-type-input"
                  value={quickTypeText}
                  onChangeText={setQuickTypeText}
                  multiline
                  placeholder={t('plan.typeTripPlaceholder')}
                  placeholderTextColor={theme.colors.textSecondary}
                  style={[
                    styles.quickTypeBox,
                    theme.typography.body,
                    {
                      color: theme.colors.text,
                      backgroundColor: theme.colors.background,
                      borderColor: theme.colors.border,
                      borderRadius: theme.radii.card,
                      padding: theme.spacing.md,
                    },
                  ]}
                />
                <SecondaryButton
                  testID="plan-quick-type-send"
                  label={t('plan.sendButton')}
                  variant="primary"
                  disabled={isOffline}
                  onPress={() => void handleSendChat(quickTypeText)}
                />
              </Card>

              {/* Recent trips list */}
              <View testID="plan-recent-trips-section" style={{ gap: theme.spacing.sm }}>
                <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
                  {t('plan.recentTripsTitle')}
                </Text>

                {recentTrips.length > 0 ? (
                  recentTrips.map((booking) => (
                    <Card
                      key={booking.booking_id}
                      padding="md"
                      onPress={() => router.push(`/ticket/${booking.booking_id}`)}
                      style={styles.recentTripCard}
                    >
                      <View style={styles.labelRow}>
                        <Text
                          numberOfLines={1}
                          style={[theme.typography.label, { color: theme.colors.text, flex: 1 }]}
                        >
                          {booking.route_summary}
                        </Text>
                        <Badge
                          label={formatInr(booking.total_cost_inr, false, language)}
                          variant="primary"
                        />
                      </View>
                      <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
                        {formatIstTime(booking.depart_time, language)}
                      </Text>
                    </Card>
                  ))
                ) : recentPlaces.length > 0 ? (
                  <View style={styles.chipWrapRow}>
                    {recentPlaces.map((place) => (
                      <Chip
                        key={`${place.name}-${place.lat}`}
                        label={place.name}
                        onPress={() => setDestination(place)}
                      />
                    ))}
                  </View>
                ) : (
                  <Card variant="elevated" padding="md">
                    <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
                      {t('plan.recentTripsEmpty')}
                    </Text>
                  </Card>
                )}
              </View>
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

      <LocationPermissionModal
        visible={showLocationExplain}
        onAllowLocation={() => {
          setShowLocationExplain(false);
          void detectCurrentGps(true).then((gps) => {
            if (!gps.coords) {
              setFormValidation(t('places.locationDenied'));
              return;
            }
            setUserLocation(gps.coords);
            setHasLiveGps(true);
          });
        }}
        onEnterManually={() => {
          setShowLocationExplain(false);
          router.push('/places?target=origin');
        }}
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
    paddingBottom: 24,
  },
  greetingBlock: {
    gap: 8,
  },
  locationChipRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
  },
  banner: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
  },
  tabBar: {
    flexDirection: 'row',
  },
  tabItem: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
  searchCard: {
    gap: 10,
  },
  swapDividerRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  dividerLine: {
    flex: 1,
    height: 1,
  },
  swapCircleBtn: {
    width: 48,
    height: 48,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
  compactPickerBtn: {
    paddingHorizontal: 12,
    flexShrink: 0,
  },
  chipWrapRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 8,
  },
  moreOptionsBtn: {
    minHeight: 48,
    justifyContent: 'center',
    alignSelf: 'flex-start',
  },
  chatBox: {
    borderWidth: 1,
    minHeight: 88,
    textAlignVertical: 'top',
  },
  quickTypeBox: {
    borderWidth: 1,
    minHeight: 68,
    textAlignVertical: 'top',
  },
  recentTripCard: {
    gap: 4,
  },
  exampleChip: {
    minHeight: 48,
    justifyContent: 'center',
  },
  fieldGroup: {
    gap: 6,
  },
  labelRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: 8,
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
    minWidth: 0,
  },
  input: {
    borderWidth: 1,
    minHeight: 48,
  },
  prefixInputRow: {
    flexDirection: 'row',
    alignItems: 'center',
    borderWidth: 1,
    minHeight: 48,
    paddingHorizontal: 12,
    gap: 8,
  },
  prefixTextInput: {
    flex: 1,
    minHeight: 48,
    paddingVertical: 10,
  },
  controlsRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    flexWrap: 'wrap',
    gap: 12,
  },
  nightRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
});
