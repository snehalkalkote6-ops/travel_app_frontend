import React, { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Animated, Platform, Pressable, StyleSheet, Text, View } from 'react-native';
import { PrimaryButton } from '@/components/PrimaryButton';
import { useAppTheme } from '@/theme';
import type { Language } from '@/types';
import {
  getMicPermissionStatus,
  getSpeechLocale,
  isAudioAvailable,
  requestMicPermissionStatus,
  startWavRecording,
  startWebSpeechRecognition,
  type SafeAudioRecorder,
  type WebSpeechController,
} from '@/utils/audio';
import { triggerTapFeedback } from '@/utils/haptics';

export interface VoiceButtonProps {
  disabled?: boolean;
  isBusy?: boolean;
  language?: Language;
  variant?: 'full' | 'compact';
  testIDPrefix?: string;
  hideUnavailableMessage?: boolean;
  onRecorded?: (formData: FormData) => void;
  onTranscript?: (text: string) => void;
  onRecordingStateChange?: (recording: boolean) => void;
  onPermissionDenied?: () => void;
  onUnavailable?: (message: string) => void;
  onError?: (message: string) => void;
}

const WAVE_BARS = [14, 24, 18, 30, 20, 26, 16, 28, 18, 22];

export function VoiceButton({
  disabled = false,
  isBusy = false,
  language = 'en',
  variant = 'full',
  testIDPrefix = 'voice',
  hideUnavailableMessage = false,
  onRecorded,
  onTranscript,
  onRecordingStateChange,
  onPermissionDenied,
  onUnavailable,
  onError,
}: VoiceButtonProps) {
  const { t } = useTranslation();
  const theme = useAppTheme();

  const [isRecording, setIsRecording] = useState(false);
  const [pulsePhase, setPulsePhase] = useState(0);
  const [interimText, setInterimText] = useState('');
  const [audioAvailable, setAudioAvailable] = useState(true);

  const recorderRef = useRef<SafeAudioRecorder | null>(null);
  const webSpeechRef = useRef<WebSpeechController | null>(null);
  const pulseAnim = useRef(new Animated.Value(1)).current;

  useEffect(() => {
    setAudioAvailable(isAudioAvailable());
  }, []);

  useEffect(() => {
    if (!isRecording) {
      pulseAnim.setValue(1);
      return;
    }

    const waveTimer = setInterval(() => {
      setPulsePhase((p) => (p + 1) % WAVE_BARS.length);
    }, 180);

    const pulseLoop = Animated.loop(
      Animated.sequence([
        Animated.timing(pulseAnim, {
          toValue: 1.16,
          duration: 500,
          useNativeDriver: false,
        }),
        Animated.timing(pulseAnim, {
          toValue: 1,
          duration: 500,
          useNativeDriver: false,
        }),
      ])
    );
    pulseLoop.start();

    return () => {
      clearInterval(waveTimer);
      pulseLoop.stop();
    };
  }, [isRecording, pulseAnim]);

  useEffect(() => {
    return () => {
      if (recorderRef.current) {
        void recorderRef.current.dispose();
        recorderRef.current = null;
      }
      if (webSpeechRef.current) {
        webSpeechRef.current.abort();
        webSpeechRef.current = null;
      }
    };
  }, []);

  const stopRecordingState = () => {
    setIsRecording(false);
    setInterimText('');
    onRecordingStateChange?.(false);
  };

  const startRecording = async () => {
    if (disabled || isBusy || isRecording) return;
    triggerTapFeedback();

    if (!isAudioAvailable()) {
      setAudioAvailable(false);
      const msg =
        Platform.OS === 'web'
          ? t('plan.voiceUnavailablePleaseType')
          : t('plan.voiceDeviceUnavailable');
      onUnavailable?.(msg);
      onError?.(msg);
      return;
    }

    // Web path: Browser Web Speech API with app language (en-IN / hi-IN / mr-IN)
    if (Platform.OS === 'web') {
      const perm = await requestMicPermissionStatus();
      if (!perm.available) {
        setAudioAvailable(false);
        const msg = t('plan.voiceUnavailablePleaseType');
        onUnavailable?.(msg);
        onError?.(msg);
        return;
      }
      if (perm.status === 'denied') {
        onPermissionDenied?.();
        onError?.(t('plan.voiceMicDeniedWebBody'));
        return;
      }

      setInterimText('');
      setIsRecording(true);
      onRecordingStateChange?.(true);

      const controller = startWebSpeechRecognition({
        language,
        onInterim: (partial) => setInterimText(partial),
        onResult: (transcript) => {
          onTranscript?.(transcript);
        },
        onError: (code) => {
          webSpeechRef.current = null;
          stopRecordingState();
          if (code === 'denied') {
            onPermissionDenied?.();
            onError?.(t('plan.voiceMicDeniedWebBody'));
          } else if (code === 'unavailable') {
            setAudioAvailable(false);
            const msg = t('plan.voiceUnavailablePleaseType');
            onUnavailable?.(msg);
            onError?.(msg);
          } else if (code === 'no-speech') {
            onError?.(t('plan.voiceNoSpeechDetected'));
          } else {
            onError?.(t('plan.voiceRecordFailed'));
          }
        },
        onEnd: () => {
          webSpeechRef.current = null;
          stopRecordingState();
        },
      });

      if (!controller) {
        stopRecordingState();
        setAudioAvailable(false);
        const msg = t('plan.voiceUnavailablePleaseType');
        onUnavailable?.(msg);
        onError?.(msg);
        return;
      }

      webSpeechRef.current = controller;
      return;
    }

    // Native (Expo Go) path: runtime mic permission + lazy expo-audio WAV recording
    let perm = await getMicPermissionStatus();
    if (perm.available && perm.status !== 'granted') {
      perm = await requestMicPermissionStatus();
    }
    if (!perm.available) {
      setAudioAvailable(false);
      const msg = t('plan.voiceDeviceUnavailable');
      onUnavailable?.(msg);
      onError?.(msg);
      return;
    }
    if (perm.status === 'denied') {
      onPermissionDenied?.();
      onError?.(t('plan.voiceMicDeniedBody'));
      return;
    }
    if (perm.status !== 'granted') {
      onError?.(t('plan.voiceRecordFailed'));
      return;
    }

    const result = await startWavRecording();
    if (!result.ok) {
      stopRecordingState();
      if (result.reason === 'unavailable') {
        setAudioAvailable(false);
        const msg = t('plan.voiceDeviceUnavailable');
        onUnavailable?.(msg);
        onError?.(msg);
      } else {
        onError?.(t('plan.voiceRecordFailed'));
      }
      return;
    }

    recorderRef.current = result.recorder;
    setIsRecording(true);
    onRecordingStateChange?.(true);
  };

  const stopRecording = async () => {
    triggerTapFeedback();

    if (webSpeechRef.current) {
      const controller = webSpeechRef.current;
      webSpeechRef.current = null;
      controller.stop();
      stopRecordingState();
      return;
    }

    const rec = recorderRef.current;
    if (!rec) {
      stopRecordingState();
      return;
    }
    recorderRef.current = null;
    stopRecordingState();

    try {
      const uri = await rec.stopAndGetUri();
      if (!uri) {
        onError?.(t('plan.voiceRecordFailed'));
        return;
      }

      const formData = new FormData();
      formData.append('file', {
        uri,
        name: 'recording.wav',
        type: 'audio/wav',
      } as unknown as Blob);

      onRecorded?.(formData);
    } catch {
      onError?.(t('plan.voiceRecordFailed'));
    }
  };

  const effectivelyDisabled = disabled || isBusy || !audioAvailable;

  if (variant === 'compact') {
    if (isRecording) {
      return (
        <View
          style={[
            styles.compactListeningBox,
            {
              backgroundColor: theme.colors.dangerBg,
              borderColor: theme.colors.danger,
              borderRadius: theme.radii.card,
              padding: theme.spacing.sm,
            },
          ]}
        >
          <View style={styles.compactListeningRow}>
            <Animated.View
              testID={`${testIDPrefix}-listening-indicator`}
              style={[
                styles.compactMicPulse,
                {
                  backgroundColor: theme.colors.danger,
                  borderRadius: theme.radii.pill,
                  transform: [{ scale: pulseAnim }],
                },
              ]}
            >
              <Text style={[theme.typography.caption, { color: theme.colors.onDanger }]}>🎙️</Text>
            </Animated.View>
            <View style={{ flex: 1, minWidth: 0 }}>
              <Text style={[theme.typography.label, { color: theme.colors.dangerText }]}>
                {t('plan.voiceListening')}
                {Platform.OS === 'web' ? ` (${getSpeechLocale(language)})` : ''}
              </Text>
              {interimText ? (
                <Text
                  numberOfLines={2}
                  style={[theme.typography.caption, { color: theme.colors.text }]}
                >
                  {interimText}
                </Text>
              ) : null}
            </View>
            <PrimaryButton
              testID={`${testIDPrefix}-stop-button`}
              label={t('plan.voiceStopButton')}
              variant="danger"
              size="md"
              onPress={() => void stopRecording()}
            />
          </View>
        </View>
      );
    }

    return (
      <Pressable
        testID={`${testIDPrefix}-start-button`}
        accessibilityRole="button"
        accessibilityLabel={t('plan.voiceTapToSpeak')}
        disabled={effectivelyDisabled}
        onPress={() => void startRecording()}
        style={[
          styles.compactBtn,
          {
            minHeight: theme.minTapTarget,
            backgroundColor: theme.colors.primarySubtle,
            borderColor: theme.colors.primary,
            borderRadius: theme.radii.pill,
            opacity: effectivelyDisabled ? 0.5 : 1,
          },
        ]}
      >
        <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
          🎙️ {t('plan.voiceMicButton')}
        </Text>
      </Pressable>
    );
  }

  return (
    <View style={styles.container}>
      {isRecording ? (
        <View testID={`${testIDPrefix}-listening-indicator`} style={styles.listeningHeader}>
          <Animated.View
            style={[
              styles.micPulseCircle,
              {
                backgroundColor: theme.colors.danger,
                borderRadius: theme.radii.pill,
                transform: [{ scale: pulseAnim }],
              },
            ]}
          >
            <Text style={[theme.typography.heading, { color: theme.colors.onDanger }]}>🎙️</Text>
          </Animated.View>
          <Text style={[theme.typography.label, { color: theme.colors.dangerText }]}>
            {t('plan.voiceListening')}
            {Platform.OS === 'web' ? ` (${getSpeechLocale(language)})` : ''}
          </Text>
          {interimText ? (
            <Text
              testID={`${testIDPrefix}-interim-text`}
              style={[
                theme.typography.body,
                { color: theme.colors.text, textAlign: 'center' },
              ]}
            >
              “{interimText}”
            </Text>
          ) : null}
        </View>
      ) : null}

      <View testID="voice-waveform" style={styles.waveform}>
        {WAVE_BARS.map((baseHeight, idx) => {
          const activeFactor = isRecording ? ((idx + pulsePhase) % 3 === 0 ? 1.3 : 0.75) : 0.4;
          return (
            <View
              key={idx}
              style={[
                styles.bar,
                {
                  height: Math.round(baseHeight * activeFactor),
                  backgroundColor: isRecording ? theme.colors.danger : theme.colors.border,
                },
              ]}
            />
          );
        })}
      </View>

      {!audioAvailable && !hideUnavailableMessage ? (
        <Text
          testID="voice-device-unavailable"
          style={[
            theme.typography.caption,
            { color: theme.colors.textSecondary, textAlign: 'center' },
          ]}
        >
          {Platform.OS === 'web'
            ? t('plan.voiceUnavailablePleaseType')
            : t('plan.voiceDeviceUnavailable')}
        </Text>
      ) : null}

      {isRecording ? (
        <PrimaryButton
          testID={`${testIDPrefix}-stop-button`}
          label={t('plan.voiceStopButton')}
          variant="danger"
          onPress={() => void stopRecording()}
          style={{ width: '100%' }}
        />
      ) : (
        <Pressable
          testID="voice-hold-button"
          accessibilityRole="button"
          accessibilityLabel={t('plan.voiceTapToSpeak')}
          disabled={effectivelyDisabled}
          onPress={() => void startRecording()}
          style={[
            styles.holdBtn,
            {
              minHeight: theme.minTapTarget,
              backgroundColor: theme.colors.primary,
              borderRadius: theme.radii.button,
              opacity: effectivelyDisabled ? 0.5 : 1,
            },
          ]}
        >
          <Text style={[theme.typography.heading, { color: theme.colors.primaryText }]}>
            🎙️ {t('plan.voiceTapToSpeak')}
          </Text>
        </Pressable>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    alignItems: 'center',
    gap: 12,
    width: '100%',
  },
  listeningHeader: {
    alignItems: 'center',
    gap: 8,
  },
  micPulseCircle: {
    width: 56,
    height: 56,
    alignItems: 'center',
    justifyContent: 'center',
  },
  waveform: {
    height: 44,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  bar: {
    width: 6,
    borderRadius: 3,
  },
  holdBtn: {
    width: '100%',
    paddingVertical: 16,
    paddingHorizontal: 24,
    alignItems: 'center',
    justifyContent: 'center',
  },
  compactBtn: {
    borderWidth: 1,
    paddingHorizontal: 14,
    paddingVertical: 8,
    alignItems: 'center',
    justifyContent: 'center',
  },
  compactListeningBox: {
    borderWidth: 1,
    width: '100%',
  },
  compactListeningRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
  },
  compactMicPulse: {
    width: 40,
    height: 40,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
