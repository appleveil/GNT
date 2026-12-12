import React, { useEffect, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import Sheet from './Sheet';
import { Banner, PrimaryButton, TextField } from './ui';
import { api, getRefreshToken } from '../api/client';
import { readApiError } from '../api/errors';
import { colors, spacing } from '../theme/tokens';

/**
 * Change your own password — POST /auth/change-password/ (added 2026-12-12). Sends the current
 * refresh token so this device stays signed in while the server signs out every other one.
 */
export default function ChangePasswordSheet({ visible, onClose }: { visible: boolean; onClose: () => void }) {
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [confirm, setConfirm] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  useEffect(() => {
    if (visible) {
      setCurrent('');
      setNext('');
      setConfirm('');
      setError(null);
      setDone(false);
    }
  }, [visible]);

  async function submit() {
    if (submitting) return;
    if (!current || !next) return setError('Fill in every field.');
    if (next !== confirm) return setError('The new passwords do not match.');
    setSubmitting(true);
    setError(null);
    try {
      const refresh = await getRefreshToken();
      await api.post('/auth/change-password/', {
        current_password: current,
        new_password: next,
        refresh: refresh ?? undefined,
      });
      setDone(true);
    } catch (err) {
      setError(readApiError(err, 'Could not change the password.').message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Sheet visible={visible} title="Change password" busy={submitting} onClose={onClose}>
      {done ? (
        <View style={styles.gap}>
          <Text style={styles.ok}>Password changed.</Text>
          <PrimaryButton title="Done" onPress={onClose} />
        </View>
      ) : (
        <View style={styles.gap}>
          <TextField value={current} onChangeText={setCurrent} placeholder="Current password" secureTextEntry autoCapitalize="none" autoComplete="current-password" />
          <TextField value={next} onChangeText={setNext} placeholder="New password" secureTextEntry autoCapitalize="none" autoComplete="new-password" />
          <TextField value={confirm} onChangeText={setConfirm} placeholder="Confirm new password" secureTextEntry autoCapitalize="none" autoComplete="new-password" onSubmitEditing={submit} />
          {error ? <Banner tone="danger">{error}</Banner> : null}
          <PrimaryButton title="Change password" onPress={submit} loading={submitting} />
        </View>
      )}
    </Sheet>
  );
}

const styles = StyleSheet.create({
  gap: { gap: spacing.md, marginTop: spacing.md },
  ok: { fontSize: 15, fontWeight: '600', color: colors.textPrimary, textAlign: 'center' },
});
