export type ModelLabelKind = 'rule_based' | 'learned' | 'unknown';

const RULE_BASED_TOKENS = ['rules', 'buffer', 'passthrough', 'osm-weights'];

/**
 * Turns a backend model_versions entry into a plain label key per Section 6:
 * - Version containing rules, buffer, passthrough or osm-weights -> Rule-based estimate
 * - Version containing lgbm -> Learned model
 */
export function classifyModelVersion(version: string): ModelLabelKind {
  const lower = version.toLowerCase();
  if (RULE_BASED_TOKENS.some((token) => lower.includes(token))) {
    return 'rule_based';
  }
  if (lower.includes('lgbm')) {
    return 'learned';
  }
  return 'unknown';
}

export function formatModelVersionLabel(version: string): string {
  const kind = classifyModelVersion(version);
  if (kind === 'rule_based') return 'Rule-based estimate';
  if (kind === 'learned') return 'Learned model';
  return version;
}

