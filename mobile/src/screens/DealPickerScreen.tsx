import React, { useMemo } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';
import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import Badge from '../components/Badge';
import LedgerList from '../components/LedgerList';
import Page from '../components/Page';
import { Card } from '../components/ui';
import { useApi } from '../hooks/useApi';
import type { DealFlowParamList } from '../navigation/types';
import { colors, radii, spacing } from '../theme/tokens';
import { N } from '../utils/format';
import type { LedgerRow, Player, ProfitSplitStatus } from '../types/api';

/**
 * Deal-type picker for one player — port of DealTypePickerView.vue. Fixed only
 * makes sense against debt, Transfer only against a positive balance, Stake &
 * Profit Split is always available (ACTIVE badge when one is live). Eligibility
 * is a UX nicety; the server enforces the same caps. The player's deal history
 * sits underneath, newest first.
 */
export default function DealPickerScreen({ route, navigation }: NativeStackScreenProps<DealFlowParamList, 'DealPicker'>) {
  const { playerId } = route.params;
  const player = useApi<Player>(`/players/${playerId}/`);
  const arrangement = useApi<ProfitSplitStatus | null>(`/deals/profit-split/${playerId}/`);
  const history = useApi<LedgerRow[]>('/transactions/deal-history/', { player: playerId });
  const rows = useMemo(() => (history.data ?? []).slice().reverse(), [history.data]); // API returns ascending

  const p = player.data;
  const balance = p ? Number(p.balance) : 0;
  const hasDebt = balance < 0;
  const hasFunds = balance > 0;

  return (
    <Page
      underHeader
      loading={player.loading && !p}
      error={player.error}
      refreshing={player.refreshing}
      onRefresh={() => {
        player.refresh();
        arrangement.reload();
        history.reload();
      }}
    >
      {p ? (
        <>
          <Text style={styles.name}>{p.display_name}</Text>
          <Text style={styles.code}>{p.account_code}</Text>

          <Card style={styles.balanceCard}>
            <Text style={styles.balanceLabel}>Balance</Text>
            <Text style={[styles.balance, hasFunds && { color: colors.successText }, hasDebt && { color: colors.dangerText }]}>
              {hasFunds ? '+' : ''}
              {N(balance)}
            </Text>
          </Card>

          <TypeCard
            title="Fixed"
            description={hasDebt ? "Reduce this player's outstanding debt by a fixed amount. Can't be reversed." : 'No outstanding balance to forgive.'}
            disabled={!hasDebt}
            onPress={() => navigation.navigate('DealFixed', { playerId })}
          />
          <TypeCard
            title="Transfer"
            description={hasFunds ? "Use this player's excess balance to help settle another player's debt." : 'No available balance to transfer.'}
            disabled={!hasFunds}
            onPress={() => navigation.navigate('DealTransfer', { playerId })}
          />
          <TypeCard
            title="Stake and Profit splits"
            description="A standing arrangement — house covers part of buy-in and/or takes a payout cut."
            badge={arrangement.data ? <Badge label="ACTIVE" tone="success" /> : undefined}
            onPress={() => navigation.navigate('DealProfitSplit', { playerId })}
          />

          <Text style={styles.sectionTitle}>Deal history</Text>
          <Card>
            {history.loading && !history.data ? (
              <ActivityIndicator color={colors.accent} />
            ) : history.error ? (
              <Text style={styles.muted}>Could not load this player's deal history.</Text>
            ) : !rows.length ? (
              <Text style={styles.muted}>Nothing recorded for {p.display_name} yet.</Text>
            ) : (
              <LedgerList
                rows={rows}
                showDate
                showDeal
                activeDealId={arrangement.loading ? undefined : (arrangement.data?.arrangement.id ?? null)}
              />
            )}
          </Card>
        </>
      ) : null}
    </Page>
  );
}

function TypeCard({
  title,
  description,
  badge,
  disabled,
  onPress,
}: {
  title: string;
  description: string;
  badge?: React.ReactNode;
  disabled?: boolean;
  onPress: () => void;
}) {
  return (
    <Pressable onPress={onPress} disabled={disabled} style={[styles.type, disabled && { opacity: 0.45 }]}>
      <View style={styles.typeTitleRow}>
        <Text style={styles.typeTitle}>{title}</Text>
        {badge}
      </View>
      <Text style={styles.typeDesc}>{description}</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  name: { fontSize: 22, fontWeight: '700', color: colors.textPrimary },
  code: { fontSize: 12.5, color: colors.textSecondary, marginTop: 2, marginBottom: spacing.lg },
  balanceCard: { alignItems: 'center', paddingVertical: spacing.xl },
  balanceLabel: { fontSize: 11, fontWeight: '700', letterSpacing: 0.5, textTransform: 'uppercase', color: colors.textSecondary, marginBottom: 6 },
  balance: { fontSize: 30, fontWeight: '700', color: colors.textPrimary, fontVariant: ['tabular-nums'] },
  type: {
    backgroundColor: colors.surface,
    borderWidth: 1.5,
    borderColor: colors.border,
    borderRadius: radii.md,
    padding: spacing.lg,
    marginBottom: spacing.md,
  },
  typeTitleRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, marginBottom: 3 },
  typeTitle: { fontSize: 14.5, fontWeight: '700', color: colors.textPrimary },
  typeDesc: { fontSize: 12.5, color: colors.textSecondary, lineHeight: 18 },
  sectionTitle: { fontSize: 15, fontWeight: '700', color: colors.textPrimary, marginTop: spacing.lg, marginBottom: spacing.md },
  muted: { fontSize: 13, color: colors.textSecondary },
});
