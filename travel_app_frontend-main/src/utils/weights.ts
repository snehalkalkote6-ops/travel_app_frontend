import type { Weights } from '@/types';

export const WEIGHT_KEYS = ['time', 'cost', 'safety', 'crowd', 'walk', 'on_time'] as const;
export type WeightKey = (typeof WEIGHT_KEYS)[number];

export const DEFAULT_WEIGHTS: Weights = {
  time: 0.25,
  cost: 0.20,
  safety: 0.15,
  crowd: 0.15,
  walk: 0.10,
  on_time: 0.15,
};

export const WEIGHT_PRESETS = {
  cheapest: { time: 0.15, cost: 0.40, safety: 0.10, crowd: 0.10, walk: 0.15, on_time: 0.10 },
  fastest: { time: 0.40, cost: 0.10, safety: 0.05, crowd: 0.10, walk: 0.10, on_time: 0.25 },
  most_comfortable: { time: 0.15, cost: 0.10, safety: 0.10, crowd: 0.35, walk: 0.20, on_time: 0.10 },
  safest: { time: 0.10, cost: 0.10, safety: 0.40, crowd: 0.15, walk: 0.10, on_time: 0.15 },
} as const satisfies Record<string, Weights>;

function clamp01(value: number): number {
  if (!Number.isFinite(value) || value < 0) return 0;
  if (value > 1) return 1;
  return value;
}

function round4(value: number): number {
  return Math.round(value * 10000) / 10000;
}

/**
 * Normalises the six slider weights so they sum to 1.
 * Display-only rule exception: only calculation permitted in the frontend.
 */
export function normaliseWeights(weights: Weights): Weights {
  const clamped = WEIGHT_KEYS.reduce(
    (acc, key) => {
      acc[key] = Math.max(0, Number.isFinite(weights[key]) ? weights[key] : 0);
      return acc;
    },
    {} as Record<WeightKey, number>
  );

  const sum = WEIGHT_KEYS.reduce((acc, key) => acc + clamped[key], 0);
  if (sum <= 0) {
    return { ...DEFAULT_WEIGHTS };
  }

  const result = {} as Weights;
  let running = 0;
  for (let i = 0; i < WEIGHT_KEYS.length; i += 1) {
    const key = WEIGHT_KEYS[i];
    if (i === WEIGHT_KEYS.length - 1) {
      result[key] = round4(Math.max(0, 1 - running));
    } else {
      const val = round4(clamped[key] / sum);
      result[key] = val;
      running += val;
    }
  }
  return result;
}

/**
 * Updates one slider weight to `nextValue` and scales the remaining five
 * proportionally so the total remains 1.
 */
export function adjustWeight(weights: Weights, changedKey: WeightKey, nextValue: number): Weights {
  const target = round4(clamp01(nextValue));
  const remaining = round4(Math.max(0, 1 - target));
  const otherKeys = WEIGHT_KEYS.filter((k) => k !== changedKey);
  const othersSum = otherKeys.reduce((acc, k) => acc + Math.max(0, weights[k]), 0);

  const next = { ...weights, [changedKey]: target } as Weights;
  let allocated = 0;

  for (let i = 0; i < otherKeys.length; i += 1) {
    const key = otherKeys[i];
    if (i === otherKeys.length - 1) {
      next[key] = round4(Math.max(0, remaining - allocated));
    } else if (othersSum > 0) {
      const scaled = round4((Math.max(0, weights[key]) / othersSum) * remaining);
      next[key] = scaled;
      allocated += scaled;
    } else {
      const even = round4(remaining / otherKeys.length);
      next[key] = even;
      allocated += even;
    }
  }

  return next;
}

