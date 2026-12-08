import React, { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Platform, Pressable, StyleSheet, Text, View } from 'react-native';
import { useAppTheme } from '@/theme';
import { isAudioAvailable, startWavRecording, type SafeAudioRecorder } from '@/utils/audio';

export interface VoiceButtonProps {
  disabled?: boolean;
  isBusy?: boolean;
  onRecorded: (formData: FormData) => void;
  onRecordingStateChange?: (recording: boolean) => void;
  onError?: (message: string) => void;
}

const WAVE_BARS = [14, 24, 18, 30, 20, 26, 16, 28, 18, 22];

export function VoiceButton({
  disabled = false,
  isBusy = false,
  onRecorded,
  onRecordingStateChange,
  onError,
}: VoiceButtonProps) {
  const { t } = useTranslation();
  const theme = useAppTheme();

  const [isRecording, setIsRecording] = useState(false);
  const [pulsePhase, setPulsePhase] = useState(0);
  const [audioAvailable, setAudioAvailable] = useState(true);
  const recorderRef = useRef<SafeAudioRecorder | null>(null);

  useEffect(() => {
    setAudioAvailable(isAudioAvailable());
  }, []);

  useEffect(() => {
    if (!isRecording) return;
    const timer = setInterval(() => {
      setPulsePhase((p) => (p + 1) % WAVE_BARS.length);
    }, 180);
    return () => clearInterval(timer);
  }, [isRecording]);

  useEffect(() => {
    return () => {
      if (recorderRef.current) {
        void recorderRef.current.dispose();
        recorderRef.current = null;
      }
    };
  }, []);

  const startRecording = async () => {
    if (disabled || isBusy || isRecording) return;
    if (!audioAvailable) {
      onError?.(t('plan.voiceDeviceUnavailable'));
      return;
    }

    const result = await startWavRecording();
    if (!result.ok) {
      setIsRecording(false);
      onRecordingStateChange?.(false);
      if (result.reason === 'unavailable') {
        if (Platform.OS !== 'web') {
          setAudioAvailable(false);
        }
        onError?.(
          Platform.OS === 'web' ? t('plan.voiceWebUnavailable') : t('plan.voiceDeviceUnavailable')
        );
      } else {
        onError?.(
          Platform.OS === 'web' ? t('plan.voiceWebUnavailable') : t('plan.voiceRecordFailed')
        );
      }
      return;
    }

    recorderRef.current = result.recorder;
    setIsRecording(true);
    onRecordingStateChange?.(true);
  };

  const stopRecording = async () => {
    const rec = recorderRef.current;
    if (!rec) return;
    recorderRef.current = null;
    setIsRecording(false);
    onRecordingStateChange?.(false);

    try {
      const uri = await rec.stopAndGetUri();
      if (!uri) {
        onError?.(t('plan.voiceRecordFailed'));
        return;
      }

      const formData = new FormData();
      if (Platform.OS === 'web') {
        try {
          const blob = await fetch(uri).then((r) => r.blob());
          formData.append('file', blob, 'recording.wav');
        } catch {
          formData.append('file', uri);
        }
      } else {
        formData.append('file', {
          uri,
          name: 'recording.wav',
          type: 'audio/wav',
        } as unknown as Blob);
      }

      onRecorded(formData);
    } catch {
      onError?.(t('plan.voiceRecordFailed'));
    }
  };

  const effectivelyDisabled = disabled || isBusy || !audioAvailable;

  return (
    <View style={styles.container}>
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

      {!audioAvailable ? (
        <Text
          testID="voice-device-unavailable"
          style={[theme.typography.caption, { color: theme.colors.textMuted, textAlign: 'center' }]}
        >
          {t('plan.voiceDeviceUnavailable')}
        </Text>
      ) : null}

      <Pressable
        testID="voice-hold-button"
        accessibilityRole="button"
        disabled={effectivelyDisabled}
        onPressIn={() => void startRecording()}
        onPressOut={() => {
          if (isRecording) {
            void stopRecording();
          }
        }}
        style={[
          styles.holdBtn,
          {
            backgroundColor: isRecording ? theme.colors.danger : theme.colors.primary,
            borderRadius: theme.radii.lg,
            opacity: effectivelyDisabled ? 0.5 : 1,
          },
        ]}
      >
        <Text style={[theme.typography.heading, { color: '#FFFFFF' }]}>
          {isRecording ? t('plan.voiceReleaseToSend') : t('plan.voiceHoldToTalk')}
        </Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    alignItems: 'center',
    gap: 14,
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
    paddingVertical: 18,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
