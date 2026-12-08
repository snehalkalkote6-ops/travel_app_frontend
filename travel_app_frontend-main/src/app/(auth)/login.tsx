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
import { Badge } from '@/components/Badge';
import { Card } from '@/components/Card';
import { EmptyState } from '@/components/EmptyState';
import { LanguageSwitcher } from '@/components/LanguageSwitcher';
import { LoadingSkeleton } from '@/components/LoadingSkeleton';
import { PrimaryButton } from '@/components/PrimaryButton';
import { ScreenHeader } from '@/components/ScreenHeader';
import { SecondaryButton } from '@/components/SecondaryButton';
import { env } from '@/config/env';
import { usePrefsStore } from '@/store/prefs';
import { useSessionStore } from '@/store/session';
import { useAppTheme } from '@/theme';
import { getFriendlyErrorMessage } from '@/utils/friendlyError';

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
        setApiErrorMsg(getFriendlyErrorMessage(err, t));
      }
    } finally {
      setIsLoading(false);
    }
  };

  const handleUseDemoLogin = () => {
    setValidationMsg(null);
    setApiErrorMsg(null);
    setPhone('9876543210');
    setOtp('123456');
    setIsDemoMode(true);
    setStep('otp');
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
      const hasCompletedOnboarding = useSessionStore.getState().hasCompletedOnboarding;
      const hasSeenPreferencesSetup = usePrefsStore.getState().hasSeenPreferencesSetup;
      if (hasCompletedOnboarding || hasSeenPreferencesSetup) {
        router.replace('/plan');
      } else {
        router.replace('/setup');
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 429) {
        setApiErrorMsg(t('errors.rateLimited'));
      } else {
        setApiErrorMsg(getFriendlyErrorMessage(err, t));
      }
    } finally {
      setIsLoading(false);
    }
  };

  if (isLoading) {
    return (
      <LoadingSkeleton
        variant="screen"
        message={step === 'phone' ? t('login.sendingOtp') : t('login.verifyingOtp')}
      />
    );
  }

  if (apiErrorMsg) {
    return (
      <EmptyState
        variant="error"
        title={t('login.title')}
        message={apiErrorMsg}
        actionLabel={t('common.tryAgain')}
        onAction={() => setApiErrorMsg(null)}
      />
    );
  }

  return (
    <SafeAreaView style={[styles.safe, { backgroundColor: theme.colors.background }]}>
      <KeyboardAvoidingView
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
        style={[styles.container, { padding: theme.spacing.xl, gap: theme.spacing.md }]}
      >
        <LanguageSwitcher testIDPrefix="login-lang" />
        <Card padding="xl" style={{ gap: theme.spacing.md }}>
          <ScreenHeader
            title={t('login.title')}
            subtitle={t('login.subtitle')}
            rightAction={
              isDemoMode ? (
                <Badge testID="demo-login-label" label={t('login.demoBadge')} variant="warning" />
              ) : undefined
            }
          />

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
                placeholderTextColor={theme.colors.textSecondary}
                style={[
                  styles.input,
                  theme.typography.body,
                  {
                    color: theme.colors.text,
                    backgroundColor: theme.colors.background,
                    borderColor: theme.colors.border,
                    borderRadius: theme.radii.card,
                    padding: theme.spacing.md,
                  },
                ]}
              />

              {normalizedPhone.length === 0 ? (
                <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
                  {t('login.emptyStateMessage')}
                </Text>
              ) : null}

              {validationMsg ? (
                <Text style={[theme.typography.caption, { color: theme.colors.danger }]}>
                  {validationMsg}
                </Text>
              ) : null}

              <PrimaryButton
                testID="login-send-otp"
                label={t('login.sendOtp')}
                onPress={() => void handleRequestOtp()}
              />

              {env.SHOW_DEMO_HELPERS ? (
                <SecondaryButton
                  testID="login-use-demo"
                  label={t('login.useDemoLogin')}
                  variant="primary"
                  onPress={handleUseDemoLogin}
                />
              ) : null}
            </View>
          ) : (
            <View style={{ gap: theme.spacing.md }}>
              <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
                {t('login.phoneLabel')}: {normalizedPhone}
              </Text>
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
                placeholderTextColor={theme.colors.textSecondary}
                style={[
                  styles.input,
                  theme.typography.body,
                  {
                    color: theme.colors.text,
                    backgroundColor: theme.colors.background,
                    borderColor: theme.colors.border,
                    borderRadius: theme.radii.card,
                    padding: theme.spacing.md,
                  },
                ]}
              />

              {isDemoMode ? (
                <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
                  {t('login.demoHint')}
                </Text>
              ) : null}

              {validationMsg ? (
                <Text style={[theme.typography.caption, { color: theme.colors.danger }]}>
                  {validationMsg}
                </Text>
              ) : null}

              <PrimaryButton
                testID="login-verify-otp"
                label={t('login.verifyOtp')}
                onPress={() => void handleVerifyOtp()}
              />

              {env.SHOW_DEMO_HELPERS ? (
                <SecondaryButton
                  testID="login-use-demo"
                  label={t('login.useDemoLogin')}
                  variant="primary"
                  onPress={handleUseDemoLogin}
                />
              ) : null}

              <View style={styles.secondaryRow}>
                <Pressable
                  accessibilityRole="button"
                  style={{ minHeight: theme.minTapTarget, justifyContent: 'center' }}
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
                <Pressable
                  accessibilityRole="button"
                  style={{ minHeight: theme.minTapTarget, justifyContent: 'center' }}
                  onPress={() => void handleRequestOtp()}
                >
                  <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
                    {t('login.resendOtp')}
                  </Text>
                </Pressable>
              </View>
            </View>
          )}
        </Card>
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
  input: {
    borderWidth: 1,
    minHeight: 48,
  },
  secondaryRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    marginTop: 4,
  },
});
