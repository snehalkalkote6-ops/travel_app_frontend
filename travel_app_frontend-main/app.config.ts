import type { ConfigContext, ExpoConfig } from 'expo/config';

export default ({ config }: ConfigContext): ExpoConfig => ({
  ...config,
  name: config.name ?? 'Travel Decision Agent',
  slug: config.slug ?? 'travel-app',
  // TODO(FCM-KEYS): Add android.googleServicesFile: './google-services.json' and
  // ios.googleServicesFile: './GoogleService-Info.plist' before building an EAS binary with FCM.
  extra: {
    ...config.extra,
    API_BASE_URL: process.env.API_BASE_URL ?? 'https://api.example.invalid',
    MAP_STYLE_URL: process.env.MAP_STYLE_URL ?? '',
    SENTRY_DSN: process.env.SENTRY_DSN ?? '',
    USE_MOCK: (process.env.USE_MOCK ?? 'true').toLowerCase() !== 'false',
    SHOW_DEMO_HELPERS: (process.env.SHOW_DEMO_HELPERS ?? 'true').toLowerCase() !== 'false',
    // TODO(FCM-KEYS): Expose FCM_SENDER_ID / EAS_PROJECT_ID here once provisioned.
  },
});

