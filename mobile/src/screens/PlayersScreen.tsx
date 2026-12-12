import React, { useEffect, useMemo, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import Badge from '../components/Badge';
import Page from '../components/Page';
import Sheet from '../components/Sheet';
import { Banner, Card, Field, MoneyInput, OutlineDangerButton, PrimaryButton, SegmentedControl, TextField } from '../components/ui';
import { api } from '../api/client';
import { readApiError } from '../api/errors';
import { useFeatures } from '../hooks/useFeatures';
import { useApi } from '../hooks/useApi';
import type { PlayersStackParamList } from '../navigation/types';
import { colors, radii, spacing } from '../theme/tokens';
import { formatAmountForDisplay, parseAmountInput } from '../utils/amount';
import { N } from '../utils/format';
import type { Player } from '../types/api';

/**
 * Players roster — port of frontend/src/views/accountant/RosterListView.vue.
 * Tap a row for its actions (View ledger / Credit limit / Payout). "Deal" joins
 * the sheet when the Deals screens land. 🤝 = active Stake/Profit Split deal,
 * 🏦 = a bank account on file.
 */
export default function PlayersScreen() {
  const { featureOn } = useFeatures();
  const nav = useNavigation<NativeStackNavigationProp<PlayersStackParamList>>();
  const players = useApi<Player[]>('/players/');
  const deals = useApi<{ player: number }[]>('/deals/profit-split/active/');

  const [search, setSearch] = useState('');
  const [selected, setSelected] = useState<Player | null>(null);
  const [limitFor, setLimitFor] = useState<Player | null>(null);
  const [limit, setLimit] = useState('');
  const [saving, setSaving] = useState(false);
  const [limitError, setLimitError] = useState<string | null>(null);

  // "Payment received" — a payment that arrived outside any game-day (game_day: null).
  type Method = 'PAYMENT_CASH' | 'PAYMENT_TRANSFER' | 'PAYMENT_POS';
  const [payFor, setPayFor] = useState<Player | null>(null);
  const [payMethod, setPayMethod] = useState<Method>('PAYMENT_TRANSFER');
  const [payAmount, setPayAmount] = useState('');
  const [payNotes, setPayNotes] = useState('');
  const [paying, setPaying] = useState(false);
  const [payError, setPayError] = useState<string | null>(null);
  // Club bank the Transfer/POS payment landed in (picker shows once the Owner has added one).
  type ClubBank = { id: number; bank_name: string; account_number: string; for_transfer: boolean; for_pos: boolean; is_active: boolean };
  const clubBanks = useApi<ClubBank[]>('/club-bank-accounts/');
  const [payBank, setPayBank] = useState<string>('');
  const bankOptions = useMemo(() => {
    const flag = payMethod === 'PAYMENT_TRANSFER' ? 'for_transfer' : payMethod === 'PAYMENT_POS' ? 'for_pos' : null;
    const rows = Array.isArray(clubBanks.data) ? clubBanks.data : [];
    return flag ? rows.filter((b) => b.is_active && b[flag]) : [];
  }, [clubBanks.data, payMethod]);
  useEffect(() => {
    setPayBank((cur) => (bankOptions.some((b) => String(b.id) === cur) ? cur : bankOptions.length === 1 ? String(bankOptions[0].id) : ''));
  }, [bankOptions]);

  const dealIds = useMemo(() => new Set((deals.data ?? []).map((d) => d.player)), [deals.data]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    const all = players.data ?? [];
    if (!q) return all;
    return all.filter((p) => (p.account_codes ?? [p.account_code]).some((c) => c.toLowerCase().includes(q)) || p.display_name.toLowerCase().includes(q) || (p.card_number ?? '').toLowerCase().includes(q));
  }, [players.data, search]);

  function openLimit(p: Player) {
    setSelected(null);
    setLimit(p.chips_limit != null ? String(Math.round(Number(p.chips_limit))) : '');
    setLimitError(null);
    setLimitFor(p);
  }

  function openPayment(p: Player) {
    setSelected(null);
    setPayMethod('PAYMENT_TRANSFER');
    setPayAmount('');
    setPayNotes('');
    setPayError(null);
    setPayFor(p);
  }

  async function savePayment() {
    if (!payFor || paying || !(Number(payAmount) > 0)) return;
    if (bankOptions.length && !payBank) {
      setPayError('Select the bank for this payment.');
      return;
    }
    setPaying(true);
    setPayError(null);
    try {
      await api.post('/transactions/', {
        game_day: null,
        player: payFor.id,
        type: payMethod,
        amount: String(Math.round(Number(payAmount))),
        notes: payNotes,
        ...(bankOptions.length ? { received_into: Number(payBank) } : {}),
      });
      setPayFor(null);
      players.reload();
    } catch (err) {
      setPayError(readApiError(err, 'Could not record this payment.').message);
    } finally {
      setPaying(false);
    }
  }

  async function saveLimit() {
    if (!limitFor || saving) return;
    setSaving(true);
    setLimitError(null);
    try {
      await api.patch(`/players/${limitFor.id}/`, { chips_limit: limit === '' ? null : limit });
      setLimitFor(null);
      players.reload();
    } catch (err) {
      setLimitError(readApiError(err, 'Could not update the credit limit.').message);
    } finally {
      setSaving(false);
    }
  }

  const balance = (p: Player) => Number(p.balance);

  return (
    <Page
      title="Players"
      subtitle="Full roster — lifetime balance across every game-day."
      loading={players.loading && !players.data}
      error={players.error}
      refreshing={players.refreshing}
      onRefresh={() => {
        players.refresh();
        deals.reload();
      }}
    >
      <View style={{ marginBottom: spacing.lg }}>
        <TextField value={search} onChangeText={setSearch} placeholder="Search by name or account code…" autoCapitalize="none" />
      </View>

      <Card>
        {!filtered.length ? <Text style={styles.muted}>No players match.</Text> : null}
        {filtered.map((p, i) => (
          <Pressable key={p.id} onPress={() => setSelected(p)} style={[styles.row, i > 0 && styles.rowBorder]}>
            <View style={{ flex: 1 }}>
              <Text style={styles.name}>
                {p.display_name}
                {dealIds.has(p.id) ? '  🤝' : ''}
                {p.bank_accounts?.length ? '  🏦' : ''}
              </Text>
              <Text style={styles.sub}>
                {p.account_code}
                {p.chips_limit != null ? ` · Credit limit ${N(p.chips_limit)}` : ''}
              </Text>
              {!p.is_active ? (
                <View style={{ marginTop: 4 }}>
                  <Badge label="inactive" tone="neutral" />
                </View>
              ) : null}
            </View>
            <Text style={[styles.money, balance(p) > 0 && { color: colors.successText }, balance(p) < 0 && { color: colors.dangerText }]}>
              {N(p.balance)}
            </Text>
          </Pressable>
        ))}
      </Card>

      <Sheet
        visible={selected !== null}
        title={selected?.display_name ?? ''}
        subtitle={selected ? `${selected.account_code} · Balance ${N(selected.balance)}` : undefined}
        onClose={() => setSelected(null)}
      >
        {selected ? (
          <View style={{ gap: spacing.md }}>
            <PrimaryButton
              title="View ledger"
              onPress={() => {
                const id = selected.id;
                setSelected(null);
                nav.navigate('PlayerLedger', { playerId: id });
              }}
            />
            {featureOn('deals') && (
              <Pressable
                style={styles.secondary}
                onPress={() => {
                  const id = selected.id;
                  setSelected(null);
                  // Pushed onto the Players stack (not the Deals tab), so Back returns here.
                  nav.navigate('DealPicker', { playerId: id });
                }}
              >
                <Text style={styles.secondaryText}>Deal</Text>
              </Pressable>
            )}
            <Pressable style={styles.secondary} onPress={() => openPayment(selected)}>
              <Text style={styles.secondaryText}>Payment received</Text>
            </Pressable>
            <OutlineDangerButton
              title={balance(selected) > 0 ? 'Payout' : 'Payout (nothing owed to this player)'}
              disabled={!(balance(selected) > 0)}
              onPress={() => {
                const id = selected.id;
                setSelected(null);
                nav.navigate('PlayerPayout', { playerId: id });
              }}
            />
            <Pressable style={styles.secondary} onPress={() => openLimit(selected)}>
              <Text style={styles.secondaryText}>Credit limit</Text>
            </Pressable>
          </View>
        ) : null}
      </Sheet>

      <Sheet
        visible={payFor !== null}
        title={payFor ? `${payFor.display_name} — payment received` : ''}
        subtitle="Recorded outside a game-day — it appears in the Off-table ledger."
        busy={paying}
        onClose={() => setPayFor(null)}
      >
        <View style={{ gap: spacing.md }}>
          <SegmentedControl<Method>
            options={[
              { label: 'Cash', value: 'PAYMENT_CASH' },
              { label: 'Transfer', value: 'PAYMENT_TRANSFER' },
              { label: 'POS', value: 'PAYMENT_POS' },
            ]}
            value={payMethod}
            onChange={setPayMethod}
          />
          {bankOptions.length ? (
            <Field label={payMethod === 'PAYMENT_POS' ? 'Bank that operated the POS' : 'Bank transferred to'}>
              <SegmentedControl<string>
                options={bankOptions.map((b) => ({ label: `${b.bank_name} ${b.account_number.slice(-4)}`, value: String(b.id) }))}
                value={payBank}
                onChange={setPayBank}
              />
            </Field>
          ) : null}
          <Field label="Amount (₦)">
            <MoneyInput
              value={formatAmountForDisplay(payAmount)}
              onChangeText={(v) => setPayAmount(parseAmountInput(v))}
              placeholder="0"
              keyboardType="number-pad"
            />
          </Field>
          <Field label="Note (optional)">
            <TextField value={payNotes} onChangeText={setPayNotes} />
          </Field>
          {payError ? <Banner tone="danger">{payError}</Banner> : null}
          <PrimaryButton title="Record payment" onPress={savePayment} loading={paying} disabled={!(Number(payAmount) > 0)} />
        </View>
      </Sheet>

      <Sheet
        visible={limitFor !== null}
        title={limitFor ? `${limitFor.display_name} — credit limit` : ''}
        subtitle="Max unpaid chips before settling up. Resets each game-day — not the same as a table's per-buy-in cap. Leave blank for no cap."
        busy={saving}
        onClose={() => setLimitFor(null)}
      >
        <Field label="Credit limit" error={limitError ?? undefined}>
          <MoneyInput
            value={formatAmountForDisplay(limit)}
            onChangeText={(v) => setLimit(parseAmountInput(v))}
            placeholder="No cap"
            keyboardType="number-pad"
          />
        </Field>
        <PrimaryButton title="Save" onPress={saveLimit} loading={saving} />
      </Sheet>
    </Page>
  );
}

const styles = StyleSheet.create({
  muted: { fontSize: 13, color: colors.textSecondary },
  row: { flexDirection: 'row', alignItems: 'center', gap: spacing.md, paddingVertical: spacing.md },
  rowBorder: { borderTopWidth: 1, borderTopColor: colors.border },
  name: { fontSize: 14.5, fontWeight: '600', color: colors.textPrimary },
  sub: { fontSize: 11.5, color: colors.textSecondary, marginTop: 2 },
  money: { fontSize: 14.5, fontWeight: '700', color: colors.textPrimary, fontVariant: ['tabular-nums'] },
  secondary: {
    height: 52,
    borderRadius: radii.md,
    borderWidth: 1.5,
    borderColor: colors.borderStrong,
    alignItems: 'center',
    justifyContent: 'center',
  },
  secondaryText: { color: colors.textPrimary, fontSize: 14, fontWeight: '600' },
});
