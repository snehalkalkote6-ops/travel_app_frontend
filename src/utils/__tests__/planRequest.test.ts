import Ajv from 'ajv';
import planSchema from '../../../contracts/agents/plan.json';
import { isInsideSupportedCities } from '@/utils/cities';
import { buildFormPlanRequest } from '@/utils/planRequest';
import { WEIGHT_KEYS } from '@/utils/weights';

const ajv = new Ajv({ allErrors: true, strict: false });

describe('buildFormPlanRequest & city geofence', () => {
  it('builds a contract-valid PlanRequest with r_xxxxxxxx id, +05:30 timestamps, and normalised weights', () => {
    const req = buildFormPlanRequest({
      origin: { name: 'My location', lat: 18.5204, lon: 73.8567 },
      destination: {
        place_id: 'PUN:place_coep',
        name: 'COEP Technological University',
        lat: 18.5293,
        lon: 73.8565,
      },
      arriveByHhmm: '09:00',
      maxCostInr: 100,
      maxWalkM: 500,
      languageHint: 'mr',
      userLocation: { lat: 18.5204, lon: 73.8567 },
      weights: { time: 3, cost: 3, safety: 1, crowd: 1, walk: 1, on_time: 1 },
      nightMode: 'auto',
      referenceDate: new Date('2026-11-26T02:30:00.000Z'),
    });

    expect(req.request_id).toMatch(/^r_[a-z0-9]{8}$/);
    expect(req.input_type).toBe('form');
    expect(req.language_hint).toBe('mr');
    expect(req.now).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+05:30$/);
    expect(req.form?.constraints?.arrive_by).toBe('2026-11-26T09:00:00+05:30');
    expect(req.form?.constraints?.max_cost_inr).toBe(100);
    expect(req.form?.constraints?.max_walk_m).toBe(500);

    const weights = req.ui_overrides?.weights;
    expect(weights).toBeDefined();
    expect(Object.keys(weights ?? {}).sort()).toEqual([...WEIGHT_KEYS].sort());
    const sum = WEIGHT_KEYS.reduce((acc, k) => acc + (weights?.[k] ?? 0), 0);
    expect(sum).toBeCloseTo(1, 4);

    const validate = ajv.compile({
      $schema: planSchema.$schema,
      definitions: planSchema.definitions,
      $ref: '#/definitions/PlanRequest',
    });
    expect(validate(req)).toBe(true);
  });

  it('reuses the provided request_id on retry', () => {
    const req = buildFormPlanRequest({
      requestId: 'r_retry123',
      origin: { name: 'Swargate', lat: 18.5018, lon: 73.8636 },
      destination: { name: 'COEP', lat: 18.5293, lon: 73.8565 },
      languageHint: 'en',
      userLocation: { lat: 18.5018, lon: 73.8636 },
      weights: { time: 0.25, cost: 0.2, safety: 0.15, crowd: 0.15, walk: 0.1, on_time: 0.15 },
      nightMode: 'off',
    });
    expect(req.request_id).toBe('r_retry123');
  });

  it('detects Pune, Mumbai, Nashik and rejects outside coordinates', () => {
    expect(isInsideSupportedCities(18.5204, 73.8567)).toBe(true); // Pune
    expect(isInsideSupportedCities(19.0178, 72.8478)).toBe(true); // Mumbai
    expect(isInsideSupportedCities(20.0063, 73.7924)).toBe(true); // Nashik
    expect(isInsideSupportedCities(28.6139, 77.2090)).toBe(false); // Delhi
  });
});

