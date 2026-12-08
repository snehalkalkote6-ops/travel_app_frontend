import Constants from 'expo-constants';

export interface AppEnv {
  API_BASE_URL: string;
  MAP_STYLE_URL: string;
  SENTRY_DSN: string;
  USE_MOCK: boolean;
  SHOW_DEMO_HELPERS: boolean;
}

const extra = (Constants.expoConfig?.extra ?? {}) as Partial<Record<keyof AppEnv, unknown>>;

function readBoolean(value: unknown, fallback: boolean): boolean {
  if (typeof value === 'boolean') return value;
  if (typeof value === 'string') return value.toLowerCase() !== 'false';
  return fallback;
}

export const env: AppEnv = {
  API_BASE_URL: String(extra.API_BASE_URL ?? process.env.API_BASE_URL ?? 'https://api.example.invalid'),
  MAP_STYLE_URL: String(extra.MAP_STYLE_URL ?? process.env.MAP_STYLE_URL ?? ''),
  SENTRY_DSN: String(extra.SENTRY_DSN ?? process.env.SENTRY_DSN ?? ''),
  USE_MOCK: readBoolean(extra.USE_MOCK ?? process.env.USE_MOCK, true),
  SHOW_DEMO_HELPERS: readBoolean(extra.SHOW_DEMO_HELPERS ?? process.env.SHOW_DEMO_HELPERS, true),
};
