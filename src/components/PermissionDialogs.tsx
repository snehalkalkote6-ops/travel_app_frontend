import * as Location from 'expo-location';
import type * as NotificationsTypes from 'expo-notifications';
import React, { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Modal, Platform, Pressable, StyleSheet, Text, View } from 'react-native';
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
              : theme.colors.textMuted;

        return (
          <View
            key={item.kind}
            style={[
              styles.row,
              {
                backgroundColor: theme.colors.surface,
                borderColor: theme.colors.border,
                borderRadius: theme.radii.md,
                padding: theme.spacing.md,
              },
            ]}
          >
            <View style={styles.rowText}>
              <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                {item.title}
              </Text>
              <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
                {item.desc}
              </Text>
              <Text style={[theme.typography.caption, { color: statusColor, marginTop: 4 }]}>
                {statusLabel}
              </Text>
            </View>

            <Pressable
              testID={`permission-enable-${item.kind}`}
              accessibilityRole="button"
              onPress={() => setActivePrompt(item.kind)}
              style={[
                styles.enableBtn,
                {
                  backgroundColor:
                    status === 'granted' ? theme.colors.surfaceElevated : theme.colors.primary,
                  borderRadius: theme.radii.md,
                  paddingHorizontal: theme.spacing.md,
                  paddingVertical: theme.spacing.sm,
                },
              ]}
            >
              <Text
                style={[
                  theme.typography.label,
                  {
                    color: status === 'granted' ? theme.colors.text : theme.colors.primaryText,
                  },
                ]}
              >
                {status === 'granted' ? t('common.granted') : t('permissions.requestButton')}
              </Text>
            </Pressable>
          </View>
        );
      })}

      <Modal
        visible={activeItem !== undefined}
        transparent
        animationType="fade"
        onRequestClose={() => setActivePrompt(null)}
      >
        <View style={styles.modalBackdrop}>
          <View
            style={[
              styles.modalCard,
              {
                backgroundColor: theme.colors.surface,
                borderColor: theme.colors.border,
                borderRadius: theme.radii.lg,
                padding: theme.spacing.xl,
              },
            ]}
          >
            {activeItem ? (
              <>
                <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
                  {t('permissions.dialogTitle', { name: activeItem.title })}
                </Text>
                <Text
                  style={[
                    theme.typography.body,
                    { color: theme.colors.textMuted, marginTop: theme.spacing.sm },
                  ]}
                >
                  {activeItem.desc}
                </Text>
                {Platform.OS === 'web' ? (
                  <Text
                    style={[
                      theme.typography.caption,
                      { color: theme.colors.textMuted, marginTop: theme.spacing.sm },
                    ]}
                  >
                    {t('permissions.webFallbackNote')}
                  </Text>
                ) : null}

                <View style={[styles.modalActions, { marginTop: theme.spacing.lg }]}>
                  <Pressable
                    accessibilityRole="button"
                    onPress={() => setActivePrompt(null)}
                    disabled={requesting}
                    style={[
                      styles.modalBtn,
                      {
                        borderColor: theme.colors.border,
                        borderWidth: 1,
                        borderRadius: theme.radii.md,
                      },
                    ]}
                  >
                    <Text style={[theme.typography.label, { color: theme.colors.text }]}>
                      {t('common.notNow')}
                    </Text>
                  </Pressable>
                  <Pressable
                    testID="permission-dialog-allow"
                    accessibilityRole="button"
                    disabled={requesting}
                    onPress={() => void requestPermission(activeItem.kind)}
                    style={[
                      styles.modalBtn,
                      {
                        backgroundColor: theme.colors.primary,
                        borderRadius: theme.radii.md,
                      },
                    ]}
                  >
                    <Text style={[theme.typography.label, { color: theme.colors.primaryText }]}>
                      {t('common.allow')}
                    </Text>
                  </Pressable>
                </View>
              </>
            ) : null}
          </View>
        </View>
      </Modal>
    </View>
  );
}

const styles = StyleSheet.create({
  row: {
    borderWidth: 1,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 12,
  },
  rowText: {
    flex: 1,
  },
  enableBtn: {
    alignItems: 'center',
    justifyContent: 'center',
  },
  modalBackdrop: {
    flex: 1,
    backgroundColor: 'rgba(0,0,0,0.45)',
    justifyContent: 'center',
    alignItems: 'center',
    padding: 20,
  },
  modalCard: {
    width: '100%',
    maxWidth: 400,
    borderWidth: 1,
  },
  modalActions: {
    flexDirection: 'row',
    justifyContent: 'flex-end',
    gap: 10,
  },
  modalBtn: {
    paddingVertical: 10,
    paddingHorizontal: 16,
    alignItems: 'center',
  },
});
