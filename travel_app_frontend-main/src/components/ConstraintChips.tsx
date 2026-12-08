import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Modal, Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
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
      <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
        {t('plan.chips.title')}
      </Text>

      {chips.length === 0 ? (
        <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
          {t('plan.chips.none')}
        </Text>
      ) : (
        <View style={[styles.chipRow, { gap: theme.spacing.sm }]}>
          {chips.map((chip) => (
            <Pressable
              key={chip.key}
              testID={`constraint-chip-${chip.key}`}
              accessibilityRole="button"
              onPress={() => openEditor(chip.key, chip.raw)}
              style={[
                styles.chip,
                {
                  backgroundColor: theme.colors.surfaceElevated,
                  borderColor: theme.colors.primary,
                  borderRadius: theme.radii.pill,
                },
              ]}
            >
              <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
                {chip.label}
              </Text>
            </Pressable>
          ))}
        </View>
      )}

      <Modal
        visible={editingKey !== null}
        transparent
        animationType="fade"
        onRequestClose={() => setEditingKey(null)}
      >
        <View style={styles.backdrop}>
          <View
            style={[
              styles.modalCard,
              {
                backgroundColor: theme.colors.surface,
                borderColor: theme.colors.border,
                borderRadius: theme.radii.lg,
                padding: theme.spacing.lg,
              },
            ]}
          >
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
                  borderRadius: theme.radii.md,
                  padding: theme.spacing.md,
                  marginTop: theme.spacing.md,
                },
              ]}
            />
            <View style={[styles.modalActions, { marginTop: theme.spacing.md }]}>
              <Pressable accessibilityRole="button" onPress={clearEdit} style={styles.btn}>
                <Text style={[theme.typography.label, { color: theme.colors.danger }]}>
                  {t('common.clear')}
                </Text>
              </Pressable>
              <Pressable
                accessibilityRole="button"
                onPress={() => setEditingKey(null)}
                style={styles.btn}
              >
                <Text style={[theme.typography.label, { color: theme.colors.textMuted }]}>
                  {t('common.cancel')}
                </Text>
              </Pressable>
              <Pressable
                testID="constraint-chip-apply"
                accessibilityRole="button"
                onPress={applyEdit}
                style={[
                  styles.btn,
                  { backgroundColor: theme.colors.primary, borderRadius: theme.radii.md },
                ]}
              >
                <Text style={[theme.typography.label, { color: theme.colors.primaryText }]}>
                  {t('common.apply')}
                </Text>
              </Pressable>
            </View>
          </View>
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
  chip: {
    borderWidth: 1,
    paddingVertical: 6,
    paddingHorizontal: 12,
  },
  backdrop: {
    flex: 1,
    backgroundColor: 'rgba(0,0,0,0.45)',
    justifyContent: 'center',
    alignItems: 'center',
    padding: 20,
  },
  modalCard: {
    width: '100%',
    maxWidth: 380,
    borderWidth: 1,
  },
  input: {
    borderWidth: 1,
  },
  modalActions: {
    flexDirection: 'row',
    justifyContent: 'flex-end',
    gap: 10,
  },
  btn: {
    paddingVertical: 8,
    paddingHorizontal: 12,
  },
});
