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

export function formatDistance(
  metres: number,
  options?: { units?: 'auto_km_m' | 'metres_only'; lang?: Language }
): string {
  const m = Math.max(0, Math.round(metres));
  const lang = options?.lang ?? 'en';
  const units = options?.units ?? 'auto_km_m';
  const fmt = (val: number, maxFrac = 0) => {
    try {
      return new Intl.NumberFormat(LOCALE_MAP[lang], {
        maximumFractionDigits: maxFrac,
      }).format(val);
    } catch {
      return String(val);
    }
  };
  if (units !== 'metres_only' && m >= 1000) {
    const km = Math.round((m / 1000) * 10) / 10;
    return `${fmt(km, 1)} km`;
  }
  return `${fmt(m)} m`;
}

export function formatProbabilityPct(prob: number, lang: Language = 'en'): string {
  const clamped = Math.max(0, Math.min(1, prob));
  const pct = Math.round(clamped * 100);
  try {
    const formatted = new Intl.NumberFormat(LOCALE_MAP[lang], {
      maximumFractionDigits: 0,
    }).format(pct);
    return `${formatted}%`;
  } catch {
    return `${pct}%`;
  }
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

