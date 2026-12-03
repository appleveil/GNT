import React, { useMemo, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import LedgerList from '../../components/LedgerList';
import Page from '../../components/Page';
import VoidSheet from '../../components/VoidSheet';
import { Card, SegmentedControl } from '../../components/ui';
import { useApi } from '../../hooks/useApi';
import { colors, radii, spacing } from '../../theme/tokens';
import { N } from '../../utils/format';
import type { LedgerRow, Player } from '../../types/api';

type View_ = 'ACTIVITY' | 'PLAYERS';

/**
 * Off-table ledger — port of OffTableView.vue: activity recorded outside any game-day (deals,
 * write-offs, direct payments) from GET /outstanding/, as a full-activity feed (with Void) or one
 * line per player with their current balance (biggest absolute balance first).
 */
export default function OffTableScreen() {
  const players = useApi<Player[]>('/players/');
  const ledger = useApi<LedgerRow[]>('/outstanding/');
  const [view, setView] = useState<View_>('ACTIVITY');
  const [voiding, setVoiding] = useState<LedgerRow | null>(null);

  const names = useMemo(() => new Map((players.data ?? []).map((p) => [p.id, p.display_name])), [players.data]);
  const nameOf = (row: LedgerRow) => (row.player ? (names.get(row.player) ?? '') : '');

  const feed = useMemo(() => (ledger.data ?? []).slice().reverse(), [ledger.data]); // API returns ascending
  const byPlayer = useMemo(() => {
    const latest = new Map<number, LedgerRow>(); // rows ascend, so the last one seen is the newest
    for (const r of ledger.data ?? []) if (r.player) latest.set(r.player, r);
    return Array.from(latest.values())
      .map((r) => ({ id: r.player as number, name: names.get(r.player as number) ?? '', balance: Number(r.running_balance) }))
      .sort((a, b) => Math.abs(b.balance) - Math.abs(a.balance));
  }, [ledger.data, names]);

  return (
    <Page
      underHeader
      loading={ledger.loading && !ledger.data}
      error={ledger.error || players.error}
      refreshing={ledger.refreshing}
      onRefresh={() => {
        ledger.refresh();
        players.reload();
      }}
    >
      {ledger.data && !ledger.data.length ? <Text style={styles.muted}>No between-game-day activity recorded.</Text> : null}
      {ledger.data?.length ? (
        <>
          <SegmentedControl
            options={[
              { label: 'Full activity', value: 'ACTIVITY' },
              { label: 'By player', value: 'PLAYERS' },
            ]}
            value={view}
            onChange={setView}
          />
          {view === 'ACTIVITY' ? (
            <Card>
              <LedgerList rows={feed} showDate playerName={nameOf} onVoid={setVoiding} />
            </Card>
          ) : (
            byPlayer.map((p) => (
              <View key={p.id} style={styles.row}>
                <Text style={styles.name}>{p.name}</Text>
                <Text style={[styles.money, { color: p.balance > 0 ? colors.successText : p.balance < 0 ? colors.dangerText : colors.textTertiary }]}>
                  {p.balance > 0 ? '+' : ''}
                  {N(p.balance)}
                </Text>
              </View>
            ))
          )}
        </>
      ) : null}

      <VoidSheet
        transaction={voiding}
        playerName={voiding ? nameOf(voiding) : undefined}
        onClose={() => setVoiding(null)}
        onVoided={() => {
          setVoiding(null);
          ledger.reload();
        }}
      />
    </Page>
  );
}

const styles = StyleSheet.create({
  muted: { fontSize: 13, color: colors.textSecondary },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    paddingVertical: 12,
    paddingHorizontal: 14,
    marginBottom: spacing.sm,
  },
  name: { fontSize: 14, fontWeight: '600', color: colors.textPrimary },
  money: { fontSize: 14, fontWeight: '700', fontVariant: ['tabular-nums'] },
});
