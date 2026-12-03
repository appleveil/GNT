import React, { useEffect, useState } from 'react';
import { Alert, Pressable, StyleSheet, Text, View } from 'react-native';
import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import Badge from '../components/Badge';
import BankAccountSheet from '../components/BankAccountSheet';
import Page from '../components/Page';
import { Banner, Card, Field, LinkButton, MoneyInput, PrimaryButton } from '../components/ui';
import { api } from '../api/client';
import { readApiError } from '../api/errors';
import { useApi } from '../hooks/useApi';
import type { PlayersStackParamList } from '../navigation/types';
import { usePayoutBadge } from '../state/PayoutBadge';
import { colors, radii, spacing } from '../theme/tokens';
import { formatAmountForDisplay, parseAmountInput } from '../utils/amount';
import { N } from '../utils/format';
import type { Player } from '../types/api';

/**
 * Owner "Payout" — port of PlayerPayoutView.vue. POST /transactions/direct-payout/:
 * no game-day, capped at the player's lifetime balance, and the Owner picks how
 * much to send. Sending asks for confirmation first (it moves real money). If
 * the player has no default bank account, the bank sheet opens and the payout
 * is retried automatically once one is added.
 */
export default function PlayerPayoutScreen({ route, navigation }: NativeStackScreenProps<PlayersStackParamList, 'PlayerPayout'>) {
  const { playerId } = route.params;
  const player = useApi<Player>(`/players/${playerId}/`);
  const badge = usePayoutBadge();

  const [amount, setAmount] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [bankOpen, setBankOpen] = useState(false);
  const [retryAfterBank, setRetryAfterBank] = useState(false);

  const p = player.data;
  const available = p ? Math.max(Number(p.balance), 0) : 0;
  const hasDefaultBank = !!p?.bank_accounts?.some((b) => b.is_default);
  const amt = Number(amount || 0);
  const validation = amt <= 0 ? 'Enter an amount.' : amt > available ? `Can't exceed what's owed (${N(available)}).` : null;

  function submit() {
    if (!p || validation || submitting) return;
    if (!hasDefaultBank) {
      setRetryAfterBank(true);
      setBankOpen(true);
      return;
    }
    Alert.alert('Send payout?', `${N(amt)} will be sent to ${p.display_name}.`, [
      { text: 'Cancel', style: 'cancel' },
      { text: 'Send', onPress: send },
    ]);
  }

  async function send() {
    if (!p) return;
    setSubmitting(true);
    setError(null);
    try {
      const txn = await api.post<{ status: string }>('/transactions/direct-payout/', { player: p.id, amount });
      badge.refresh(); // a non-auto-approved payout adds to the Payouts tab badge
      Alert.alert(
        'Payout done',
        `Payout of ${N(amt)} ${txn.status === 'APPROVED' ? 'sent to' : 'requested for'} ${p.display_name}.`,
      );
      navigation.goBack();
    } catch (err) {
      setError(readApiError(err, 'Could not send this payout.').message);
    } finally {
      setSubmitting(false);
    }
  }

  // After a bank account is added from a submit attempt, carry on with the payout.
  useEffect(() => {
    if (retryAfterBank && hasDefaultBank && !bankOpen) {
      setRetryAfterBank(false);
      submit();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [retryAfterBank, hasDefaultBank, bankOpen]);

  return (
    <Page
      underHeader
      subtitle={p ? `${p.display_name} · ${p.account_code}` : undefined}
      loading={player.loading && !p}
      error={player.error}
      refreshing={player.refreshing}
      onRefresh={player.refresh}
    >
      {p ? (
        <>
          <Card>
            <View style={styles.available}>
              <Text style={styles.availableLabel}>Owed to {p.display_name}</Text>
              <Text style={styles.availableAmount}>{N(available)}</Text>
            </View>

            {!available ? (
              <Text style={styles.muted}>Nothing currently owed to {p.display_name}.</Text>
            ) : (
              <>
                <Field label="Amount to send" error={amount && validation ? validation : undefined}>
                  <MoneyInput
                    value={formatAmountForDisplay(amount)}
                    onChangeText={(v) => setAmount(parseAmountInput(v))}
                    placeholder="0"
                    keyboardType="number-pad"
                  />
                </Field>
                <Pressable onPress={() => setAmount(String(available))} style={{ marginBottom: spacing.lg }}>
                  <Text style={styles.all}>Send all ({N(available)})</Text>
                </Pressable>
                {error ? <Banner tone="danger">{error}</Banner> : null}
                <PrimaryButton title="Send payout" onPress={submit} disabled={!!validation} loading={submitting} />
              </>
            )}
          </Card>

          <Card>
            <View style={styles.bankHead}>
              <Text style={styles.sectionTitle}>Receiving bank accounts</Text>
              <LinkButton
                title={p.bank_accounts.length ? 'Manage' : '+ Add'}
                onPress={() => {
                  setRetryAfterBank(false);
                  setBankOpen(true);
                }}
              />
            </View>
            {p.bank_accounts.map((b) => (
              <View key={b.id} style={styles.bankRow}>
                <View style={{ flex: 1 }}>
                  <Text style={styles.bankName}>
                    {b.bank_name} · {b.account_number}
                  </Text>
                  <Text style={styles.bankSub}>{b.account_name}</Text>
                </View>
                {b.is_default ? <Badge label="default" tone="success" /> : null}
              </View>
            ))}
            {!p.bank_accounts.length ? <Text style={styles.muted}>No bank accounts on file.</Text> : null}
          </Card>
        </>
      ) : null}

      <BankAccountSheet visible={bankOpen} player={p} onClose={() => setBankOpen(false)} onChanged={player.reload} />
    </Page>
  );
}

const styles = StyleSheet.create({
  muted: { fontSize: 13, color: colors.textSecondary },
  available: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    borderWidth: 1,
    borderStyle: 'dashed',
    borderColor: colors.borderStrong,
    backgroundColor: colors.disabledSurface,
    borderRadius: radii.sm,
    padding: spacing.md,
    marginBottom: spacing.lg,
  },
  availableLabel: { fontSize: 12.5, color: colors.textSecondary, flex: 1 },
  availableAmount: { fontSize: 16, fontWeight: '700', color: colors.successText, fontVariant: ['tabular-nums'] },
  all: { fontSize: 13, fontWeight: '700', color: colors.accentText },
  bankHead: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginBottom: spacing.sm },
  sectionTitle: { fontSize: 14, fontWeight: '700', color: colors.textPrimary },
  bankRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
    paddingVertical: spacing.md,
    borderTopWidth: 1,
    borderTopColor: colors.border,
  },
  bankName: { fontSize: 13.5, fontWeight: '600', color: colors.textPrimary },
  bankSub: { fontSize: 11.5, color: colors.textSecondary, marginTop: 2 },
});
