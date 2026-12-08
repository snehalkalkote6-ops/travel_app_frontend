import React from 'react';
import { useTranslation } from 'react-i18next';
import { Modal, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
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
      <View style={styles.backdrop}>
        <View
          testID="model-transparency-sheet"
          style={[
            styles.sheet,
            {
              backgroundColor: theme.colors.background,
              borderColor: theme.colors.border,
              borderTopLeftRadius: theme.radii.lg,
              borderTopRightRadius: theme.radii.lg,
              padding: theme.spacing.lg,
            },
          ]}
        >
          <View style={styles.headerRow}>
            <Text style={[theme.typography.heading, { color: theme.colors.text, flex: 1 }]}>
              {t('models.transparencyTitle')}
            </Text>
            <Pressable
              testID="model-transparency-close"
              accessibilityRole="button"
              accessibilityLabel={t('common.done')}
              onPress={onClose}
              style={[
                styles.closeBtn,
                {
                  backgroundColor: theme.colors.primary,
                  borderRadius: theme.radii.md,
                  paddingHorizontal: theme.spacing.md,
                },
              ]}
            >
              <Text style={[theme.typography.label, { color: theme.colors.primaryText }]}>
                {t('common.done')}
              </Text>
            </Pressable>
          </View>

          <ScrollView contentContainerStyle={{ gap: theme.spacing.md, paddingBottom: 24 }}>
            <Text style={[theme.typography.body, { color: theme.colors.textMuted }]}>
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
                <View
                  key={modelKey}
                  testID={`model-transparency-item-${modelKey}`}
                  style={[
                    styles.itemCard,
                    {
                      backgroundColor: theme.colors.surface,
                      borderColor: theme.colors.border,
                      borderRadius: theme.radii.md,
                      padding: theme.spacing.md,
                    },
                  ]}
                >
                  <View style={styles.itemHeader}>
                    <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                      {modelName}
                    </Text>
                    <View
                      style={[
                        styles.kindPill,
                        {
                          backgroundColor: theme.colors.surfaceElevated,
                          borderColor: theme.colors.border,
                          borderRadius: theme.radii.pill,
                        },
                      ]}
                    >
                      <Text style={[theme.typography.caption, { color: theme.colors.primary }]}>
                        {kindLabel}
                      </Text>
                    </View>
                  </View>
                  <Text style={[theme.typography.caption, { color: theme.colors.text }]}>
                    {description}
                  </Text>
                  <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
                    {t('models.versionTag', { version })}
                  </Text>
                </View>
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
    backgroundColor: 'rgba(0,0,0,0.45)',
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
  closeBtn: {
    minHeight: 48,
    minWidth: 64,
    alignItems: 'center',
    justifyContent: 'center',
  },
  itemCard: {
    borderWidth: 1,
    gap: 6,
  },
  itemHeader: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: 8,
  },
  kindPill: {
    borderWidth: 1,
    paddingHorizontal: 8,
    paddingVertical: 2,
  },
});
