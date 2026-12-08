import * as Location from 'expo-location';
import type * as NotificationsTypes from 'expo-notifications';
import React, { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Modal, Platform, StyleSheet, Text, View } from 'react-native';
import { Card } from '@/components/Card';
import { PrimaryButton } from '@/components/PrimaryButton';
import { SecondaryButton } from '@/components/SecondaryButton';
import { useAppTheme } from '@/theme';
import { getMicPermissionStatus, requestMicPermissionStatus } from '@/utils/audio';

function loadNotificationsSafely(): typeof NotificationsTypes | null {
  if (Platform.OS === 'web') return null;
  try {
    // Load lazily inside functions so missing native modules never crash on screen load.
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    return require('expo-notifications') as typeof NotificationsTypes;
  } catch {
    return null;
  }
}

export type PermissionKind = 'location' | 'microphone' | 'notifications';
export type PermissionStatusValue = 'granted' | 'denied' | 'pending';

export interface PermissionStatuses {
  location: PermissionStatusValue;
  microphone: PermissionStatusValue;
  notifications: PermissionStatusValue;
}

function mapExpoStatus(status?: string): PermissionStatusValue {
  if (status === 'granted') return 'granted';
  if (status === 'denied') return 'denied';
  return 'pending';
}

export interface PermissionDialogsProps {
  onStatusChange?: (statuses: PermissionStatuses) => void;
}

export function PermissionDialogs({ onStatusChange }: PermissionDialogsProps) {
  const { t } = useTranslation();
  const theme = useAppTheme();

  const [statuses, setStatuses] = useState<PermissionStatuses>({
    location: 'pending',
    microphone: 'pending',
    notifications: 'pending',
  });
  const [activePrompt, setActivePrompt] = useState<PermissionKind | null>(null);
  const [requesting, setRequesting] = useState(false);

  const syncStatuses = useCallback(
    (next: PermissionStatuses) => {
      setStatuses(next);
      onStatusChange?.(next);
    },
    [onStatusChange]
  );

  useEffect(() => {
    let mounted = true;
    async function checkAll() {
      const next: PermissionStatuses = {
        location: 'pending',
        microphone: 'pending',
        notifications: 'pending',
      };
      try {
        const loc = await Location.getForegroundPermissionsAsync();
        next.location = mapExpoStatus(loc.status);
      } catch {
        next.location = 'pending';
      }
      try {
        const mic = await getMicPermissionStatus();
        next.microphone = mic.available ? mapExpoStatus(mic.status) : 'pending';
      } catch {
        next.microphone = 'pending';
      }
      try {
        const Notifications = loadNotificationsSafely();
        if (Notifications?.getPermissionsAsync) {
          const notif = await Notifications.getPermissionsAsync();
          next.notifications = mapExpoStatus(notif.status);
        }
      } catch {
        next.notifications = 'pending';
      }
      if (mounted) syncStatuses(next);
    }
    void checkAll();
    return () => {
      mounted = false;
    };
  }, [syncStatuses]);

  const requestPermission = async (kind: PermissionKind) => {
    setRequesting(true);
    let result: PermissionStatusValue = 'denied';
    try {
      if (kind === 'location') {
        const res = await Location.requestForegroundPermissionsAsync();
        result = mapExpoStatus(res.status);
      } else if (kind === 'microphone') {
        const res = await requestMicPermissionStatus();
        result = res.available ? mapExpoStatus(res.status) : 'denied';
      } else if (kind === 'notifications') {
        if (Platform.OS === 'web' && typeof Notification !== 'undefined') {
          const perm = await Notification.requestPermission();
          result = perm === 'granted' ? 'granted' : 'denied';
        } else if (Platform.OS !== 'web') {
          const Notifications = loadNotificationsSafely();
          if (Notifications?.requestPermissionsAsync) {
            const res = await Notifications.requestPermissionsAsync();
            result = mapExpoStatus(res.status);
          } else {
            result = 'pending';
          }
        }
      }
    } catch {
      result = 'denied';
    } finally {
      setRequesting(false);
      setActivePrompt(null);
      syncStatuses({ ...statuses, [kind]: result });
    }
  };

  const items: Array<{ kind: PermissionKind; title: string; desc: string }> = [
    {
      kind: 'location',
      title: t('permissions.locationTitle'),
      desc: t('permissions.locationDesc'),
    },
    {
      kind: 'microphone',
      title: t('permissions.microphoneTitle'),
      desc: t('permissions.microphoneDesc'),
    },
    {
      kind: 'notifications',
      title: t('permissions.notificationsTitle'),
      desc: t('permissions.notificationsDesc'),
    },
  ];

  const activeItem = items.find((i) => i.kind === activePrompt);

  return (
    <View style={{ gap: theme.spacing.sm }}>
      {items.map((item) => {
        const status = statuses[item.kind];
        const statusLabel = t(`common.${status}`);
        const statusColor =
          status === 'granted'
            ? theme.colors.success
            : status === 'denied'
              ? theme.colors.danger
              : theme.colors.textSecondary;

        return (
          <Card key={item.kind} padding="md" style={styles.row}>
            <View style={styles.rowText}>
              <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                {item.title}
              </Text>
              <Text style={[theme.typography.caption, { color: theme.colors.textSecondary }]}>
                {item.desc}
              </Text>
              <Text style={[theme.typography.caption, { color: statusColor, marginTop: 4 }]}>
                {statusLabel}
              </Text>
            </View>

            {status === 'granted' ? (
              <SecondaryButton
                testID={`permission-enable-${item.kind}`}
                label={t('common.granted')}
                variant="primary"
                onPress={() => setActivePrompt(item.kind)}
              />
            ) : (
              <PrimaryButton
                testID={`permission-enable-${item.kind}`}
                label={t('permissions.requestButton')}
                size="md"
                onPress={() => setActivePrompt(item.kind)}
              />
            )}
          </Card>
        );
      })}

      <Modal
        visible={activeItem !== undefined}
        transparent
        animationType="fade"
        onRequestClose={() => setActivePrompt(null)}
      >
        <View style={[styles.modalBackdrop, { backgroundColor: theme.colors.backdrop }]}>
          <Card padding="xl" style={styles.modalCard}>
            {activeItem ? (
              <>
                <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
                  {t('permissions.dialogTitle', { name: activeItem.title })}
                </Text>
                <Text
                  style={[
                    theme.typography.body,
                    { color: theme.colors.textSecondary, marginTop: theme.spacing.sm },
                  ]}
                >
                  {activeItem.desc}
                </Text>
                {Platform.OS === 'web' ? (
                  <Text
                    style={[
                      theme.typography.caption,
                      { color: theme.colors.textSecondary, marginTop: theme.spacing.sm },
                    ]}
                  >
                    {t('permissions.webFallbackNote')}
                  </Text>
                ) : null}

                <View style={[styles.modalActions, { marginTop: theme.spacing.lg }]}>
                  <SecondaryButton
                    label={t('common.notNow')}
                    disabled={requesting}
                    onPress={() => setActivePrompt(null)}
                  />
                  <PrimaryButton
                    testID="permission-dialog-allow"
                    label={t('common.allow')}
                    size="md"
                    disabled={requesting}
                    onPress={() => void requestPermission(activeItem.kind)}
                  />
                </View>
              </>
            ) : null}
          </Card>
        </View>
      </Modal>
    </View>
  );
}

const styles = StyleSheet.create({
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 12,
  },
  rowText: {
    flex: 1,
  },
  modalBackdrop: {
    flex: 1,
    justifyContent: 'center',
    alignItems: 'center',
    padding: 20,
  },
  modalCard: {
    width: '100%',
    maxWidth: 400,
  },
  modalActions: {
    flexDirection: 'row',
    justifyContent: 'flex-end',
    gap: 10,
  },
});
