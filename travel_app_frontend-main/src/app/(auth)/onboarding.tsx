import { useQuery } from '@tanstack/react-query';
import { router } from 'expo-router';
import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { getConfig } from '@/api';
import { EmptyOrErrorState } from '@/components/EmptyOrErrorState';
import { usePrefsStore } from '@/store/prefs';
import { useAppTheme } from '@/theme';

const CARDS = [
  { titleKey: 'onboarding.card1Title', bodyKey: 'onboarding.card1Body' },
  { titleKey: 'onboarding.card2Title', bodyKey: 'onboarding.card2Body' },
  { titleKey: 'onboarding.card3Title', bodyKey: 'onboarding.card3Body' },
] as const;

export default function OnboardingScreen() {
  const { t } = useTranslation();
  const theme = useAppTheme();
  const applyConfig = usePrefsStore((s) => s.applyConfig);
  const [cardIndex, setCardIndex] = useState(0);

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['config'],
    queryFn: getConfig,
    staleTime: Infinity,
    retry: false,
  });

  useEffect(() => {
    if (data) {
      applyConfig(data);
    }
  }, [data, applyConfig]);

  if (isLoading) {
    return <EmptyOrErrorState variant="loading" message={t('onboarding.loadingConfig')} />;
  }

  if (isError) {
    return (
      <EmptyOrErrorState
        variant="error"
        title={t('onboarding.configErrorTitle')}
        message={error instanceof Error ? error.message : t('errors.generic')}
        actionLabel={t('common.retry')}
        onAction={() => {
          void refetch();
        }}
      />
    );
  }

  if (!data || data.supported_cities.length === 0) {
    return (
      <EmptyOrErrorState
        variant="empty"
        title={t('onboarding.configEmptyTitle')}
        message={t('onboarding.configEmptyMessage')}
        actionLabel={t('common.retry')}
        onAction={() => {
          void refetch();
        }}
      />
    );
  }

  const currentCard = CARDS[cardIndex];
  const isLast = cardIndex === CARDS.length - 1;

  const handleNext = () => {
    if (isLast) {
      router.push('/language');
      return;
    }
    setCardIndex((prev) => prev + 1);
  };

  return (
    <SafeAreaView style={[styles.safe, { backgroundColor: theme.colors.background }]}>
      <View style={[styles.container, { padding: theme.spacing.xl }]}>
        <View style={styles.topRow}>
          <Text style={[theme.typography.label, { color: theme.colors.textMuted }]}>
            {t('onboarding.stepCounter', { current: cardIndex + 1, total: CARDS.length })}
          </Text>
          <Pressable
            testID="onboarding-skip"
            accessibilityRole="button"
            onPress={() => router.push('/language')}
          >
            <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
              {t('common.skip')}
            </Text>
          </Pressable>
        </View>

        <View
          style={[
            styles.card,
            {
              backgroundColor: theme.colors.surface,
              borderColor: theme.colors.border,
              borderRadius: theme.radii.lg,
              padding: theme.spacing.xl,
            },
          ]}
        >
          <Text style={[theme.typography.caption, { color: theme.colors.primary }]}>
            {t('app.name')}
          </Text>
          <Text
            testID="onboarding-card-title"
            style={[theme.typography.title, { color: theme.colors.text, marginTop: theme.spacing.sm }]}
          >
            {t(currentCard.titleKey)}
          </Text>
          <Text
            style={[
              theme.typography.body,
              { color: theme.colors.textMuted, marginTop: theme.spacing.md },
            ]}
          >
            {t(currentCard.bodyKey)}
          </Text>

          <View style={[styles.dots, { marginTop: theme.spacing.xl }]}>
            {CARDS.map((card, idx) => (
              <View
                key={card.titleKey}
                style={[
                  styles.dot,
                  {
                    backgroundColor:
                      idx === cardIndex ? theme.colors.primary : theme.colors.border,
                  },
                ]}
              />
            ))}
          </View>
        </View>

        <View style={styles.footer}>
          <Text
            style={[
              theme.typography.caption,
              { color: theme.colors.textMuted, textAlign: 'center', marginBottom: theme.spacing.md },
            ]}
          >
            {t('onboarding.citiesLabel', { cities: data.supported_cities.join(', ') })}
          </Text>

          <Pressable
            testID="onboarding-next"
            accessibilityRole="button"
            onPress={handleNext}
            style={[
              styles.nextBtn,
              {
                backgroundColor: theme.colors.primary,
                borderRadius: theme.radii.md,
                paddingVertical: theme.spacing.md,
              },
            ]}
          >
            <Text style={[theme.typography.heading, { color: theme.colors.primaryText }]}>
              {t('common.next')}
            </Text>
          </Pressable>
        </View>
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: {
    flex: 1,
  },
  container: {
    flex: 1,
    justifyContent: 'space-between',
    maxWidth: 480,
    width: '100%',
    alignSelf: 'center',
  },
  topRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  card: {
    borderWidth: 1,
  },
  dots: {
    flexDirection: 'row',
    gap: 8,
  },
  dot: {
    width: 10,
    height: 10,
    borderRadius: 5,
  },
  footer: {
    width: '100%',
  },
  nextBtn: {
    alignItems: 'center',
    justifyContent: 'center',
  },
});
