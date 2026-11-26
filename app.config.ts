import type { ConfigContext, ExpoConfig } from 'expo/config';

export default ({ config }: ConfigContext): ExpoConfig => ({
  ...config,
  name: config.name ?? 'Travel Decision Agent',
  slug: config.slug ?? 'travel-app',
  extra: {
    ...config.extra,
    API_BASE_URL: process.env.API_BASE_URL ?? 'https://api.example.invalid',
    MAP_STYLE_URL: process.env.MAP_STYLE_URL ?? 'https://demotiles.maplibre.org/style.json',
    SENTRY_DSN: process.env.SENTRY_DSN ?? '',
    USE_MOCK: (process.env.USE_MOCK ?? 'true').toLowerCase() !== 'false',
  },
});

