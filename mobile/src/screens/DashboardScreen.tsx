import React from 'react';
import { StyleSheet, Text, View } from 'react-native';
import Page from '../components/Page';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import AccountMenu from '../components/AccountMenu';
import { Card } from '../components/ui';
import type { HomeStackParamList } from '../navigation/types';
import { useApi } from '../hooks/useApi';
import { useAuth } from '../auth/AuthContext';
import { colors, spacing } from '../theme/tokens';
import { N, formatStarted } from '../utils/format';
import type { DashboardTotals, GameDay, Table } from '../types/api';

function Stat({ label, value, tone, stub }: { label: string; value: string; tone?: 'pos' | 'neg'; stub?: string }) {
  return (
    <Card style={styles.stat}>
      <Text style={styles.statLabel}>{label}</Text>
      <Text style={[styles.statValue, tone === 'pos' && { color: colors.successText }, tone === 'neg' && { color: colors.dangerText }]}>
        {value}
      </Text>
      {stub ? <Text style={styles.statStub}>{stub}</Text> : null}
    </Card>
  );
}

export default function DashboardScreen() {
  const { user, logout } = useAuth();
  const nav = useNavigation<NativeStackNavigationProp<HomeStackParamList>>();
  const totals = useApi<DashboardTotals>('/dashboard/');
  const openDays = useApi<GameDay[]>('/game-days/', { status: 'OPEN' });
  const tables = useApi<Table[]>('/tables/');

  const t = totals.data;
  const roi = Number(t?.deals_roi_this_month ?? 0);
  const tableName = (id: number | null) => tables.data?.find((x) => x.id === id)?.name ?? null;

  function refresh() {
    totals.refresh();
    openDays.reload();
    tables.reload();
  }

  return (
    <Page
      title="Dashboard"
      subtitle={user ? `Welcome, ${user.fullName}` : undefined}
      loading={totals.loading && !t}
      error={totals.error}
      refreshing={totals.refreshing}
      onRefresh={refresh}
      headerRight={
        user ? (
          <AccountMenu
            name={user.fullName}
            roleLabel="Owner"
            onActivityLog={() => nav.navigate('ActivityLog')}
            onSettings={() => nav.navigate('Settings')}
            onLogout={logout}
          />
        ) : undefined
      }
    >
      {t ? (
        <>
          <View style={styles.grid}>
            <Stat label="Owed by players" value={N(t.total_outstanding_from_players)} tone="pos" stub={`${t.debtor_count} players`} />
            <Stat label="Owed to players" value={N(t.total_outstanding_to_players)} tone="neg" stub={`${t.creditor_count} players`} />
            {t.main_account_balance !== undefined ? <Stat label="Main account" value={N(t.main_account_balance)} /> : null}
            {t.total_rake_this_month !== undefined ? <Stat label="Rake this month" value={N(t.total_rake_this_month)} /> : null}
            {t.deals_roi_this_month !== undefined ? (
              <Stat label="Deals ROI" value={N(roi)} tone={roi >= 0 ? 'pos' : 'neg'} stub="This month" />
            ) : null}
          </View>

          <Card>
            <Text style={styles.sectionTitle}>Live tables</Text>
            {openDays.error ? (
              <Text style={styles.muted}>Could not load live tables.</Text>
            ) : !openDays.data?.length ? (
              <Text style={styles.muted}>No game-day is open right now.</Text>
            ) : (
              openDays.data.map((gd, i) => (
                <View key={gd.id} style={[styles.liveRow, i > 0 && styles.liveRowBorder]}>
                  <Text style={styles.liveTitle}>{tableName(gd.table) ?? `Game-Day #${gd.number}`}</Text>
                  <Text style={styles.liveSub}>
                    Game-Day #{gd.number} · started {formatStarted(gd.started_at)}
                  </Text>
                </View>
              ))
            )}
          </Card>
        </>
      ) : null}
    </Page>
  );
}

const styles = StyleSheet.create({
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.md, marginBottom: spacing.lg },
  stat: { flexGrow: 1, flexBasis: '45%', marginBottom: 0, padding: spacing.md },
  statLabel: { fontSize: 12, fontWeight: '600', color: colors.textSecondary },
  statValue: { fontSize: 20, fontWeight: '700', color: colors.textPrimary, marginTop: spacing.xs, fontVariant: ['tabular-nums'] },
  statStub: { fontSize: 11.5, color: colors.textTertiary, marginTop: 2 },
  sectionTitle: { fontSize: 14, fontWeight: '700', color: colors.textPrimary, marginBottom: spacing.md },
  muted: { fontSize: 13, color: colors.textSecondary },
  liveRow: { paddingVertical: spacing.sm },
  liveRowBorder: { borderTopWidth: 1, borderTopColor: colors.border },
  liveTitle: { fontSize: 14, fontWeight: '600', color: colors.textPrimary },
  liveSub: { fontSize: 12, color: colors.textSecondary, marginTop: 2 },
});
