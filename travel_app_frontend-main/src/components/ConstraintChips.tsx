import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Modal, StyleSheet, Text, TextInput, View } from 'react-native';
import { Card } from '@/components/Card';
import { Chip } from '@/components/Chip';
import { PrimaryButton } from '@/components/PrimaryButton';
import { SecondaryButton } from '@/components/SecondaryButton';
import { useAppTheme } from '@/theme';

export interface ConstraintValues {
  max_cost_inr?: number;
  arrive_by?: string;
  max_walk_m?: number;
  depart_after?: string;
}

export type EditableConstraintKey = keyof ConstraintValues;

export interface ConstraintChipsProps {
  constraints: ConstraintValues;
  onChange: (next: ConstraintValues) => void;
}

export function ConstraintChips({ constraints, onChange }: ConstraintChipsProps) {
  const { t } = useTranslation();
  const theme = useAppTheme();

  const [editingKey, setEditingKey] = useState<EditableConstraintKey | null>(null);
  const [draftValue, setDraftValue] = useState('');

  const chips: Array<{ key: EditableConstraintKey; label: string; raw: string }> = [];
  if (constraints.max_cost_inr !== undefined) {
    chips.push({
      key: 'max_cost_inr',
      label: t('plan.chips.budget', { amount: constraints.max_cost_inr }),
      raw: String(constraints.max_cost_inr),
    });
  }
  if (constraints.arrive_by) {
    chips.push({
      key: 'arrive_by',
      label: t('plan.chips.arriveBy', { time: constraints.arrive_by }),
      raw: constraints.arrive_by,
    });
  }
  if (constraints.max_walk_m !== undefined) {
    chips.push({
      key: 'max_walk_m',
      label: t('plan.chips.maxWalk', { metres: constraints.max_walk_m }),
      raw: String(constraints.max_walk_m),
    });
  }
  if (constraints.depart_after) {
    chips.push({
      key: 'depart_after',
      label: t('plan.chips.depart', { time: constraints.depart_after }),
      raw: constraints.depart_after,
    });
  }

  const openEditor = (key: EditableConstraintKey, currentRaw: string) => {
    setEditingKey(key);
    setDraftValue(currentRaw);
  };

  const applyEdit = () => {
    if (!editingKey) return;
    const trimmed = draftValue.trim();
    const next = { ...constraints };

    if (!trimmed) {
      delete next[editingKey];
    } else if (editingKey === 'max_cost_inr' || editingKey === 'max_walk_m') {
      const num = Number(trimmed.replace(/\D/g, ''));
      if (Number.isFinite(num) && num > 0) {
        next[editingKey] = num;
      } else {
        delete next[editingKey];
      }
    } else {
      next[editingKey] = trimmed;
    }

    onChange(next);
    setEditingKey(null);
  };

  const clearEdit = () => {
    if (!editingKey) return;
    const next = { ...constraints };
    delete next[editingKey];
    onChange(next);
    setEditingKey(null);
  };

  return (
    <View style={{ gap: theme.spacing.xs }}>
      <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
        {t('plan.chips.title')}
      </Text>

      {chips.length === 0 ? (
        <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
          {t('plan.chips.none')}
        </Text>
      ) : (
        <View style={[styles.chipRow, { gap: theme.spacing.sm }]}>
          {chips.map((chip) => (
            <Chip
              key={chip.key}
              testID={`constraint-chip-${chip.key}`}
              label={chip.label}
              onPress={() => openEditor(chip.key, chip.raw)}
              style={{
                borderColor: theme.colors.primary,
                backgroundColor: theme.colors.surfaceElevated,
              }}
              textStyle={{ color: theme.colors.primary }}
            />
          ))}
        </View>
      )}

      <Modal
        visible={editingKey !== null}
        transparent
        animationType="fade"
        onRequestClose={() => setEditingKey(null)}
      >
        <View style={[styles.backdrop, { backgroundColor: theme.colors.backdrop }]}>
          <Card padding="lg" style={styles.modalCard}>
            <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
              {editingKey === 'max_cost_inr'
                ? t('plan.budgetLabel')
                : editingKey === 'arrive_by'
                  ? t('plan.arriveByLabel')
                  : editingKey === 'max_walk_m'
                    ? t('plan.maxWalkLabel')
                    : t('plan.departLabel')}
            </Text>
            <TextInput
              testID="constraint-chip-input"
              value={draftValue}
              onChangeText={setDraftValue}
              keyboardType={
                editingKey === 'max_cost_inr' || editingKey === 'max_walk_m'
                  ? 'number-pad'
                  : 'default'
              }
              style={[
                styles.input,
                theme.typography.body,
                {
                  color: theme.colors.text,
                  backgroundColor: theme.colors.background,
                  borderColor: theme.colors.border,
                  borderRadius: theme.radii.card,
                  padding: theme.spacing.md,
                  marginTop: theme.spacing.sm,
                },
              ]}
            />
            <View style={[styles.modalActions, { marginTop: theme.spacing.md }]}>
              <SecondaryButton label={t('common.clear')} variant="danger" onPress={clearEdit} />
              <SecondaryButton label={t('common.cancel')} onPress={() => setEditingKey(null)} />
              <PrimaryButton
                testID="constraint-chip-apply"
                label={t('common.apply')}
                size="md"
                onPress={applyEdit}
              />
            </View>
          </Card>
        </View>
      </Modal>
    </View>
  );
}

const styles = StyleSheet.create({
  chipRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
  },
  backdrop: {
    flex: 1,
    justifyContent: 'center',
    alignItems: 'center',
    padding: 20,
  },
  modalCard: {
    width: '100%',
    maxWidth: 380,
  },
  input: {
    borderWidth: 1,
    minHeight: 48,
  },
  modalActions: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    justifyContent: 'flex-end',
    gap: 8,
  },
});
