import { useQuery } from '@tanstack/react-query';
import { router } from 'expo-router';
import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { getConfig } from '@/api';
import { Badge } from '@/components/Badge';
import { Card } from '@/components/Card';
import { EmptyState } from '@/components/EmptyState';
import { LoadingSkeleton } from '@/components/LoadingSkeleton';
import { PrimaryButton } from '@/components/PrimaryButton';
import { usePrefsStore } from '@/store/prefs';
import { useAppTheme } from '@/theme';
import { getFriendlyErrorMessage } from '@/utils/friendlyError';

const CARDS = [
  { icon: '💬', titleKey: 'onboarding.card1Title', bodyKey: 'onboarding.card1Body' },
  { icon: '🚌', titleKey: 'onboarding.card2Title', bodyKey: 'onboarding.card2Body' },
  { icon: '🎫', titleKey: 'onboarding.card3Title', bodyKey: 'onboarding.card3Body' },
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
    return <LoadingSkeleton variant="screen" message={t('onboarding.loadingConfig')} />;
  }

  if (isError) {
    return (
      <EmptyState
        variant="error"
        title={t('onboarding.configErrorTitle')}
        message={getFriendlyErrorMessage(error, t)}
        actionLabel={t('common.tryAgain')}
        onAction={() => {
          void refetch();
        }}
      />
    );
  }

  if (!data || data.supported_cities.length === 0) {
    return (
      <EmptyState
        variant="empty"
        title={t('onboarding.configEmptyTitle')}
        message={t('onboarding.configEmptyMessage')}
        actionLabel={t('common.tryAgain')}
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
          <Text style={[theme.typography.label, { color: theme.colors.textSecondary }]}>
            {t('onboarding.stepCounter', { current: cardIndex + 1, total: CARDS.length })}
          </Text>
          <Pressable
            testID="onboarding-skip"
            accessibilityRole="button"
            onPress={() => router.push('/language')}
            style={{
              minHeight: theme.minTapTarget,
              justifyContent: 'center',
              paddingHorizontal: theme.spacing.sm,
            }}
          >
            <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
              {t('common.skip')}
            </Text>
          </Pressable>
        </View>

        <Card padding="xl" style={styles.card}>
          <View style={styles.cardTopRow}>
            <Badge label={t('app.name')} variant="primary" />
            <View
              style={[
                styles.slideIcon,
                {
                  backgroundColor: theme.colors.primarySubtle,
                  borderColor: theme.colors.primary,
                  borderRadius: theme.radii.pill,
                },
              ]}
            >
              <Text accessibilityElementsHidden style={theme.typography.title}>
                {currentCard.icon}
              </Text>
            </View>
          </View>
          <Text
            testID="onboarding-card-title"
            style={[theme.typography.title, { color: theme.colors.text, marginTop: theme.spacing.xs }]}
          >
            {t(currentCard.titleKey)}
          </Text>
          <Text
            style={[
              theme.typography.body,
              { color: theme.colors.textSecondary, marginTop: theme.spacing.sm },
            ]}
          >
            {t(currentCard.bodyKey)}
          </Text>

          <View style={[styles.dots, { marginTop: theme.spacing.xl }]}>
            {CARDS.map((card, idx) => (
              <Pressable
                key={card.titleKey}
                accessibilityRole="button"
                accessibilityLabel={t('onboarding.stepCounter', {
                  current: idx + 1,
                  total: CARDS.length,
                })}
                onPress={() => setCardIndex(idx)}
                style={styles.dotHit}
              >
                <View
                  style={[
                    styles.dot,
                    {
                      width: idx === cardIndex ? 24 : 10,
                      backgroundColor:
                        idx === cardIndex ? theme.colors.primary : theme.colors.border,
                      borderRadius: theme.radii.pill,
                    },
                  ]}
                />
              </Pressable>
            ))}
          </View>
        </Card>

        <View style={styles.footer}>
          <Text
            style={[
              theme.typography.caption,
              {
                color: theme.colors.textSecondary,
                textAlign: 'center',
                marginBottom: theme.spacing.md,
              },
            ]}
          >
            {t('onboarding.citiesLabel', { cities: data.supported_cities.join(', ') })}
          </Text>

          <PrimaryButton
            testID="onboarding-next"
            label={isLast ? t('common.continue') : t('common.next')}
            onPress={handleNext}
          />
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
    gap: 8,
  },
  cardTopRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 12,
  },
  slideIcon: {
    width: 52,
    height: 52,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
  dots: {
    flexDirection: 'row',
    gap: 8,
  },
  dotHit: {
    minHeight: 48,
    justifyContent: 'center',
  },
  dot: {
    height: 10,
  },
  footer: {
    width: '100%',
  },
});
