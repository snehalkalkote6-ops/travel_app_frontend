import React from 'react';
import { useTranslation } from 'react-i18next';
import { Modal, StyleSheet, Text, View } from 'react-native';
import { Card } from '@/components/Card';
import { PrimaryButton } from '@/components/PrimaryButton';
import { SecondaryButton } from '@/components/SecondaryButton';
import { useAppTheme } from '@/theme';

export interface LocationPermissionModalProps {
  visible: boolean;
  onAllowLocation: () => void;
  onEnterManually: () => void;
  onClose?: () => void;
}

/**
 * Pre-permission explanation modal shown before requesting GPS,
 * offering a direct "Enter manually" fallback.
 */
export function LocationPermissionModal({
  visible,
  onAllowLocation,
  onEnterManually,
  onClose,
}: LocationPermissionModalProps) {
  const { t } = useTranslation();
  const theme = useAppTheme();

  return (
    <Modal
      visible={visible}
      transparent
      animationType="fade"
      onRequestClose={onClose ?? onEnterManually}
    >
      <View style={[styles.backdrop, { backgroundColor: theme.colors.backdrop }]}>
        <Card testID="location-explanation-modal" padding="xl" style={styles.card}>
          <View
            style={[
              styles.iconCircle,
              {
                backgroundColor: theme.colors.primarySubtle,
                borderColor: theme.colors.primary,
                borderRadius: theme.radii.pill,
              },
            ]}
          >
            <Text accessibilityElementsHidden style={theme.typography.title}>
              📍
            </Text>
          </View>

          <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
            {t('places.locationExplainTitle')}
          </Text>

          <Text style={[theme.typography.body, { color: theme.colors.textSecondary }]}>
            {t('places.locationExplainBody')}
          </Text>

          <View style={styles.actions}>
            <PrimaryButton
              testID="location-explain-allow"
              label={t('places.allowLocationBtn')}
              onPress={onAllowLocation}
            />
            <SecondaryButton
              testID="location-explain-manual"
              label={t('places.enterManuallyBtn')}
              size="lg"
              onPress={onEnterManually}
            />
          </View>
        </Card>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  backdrop: {
    flex: 1,
    justifyContent: 'center',
    alignItems: 'center',
    padding: 20,
  },
  card: {
    width: '100%',
    maxWidth: 400,
    gap: 12,
  },
  iconCircle: {
    width: 56,
    height: 56,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
  actions: {
    gap: 10,
    marginTop: 6,
  },
});
