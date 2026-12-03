import React, { useMemo } from 'react';
import { ActivityIndicator, Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from 'react-native';
import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import Badge from '../components/Badge';
import DealHistoryList from '../components/DealHistoryList';
import { ChevronLeftIcon, FixedIcon, ProfitSplitIcon, TransferIcon } from '../components/icons';
import { Banner, Screen } from '../components/ui';
import { useApi } from '../hooks/useApi';
import type { DealFlowParamList } from '../navigation/types';
import { colors, fonts, radii } from '../theme/tokens';
import { N } from '../utils/format';
import type { LedgerRow, Player, ProfitSplitStatus } from '../types/api';

/**
 * Deal-type picker for one player, styled to design/Picker.dc.html (the header is drawn here,
 * so the stack's native header is hidden for this screen): the player's name with "Choose a
 * deal type", a centred balance card, and three deal-type cards with a 36px icon tile. Fixed is
 * enabled only against debt, Transfer only against a positive balance (disabled cards sit at
 * 45% opacity with replacement text); Profit split is always available and shows ACTIVE when
 * one is live. Eligibility is a UX nicety — the server enforces the same caps. The player's deal
 * history (row style of design/History.dc.html) sits underneath, newest first.
 */
export default function DealPickerScreen({ route, navigation }: NativeStackScreenProps<DealFlowParamList, 'DealPicker'>) {
  const { playerId } = route.params;
  const insets = useSafeAreaInsets();
  const player = useApi<Player>(`/players/${playerId}/`);
  const arrangement = useApi<ProfitSplitStatus | null>(`/deals/profit-split/${playerId}/`);
  const history = useApi<LedgerRow[]>('/transactions/deal-history/', { player: playerId });
  const rows = useMemo(() => (history.data ?? []).slice().reverse(), [history.data]); // API returns ascending

  const p = player.data;
  const balance = p ? Number(p.balance) : 0;
  const hasDebt = balance < 0;
  const hasFunds = balance > 0;
  const balanceColor = hasFunds ? colors.successText : hasDebt ? colors.dangerText : colors.textTertiary;

  return (
    <Screen>
      <View style={{ height: insets.top }} />
      <View style={styles.header}>
        <Pressable onPress={() => navigation.goBack()} accessibilityRole="button" accessibilityLabel="Back" style={[styles.back, styles.shadow]}>
          <ChevronLeftIcon color={colors.textSecondary} />
        </Pressable>
        <View style={{ flex: 1 }}>
          <Text style={styles.title} numberOfLines={1}>
            {p?.display_name ?? 'Deal'}
          </Text>
          <Text style={styles.subtitle}>Choose a deal type</Text>
        </View>
      </View>

      {player.loading && !p ? (
        <ActivityIndicator color={colors.accent} style={{ marginTop: 24 }} />
      ) : (
        <ScrollView
          contentContainerStyle={styles.body}
          refreshControl={
            <RefreshControl
              refreshing={player.refreshing}
              onRefresh={() => {
                player.refresh();
                arrangement.reload();
                history.reload();
              }}
              tintColor={colors.accent}
            />
          }
        >
          {player.error ? <Banner tone="danger">{player.error}</Banner> : null}
          {p ? (
            <>
              <View style={[styles.balanceCard, styles.shadow]}>
                <Text style={styles.balanceLabel}>Balance</Text>
                <Text style={[styles.balance, { color: balanceColor }]}>
                  {hasFunds ? '+' : ''}
                  {N(balance)}
                </Text>
              </View>

              <TypeCard
                icon={<FixedIcon color={colors.accentText} />}
                title="Fixed"
                description={hasDebt ? "Reduce this player's outstanding debt by a fixed amount. Can't be reversed." : 'No outstanding balance to forgive.'}
                disabled={!hasDebt}
                onPress={() => navigation.navigate('DealFixed', { playerId })}
              />
              <TypeCard
                icon={<TransferIcon color={colors.accentText} />}
                title="Transfer"
                description={hasFunds ? "Use this player's excess balance to help settle another player's debt." : 'No available balance to transfer.'}
                disabled={!hasFunds}
                onPress={() => navigation.navigate('DealTransfer', { playerId })}
              />
              <TypeCard
                icon={<ProfitSplitIcon color={colors.accentText} />}
                title="Profit split"
                description="A standing arrangement — house covers part of buy-in and/or takes a payout cut."
                badge={arrangement.data ? <Badge label="ACTIVE" tone="success" /> : undefined}
                onPress={() => navigation.navigate('DealProfitSplit', { playerId })}
              />

              <Text style={styles.sectionTitle}>Deal history</Text>
              {history.loading && !history.data ? (
                <ActivityIndicator color={colors.accent} />
              ) : history.error ? (
                <Text style={styles.muted}>Could not load this player's deal history.</Text>
              ) : !rows.length ? (
                <Text style={styles.muted}>Nothing recorded for {p.display_name} yet.</Text>
              ) : (
                <DealHistoryList rows={rows} activeDealId={arrangement.loading ? undefined : (arrangement.data?.arrangement.id ?? null)} />
              )}
            </>
          ) : null}
        </ScrollView>
      )}
    </Screen>
  );
}

function TypeCard({
  icon,
  title,
  description,
  badge,
  disabled,
  onPress,
}: {
  icon: React.ReactNode;
  title: string;
  description: string;
  badge?: React.ReactNode;
  disabled?: boolean;
  onPress: () => void;
}) {
  return (
    <Pressable onPress={onPress} disabled={disabled} accessibilityState={{ disabled: !!disabled }} style={[styles.type, disabled && { opacity: 0.45 }]}>
      <View style={styles.tile}>{icon}</View>
      <View style={{ flex: 1 }}>
        <View style={styles.titleRow}>
          <Text style={styles.typeTitle}>{title}</Text>
          {badge}
        </View>
        <Text style={styles.typeDesc}>{description}</Text>
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  // box-shadow: 0 1px 3px rgba(28,34,43,0.06), 0 1px 2px rgba(28,34,43,0.04) — colour is textPrimary (#1C222B).
  shadow: {
    shadowColor: colors.textPrimary,
    shadowOpacity: 0.06,
    shadowRadius: 3,
    shadowOffset: { width: 0, height: 1 },
    elevation: 1,
  },
  header: { flexDirection: 'row', alignItems: 'center', gap: 10, paddingTop: 4, paddingHorizontal: 16, paddingBottom: 14 },
  back: { width: 32, height: 32, borderRadius: 16, backgroundColor: colors.surface, alignItems: 'center', justifyContent: 'center' },
  title: { fontSize: 18, fontWeight: '600', color: colors.textPrimary },
  subtitle: { fontSize: 12, fontWeight: '500', color: colors.textTertiary },
  body: { paddingHorizontal: 16, paddingBottom: 24, gap: 10 },
  balanceCard: {
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    paddingVertical: 20,
    paddingHorizontal: 16,
    marginBottom: 4,
    alignItems: 'center',
  },
  balanceLabel: { fontSize: 12, fontWeight: '600', color: colors.textTertiary, textTransform: 'uppercase', letterSpacing: 0.4 },
  balance: { fontFamily: fonts.mono, fontSize: 30, fontWeight: '600', marginTop: 4, fontVariant: ['tabular-nums'] },
  type: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: 12,
    backgroundColor: colors.surface,
    borderWidth: 1.5,
    borderColor: colors.border,
    borderRadius: radii.md,
    padding: 14,
  },
  tile: { width: 36, height: 36, borderRadius: 8, backgroundColor: colors.accentBg, alignItems: 'center', justifyContent: 'center' },
  titleRow: { flexDirection: 'row', alignItems: 'center', gap: 8, marginBottom: 2 },
  typeTitle: { fontSize: 14.5, fontWeight: '700', color: colors.textPrimary },
  typeDesc: { fontSize: 12.5, color: colors.textSecondary, lineHeight: 17.5 },
  sectionTitle: { fontSize: 15, fontWeight: '700', color: colors.textPrimary, marginTop: 14 },
  muted: { fontSize: 13, color: colors.textSecondary },
});
