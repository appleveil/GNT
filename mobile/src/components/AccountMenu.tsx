import React, { useState } from 'react';
import { Modal, Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import ChangePasswordSheet from './ChangePasswordSheet';
import { colors, radii, spacing } from '../theme/tokens';

/**
 * Standard account menu: a round initials button that opens a dropdown with the
 * signed-in name and role, then Activity log, Settings and Log out. Tapping outside closes it.
 */
function initials(name: string) {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return '?';
  return (parts[0][0] + (parts.length > 1 ? parts[parts.length - 1][0] : '')).toUpperCase();
}

import { useFeatures } from '../hooks/useFeatures';

export default function AccountMenu({
  name,
  roleLabel,
  onActivityLog,
  onSettings,
  onLogout,
}: {
  name: string;
  roleLabel: string;
  onActivityLog: () => void;
  onSettings: () => void;
  onLogout: () => void;
}) {
  const [open, setOpen] = useState(false);
  const { featureOn } = useFeatures();
  const [changingPassword, setChangingPassword] = useState(false);
  const insets = useSafeAreaInsets();

  function choose(fn: () => void) {
    setOpen(false);
    fn();
  }

  return (
    <>
      <Pressable
        onPress={() => setOpen(true)}
        accessibilityRole="button"
        accessibilityLabel="Account menu"
        hitSlop={8}
        style={styles.button}
      >
        <Text style={styles.initials}>{initials(name)}</Text>
      </Pressable>

      <Modal visible={open} transparent animationType="fade" onRequestClose={() => setOpen(false)}>
        <Pressable style={styles.backdrop} onPress={() => setOpen(false)}>
          <View style={[styles.menu, { top: insets.top + spacing.lg + 44 }]}>
            <View style={styles.who}>
              <Text style={styles.name} numberOfLines={1}>
                {name}
              </Text>
              <Text style={styles.role}>{roleLabel}</Text>
            </View>
            {featureOn('activity_log') && (
              <Pressable style={styles.item} onPress={() => choose(onActivityLog)}>
                <Text style={styles.itemText}>Activity log</Text>
              </Pressable>
            )}
            <Pressable style={[styles.item, styles.itemBorder]} onPress={() => choose(onSettings)}>
              <Text style={styles.itemText}>Settings</Text>
            </Pressable>
            <Pressable style={[styles.item, styles.itemBorder]} onPress={() => choose(() => setChangingPassword(true))}>
              <Text style={styles.itemText}>Change password</Text>
            </Pressable>
            <Pressable style={[styles.item, styles.itemBorder]} onPress={() => choose(onLogout)}>
              <Text style={[styles.itemText, { color: colors.dangerText }]}>Log out</Text>
            </Pressable>
          </View>
        </Pressable>
      </Modal>
      <ChangePasswordSheet visible={changingPassword} onClose={() => setChangingPassword(false)} />
    </>
  );
}

const styles = StyleSheet.create({
  button: {
    width: 40,
    height: 40,
    borderRadius: 20,
    backgroundColor: colors.accentBg,
    alignItems: 'center',
    justifyContent: 'center',
  },
  initials: { fontSize: 14, fontWeight: '700', color: colors.accentText },
  backdrop: { flex: 1, backgroundColor: 'rgba(20, 25, 32, 0.25)' },
  menu: {
    position: 'absolute',
    right: spacing.lg,
    minWidth: 210,
    backgroundColor: colors.surface,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    elevation: 8,
    shadowColor: '#000',
    shadowOpacity: 0.15,
    shadowRadius: 12,
    shadowOffset: { width: 0, height: 4 },
  },
  who: { paddingHorizontal: spacing.lg, paddingVertical: spacing.md, borderBottomWidth: 1, borderBottomColor: colors.border },
  name: { fontSize: 14, fontWeight: '700', color: colors.textPrimary },
  role: { fontSize: 12, color: colors.textSecondary, marginTop: 2 },
  item: { paddingHorizontal: spacing.lg, paddingVertical: spacing.md + 2 },
  itemBorder: { borderTopWidth: 1, borderTopColor: colors.border },
  itemText: { fontSize: 14.5, fontWeight: '600', color: colors.textPrimary },
});
