import React, { useMemo, useState } from 'react';
import { Alert, Pressable, StyleSheet, Text, View } from 'react-native';
import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import Page from '../components/Page';
import Sheet from '../components/Sheet';
import { Banner, Card, Field, MoneyInput, PrimaryButton, TextField } from '../components/ui';
import { api } from '../api/client';
import { readApiError } from '../api/errors';
import { useApi } from '../hooks/useApi';
import type { DealsStackParamList } from '../navigation/types';
import { colors, radii, spacing } from '../theme/tokens';
import { formatAmountForDisplay, parseAmountInput } from '../utils/amount';
import { N } from '../utils/format';
import type { Player } from '../types/api';

/**
 * Transfer — port of DealTransferView.vue: POST /deals/transfer/ moves part of
 * one player's positive balance to another player (a linked DEAL_TRANSFER_OUT/IN
 * pair, always on Outstanding — no game-day). The recipient is chosen from a
 * searchable sheet; amount can't exceed the available balance and a reason is
 * required.
 */
export default function DealTransferScreen({ route, navigation }: NativeStackScreenProps<DealsStackParamList, 'DealTransfer'>) {
  const { playerId } = route.params;
  const player = useApi<Player>(`/players/${playerId}/`);
  const everyone = useApi<Player[]>('/players/');

  const [target, setTarget] = useState<Player | null>(null);
  const [picking, setPicking] = useState(false);
  const [search, setSearch] = useState('');
  const [amount, setAmount] = useState('');
  const [reason, setReason] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const p = player.data;
  const available = p ? Math.max(Number(p.balance), 0) : 0;
  const amt = Number(amount || 0);
  const amountError = !amount ? null : amt <= 0 ? 'Enter an amount greater than zero.' : amt > available ? "Can't exceed the available balance." : null;
  const canSubmit = !!target && amt > 0 && !amountError && !!reason.trim();

  const candidates = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (everyone.data ?? []).filter((x) => x.id !== playerId && (!q || x.display_name.toLowerCase().includes(q)));
  }, [everyone.data, playerId, search]);

  function confirm() {
    if (!p || !target || !canSubmit || submitting) return;
    Alert.alert('Transfer?', `${N(amt)} will move from ${p.display_name} to ${target.display_name}.`, [
      { text: 'Cancel', style: 'cancel' },
      { text: 'Transfer', onPress: submit },
    ]);
  }

  async function submit() {
    if (!p || !target) return;
    setSubmitting(true);
    setError(null);
    try {
      await api.post('/deals/transfer/', {
        source_player: p.id,
        destination_player: target.id,
        amount: String(amt),
        reason: reason.trim(),
      });
      Alert.alert('Done', `${N(amt)} moved from ${p.display_name} to ${target.display_name}.`);
      navigation.goBack();
    } catch (err) {
      setError(readApiError(err, 'Could not complete the transfer.').message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Page underHeader loading={(player.loading && !p) || (everyone.loading && !everyone.data)} error={player.error || everyone.error}>
      {p ? (
        <>
          <Text style={styles.title}>Transfer</Text>
          <Text style={styles.sub}>
            From {p.display_name} · {p.account_code}
          </Text>

          {available <= 0 ? (
            <Banner tone="danger">{p.display_name} has no available balance — a Transfer requires a positive balance to give away.</Banner>
          ) : (
            <>
              <Card style={styles.balanceCard}>
                <Text style={styles.balanceLabel}>Available to transfer</Text>
                <Text style={styles.balance}>{N(available)}</Text>
              </Card>

              <Field label="Transfer to" required>
                <Pressable style={styles.picker} onPress={() => setPicking(true)}>
                  <Text style={target ? styles.pickerText : styles.pickerPlaceholder}>{target ? target.display_name : 'Choose a player…'}</Text>
                  <Text style={styles.chevron}>▾</Text>
                </Pressable>
              </Field>

              <Field label="Amount" required error={amountError ?? undefined}>
                <MoneyInput
                  value={formatAmountForDisplay(amount)}
                  onChangeText={(v) => setAmount(parseAmountInput(v))}
                  placeholder="0"
                  keyboardType="number-pad"
                />
              </Field>

              <Field label="Reason" required>
                <TextField value={reason} onChangeText={setReason} placeholder="Why is this being transferred?" multiline />
              </Field>

              {error ? <Banner tone="danger">{error}</Banner> : null}
              <PrimaryButton title="Transfer" onPress={confirm} disabled={!canSubmit} loading={submitting} />
            </>
          )}

          <Sheet visible={picking} title="Transfer to" onClose={() => setPicking(false)}>
            <View style={{ marginVertical: spacing.md }}>
              <TextField value={search} onChangeText={setSearch} placeholder="Search players…" autoCapitalize="none" />
            </View>
            {!candidates.length ? <Text style={styles.muted}>No players match.</Text> : null}
            {candidates.map((c) => (
              <Pressable
                key={c.id}
                style={[styles.option, target?.id === c.id && styles.optionOn]}
                onPress={() => {
                  setTarget(c);
                  setPicking(false);
                  setSearch('');
                }}
              >
                <Text style={styles.optionName}>{c.display_name}</Text>
                <Text
                  style={[
                    styles.optionMoney,
                    Number(c.balance) > 0 && { color: colors.successText },
                    Number(c.balance) < 0 && { color: colors.dangerText },
                  ]}
                >
                  {N(c.balance)}
                </Text>
              </Pressable>
            ))}
          </Sheet>
        </>
      ) : null}
    </Page>
  );
}

const styles = StyleSheet.create({
  title: { fontSize: 22, fontWeight: '700', color: colors.textPrimary },
  sub: { fontSize: 12.5, color: colors.textSecondary, marginTop: 2, marginBottom: spacing.lg },
  muted: { fontSize: 13, color: colors.textSecondary },
  balanceCard: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingVertical: spacing.lg },
  balanceLabel: { fontSize: 12, fontWeight: '600', color: colors.textSecondary },
  balance: { fontSize: 19, fontWeight: '700', color: colors.successText, fontVariant: ['tabular-nums'] },
  picker: {
    flexDirection: 'row',
    alignItems: 'center',
    height: 52,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    borderRadius: radii.md,
    backgroundColor: colors.surface,
    paddingHorizontal: spacing.md,
  },
  pickerText: { flex: 1, fontSize: 15, color: colors.textPrimary },
  pickerPlaceholder: { flex: 1, fontSize: 15, color: colors.textTertiary },
  chevron: { color: colors.textSecondary, fontSize: 14 },
  option: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    borderWidth: 1.5,
    borderColor: colors.border,
    borderRadius: radii.sm,
    padding: spacing.md,
    marginBottom: spacing.sm,
  },
  optionOn: { borderColor: colors.accent, backgroundColor: colors.accentBg },
  optionName: { fontSize: 14, fontWeight: '600', color: colors.textPrimary },
  optionMoney: { fontSize: 13, fontWeight: '600', color: colors.textSecondary, fontVariant: ['tabular-nums'] },
});
