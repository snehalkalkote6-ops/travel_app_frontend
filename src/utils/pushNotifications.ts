import Constants from 'expo-constants';
import type * as NotificationsTypes from 'expo-notifications';
import { Platform } from 'react-native';
import type { AlertItem } from '@/types';
import { storage } from '@/utils/storage';

export const ANDROID_CHANNEL_ALERTS = 'trip-alerts';
export const ANDROID_CHANNEL_FEEDBACK = 'feedback-reminders';
const PUSH_TOKEN_CACHE_KEY = 'push.fcm_token';

export interface PushRegistrationResult {
  status: 'granted' | 'denied' | 'web_unsupported' | 'expo_go_unsupported';
  fcmDeviceToken: string | null;
  expoPushToken: string | null;
}

let handlerConfigured = false;

function isRunningInExpoGoClient(): boolean {
  try {
    return Constants?.executionEnvironment === 'storeClient';
  } catch {
    return false;
  }
}

function loadNotificationsModule(): typeof NotificationsTypes | null {
  if (Platform.OS === 'web' || isRunningInExpoGoClient()) {
    return null;
  }
  try {
    // Load lazily inside functions so Expo Go / missing native modules never crash on import.
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    return require('expo-notifications') as typeof NotificationsTypes;
  } catch {
    return null;
  }
}

/**
 * Configures foreground notification behavior once per app lifecycle.
 */
export function configureForegroundNotificationHandler(): void {
  if (handlerConfigured || Platform.OS === 'web' || isRunningInExpoGoClient()) return;
  const Notifications = loadNotificationsModule();
  if (!Notifications?.setNotificationHandler) return;
  try {
    handlerConfigured = true;
    Notifications.setNotificationHandler({
      handleNotification: async () => ({
        shouldShowAlert: true,
        shouldPlaySound: true,
        shouldSetBadge: false,
        shouldShowBanner: true,
        shouldShowList: true,
      }),
    });
  } catch {
    handlerConfigured = false;
  }
}

/**
 * Configures Android notification channels for live delay alerts and trip feedback reminders.
 */
export async function ensureNotificationChannels(): Promise<void> {
  if (Platform.OS !== 'android' || isRunningInExpoGoClient()) return;
  const Notifications = loadNotificationsModule();
  if (!Notifications?.setNotificationChannelAsync) return;
  try {
    await Promise.all([
      Notifications.setNotificationChannelAsync(ANDROID_CHANNEL_ALERTS, {
        name: 'Trip & delay alerts',
        importance: Notifications.AndroidImportance?.HIGH ?? Notifications.AndroidImportance?.DEFAULT ?? 3,
      }),
      Notifications.setNotificationChannelAsync(ANDROID_CHANNEL_FEEDBACK, {
        name: 'Ride feedback reminders',
        importance: Notifications.AndroidImportance?.DEFAULT ?? 3,
      }),
    ]);
  } catch {
    // Ignore channel errors on unsupported clients.
  }
}

/**
 * Registers the device for push notifications (Firebase Cloud Messaging on Android / APNs on iOS).
 *
 * TODO(FCM-KEYS): Before building a standalone or EAS development client with remote push:
 * 1. Download `google-services.json` from Firebase Console and place it at the project root.
 * 2. Set `android.googleServicesFile: './google-services.json'` in `app.config.ts`.
 * 3. Add `EXPO_PUBLIC_EAS_PROJECT_ID` (or `EAS_PROJECT_ID`) and `FCM_SENDER_ID` to `.env`.
 * 4. Once backend exposes `POST /v1/me/push-token`, POST `fcmDeviceToken` / `expoPushToken` there
 *    so delayed-bus FCM pushes reach the phone even when the app is closed.
 */
export async function registerForPushNotificationsAsync(): Promise<PushRegistrationResult> {
  if (Platform.OS === 'web') {
    return { status: 'web_unsupported', fcmDeviceToken: null, expoPushToken: null };
  }
  if (isRunningInExpoGoClient()) {
    return { status: 'expo_go_unsupported', fcmDeviceToken: null, expoPushToken: null };
  }

  const Notifications = loadNotificationsModule();
  if (!Notifications) {
    return { status: 'denied', fcmDeviceToken: null, expoPushToken: null };
  }

  try {
    configureForegroundNotificationHandler();
    await ensureNotificationChannels();

    const existing = await Notifications.getPermissionsAsync();
    let status = existing.status;
    if (status !== 'granted') {
      const requested = await Notifications.requestPermissionsAsync();
      status = requested.status;
    }

    if (status !== 'granted') {
      return { status: 'denied', fcmDeviceToken: null, expoPushToken: null };
    }

    let fcmDeviceToken: string | null = null;
    let expoPushToken: string | null = null;

    try {
      // Returns native FCM registration token on Android once google-services.json is configured.
      const deviceToken = await Notifications.getDevicePushTokenAsync();
      if (typeof deviceToken.data === 'string' && deviceToken.data.length > 0) {
        fcmDeviceToken = deviceToken.data;
        await storage.setItem(PUSH_TOKEN_CACHE_KEY, fcmDeviceToken);
      }
    } catch {
      // Expected in Expo Go or when google-services.json / FCM keys are not provisioned yet.
    }

    try {
      // TODO(FCM-KEYS): Pass `{ projectId: process.env.EXPO_PUBLIC_EAS_PROJECT_ID }` once EAS is linked.
      const expoToken = await Notifications.getExpoPushTokenAsync();
      if (typeof expoToken.data === 'string' && expoToken.data.length > 0) {
        expoPushToken = expoToken.data;
      }
    } catch {
      // Safe fallback when running offline or without an EAS projectId.
    }

    return {
      status: 'granted',
      fcmDeviceToken,
      expoPushToken,
    };
  } catch {
    return { status: 'denied', fcmDeviceToken: null, expoPushToken: null };
  }
}

/**
 * Displays a local notification for an incoming live delay / rebook alert when on native.
 */
export async function scheduleDelayAlertNotification(
  alert: AlertItem,
  bookingId: string
): Promise<void> {
  if (Platform.OS === 'web' || isRunningInExpoGoClient()) return;
  const Notifications = loadNotificationsModule();
  if (!Notifications?.scheduleNotificationAsync) return;

  try {
    configureForegroundNotificationHandler();
    await Notifications.scheduleNotificationAsync({
      content: {
        title: alert.type.toUpperCase(),
        body: alert.message,
        data: {
          bookingId,
          alertId: alert.alert_id,
          suggestedAction: alert.suggested_action,
          route: `/trip/${bookingId}`,
        },
      },
      trigger: null,
    });
  } catch {
    // Ignore notification errors when module is unavailable.
  }
}

/**
 * Schedules a local feedback reminder after a demo booking's validity window ends.
 */
export async function scheduleFeedbackReminderNotification(params: {
  bookingId: string;
  routeSummary: string;
  validToIso?: string;
}): Promise<void> {
  if (Platform.OS === 'web' || isRunningInExpoGoClient()) return;
  const Notifications = loadNotificationsModule();
  if (!Notifications?.scheduleNotificationAsync) return;

  try {
    configureForegroundNotificationHandler();

    const validToMs = params.validToIso ? Date.parse(params.validToIso) : NaN;
    const nowMs = Date.now();
    const secondsUntilReminder =
      !Number.isNaN(validToMs) && validToMs > nowMs
        ? Math.max(60, Math.round((validToMs - nowMs) / 1000) + 300)
        : 1800;

    await Notifications.scheduleNotificationAsync({
      content: {
        title: 'How full was the bus?',
        body: params.routeSummary || params.bookingId,
        data: {
          bookingId: params.bookingId,
          route: `/feedback/${params.bookingId}`,
        },
      },
      trigger: {
        type: Notifications.SchedulableTriggerInputTypes?.TIME_INTERVAL ?? 'timeInterval',
        seconds: secondsUntilReminder,
        channelId: Platform.OS === 'android' ? ANDROID_CHANNEL_FEEDBACK : undefined,
      } as NotificationsTypes.NotificationTriggerInput,
    });
  } catch {
    // Ignore notification errors when module is unavailable.
  }
}
