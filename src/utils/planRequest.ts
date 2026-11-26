import type { Language, LatLon, PlaceRef, PlanRequest, Weights } from '@/types';
import type { NightModePref } from '@/store/prefs';
import { generateRequestId } from './format';
import { hhmmToIstIso, nowIstIso } from './time';
import { normaliseWeights } from './weights';

export interface BuildTextPlanInput {
  requestId?: string;
  text: string;
  languageHint: Language;
  userLocation: LatLon;
  now?: string;
  weights?: Weights;
  includeSliderWeights?: boolean;
  nightMode: NightModePref;
}

export interface BuildVoicePlanInput {
  requestId?: string;
  audioUrl: string;
  languageHint: Language;
  userLocation: LatLon;
  now?: string;
  weights?: Weights;
  includeSliderWeights?: boolean;
  nightMode: NightModePref;
}

export interface BuildFormPlanInput {
  requestId?: string;
  origin: PlaceRef;
  destination: PlaceRef;
  departAfter?: string | null;
  arriveByHhmm?: string;
  maxCostInr?: number;
  maxWalkM?: number;
  languageHint: Language;
  userLocation: LatLon;
  now?: string;
  weights: Weights;
  nightMode: NightModePref;
  referenceDate?: Date;
}

/**
 * Builds a POST /v1/plan request strictly matching Section 7 of FRONTEND_GUIDE.md.
 * Weights are normalised so the six keys (time, cost, safety, crowd, walk, on_time) sum to 1.
 */
export function buildFormPlanRequest(input: BuildFormPlanInput): PlanRequest {
  const requestId = input.requestId ?? generateRequestId();
  const now = input.now ?? nowIstIso();
  const normalisedWeights = normaliseWeights(input.weights);

  const arriveByIso = input.arriveByHhmm
    ? hhmmToIstIso(input.arriveByHhmm, input.referenceDate)
    : undefined;

  const departAfterIso = input.departAfter
    ? input.departAfter.includes('T')
      ? input.departAfter
      : hhmmToIstIso(input.departAfter, input.referenceDate) ?? null
    : null;

  const constraints: NonNullable<NonNullable<PlanRequest['form']>['constraints']> = {};
  if (typeof input.maxCostInr === 'number' && Number.isFinite(input.maxCostInr) && input.maxCostInr > 0) {
    constraints.max_cost_inr = Math.round(input.maxCostInr);
  }
  if (arriveByIso) {
    constraints.arrive_by = arriveByIso;
  }
  if (typeof input.maxWalkM === 'number' && Number.isFinite(input.maxWalkM) && input.maxWalkM >= 0) {
    constraints.max_walk_m = Math.round(input.maxWalkM);
  }

  return {
    request_id: requestId,
    input_type: 'form',
    language_hint: input.languageHint,
    user_location: {
      lat: input.userLocation.lat,
      lon: input.userLocation.lon,
    },
    now,
    ui_overrides: {
      weights: normalisedWeights,
      night_mode: input.nightMode,
    },
    form: {
      origin: input.origin,
      destination: input.destination,
      depart_after: departAfterIso,
      ...(Object.keys(constraints).length > 0 ? { constraints } : {}),
    },
  };
}

/**
 * Builds a POST /v1/plan text/chat request (Section 7):
 * sends NO weights unless the user explicitly used sliders.
 */
export function buildTextPlanRequest(input: BuildTextPlanInput): PlanRequest {
  const uiOverrides: NonNullable<PlanRequest['ui_overrides']> = {
    night_mode: input.nightMode,
  };
  if (input.includeSliderWeights && input.weights) {
    uiOverrides.weights = normaliseWeights(input.weights);
  }

  return {
    request_id: input.requestId ?? generateRequestId(),
    input_type: 'text',
    text: input.text.trim(),
    language_hint: input.languageHint,
    user_location: {
      lat: input.userLocation.lat,
      lon: input.userLocation.lon,
    },
    now: input.now ?? nowIstIso(),
    ui_overrides: uiOverrides,
  };
}

/**
 * Builds a POST /v1/plan voice request (Section 7 & 9):
 * sends audio_url, language_hint, and NO weights unless sliders were used.
 */
export function buildVoicePlanRequest(input: BuildVoicePlanInput): PlanRequest {
  const uiOverrides: NonNullable<PlanRequest['ui_overrides']> = {
    night_mode: input.nightMode,
  };
  if (input.includeSliderWeights && input.weights) {
    uiOverrides.weights = normaliseWeights(input.weights);
  }

  return {
    request_id: input.requestId ?? generateRequestId(),
    input_type: 'voice',
    audio_url: input.audioUrl,
    language_hint: input.languageHint,
    user_location: {
      lat: input.userLocation.lat,
      lon: input.userLocation.lon,
    },
    now: input.now ?? nowIstIso(),
    ui_overrides: uiOverrides,
  };
}

