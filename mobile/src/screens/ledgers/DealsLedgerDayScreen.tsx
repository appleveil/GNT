import React, { useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';
import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import Page from '../../components/Page';
import ProfitSplitSummary from '../../components/ProfitSplitSummary';
import Sheet from '../../components/Sheet';
import { Banner } from '../../components/ui';
import { useApi } from '../../hooks/useApi';
import type { LedgersStackParamList } from '../../navigation/types';
import { colors, radii, spacing } from '../../theme/tokens';
import { N } from '../../utils/format';
import type { DealsLedgerRow, ProfitSplitStatus } from '../../types/api';

/** The payout-side term of a deal, as on the web's "Stake / Split" column: a %, the fixed amount, or "—" when off. */
function splitDisplay(row: DealsLedgerRow): string {
  if (row.payout_split_method === 'FIXED') return row.fixed_amount && Number(row.fixed_amount) > 0 ? N(row.fixed_amount) : '—';
  const pct = row.payout_split_method === 'STAKE_RATIO' ? row.house_stake_pct : row.custom_ratio_pct;
  return pct && Number(pct) > 0 ? `${pct}%` : '—';
}

/**
 * One game-day of the Deals ledger (GET /deals/ledger/{game_day}/): a card per player's deal that
 * night. ROI per row = SPA In − SPA Out (the house's net for that player/deal tonight; positive is
 * a gain for the house). The PS-<id> tag opens that deal's summary in a sheet, with no navigation.
 */
export default function DealsLedgerDayScreen({ route }: NativeStackScreenProps<LedgersStackParamList, 'DealsLedgerDay'>) {
  const { gameDayId } = route.params;
  const rows = useApi<DealsLedgerRow[]>(`/deals/ledger/${gameDayId}/`);
  const [dealId, setDealId] = useState<number | null>(null);
  const deal = useApi<ProfitSplitStatus>(dealId ? `/deals/profit-split/arrangement/${dealId}/` : null);

  return (
    <Page underHeader loading={rows.loading && !rows.data} error={rows.error} refreshing={rows.refreshing} onRefresh={rows.refresh}>
      {rows.data && !rows.data.length ? <Text style={styles.muted}>No Profit Split activity for this game-day.</Text> : null}
      {(rows.data ?? []).map((r) => {
        const roi = Number(r.roi) - Number(r.spa);
        return (
          <View key={`${r.arrangement_id}-${r.player_id}`} style={styles.card}>
            <View style={styles.head}>
              <Text style={styles.name}>{r.player_name}</Text>
              <Pressable onPress={() => setDealId(r.arrangement_id)} hitSlop={8} accessibilityRole="button" accessibilityLabel={`Open deal PS-${r.arrangement_id}`}>
                <Text style={styles.tag}>PS-{r.arrangement_id}</Text>
              </Pressable>
            </View>
            <Text style={styles.terms}>
              Stake / split: {r.house_stake_pct}% / {splitDisplay(r)}
            </Text>
            <View style={styles.grid}>
              <Stat label="Chips" value={N(r.chips)} />
              <Stat label="SPA Out" value={N(r.spa)} />
              <Stat label="Cash-out" value={N(r.cash_out)} />
            </View>
            <View style={styles.grid}>
              <Stat label="SPA In" value={N(r.roi)} />
              <Stat label="ROI" value={`${roi > 0 ? '+' : ''}${N(roi)}`} color={roi >= 0 ? colors.successText : colors.dangerText} />
              <View style={{ flex: 1 }} />
            </View>
          </View>
        );
      })}

      <Sheet visible={dealId !== null} title={dealId ? `Deal PS-${dealId}` : 'Deal'} onClose={() => setDealId(null)}>
        <View style={{ marginTop: spacing.md }}>
          {deal.loading && !deal.data ? <ActivityIndicator color={colors.accent} /> : null}
          {deal.error ? <Banner tone="danger">{deal.error}</Banner> : null}
          {deal.data ? <ProfitSplitSummary status={deal.data} /> : null}
        </View>
      </Sheet>
    </Page>
  );
}

function Stat({ label, value, color }: { label: string; value: string; color?: string }) {
  return (
    <View style={{ flex: 1, marginBottom: spacing.sm }}>
      <Text style={styles.statLabel}>{label}</Text>
      <Text style={[styles.statValue, color ? { color } : null]}>{value}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  muted: { fontSize: 13, color: colors.textSecondary },
  card: { backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.border, borderRadius: radii.md, padding: spacing.lg, marginBottom: spacing.sm },
  head: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginBottom: 2 },
  name: { fontSize: 15, fontWeight: '700', color: colors.textPrimary },
  tag: { fontSize: 12.5, fontWeight: '700', color: colors.accentText },
  terms: { fontSize: 12, color: colors.textSecondary, marginBottom: spacing.md },
  grid: { flexDirection: 'row', gap: spacing.sm },
  statLabel: { fontSize: 10, fontWeight: '700', letterSpacing: 0.4, textTransform: 'uppercase', color: colors.textTertiary, marginBottom: 3 },
  statValue: { fontSize: 14, fontWeight: '700', color: colors.textPrimary, fontVariant: ['tabular-nums'] },
});
