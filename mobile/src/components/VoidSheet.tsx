import React, { useEffect, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import Sheet from './Sheet';
import { Banner, Field, OutlineDangerButton, TextField } from './ui';
import { api } from '../api/client';
import { readApiError } from '../api/errors';
import { typeLabel } from '../constants/transactionTypes';
import { colors, radii, spacing } from '../theme/tokens';
import { N, formatTime } from '../utils/format';
import type { Transaction } from '../types/api';

/**
 * Void confirm — port of VoidEntryModal.vue: POST /transactions/{id}/void/ {reason}. The entry
 * stays in the ledger, marked voided, for audit. Only mount it for an entry the Owner may void
 * (any that isn't already voided); the server enforces the rule either way.
 */
export default function VoidSheet({
  transaction,
  playerName,
  onClose,
  onVoided,
}: {
  transaction: Transaction | null;
  playerName?: string;
  onClose: () => void;
  onVoided: () => void;
}) {
  const [reason, setReason] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (transaction) {
      setReason('');
      setError(null);
    }
  }, [transaction?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  async function submit() {
    if (!transaction || !reason.trim() || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      await api.post(`/transactions/${transaction.id}/void/`, { reason: reason.trim() });
      onVoided();
    } catch (err) {
      setError(readApiError(err, 'Could not void this entry.').message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Sheet
      visible={!!transaction}
      title="Void this entry?"
      subtitle="It stays visible in the ledger, marked voided, for audit — it isn't deleted."
      busy={submitting}
      onClose={onClose}
    >
      {transaction ? (
        <>
          <View style={styles.summary}>
            <Text style={styles.summaryTitle}>
              {playerName ? `${playerName} · ` : ''}
              {typeLabel(transaction.type)}
            </Text>
            <Text style={styles.summaryMeta}>
              {N(transaction.amount)} · recorded {formatTime(transaction.created_at)}
              {transaction.recorded_by_name ? ` by ${transaction.recorded_by_name}` : ''}
            </Text>
          </View>
          <Field label="Reason" required>
            <TextField value={reason} onChangeText={setReason} placeholder="Why is this being voided?" multiline />
          </Field>
          {error ? <Banner tone="danger">{error}</Banner> : null}
          <OutlineDangerButton title={submitting ? 'Voiding…' : 'Void entry'} onPress={submit} disabled={!reason.trim() || submitting} />
        </>
      ) : null}
    </Sheet>
  );
}

const styles = StyleSheet.create({
  summary: {
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.bg,
    borderRadius: radii.sm,
    padding: spacing.md,
    marginBottom: spacing.lg,
  },
  summaryTitle: { fontSize: 13.5, fontWeight: '600', color: colors.textPrimary },
  summaryMeta: { fontSize: 12, color: colors.textTertiary, marginTop: 2, fontVariant: ['tabular-nums'] },
});
