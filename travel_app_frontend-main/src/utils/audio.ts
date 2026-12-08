import type {
  AudioPlayer,
  AudioRecorder,
  AudioStatus,
  PermissionResponse,
  RecordingOptions,
} from 'expo-audio';
import { Linking, Platform } from 'react-native';
import type { Language } from '@/types';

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

export type WebSpeechErrorCode = 'denied' | 'unavailable' | 'no-speech' | 'error';

export interface WebSpeechController {
  stop: () => void;
  abort: () => void;
}

interface SpeechRecognitionAlternativeLike {
  transcript?: string;
}

interface SpeechRecognitionResultLike {
  isFinal?: boolean;
  length: number;
  [index: number]: SpeechRecognitionAlternativeLike | undefined;
}

interface SpeechRecognitionEventLike {
  resultIndex?: number;
  results: {
    length: number;
    [index: number]: SpeechRecognitionResultLike | undefined;
  };
}

interface SpeechRecognitionErrorEventLike {
  error?: string;
}

interface SpeechRecognitionLike {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  maxAlternatives: number;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  onerror: ((event: SpeechRecognitionErrorEventLike) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
}

type SpeechRecognitionConstructor = new () => SpeechRecognitionLike;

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

export function getSpeechLocale(language: Language): 'en-IN' | 'hi-IN' | 'mr-IN' {
  if (language === 'hi') return 'hi-IN';
  if (language === 'mr') return 'mr-IN';
  return 'en-IN';
}

function getWebSpeechRecognitionConstructor(): SpeechRecognitionConstructor | null {
  if (typeof window === 'undefined') return null;
  const win = window as unknown as {
    SpeechRecognition?: SpeechRecognitionConstructor;
    webkitSpeechRecognition?: SpeechRecognitionConstructor;
  };
  return win.SpeechRecognition ?? win.webkitSpeechRecognition ?? null;
}

/**
 * Returns whether the browser Web Speech API is supported.
 */
export function isWebSpeechSupported(): boolean {
  if (Platform.OS !== 'web') return false;
  if (typeof window !== 'undefined' && window.isSecureContext === false) {
    return false;
  }
  return getWebSpeechRecognitionConstructor() !== null;
}

function loadExpoAudio(): ExpoAudioModule | null {
  try {
    // Load lazily inside functions so missing native ExpoAudio never crashes Expo Go / route evaluation.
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
 * Safely opens OS app settings on native platforms; returns false on web or if unavailable.
 */
export async function openAppSettings(): Promise<boolean> {
  if (Platform.OS === 'web' || typeof Linking?.openSettings !== 'function') {
    return false;
  }
  try {
    await Linking.openSettings();
    return true;
  } catch {
    return false;
  }
}

/**
 * Returns whether voice input is supported on the current platform.
 */
export function isAudioAvailable(): boolean {
  if (Platform.OS === 'web') {
    return isWebSpeechSupported();
  }
  return loadExpoAudio() !== null;
}

/**
 * Reads current microphone permission without throwing or prompting unexpectedly on web.
 */
export async function getMicPermissionStatus(): Promise<MicPermissionResult> {
  if (Platform.OS === 'web') {
    if (!isWebSpeechSupported()) {
      return { available: false, status: 'undetermined' };
    }
    if (typeof navigator !== 'undefined' && navigator.permissions?.query) {
      try {
        const res = await navigator.permissions.query({
          name: 'microphone' as PermissionName,
        });
        if (res.state === 'granted') return { available: true, status: 'granted' };
        if (res.state === 'denied') return { available: true, status: 'denied' };
      } catch {
        // Firefox/Safari may reject 'microphone' descriptor; treat as undetermined until tapped.
      }
    }
    return { available: true, status: 'undetermined' };
  }

  const mod = loadExpoAudio();
  if (!mod?.getRecordingPermissionsAsync) {
    return { available: false, status: 'undetermined' };
  }
  try {
    const res = await mod.getRecordingPermissionsAsync();
    return { available: true, status: mapPermissionStatus(res) };
  } catch {
    return {
      available: false,
      status: 'undetermined',
    };
  }
}

/**
 * Requests microphone permission at runtime without throwing if unavailable or denied.
 */
export async function requestMicPermissionStatus(): Promise<MicPermissionResult> {
  if (Platform.OS === 'web') {
    if (!isWebSpeechSupported()) {
      return { available: false, status: 'undetermined' };
    }
    if (typeof navigator !== 'undefined' && navigator.mediaDevices?.getUserMedia) {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        stream.getTracks().forEach((track) => track.stop());
        return { available: true, status: 'granted' };
      } catch (err) {
        const name = err instanceof Error ? err.name : '';
        if (name === 'NotFoundError' || name === 'DevicesNotFoundError') {
          return { available: false, status: 'undetermined' };
        }
        return { available: true, status: 'denied' };
      }
    }
    return { available: true, status: 'undetermined' };
  }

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
 * Starts browser Web Speech API recognition configured with the current app language.
 */
export function startWebSpeechRecognition(options: {
  language: Language;
  onInterim?: (text: string) => void;
  onResult: (text: string) => void;
  onError: (code: WebSpeechErrorCode) => void;
  onEnd: () => void;
}): WebSpeechController | null {
  const Ctor = getWebSpeechRecognitionConstructor();
  if (!Ctor) {
    return null;
  }

  let recognition: SpeechRecognitionLike;
  try {
    recognition = new Ctor();
  } catch {
    return null;
  }

  recognition.lang = getSpeechLocale(options.language);
  recognition.interimResults = true;
  recognition.continuous = false;
  recognition.maxAlternatives = 1;

  let latestTranscript = '';
  let deliveredResult = false;
  let hadError = false;
  let ended = false;
  let abortedByCaller = false;

  const finalize = () => {
    if (ended) return;
    ended = true;
    const cleaned = latestTranscript.trim();
    if (!abortedByCaller && !hadError && cleaned.length > 0 && !deliveredResult) {
      deliveredResult = true;
      options.onResult(cleaned);
    }
    options.onEnd();
  };

  recognition.onresult = (event) => {
    const parts: string[] = [];
    for (let i = 0; i < event.results.length; i += 1) {
      const alt = event.results[i]?.[0];
      if (alt?.transcript) {
        parts.push(alt.transcript);
      }
    }
    latestTranscript = parts.join(' ').trim();
    if (latestTranscript) {
      options.onInterim?.(latestTranscript);
    }
  };

  recognition.onerror = (event) => {
    const code = event?.error ?? '';
    if (abortedByCaller && code === 'aborted') {
      return;
    }
    hadError = true;
    if (code === 'not-allowed' || code === 'service-not-allowed') {
      options.onError('denied');
    } else if (code === 'audio-capture' || code === 'language-not-supported') {
      options.onError('unavailable');
    } else if (code === 'no-speech') {
      options.onError('no-speech');
    } else {
      options.onError('error');
    }
  };

  recognition.onend = () => {
    finalize();
  };

  try {
    recognition.start();
  } catch {
    return null;
  }

  return {
    stop: () => {
      try {
        recognition.stop();
      } catch {
        finalize();
      }
    },
    abort: () => {
      abortedByCaller = true;
      try {
        recognition.abort();
      } catch {
        finalize();
      }
    },
  };
}

/**
 * Prepares and starts a 16 kHz mono WAV recording via expo-audio (native).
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
