import React, { useMemo, useState } from 'react';
import { StyleSheet, Switch, Text, View } from 'react-native';
import LedgerList from '../../components/LedgerList';
import Page from '../../components/Page';
import { Card } from '../../components/ui';
import { useApi } from '../../hooks/useApi';
import { colors, fonts, spacing } from '../../theme/tokens';
import { N } from '../../utils/format';
import type { DashboardTotals, LedgerRow, Player } from '../../types/api';

/**
 * Main Account ledger — port of MainAccountLedgerView.vue: the real bank-account movements only
 * (deposits in, payouts out; GET /main-account/ledger/), newest first. "Successful only" by
 * default: a deposit at POSTED, a payout at APPROVED (a payout never reaches POSTED). A switch
 * reveals every status. Transfers read "Deposit" here, and the Payout BBF line is left out.
 * Read-only — there is no void on this ledger.
 */
const isSuccessful = (r: LedgerRow) => r.status === 'POSTED' || (r.type === 'PAYOUT' && r.status === 'APPROVED');

export default function MainAccountScreen() {
  const players = useApi<Player[]>('/players/');
  const ledger = useApi<LedgerRow[]>('/main-account/ledger/');
  const dashboard = useApi<DashboardTotals>('/dashboard/');
  const [showAll, setShowAll] = useState(false);

  const names = useMemo(() => new Map((players.data ?? []).map((p) => [p.id, p.display_name])), [players.data]);
  const feed = useMemo(() => {
    const all = ledger.data ?? [];
    return (showAll ? all : all.filter(isSuccessful)).slice().reverse(); // API returns ascending
  }, [ledger.data, showAll]);

  return (
    <Page
      underHeader
      loading={ledger.loading && !ledger.data}
      error={ledger.error || players.error || dashboard.error}
      refreshing={ledger.refreshing}
      onRefresh={() => {
        ledger.refresh();
        players.reload();
        dashboard.reload();
      }}
    >
      {ledger.data ? (
        <>
          <Card style={styles.balanceCard}>
            <Text style={styles.balanceLabel}>Main Account balance</Text>
            <Text style={styles.balance}>{dashboard.data?.main_account_balance != null ? N(dashboard.data.main_account_balance) : '—'}</Text>
          </Card>

          <View style={styles.filter}>
            <Text style={styles.filterText}>Show all statuses</Text>
            <Switch value={showAll} onValueChange={setShowAll} trackColor={{ false: colors.borderStrong, true: colors.accent }} thumbColor="#fff" />
          </View>

          <Card>
            {feed.length ? (
              <LedgerList
                rows={feed}
                showDate
                showBbf={false}
                playerName={(r) => (r.player ? (names.get(r.player) ?? '') : '')}
                typeLabelOverride={(r) => (r.type === 'PAYMENT_TRANSFER' ? 'Deposit' : undefined)}
              />
            ) : (
              <Text style={styles.muted}>
                {showAll ? 'Nothing recorded yet.' : 'No successful deposits or payouts yet — try "Show all statuses".'}
              </Text>
            )}
          </Card>
        </>
      ) : null}
    </Page>
  );
}

const styles = StyleSheet.create({
  muted: { fontSize: 13, color: colors.textSecondary },
  balanceCard: { alignItems: 'center', paddingVertical: spacing.xl },
  balanceLabel: { fontSize: 12, fontWeight: '600', letterSpacing: 0.4, textTransform: 'uppercase', color: colors.textTertiary },
  balance: { fontFamily: fonts.mono, fontSize: 26, fontWeight: '600', marginTop: 4, color: colors.textPrimary, fontVariant: ['tabular-nums'] },
  filter: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginBottom: spacing.lg },
  filterText: { fontSize: 13, color: colors.textSecondary },
});
