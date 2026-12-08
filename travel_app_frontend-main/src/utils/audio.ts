import type {
  AudioPlayer,
  AudioRecorder,
  AudioStatus,
  PermissionResponse,
  RecordingOptions,
} from 'expo-audio';
import { Platform } from 'react-native';

type ExpoAudioModule = typeof import('expo-audio');

export type MicPermissionValue = 'granted' | 'denied' | 'undetermined';

export interface MicPermissionResult {
  available: boolean;
  status: MicPermissionValue;
}

export interface SafeAudioRecorder {
  stopAndGetUri: () => Promise<string | null>;
  dispose: () => Promise<void>;
}

export interface SafeAudioPlayer {
  stop: () => void;
}

/**
 * Recording preset matching docs/FRONTEND_GUIDE.md section 9:
 * 16 kHz mono WAV so the backend ASR pipeline can ingest directly.
 */
export const WAV_16KHZ_MONO_OPTIONS: RecordingOptions = {
  isMeteringEnabled: true,
  extension: '.wav',
  sampleRate: 16000,
  numberOfChannels: 1,
  bitRate: 256000,
  android: {
    extension: '.wav',
    sampleRate: 16000,
    outputFormat: 'default',
    audioEncoder: 'default',
  },
  ios: {
    extension: '.wav',
    sampleRate: 16000,
    outputFormat: 'lpcm',
    audioQuality: 96,
    linearPCMBitDepth: 16,
    linearPCMIsBigEndian: false,
    linearPCMIsFloat: false,
  },
  web: {
    mimeType: 'audio/wav',
    bitsPerSecond: 256000,
  },
};

function loadExpoAudio(): ExpoAudioModule | null {
  try {
    // Load lazily inside functions so missing native ExpoAudio never crashes route evaluation.
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const mod = require('expo-audio') as ExpoAudioModule;
    if (!mod || !mod.AudioModule) return null;
    return mod;
  } catch {
    return null;
  }
}

function buildInitialRecorderOptions(options: RecordingOptions): Record<string, unknown> {
  const common: Record<string, unknown> = {
    extension: options.extension,
    sampleRate: options.sampleRate,
    numberOfChannels: options.numberOfChannels,
    bitRate: options.bitRate,
    isMeteringEnabled: options.isMeteringEnabled ?? false,
  };
  if (Platform.OS === 'ios') {
    return { ...common, ...options.ios };
  }
  if (Platform.OS === 'android') {
    return { ...common, ...options.android };
  }
  return { ...common, ...options.web };
}

function mapPermissionStatus(response?: Partial<PermissionResponse> | null): MicPermissionValue {
  if (response?.status === 'granted') return 'granted';
  if (response?.status === 'denied') return 'denied';
  return 'undetermined';
}

/**
 * Returns whether the expo-audio native module is present and usable.
 */
export function isAudioAvailable(): boolean {
  return loadExpoAudio() !== null;
}

/**
 * Reads current microphone permission without throwing if expo-audio native module is unavailable.
 */
export async function getMicPermissionStatus(): Promise<MicPermissionResult> {
  const mod = loadExpoAudio();
  if (!mod?.getRecordingPermissionsAsync) {
    return { available: false, status: 'undetermined' };
  }
  try {
    const res = await mod.getRecordingPermissionsAsync();
    return { available: true, status: mapPermissionStatus(res) };
  } catch {
    return {
      available: Platform.OS === 'web',
      status: 'undetermined',
    };
  }
}

/**
 * Requests microphone permission without throwing if expo-audio native module is unavailable.
 */
export async function requestMicPermissionStatus(): Promise<MicPermissionResult> {
  const mod = loadExpoAudio();
  if (!mod?.requestRecordingPermissionsAsync) {
    return { available: false, status: 'denied' };
  }
  try {
    const res = await mod.requestRecordingPermissionsAsync();
    return { available: true, status: mapPermissionStatus(res) };
  } catch {
    return { available: false, status: 'denied' };
  }
}

/**
 * Prepares and starts a 16 kHz mono WAV recording via expo-audio.
 */
export async function startWavRecording(): Promise<
  | { ok: true; recorder: SafeAudioRecorder }
  | { ok: false; reason: 'unavailable' | 'error' }
> {
  if (
    Platform.OS === 'web' &&
    (typeof navigator === 'undefined' || !navigator.mediaDevices?.getUserMedia)
  ) {
    return { ok: false, reason: 'unavailable' };
  }

  const mod = loadExpoAudio();
  if (!mod?.AudioModule?.AudioRecorder) {
    return { ok: false, reason: 'unavailable' };
  }

  let recorder: AudioRecorder | null = null;
  try {
    if (mod.setAudioModeAsync) {
      await mod.setAudioModeAsync({
        allowsRecording: true,
        playsInSilentMode: true,
      });
    }

    const platformOptions = buildInitialRecorderOptions(WAV_16KHZ_MONO_OPTIONS);
    recorder = new mod.AudioModule.AudioRecorder(
      platformOptions as unknown as Partial<RecordingOptions>
    );
    await recorder.prepareToRecordAsync(WAV_16KHZ_MONO_OPTIONS);
    recorder.record();

    const activeRecorder = recorder;
    return {
      ok: true,
      recorder: {
        stopAndGetUri: async () => {
          await activeRecorder.stop();
          const uri = activeRecorder.uri || activeRecorder.getStatus?.()?.url || null;
          return uri && uri.length > 0 ? uri : null;
        },
        dispose: async () => {
          try {
            if (activeRecorder.isRecording) {
              await activeRecorder.stop();
            }
          } catch {
            // Best-effort cleanup on unmount.
          }
        },
      },
    };
  } catch {
    if (recorder) {
      try {
        if (recorder.isRecording) {
          await recorder.stop();
        }
      } catch {
        // Ignore cleanup errors.
      }
    }
    return { ok: false, reason: 'error' };
  }
}

/**
 * Plays a remote audio_url via expo-audio and invokes onDidFinish when playback completes.
 */
export async function playRemoteAudio(
  uri: string,
  onDidFinish: () => void
): Promise<SafeAudioPlayer | null> {
  const mod = loadExpoAudio();
  if (!mod?.createAudioPlayer) {
    return null;
  }

  let player: AudioPlayer | null = null;
  let subscription: { remove?: () => void } | null = null;
  try {
    if (mod.setAudioModeAsync) {
      await mod.setAudioModeAsync({
        allowsRecording: false,
        playsInSilentMode: true,
      });
    }
    player = mod.createAudioPlayer(uri);
    if (typeof player.addListener === 'function') {
      subscription = player.addListener('playbackStatusUpdate', (status: AudioStatus) => {
        if (status?.didJustFinish) {
          onDidFinish();
        }
      });
    }
    player.play();

    const activePlayer = player;
    const activeSub = subscription;
    return {
      stop: () => {
        try {
          activeSub?.remove?.();
        } catch {
          // Ignore listener cleanup failures.
        }
        try {
          activePlayer.pause();
        } catch {
          // Ignore pause failures.
        }
        try {
          activePlayer.remove();
        } catch {
          // Ignore player release failures.
        }
      },
    };
  } catch {
    try {
      subscription?.remove?.();
    } catch {
      // Ignore cleanup failures.
    }
    try {
      player?.remove();
    } catch {
      // Ignore cleanup failures.
    }
    return null;
  }
}
