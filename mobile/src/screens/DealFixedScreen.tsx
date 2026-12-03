import React, { useState } from 'react';
import { Alert, Pressable, StyleSheet, Text } from 'react-native';
import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import Page from '../components/Page';
import { Banner, Card, Field, MoneyInput, PrimaryButton, TextField } from '../components/ui';
import { api } from '../api/client';
import { readApiError } from '../api/errors';
import { useApi } from '../hooks/useApi';
import type { DealsStackParamList } from '../navigation/types';
import { colors, spacing } from '../theme/tokens';
import { formatAmountForDisplay, parseAmountInput } from '../utils/amount';
import { N } from '../utils/format';
import type { GameDay, Player } from '../types/api';

/**
 * Fixed write-off — port of DealFixedView.vue: POST /transactions/ {type:
 * WRITE_OFF}. Reduces a player's outstanding debt by a fixed amount; the server
 * caps it at the debt and requires a reason. It's attached to the open game-day
 * if there is one (otherwise it lands on Outstanding). Can't be reversed.
 */
export default function DealFixedScreen({ route, navigation }: NativeStackScreenProps<DealsStackParamList, 'DealFixed'>) {
  const { playerId } = route.params;
  const player = useApi<Player>(`/players/${playerId}/`);
  const openDays = useApi<GameDay[]>('/game-days/', { status: 'OPEN' });

  const [amount, setAmount] = useState('');
  const [reason, setReason] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const p = player.data;
  const outstanding = p ? Math.max(-Number(p.balance), 0) : 0;
  const amt = Number(amount || 0);
  const amountError = !amount ? null : amt <= 0 ? 'Enter an amount greater than zero.' : amt > outstanding ? "Can't enter more than the outstanding balance." : null;
  const canSubmit = !!p && outstanding > 0 && amt > 0 && !amountError && !!reason.trim();

  function confirm() {
    if (!p || !canSubmit || submitting) return;
    Alert.alert('Apply write-off?', `${N(amt)} will be cleared from ${p.display_name}'s outstanding balance. This can't be reversed.`, [
      { text: 'Cancel', style: 'cancel' },
      { text: 'Apply', style: 'destructive', onPress: submit },
    ]);
  }

  async function submit() {
    if (!p) return;
    setSubmitting(true);
    setError(null);
    try {
      const openDay = openDays.data?.[0];
      await api.post('/transactions/', {
        type: 'WRITE_OFF',
        player: p.id,
        amount: String(amt),
        notes: reason.trim(),
        ...(openDay ? { game_day: openDay.id } : {}),
      });
      Alert.alert('Done', `${N(amt)} cleared from ${p.display_name}'s outstanding balance.`);
      navigation.goBack();
    } catch (err) {
      setError(readApiError(err, 'Could not apply the write-off.').message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Page underHeader loading={player.loading && !p} error={player.error}>
      {p ? (
        <>
          <Text style={styles.title}>Fixed write-off</Text>
          <Text style={styles.sub}>
            {p.display_name} · {p.account_code}
          </Text>

          <Card style={styles.balanceCard}>
            <Text style={styles.balanceLabel}>Outstanding</Text>
            <Text style={[styles.balance, outstanding > 0 && { color: colors.dangerText }]}>{N(outstanding)}</Text>
          </Card>

          <Field label="Clear balance by" required error={amountError ?? undefined}>
            <MoneyInput
              value={formatAmountForDisplay(amount)}
              onChangeText={(v) => setAmount(parseAmountInput(v))}
              placeholder="0"
              keyboardType="number-pad"
            />
          </Field>
          <Pressable onPress={() => setAmount(String(outstanding))} style={{ marginBottom: spacing.lg }}>
            <Text style={styles.link}>Clear all ({N(outstanding)})</Text>
          </Pressable>

          <Field label="Reason" required>
            <TextField value={reason} onChangeText={setReason} placeholder="Why is this being written off?" multiline />
          </Field>

          <Banner tone="warn">This can't be reversed once submitted.</Banner>
          {error ? <Banner tone="danger">{error}</Banner> : null}

          <PrimaryButton title="Apply write-off" onPress={confirm} disabled={!canSubmit} loading={submitting} />
        </>
      ) : null}
    </Page>
  );
}

const styles = StyleSheet.create({
  title: { fontSize: 22, fontWeight: '700', color: colors.textPrimary },
  sub: { fontSize: 12.5, color: colors.textSecondary, marginTop: 2, marginBottom: spacing.lg },
  balanceCard: { alignItems: 'center', paddingVertical: spacing.xl },
  balanceLabel: { fontSize: 11, fontWeight: '700', letterSpacing: 0.5, textTransform: 'uppercase', color: colors.textSecondary, marginBottom: 6 },
  balance: { fontSize: 30, fontWeight: '700', color: colors.textPrimary, fontVariant: ['tabular-nums'] },
  link: { fontSize: 13, fontWeight: '700', color: colors.accentText },
});
