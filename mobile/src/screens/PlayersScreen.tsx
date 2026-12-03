import React, { useMemo, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { useNavigation, type NavigationProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import Badge from '../components/Badge';
import Page from '../components/Page';
import Sheet from '../components/Sheet';
import { Card, Field, MoneyInput, OutlineDangerButton, PrimaryButton, TextField } from '../components/ui';
import { api } from '../api/client';
import { readApiError } from '../api/errors';
import { useApi } from '../hooks/useApi';
import type { PlayersStackParamList, RootTabParamList } from '../navigation/types';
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
  const nav = useNavigation<NativeStackNavigationProp<PlayersStackParamList>>();
  const players = useApi<Player[]>('/players/');
  const deals = useApi<{ player: number }[]>('/deals/profit-split/active/');

  const [search, setSearch] = useState('');
  const [selected, setSelected] = useState<Player | null>(null);
  const [limitFor, setLimitFor] = useState<Player | null>(null);
  const [limit, setLimit] = useState('');
  const [saving, setSaving] = useState(false);
  const [limitError, setLimitError] = useState<string | null>(null);

  const dealIds = useMemo(() => new Set((deals.data ?? []).map((d) => d.player)), [deals.data]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    const all = players.data ?? [];
    if (!q) return all;
    return all.filter((p) => p.account_code.toLowerCase().includes(q) || p.display_name.toLowerCase().includes(q));
  }, [players.data, search]);

  function openLimit(p: Player) {
    setSelected(null);
    setLimit(p.chips_limit != null ? String(Math.round(Number(p.chips_limit))) : '');
    setLimitError(null);
    setLimitFor(p);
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
            <Pressable
              style={styles.secondary}
              onPress={() => {
                const id = selected.id;
                setSelected(null);
                // The Deals tab is a sibling navigator, so go up to the tab bar first.
                (nav.getParent() as NavigationProp<RootTabParamList> | undefined)?.navigate('DealsTab', {
                  screen: 'DealPicker',
                  params: { playerId: id },
                });
              }}
            >
              <Text style={styles.secondaryText}>Deal</Text>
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
