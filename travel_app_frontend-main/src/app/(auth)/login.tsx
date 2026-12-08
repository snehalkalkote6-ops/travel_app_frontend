import { router } from 'expo-router';
import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  KeyboardAvoidingView,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { ApiError, getPreferences, requestOtp, verifyOtp } from '@/api';
import { EmptyOrErrorState } from '@/components/EmptyOrErrorState';
import { env } from '@/config/env';
import { usePrefsStore } from '@/store/prefs';
import { useSessionStore } from '@/store/session';
import { useAppTheme } from '@/theme';

export default function LoginScreen() {
  const { t } = useTranslation();
  const theme = useAppTheme();
  const setTokens = useSessionStore((s) => s.setTokens);

  const [phone, setPhone] = useState('');
  const [otp, setOtp] = useState('');
  const [step, setStep] = useState<'phone' | 'otp'>('phone');
  const [isDemoMode, setIsDemoMode] = useState(true);
  const [isLoading, setIsLoading] = useState(false);
  const [validationMsg, setValidationMsg] = useState<string | null>(null);
  const [apiErrorMsg, setApiErrorMsg] = useState<string | null>(null);

  const normalizedPhone = phone.replace(/\D/g, '');

  const handleRequestOtp = async () => {
    setValidationMsg(null);
    if (normalizedPhone.length !== 10) {
      setValidationMsg(t('login.invalidPhone'));
      return;
    }

    setIsLoading(true);
    setApiErrorMsg(null);
    try {
      const res = await requestOtp(normalizedPhone);
      setIsDemoMode(res?.is_demo ?? true);
      setStep('otp');
    } catch (err) {
      if (err instanceof ApiError && err.status === 429) {
        setApiErrorMsg(t('errors.rateLimited'));
      } else {
        setApiErrorMsg(err instanceof Error ? err.message : t('errors.generic'));
      }
    } finally {
      setIsLoading(false);
    }
  };

  const handleVerifyOtp = async () => {
    setValidationMsg(null);
    const trimmedOtp = otp.trim();
    if (!/^\d{6}$/.test(trimmedOtp)) {
      setValidationMsg(t('login.invalidOtp'));
      return;
    }

    setIsLoading(true);
    setApiErrorMsg(null);
    try {
      const res = await verifyOtp(normalizedPhone, trimmedOtp);
      if (!res) {
        throw new Error(t('errors.generic'));
      }
      await setTokens(res.access_token, res.refresh_token);
      if (!env.USE_MOCK) {
        try {
          const remotePrefs = await getPreferences();
          await usePrefsStore.getState().applyRemotePreferences(remotePrefs);
        } catch {
          // Keep user's onboarding language/default weights if offline or new profile
        }
      }
      router.replace('/setup');
    } catch (err) {
      if (err instanceof ApiError && err.status === 429) {
        setApiErrorMsg(t('errors.rateLimited'));
      } else {
        setApiErrorMsg(err instanceof Error ? err.message : t('errors.generic'));
      }
    } finally {
      setIsLoading(false);
    }
  };

  if (isLoading) {
    return (
      <EmptyOrErrorState
        variant="loading"
        message={step === 'phone' ? t('login.sendingOtp') : t('login.verifyingOtp')}
      />
    );
  }

  if (apiErrorMsg) {
    return (
      <EmptyOrErrorState
        variant="error"
        title={t('login.title')}
        message={apiErrorMsg}
        actionLabel={t('common.retry')}
        onAction={() => setApiErrorMsg(null)}
      />
    );
  }

  return (
    <SafeAreaView style={[styles.safe, { backgroundColor: theme.colors.background }]}>
      <KeyboardAvoidingView
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
        style={[styles.container, { padding: theme.spacing.xl }]}
      >
        <View style={{ gap: theme.spacing.md }}>
          <View style={styles.titleRow}>
            <Text style={[theme.typography.title, { color: theme.colors.text }]}>
              {t('login.title')}
            </Text>
            {isDemoMode ? (
              <View
                testID="demo-login-label"
                style={[
                  styles.demoBadge,
                  {
                    backgroundColor: theme.colors.warningBg,
                    borderColor: theme.colors.warningBorder,
                    borderRadius: theme.radii.pill,
                  },
                ]}
              >
                <Text style={[theme.typography.caption, { color: theme.colors.warningText }]}>
                  {t('login.demoBadge')}
                </Text>
              </View>
            ) : null}
          </View>

          <Text style={[theme.typography.body, { color: theme.colors.textMuted }]}>
            {t('login.subtitle')}
          </Text>

          {step === 'phone' ? (
            <View style={{ gap: theme.spacing.md }}>
              <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                {t('login.phoneLabel')}
              </Text>
              <TextInput
                testID="login-phone-input"
                value={phone}
                onChangeText={setPhone}
                keyboardType="phone-pad"
                maxLength={14}
                placeholder={t('login.phonePlaceholder')}
                placeholderTextColor={theme.colors.textMuted}
                style={[
                  styles.input,
                  theme.typography.body,
                  {
                    color: theme.colors.text,
                    backgroundColor: theme.colors.surface,
                    borderColor: theme.colors.border,
                    borderRadius: theme.radii.md,
                    padding: theme.spacing.md,
                  },
                ]}
              />

              {normalizedPhone.length === 0 ? (
                <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
                  {t('login.emptyStateMessage')}
                </Text>
              ) : null}

              {validationMsg ? (
                <Text style={[theme.typography.caption, { color: theme.colors.danger }]}>
                  {validationMsg}
                </Text>
              ) : null}

              <Pressable
                testID="login-send-otp"
                accessibilityRole="button"
                onPress={() => void handleRequestOtp()}
                style={[
                  styles.primaryBtn,
                  {
                    backgroundColor: theme.colors.primary,
                    borderRadius: theme.radii.md,
                    paddingVertical: theme.spacing.md,
                  },
                ]}
              >
                <Text style={[theme.typography.heading, { color: theme.colors.primaryText }]}>
                  {t('login.sendOtp')}
                </Text>
              </Pressable>
            </View>
          ) : (
            <View style={{ gap: theme.spacing.md }}>
              <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                {t('login.otpLabel')}
              </Text>
              <TextInput
                testID="login-otp-input"
                value={otp}
                onChangeText={setOtp}
                keyboardType="number-pad"
                maxLength={6}
                placeholder={t('login.otpPlaceholder')}
                placeholderTextColor={theme.colors.textMuted}
                style={[
                  styles.input,
                  theme.typography.body,
                  {
                    color: theme.colors.text,
                    backgroundColor: theme.colors.surface,
                    borderColor: theme.colors.border,
                    borderRadius: theme.radii.md,
                    padding: theme.spacing.md,
                  },
                ]}
              />

              {isDemoMode ? (
                <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
                  {t('login.demoHint')}
                </Text>
              ) : null}

              {validationMsg ? (
                <Text style={[theme.typography.caption, { color: theme.colors.danger }]}>
                  {validationMsg}
                </Text>
              ) : null}

              <Pressable
                testID="login-verify-otp"
                accessibilityRole="button"
                onPress={() => void handleVerifyOtp()}
                style={[
                  styles.primaryBtn,
                  {
                    backgroundColor: theme.colors.primary,
                    borderRadius: theme.radii.md,
                    paddingVertical: theme.spacing.md,
                  },
                ]}
              >
                <Text style={[theme.typography.heading, { color: theme.colors.primaryText }]}>
                  {t('login.verifyOtp')}
                </Text>
              </Pressable>

              <View style={styles.secondaryRow}>
                <Pressable
                  accessibilityRole="button"
                  onPress={() => {
                    setStep('phone');
                    setOtp('');
                    setValidationMsg(null);
                  }}
                >
                  <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
                    {t('login.changePhone')}
                  </Text>
                </Pressable>
                <Pressable accessibilityRole="button" onPress={() => void handleRequestOtp()}>
                  <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
                    {t('login.resendOtp')}
                  </Text>
                </Pressable>
              </View>
            </View>
          )}
        </View>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: {
    flex: 1,
  },
  container: {
    flex: 1,
    justifyContent: 'center',
    maxWidth: 480,
    width: '100%',
    alignSelf: 'center',
  },
  titleRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 12,
  },
  demoBadge: {
    borderWidth: 1,
    paddingHorizontal: 10,
    paddingVertical: 4,
  },
  input: {
    borderWidth: 1,
  },
  primaryBtn: {
    alignItems: 'center',
    justifyContent: 'center',
  },
  secondaryRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    marginTop: 4,
  },
});
