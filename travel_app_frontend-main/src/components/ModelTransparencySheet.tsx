import React from 'react';
import { useTranslation } from 'react-i18next';
import { Modal, ScrollView, StyleSheet, Text, View } from 'react-native';
import { Badge } from '@/components/Badge';
import { Card } from '@/components/Card';
import { PrimaryButton } from '@/components/PrimaryButton';
import { useAppTheme } from '@/theme';
import { classifyModelVersion } from '@/utils/model_labels';

export interface ModelTransparencySheetProps {
  visible: boolean;
  modelVersions: Record<string, string | undefined>;
  onClose: () => void;
}

/**
 * Translates backend model_versions keys and version strings into plain-language
 * explanations for riders per Sections 6 and 11 of FRONTEND_GUIDE.md.
 */
export function ModelTransparencySheet({
  visible,
  modelVersions,
  onClose,
}: ModelTransparencySheetProps) {
  const { t } = useTranslation();
  const theme = useAppTheme();

  const entries = Object.entries(modelVersions).filter(
    (entry): entry is [string, string] => Boolean(entry[1])
  );

  return (
    <Modal visible={visible} animationType="slide" transparent onRequestClose={onClose}>
      <View style={[styles.backdrop, { backgroundColor: theme.colors.backdrop }]}>
        <View
          testID="model-transparency-sheet"
          style={[
            styles.sheet,
            {
              backgroundColor: theme.colors.background,
              borderColor: theme.colors.border,
              borderTopLeftRadius: theme.radii.card,
              borderTopRightRadius: theme.radii.card,
              padding: theme.spacing.lg,
            },
          ]}
        >
          <View style={styles.headerRow}>
            <Text style={[theme.typography.heading, { color: theme.colors.text, flex: 1 }]}>
              {t('models.transparencyTitle')}
            </Text>
            <PrimaryButton
              testID="model-transparency-close"
              label={t('common.done')}
              size="md"
              accessibilityLabel={t('common.done')}
              onPress={onClose}
            />
          </View>

          <ScrollView contentContainerStyle={{ gap: theme.spacing.md, paddingBottom: 24 }}>
            <Text style={[theme.typography.body, { color: theme.colors.textSecondary }]}>
              {t('models.transparencyIntro')}
            </Text>

            {entries.map(([modelKey, version]) => {
              const kind = classifyModelVersion(version);
              const kindLabel =
                kind === 'rule_based'
                  ? t('models.ruleBased')
                  : kind === 'learned'
                    ? t('models.learned')
                    : t('models.otherModel');
              const description =
                kind === 'rule_based'
                  ? t('models.ruleBasedDesc')
                  : kind === 'learned'
                    ? t('models.learnedDesc')
                    : t('models.otherModelDesc');
              const modelName = t(`models.names.${modelKey}`, {
                defaultValue: modelKey.replace(/_/g, ' '),
              });

              return (
                <Card
                  key={modelKey}
                  testID={`model-transparency-item-${modelKey}`}
                  padding="md"
                  style={styles.itemCard}
                >
                  <View style={styles.itemHeader}>
                    <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                      {modelName}
                    </Text>
                    <Badge label={kindLabel} variant="primary" />
                  </View>
                  <Text style={[theme.typography.caption, { color: theme.colors.text }]}>
                    {description}
                  </Text>
                  <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
                    {t('models.versionTag', { version })}
                  </Text>
                </Card>
              );
            })}
          </ScrollView>
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  backdrop: {
    flex: 1,
    justifyContent: 'flex-end',
  },
  sheet: {
    maxHeight: '85%',
    borderWidth: 1,
    gap: 12,
  },
  headerRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 8,
  },
  itemCard: {
    gap: 6,
  },
  itemHeader: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: 8,
  },
});
