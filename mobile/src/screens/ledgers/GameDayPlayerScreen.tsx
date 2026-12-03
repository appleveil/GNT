import React, { useMemo, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import LedgerList from '../../components/LedgerList';
import Page from '../../components/Page';
import VoidSheet from '../../components/VoidSheet';
import { Card } from '../../components/ui';
import { useApi } from '../../hooks/useApi';
import type { LedgersStackParamList } from '../../navigation/types';
import { colors, radii, spacing } from '../../theme/tokens';
import { N } from '../../utils/format';
import type { LedgerRow } from '../../types/api';

// Matches gaming/selectors.py's PAYMENT_TYPES — the four types the game-day "Payments" total sums.
const PAYMENT_TYPES = new Set(['PAYMENT_CASH', 'PAYMENT_TRANSFER', 'PAYMENT_POS', 'PAYMENT_DEAL']);

/**
 * One player's activity for one game-day (GET /game-days/{id}/players/{pid}/ledger/): mini totals
 * computed from the rows (voided rows excluded) and the ledger, newest first, with Void on each
 * entry — the same rule as the web (the Owner can void any entry that isn't already voided).
 */
export default function GameDayPlayerScreen({ route }: NativeStackScreenProps<LedgersStackParamList, 'GameDayPlayer'>) {
  const { gameDayId, playerId, name, code } = route.params;
  const ledger = useApi<LedgerRow[]>(`/game-days/${gameDayId}/players/${playerId}/ledger/`);
  const [voiding, setVoiding] = useState<LedgerRow | null>(null);

  const rows = useMemo(() => (ledger.data ?? []).slice().reverse(), [ledger.data]); // API returns ascending
  const stats = useMemo(() => {
    let chipsOut = 0;
    let payments = 0;
    let chipsReturned = 0;
    const all = ledger.data ?? [];
    for (const r of all) {
      if (r.is_voided) continue;
      const amt = Number(r.amount);
      if (r.type === 'CHIPS_OUT') chipsOut += amt;
      else if (r.type === 'CHIPS_IN') chipsReturned += amt;
      else if (PAYMENT_TYPES.has(r.type)) payments += amt;
    }
    const last = all[all.length - 1];
    let balance = last ? Number(last.running_balance) : 0;
    // A netted payout settles the account to 0 (until voided) — see utils/nettedPayout.js on the web.
    let netted: LedgerRow | null = null;
    for (const r of all) {
      if (r.type !== 'PAYOUT' || !r.requested_amount) continue;
      if (!netted || new Date(r.created_at) > new Date(netted.created_at)) netted = r;
    }
    if (netted) balance = netted.is_voided ? Number(netted.amount) : 0;
    return { chipsOut, payments, chipsReturned, balance };
  }, [ledger.data]);

  return (
    <Page
      underHeader
      subtitle={`${name} · ${code}`}
      loading={ledger.loading && !ledger.data}
      error={ledger.error}
      refreshing={ledger.refreshing}
      onRefresh={ledger.refresh}
    >
      {ledger.data ? (
        <>
          <View style={styles.grid}>
            <Mini label="Chips out" value={N(stats.chipsOut)} />
            <Mini label="Payments" value={N(stats.payments)} />
          </View>
          <View style={styles.grid}>
            <Mini label="Chips returned" value={N(stats.chipsReturned)} />
            <Mini label="Balance" value={N(stats.balance)} highlight />
          </View>
          <Card>
            {rows.length ? <LedgerList rows={rows} onVoid={setVoiding} /> : <Text style={styles.muted}>Nothing recorded for {name} that game-day.</Text>}
          </Card>
        </>
      ) : null}

      <VoidSheet
        transaction={voiding}
        playerName={name}
        onClose={() => setVoiding(null)}
        onVoided={() => {
          setVoiding(null);
          ledger.reload();
        }}
      />
    </Page>
  );
}

function Mini({ label, value, highlight }: { label: string; value: string; highlight?: boolean }) {
  return (
    <View style={[styles.mini, highlight && styles.miniHi]}>
      <Text style={styles.miniLabel}>{label}</Text>
      <Text style={[styles.miniValue, highlight && { color: colors.accentText }]}>{value}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  muted: { fontSize: 13, color: colors.textSecondary },
  grid: { flexDirection: 'row', gap: spacing.sm, marginBottom: spacing.sm },
  mini: { flex: 1, backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.border, borderRadius: radii.sm, padding: spacing.md },
  miniHi: { borderColor: colors.accent, backgroundColor: colors.accentBg },
  miniLabel: { fontSize: 10, fontWeight: '700', letterSpacing: 0.4, textTransform: 'uppercase', color: colors.textTertiary, marginBottom: 4 },
  miniValue: { fontSize: 15, fontWeight: '700', color: colors.textPrimary, fontVariant: ['tabular-nums'] },
});
