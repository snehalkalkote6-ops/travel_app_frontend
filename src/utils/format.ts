import type { TFunction } from 'i18next';
import type { Language } from '@/types';

const LOCALE_MAP: Record<Language, string> = {
  en: 'en-IN',
  hi: 'hi-IN',
  mr: 'mr-IN',
};

export function formatInr(amount: number, isEstimate = false, lang: Language = 'en'): string {
  const rounded = Math.round(amount);
  let formatted: string;
  try {
    formatted = new Intl.NumberFormat(LOCALE_MAP[lang], {
      maximumFractionDigits: 0,
    }).format(rounded);
  } catch {
    formatted = String(rounded);
  }
  return `${isEstimate ? '~' : ''}Rs ${formatted}`;
}

export function formatDistance(metres: number): string {
  const m = Math.max(0, Math.round(metres));
  if (m >= 1000) {
    const km = Math.round((m / 1000) * 10) / 10;
    return `${km} km`;
  }
  return `${m} m`;
}

export function formatProbabilityPct(prob: number): string {
  const clamped = Math.max(0, Math.min(1, prob));
  return `${Math.round(clamped * 100)}%`;
}

const KNOWN_REASON_KEYS = new Set([
  'cheapest',
  'fastest',
  'low_walk',
  'safest',
  'least_crowded',
  'step_free',
]);

/**
 * Maps a recommendation reason code per Section 6:
 * - known codes & NNpct_on_time -> translated string
 * - unknown codes -> empty string (table row: "Unknown reason shows nothing")
 */
export function mapReasonCode(code: string, t: TFunction): string {
  if (KNOWN_REASON_KEYS.has(code)) {
    return t(`reasons.${code}`);
  }
  const pctMatch = /^(\d+)pct_on_time$/.exec(code);
  if (pctMatch) {
    return t('reasons.pct_on_time', { pct: Number(pctMatch[1]) });
  }
  return '';
}

const KNOWN_REMOVED_KEYS = new Set([
  'over_budget',
  'too_late',
  'over_walk_limit',
  'low_on_time_prob',
]);

/**
 * Maps a removed journey reason code per Section 6:
 * unknown codes fall back to "Not suitable" (translated).
 */
export function mapRemovedReasonCode(code: string, t: TFunction): string {
  if (KNOWN_REMOVED_KEYS.has(code)) {
    return t(`removed.${code}`);
  }
  return t('removed.unknown');
}

const REQUEST_ID_CHARS = 'abcdefghijklmnopqrstuvwxyz0123456789';

export function generateRequestId(): string {
  let suffix = '';
  for (let i = 0; i < 8; i += 1) {
    suffix += REQUEST_ID_CHARS[Math.floor(Math.random() * REQUEST_ID_CHARS.length)];
  }
  return `r_${suffix}`;
}

