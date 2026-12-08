import { Platform, Vibration } from 'react-native';

/**
 * Triggers a light, best-effort tactile feedback on button/chip press.
 * Falls back safely when expo-haptics or Vibration is unavailable (e.g. web/tests).
 */
export function triggerTapFeedback(): void {
  if (Platform.OS === 'web' || process.env.JEST_WORKER_ID !== undefined) return;
  try {
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const haptics = require('expo-haptics') as {
      impactAsync?: (style?: unknown) => Promise<void>;
      ImpactFeedbackStyle?: { Light?: unknown };
    };
    if (haptics?.impactAsync) {
      void haptics.impactAsync(haptics.ImpactFeedbackStyle?.Light).catch(() => {});
      return;
    }
  } catch {
    // expo-haptics not bundled; use subtle Vibration fallback on native
  }
  try {
    Vibration.vibrate(8);
  } catch {
    // Ignore when permission or native module is unavailable
  }
}
