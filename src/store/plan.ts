import { create } from 'zustand';
import type { PlaceRef, PlanResponse } from '@/types';
import { generateRequestId } from '@/utils/format';
import { storage } from '@/utils/storage';

const LAST_PLAN_KEY = 'plan.last_response';
const RECENT_PLACES_KEY = 'places.recent';

export type PlanInputMode = 'chat' | 'voice' | 'form';
export type PlanLoadingStage =
  | 'idle'
  | 'understanding'
  | 'finding_routes'
  | 'scoring'
  | 'ranking';

export interface PlanConstraintsState {
  max_cost_inr?: number;
  arrive_by?: string;
  max_walk_m?: number;
  depart_after?: string;
}

export interface PlanState {
  requestId: string;
  inputMode: PlanInputMode;
  origin: PlaceRef | null;
  destination: PlaceRef | null;
  constraints: PlanConstraintsState;
  recentPlaces: PlaceRef[];
  slidersModified: boolean;
  selectedJourneyId: string | null;
  lastResponse: PlanResponse | null;
  clarifyQuestion: string | null;
  transcriptEcho: string | null;
  loadingStage: PlanLoadingStage;
  errorMessage: string | null;
  hydrate: () => Promise<void>;
  startNewRequestId: () => string;
  setInputMode: (mode: PlanInputMode) => void;
  setOrigin: (origin: PlaceRef | null) => void;
  setDestination: (destination: PlaceRef | null) => void;
  setConstraints: (constraints: PlanConstraintsState) => void;
  addRecentPlace: (place: PlaceRef) => Promise<void>;
  setSlidersModified: (modified: boolean) => void;
  setSelectedJourneyId: (journeyId: string | null) => void;
  setClarifyQuestion: (question: string | null) => void;
  setTranscriptEcho: (transcript: string | null) => void;
  setLoadingStage: (stage: PlanLoadingStage) => void;
  setErrorMessage: (message: string | null) => void;
  setLastResponse: (response: PlanResponse) => Promise<void>;
  resetPlanState: () => Promise<void>;
}

export const usePlanStore = create<PlanState>((set, get) => ({
  requestId: generateRequestId(),
  inputMode: 'form',
  origin: null,
  destination: null,
  constraints: {},
  recentPlaces: [],
  slidersModified: false,
  selectedJourneyId: null,
  lastResponse: null,
  clarifyQuestion: null,
  transcriptEcho: null,
  loadingStage: 'idle',
  errorMessage: null,

  hydrate: async () => {
    const [cached, recent] = await Promise.all([
      storage.getJson<PlanResponse>(LAST_PLAN_KEY),
      storage.getJson<PlaceRef[]>(RECENT_PLACES_KEY),
    ]);
    set({
      ...(cached ? { lastResponse: cached } : {}),
      ...(Array.isArray(recent) ? { recentPlaces: recent } : {}),
    });
  },

  startNewRequestId: () => {
    const nextId = generateRequestId();
    set({ requestId: nextId });
    return nextId;
  },

  setInputMode: (inputMode) => set({ inputMode }),
  setOrigin: (origin) => set({ origin }),
  setDestination: (destination) => set({ destination }),
  setConstraints: (constraints) => set({ constraints }),

  addRecentPlace: async (place) => {
    const prev = get().recentPlaces.filter((p) => p.name !== place.name);
    const next = [place, ...prev].slice(0, 6);
    set({ recentPlaces: next });
    await storage.setJson(RECENT_PLACES_KEY, next);
  },

  setSlidersModified: (slidersModified) => set({ slidersModified }),
  setSelectedJourneyId: (selectedJourneyId) => set({ selectedJourneyId }),
  setClarifyQuestion: (clarifyQuestion) => set({ clarifyQuestion }),
  setTranscriptEcho: (transcriptEcho) => set({ transcriptEcho }),
  setLoadingStage: (loadingStage) => set({ loadingStage }),
  setErrorMessage: (errorMessage) => set({ errorMessage }),

  setLastResponse: async (lastResponse) => {
    const firstJourneyId = lastResponse.recommendations[0]?.journey.journey_id ?? null;
    const parsed = lastResponse.parsed_constraints;
    set((state) => ({
      lastResponse,
      selectedJourneyId: firstJourneyId,
      errorMessage: null,
      clarifyQuestion:
        lastResponse.status === 'clarify' ? lastResponse.clarification_question ?? null : null,
      transcriptEcho: lastResponse.transcript ?? state.transcriptEcho,
      ...(parsed
        ? {
            constraints: {
              ...state.constraints,
              ...(parsed.max_cost_inr !== undefined ? { max_cost_inr: parsed.max_cost_inr } : {}),
              ...(parsed.arrive_by ? { arrive_by: parsed.arrive_by } : {}),
              ...(parsed.max_walk_m !== undefined ? { max_walk_m: parsed.max_walk_m } : {}),
              ...(parsed.depart_after ? { depart_after: parsed.depart_after } : {}),
            },
          }
        : {}),
    }));
    await storage.setJson(LAST_PLAN_KEY, lastResponse);
  },

  resetPlanState: async () => {
    await Promise.all([
      storage.removeItem(LAST_PLAN_KEY),
      storage.removeItem(RECENT_PLACES_KEY),
    ]);
    set({
      requestId: generateRequestId(),
      inputMode: 'form',
      origin: null,
      destination: null,
      constraints: {},
      recentPlaces: [],
      slidersModified: false,
      selectedJourneyId: null,
      lastResponse: null,
      clarifyQuestion: null,
      transcriptEcho: null,
      loadingStage: 'idle',
      errorMessage: null,
    });
  },
}));
