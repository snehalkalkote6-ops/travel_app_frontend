import {
  DEFAULT_WEIGHTS,
  WEIGHT_KEYS,
  WEIGHT_PRESETS,
  adjustWeight,
  normaliseWeights,
} from '@/utils/weights';

import type { Weights } from '@/types';

function sumWeights(w: Weights): number {
  return WEIGHT_KEYS.reduce((acc, k) => acc + w[k], 0);
}

describe('weights utility', () => {
  it('normalises arbitrary positive weights to sum to 1', () => {
    const normalised = normaliseWeights({
      time: 2,
      cost: 2,
      safety: 1,
      crowd: 1,
      walk: 1,
      on_time: 1,
    });
    expect(sumWeights(normalised)).toBeCloseTo(1, 4);
    expect(normalised.time).toBeCloseTo(0.25, 4);
    expect(normalised.cost).toBeCloseTo(0.25, 4);
  });

  it('falls back to DEFAULT_WEIGHTS when all inputs are zero or negative', () => {
    const normalised = normaliseWeights({
      time: 0,
      cost: -1,
      safety: 0,
      crowd: 0,
      walk: 0,
      on_time: 0,
    });
    expect(normalised).toEqual(DEFAULT_WEIGHTS);
    expect(sumWeights(normalised)).toBeCloseTo(1, 4);
  });

  it('scales the other five weights proportionally when one slider moves', () => {
    const start = { ...WEIGHT_PRESETS.cheapest };
    const updated = adjustWeight(start, 'time', 0.5);
    expect(updated.time).toBeCloseTo(0.5, 4);
    expect(sumWeights(updated)).toBeCloseTo(1, 4);
    // cost was 0.40 out of remaining 0.85; with 0.50 remaining it should be (0.40/0.85)*0.50
    expect(updated.cost).toBeCloseTo((0.4 / 0.85) * 0.5, 3);
  });

  it('handles moving a slider to 1 and back down when others are zero', () => {
    const maxed = adjustWeight(DEFAULT_WEIGHTS, 'safety', 1);
    expect(maxed.safety).toBe(1);
    expect(sumWeights(maxed)).toBeCloseTo(1, 4);

    const lowered = adjustWeight(maxed, 'safety', 0.5);
    expect(lowered.safety).toBe(0.5);
    expect(lowered.time).toBeCloseTo(0.1, 4);
    expect(sumWeights(lowered)).toBeCloseTo(1, 4);
  });

  it('has presets that each sum to 1', () => {
    for (const preset of Object.values(WEIGHT_PRESETS)) {
      expect(sumWeights(preset)).toBeCloseTo(1, 4);
    }
  });
});

