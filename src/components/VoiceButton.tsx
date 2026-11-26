import { Audio } from 'expo-av';
import React, { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Platform, Pressable, StyleSheet, Text, View } from 'react-native';
import { useAppTheme } from '@/theme';

export interface VoiceButtonProps {
  disabled?: boolean;
  isBusy?: boolean;
  onRecorded: (formData: FormData) => void;
  onRecordingStateChange?: (recording: boolean) => void;
  onError?: (message: string) => void;
}

const WAVE_BARS = [14, 24, 18, 30, 20, 26, 16, 28, 18, 22];

const WAV_16KHZ_MONO_OPTIONS: Audio.RecordingOptions = {
  isMeteringEnabled: true,
  android: {
    extension: '.wav',
    outputFormat: Audio.AndroidOutputFormat.DEFAULT,
    audioEncoder: Audio.AndroidAudioEncoder.DEFAULT,
    sampleRate: 16000,
    numberOfChannels: 1,
    bitRate: 256000,
  },
  ios: {
    extension: '.wav',
    outputFormat: Audio.IOSOutputFormat.LINEARPCM,
    audioQuality: Audio.IOSAudioQuality.HIGH,
    sampleRate: 16000,
    numberOfChannels: 1,
    bitRate: 256000,
    linearPCMBitDepth: 16,
    linearPCMIsBigEndian: false,
    linearPCMIsFloat: false,
  },
  web: {
    mimeType: 'audio/wav',
    bitsPerSecond: 256000,
  },
};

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
  const recordingRef = useRef<Audio.Recording | null>(null);

  useEffect(() => {
    if (!isRecording) return;
    const timer = setInterval(() => {
      setPulsePhase((p) => (p + 1) % WAVE_BARS.length);
    }, 180);
    return () => clearInterval(timer);
  }, [isRecording]);

  useEffect(() => {
    return () => {
      if (recordingRef.current) {
        void recordingRef.current.stopAndUnloadAsync();
      }
    };
  }, []);

  const startRecording = async () => {
    if (disabled || isBusy || isRecording) return;
    try {
      if (
        Platform.OS === 'web' &&
        (typeof navigator === 'undefined' || !navigator.mediaDevices?.getUserMedia)
      ) {
        onError?.(t('plan.voiceWebUnavailable'));
        return;
      }

      if (Audio.setAudioModeAsync) {
        await Audio.setAudioModeAsync({
          allowsRecordingIOS: true,
          playsInSilentModeIOS: true,
        });
      }

      const recording = new Audio.Recording();
      await recording.prepareToRecordAsync(WAV_16KHZ_MONO_OPTIONS);
      await recording.startAsync();
      recordingRef.current = recording;
      setIsRecording(true);
      onRecordingStateChange?.(true);
    } catch {
      setIsRecording(false);
      onRecordingStateChange?.(false);
      onError?.(
        Platform.OS === 'web' ? t('plan.voiceWebUnavailable') : t('plan.voiceRecordFailed')
      );
    }
  };

  const stopRecording = async () => {
    const rec = recordingRef.current;
    if (!rec) return;
    recordingRef.current = null;
    setIsRecording(false);
    onRecordingStateChange?.(false);

    try {
      await rec.stopAndUnloadAsync();
      const uri = rec.getURI();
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

      <Pressable
        testID="voice-hold-button"
        accessibilityRole="button"
        disabled={disabled || isBusy}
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
            opacity: disabled || isBusy ? 0.5 : 1,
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
