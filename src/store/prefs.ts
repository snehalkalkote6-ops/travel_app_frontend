import { create } from 'zustand';
import { changeAppLanguage } from '@/i18n';
import type { ConfigResponse, Language, Preferences, Weights } from '@/types';
import { storage } from '@/utils/storage';
import { DEFAULT_WEIGHTS, adjustWeight, normaliseWeights, type WeightKey } from '@/utils/weights';

const PREFS_KEY = 'user.preferences';

export type NightModePref = 'auto' | 'on' | 'off';

export interface PrefsState {
  language: Language;
  weights: Weights;
  maxWalkM: number;
  nightMode: NightModePref;
  hasSavedPrefs: boolean;
  isHydrated: boolean;
  config: ConfigResponse | null;
  hydrate: () => Promise<void>;
  setLanguage: (language: Language) => Promise<void>;
  setWeights: (weights: Weights) => void;
  updateSliderWeight: (key: WeightKey, value: number) => void;
  setMaxWalkM: (maxWalkM: number) => void;
  setNightMode: (nightMode: NightModePref) => void;
  applyConfig: (config: ConfigResponse) => void;
  applyRemotePreferences: (prefs: Preferences) => Promise<void>;
  toPreferencesPayload: () => Preferences;
}

export const usePrefsStore = create<PrefsState>((set, get) => ({
  language: 'en',
  weights: { ...DEFAULT_WEIGHTS },
  maxWalkM: 800,
  nightMode: 'auto',
  hasSavedPrefs: false,
  isHydrated: false,
  config: null,

  hydrate: async () => {
    const saved = await storage.getJson<Partial<Preferences>>(PREFS_KEY);
    if (!saved) {
      set({ isHydrated: true });
      return;
    }
    const language = saved.language ?? 'en';
    await changeAppLanguage(language);
    set({
      language,
      weights: saved.weights ? normaliseWeights(saved.weights) : { ...DEFAULT_WEIGHTS },
      maxWalkM: saved.max_walk_m ?? 800,
      nightMode: saved.night_mode ?? 'auto',
      hasSavedPrefs: true,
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
      hasSavedPrefs: true,
    });
    await storage.setJson(PREFS_KEY, normalised);
  },

  toPreferencesPayload: () => {
    const state = get();
    return {
      weights: normaliseWeights(state.weights),
      max_walk_m: state.maxWalkM,
      language: state.language,
      night_mode: state.nightMode,
    };
  },
}));
