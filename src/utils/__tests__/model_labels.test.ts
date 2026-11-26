import { classifyModelVersion, formatModelVersionLabel } from '@/utils/model_labels';

describe('model_labels utility', () => {
  it('maps rules, buffer, passthrough and osm-weights to Rule-based estimate', () => {
    expect(formatModelVersionLabel('rules-v1')).toBe('Rule-based estimate');
    expect(formatModelVersionLabel('buffer-v1')).toBe('Rule-based estimate');
    expect(formatModelVersionLabel('passthrough-v1')).toBe('Rule-based estimate');
    expect(formatModelVersionLabel('osm-weights-v1')).toBe('Rule-based estimate');
  });

  it('maps lgbm to Learned model', () => {
    expect(formatModelVersionLabel('lgbm-v1')).toBe('Learned model');
    expect(classifyModelVersion('crowd-lgbm-v2')).toBe('learned');
  });

  it('returns raw version string for unrecognised identifiers', () => {
    expect(formatModelVersionLabel('custom-v0')).toBe('custom-v0');
    expect(classifyModelVersion('custom-v0')).toBe('unknown');
  });
});

