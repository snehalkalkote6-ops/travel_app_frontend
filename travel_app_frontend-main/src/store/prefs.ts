import { create } from 'zustand';
import { changeAppLanguage } from '@/i18n';
import type { ConfigResponse, Language, Preferences, Weights } from '@/types';
import { storage } from '@/utils/storage';
import { DEFAULT_WEIGHTS, adjustWeight, normaliseWeights, type WeightKey } from '@/utils/weights';

export const PREFS_KEY = 'user.preferences';
export const LOCAL_SETTINGS_KEY = 'user.settings.local';
export const SETUP_SEEN_KEY = 'user.setup_seen';

export type NightModePref = 'auto' | 'on' | 'off';
export type DistanceUnitPref = 'auto_km_m' | 'metres_only';
export type TransportPref = 'any' | 'bus' | 'metro_train' | 'auto';

interface LocalSettings {
  voiceReplies?: boolean;
  units?: DistanceUnitPref;
  notificationsEnabled?: boolean;
  preferredTransport?: TransportPref;
  defaultBudgetInr?: number | null;
}

export interface PrefsState {
  language: Language;
  weights: Weights;
  maxWalkM: number;
  nightMode: NightModePref;
  voiceReplies: boolean;
  units: DistanceUnitPref;
  notificationsEnabled: boolean;
  preferredTransport: TransportPref;
  defaultBudgetInr: number | null;
  hasSeenPreferencesSetup: boolean;
  hasSavedPrefs: boolean;
  isHydrated: boolean;
  config: ConfigResponse | null;
  hydrate: () => Promise<void>;
  setLanguage: (language: Language) => Promise<void>;
  setWeights: (weights: Weights) => void;
  updateSliderWeight: (key: WeightKey, value: number) => void;
  setMaxWalkM: (maxWalkM: number) => void;
  setNightMode: (nightMode: NightModePref) => void;
  setPreferredTransport: (transport: TransportPref) => Promise<void>;
  setDefaultBudgetInr: (budget: number | null) => Promise<void>;
  setQuickTravelDefaults: (defaults: {
    weights: Weights;
    preferredTransport: TransportPref;
    defaultBudgetInr: number | null;
  }) => Promise<void>;
  setPreferencesSetupSeen: (seen: boolean) => Promise<void>;
  setVoiceReplies: (enabled: boolean) => Promise<void>;
  setUnits: (units: DistanceUnitPref) => Promise<void>;
  setNotificationsEnabled: (enabled: boolean) => Promise<void>;
  applyConfig: (config: ConfigResponse) => void;
  applyRemotePreferences: (prefs: Preferences) => Promise<void>;
  resetPrefs: () => Promise<void>;
  toPreferencesPayload: () => Preferences;
}

function serializeLocalSettings(state: PrefsState): LocalSettings {
  return {
    voiceReplies: state.voiceReplies,
    units: state.units,
    notificationsEnabled: state.notificationsEnabled,
    preferredTransport: state.preferredTransport,
    defaultBudgetInr: state.defaultBudgetInr,
  };
}

export const usePrefsStore = create<PrefsState>((set, get) => ({
  language: 'en',
  weights: { ...DEFAULT_WEIGHTS },
  maxWalkM: 800,
  nightMode: 'auto',
  voiceReplies: true,
  units: 'auto_km_m',
  notificationsEnabled: true,
  preferredTransport: 'any',
  defaultBudgetInr: null,
  hasSeenPreferencesSetup: false,
  hasSavedPrefs: false,
  isHydrated: false,
  config: null,

  hydrate: async () => {
    const [saved, localSettings, setupSeenFlag] = await Promise.all([
      storage.getJson<Partial<Preferences>>(PREFS_KEY),
      storage.getJson<LocalSettings>(LOCAL_SETTINGS_KEY),
      storage.getItem(SETUP_SEEN_KEY),
    ]);
    const language = saved?.language ?? 'en';
    if (saved) {
      await changeAppLanguage(language);
    }
    set({
      ...(saved
        ? {
            language,
            weights: saved.weights ? normaliseWeights(saved.weights) : { ...DEFAULT_WEIGHTS },
            maxWalkM: saved.max_walk_m ?? 800,
            nightMode: saved.night_mode ?? 'auto',
            hasSavedPrefs: true,
          }
        : {}),
      voiceReplies: localSettings?.voiceReplies ?? true,
      units: localSettings?.units ?? 'auto_km_m',
      notificationsEnabled: localSettings?.notificationsEnabled ?? true,
      preferredTransport: localSettings?.preferredTransport ?? 'any',
      defaultBudgetInr:
        typeof localSettings?.defaultBudgetInr === 'number' ? localSettings.defaultBudgetInr : null,
      hasSeenPreferencesSetup: setupSeenFlag === 'true',
      isHydrated: true,
    });
  },

  setLanguage: async (language) => {
    await changeAppLanguage(language);
    set({ language });
    await storage.setJson(PREFS_KEY, get().toPreferencesPayload());
  },

  setWeights: (weights) => {
    set({ weights: normaliseWeights(weights) });
  },

  updateSliderWeight: (key, value) => {
    set((state) => ({ weights: adjustWeight(state.weights, key, value) }));
  },

  setMaxWalkM: (maxWalkM) => set({ maxWalkM: Math.max(0, Math.round(maxWalkM)) }),

  setNightMode: (nightMode) => set({ nightMode }),

  setPreferredTransport: async (preferredTransport) => {
    set({ preferredTransport });
    await storage.setJson(LOCAL_SETTINGS_KEY, serializeLocalSettings(get()));
  },

  setDefaultBudgetInr: async (defaultBudgetInr) => {
    set({ defaultBudgetInr });
    await storage.setJson(LOCAL_SETTINGS_KEY, serializeLocalSettings(get()));
  },

  setQuickTravelDefaults: async ({ weights, preferredTransport, defaultBudgetInr }) => {
    const normalised = normaliseWeights(weights);
    set({
      weights: normalised,
      preferredTransport,
      defaultBudgetInr,
      hasSavedPrefs: true,
      hasSeenPreferencesSetup: true,
    });
    await Promise.all([
      storage.setJson(PREFS_KEY, get().toPreferencesPayload()),
      storage.setJson(LOCAL_SETTINGS_KEY, serializeLocalSettings(get())),
      storage.setItem(SETUP_SEEN_KEY, 'true'),
    ]);
  },

  setPreferencesSetupSeen: async (seen) => {
    set({ hasSeenPreferencesSetup: seen });
    await storage.setItem(SETUP_SEEN_KEY, seen ? 'true' : 'false');
  },

  setVoiceReplies: async (voiceReplies) => {
    set({ voiceReplies });
    await storage.setJson(LOCAL_SETTINGS_KEY, serializeLocalSettings(get()));
  },

  setUnits: async (units) => {
    set({ units });
    await storage.setJson(LOCAL_SETTINGS_KEY, serializeLocalSettings(get()));
  },

  setNotificationsEnabled: async (notificationsEnabled) => {
    set({ notificationsEnabled });
    await storage.setJson(LOCAL_SETTINGS_KEY, serializeLocalSettings(get()));
  },

  applyConfig: (config) => {
    set((state) => ({
      config,
      weights: state.hasSavedPrefs ? state.weights : normaliseWeights(config.default_weights),
    }));
  },

  applyRemotePreferences: async (prefs) => {
    await changeAppLanguage(prefs.language);
    const normalised: Preferences = {
      ...prefs,
      weights: normaliseWeights(prefs.weights),
    };
    set({
      language: normalised.language,
      weights: normalised.weights,
      maxWalkM: normalised.max_walk_m,
      nightMode: normalised.night_mode,
      ...(typeof normalised.voice_replies === 'boolean'
        ? { voiceReplies: normalised.voice_replies }
        : {}),
      hasSavedPrefs: true,
      hasSeenPreferencesSetup: true,
    });
    await Promise.all([
      storage.setJson(PREFS_KEY, normalised),
      storage.setItem(SETUP_SEEN_KEY, 'true'),
    ]);
    if (typeof normalised.voice_replies === 'boolean') {
      await storage.setJson(LOCAL_SETTINGS_KEY, serializeLocalSettings(get()));
    }
  },

  resetPrefs: async () => {
    await Promise.all([
      storage.removeItem(PREFS_KEY),
      storage.removeItem(LOCAL_SETTINGS_KEY),
      storage.removeItem(SETUP_SEEN_KEY),
      changeAppLanguage('en'),
    ]);
    set({
      language: 'en',
      weights: { ...DEFAULT_WEIGHTS },
      maxWalkM: 800,
      nightMode: 'auto',
      voiceReplies: true,
      units: 'auto_km_m',
      notificationsEnabled: true,
      preferredTransport: 'any',
      defaultBudgetInr: null,
      hasSeenPreferencesSetup: false,
      hasSavedPrefs: false,
    });
  },

  toPreferencesPayload: () => {
    const state = get();
    return {
      weights: normaliseWeights(state.weights),
      max_walk_m: state.maxWalkM,
      language: state.language,
      night_mode: state.nightMode,
      voice_replies: state.voiceReplies,
    };
  },
}));
