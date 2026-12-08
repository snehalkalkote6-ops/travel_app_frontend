import type { Language } from '@/types';

const IST_OFFSET_MINUTES = 330; // +05:30

function pad2(n: number): string {
  return String(Math.floor(Math.abs(n))).padStart(2, '0');
}

function getIstComponents(date: Date) {
  const utcMs = date.getTime() + date.getTimezoneOffset() * 60_000;
  const ist = new Date(utcMs + IST_OFFSET_MINUTES * 60_000);
  return {
    yyyy: ist.getFullYear(),
    mm: pad2(ist.getMonth() + 1),
    dd: pad2(ist.getDate()),
    hh: ist.getHours(),
    hhStr: pad2(ist.getHours()),
    minStr: pad2(ist.getMinutes()),
    ssStr: pad2(ist.getSeconds()),
  };
}

/**
 * Formats a Date as ISO 8601 with +05:30 (IST) timezone offset.
 */
export function toIstIsoString(date: Date): string {
  const { yyyy, mm, dd, hhStr, minStr, ssStr } = getIstComponents(date);
  return `${yyyy}-${mm}-${dd}T${hhStr}:${minStr}:${ssStr}+05:30`;
}

export function nowIstIso(): string {
  return toIstIsoString(new Date());
}

/**
 * Converts a user-entered HH:MM string (24h) into today's IST ISO 8601 string (+05:30).
 * Returns undefined if input is empty or invalid.
 */
export function hhmmToIstIso(hhmm: string, referenceDate: Date = new Date()): string | undefined {
  const match = /^([01]?\d|2[0-3]):([0-5]\d)$/.exec(hhmm.trim());
  if (!match) return undefined;
  const { yyyy, mm, dd } = getIstComponents(referenceDate);
  const hh = pad2(Number(match[1]));
  const min = match[2];
  return `${yyyy}-${mm}-${dd}T${hh}:${min}:00+05:30`;
}

/**
 * Simple sunset check in IST (18:00 to 05:59) for auto showing the night mode toggle.
 */
export function isAfterSunsetIst(date: Date = new Date()): boolean {
  const { hh } = getIstComponents(date);
  return hh >= 18 || hh < 6;
}

const LOCALE_MAP: Record<Language, string> = {
  en: 'en-IN',
  hi: 'hi-IN',
  mr: 'mr-IN',
};

/**
 * Formats an ISO timestamp in IST using the user's selected language.
 */
export function formatIstTime(isoString: string, lang: Language = 'en'): string {
  const parsed = new Date(isoString);
  if (Number.isNaN(parsed.getTime())) return isoString;
  try {
    return new Intl.DateTimeFormat(LOCALE_MAP[lang], {
      timeZone: 'Asia/Kolkata',
      hour: 'numeric',
      minute: '2-digit',
      hour12: true,
    }).format(parsed);
  } catch {
    return isoString;
  }
}

export function formatDurationMin(minutes: number, lang: Language = 'en'): string {
  const rounded = Math.max(0, Math.round(minutes));
  try {
    const formatted = new Intl.NumberFormat(LOCALE_MAP[lang], {
      maximumFractionDigits: 0,
    }).format(rounded);
    return `${formatted} min`;
  } catch {
    return `${rounded} min`;
  }
}
