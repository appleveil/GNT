import React from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { ChevronRightIcon } from '../../components/icons';
import Page from '../../components/Page';
import { useApi } from '../../hooks/useApi';
import type { LedgersStackParamList } from '../../navigation/types';
import { colors, radii, spacing } from '../../theme/tokens';
import { N, formatDate } from '../../utils/format';
import type { DealsLedgerDay } from '../../types/api';

/**
 * Deals ledger — port of LedgersDealsView.vue (summary): one card per game-day that had Stake and
 * Profit Split activity (GET /deals/ledger/). Stake = that night's SPA Out, ROI = its SPA In,
 * Net = stake − roi, so a NEGATIVE net is a gain for the house (shown green, as on the web).
 */
export default function DealsLedgerScreen() {
  const nav = useNavigation<NativeStackNavigationProp<LedgersStackParamList>>();
  const days = useApi<DealsLedgerDay[]>('/deals/ledger/');

  return (
    <Page underHeader loading={days.loading && !days.data} error={days.error} refreshing={days.refreshing} onRefresh={days.refresh}>
      {days.data && !days.data.length ? <Text style={styles.muted}>No Profit Split activity recorded yet.</Text> : null}
      {(days.data ?? []).map((d) => {
        const net = Number(d.net);
        return (
          <Pressable key={d.game_day_id} onPress={() => nav.navigate('DealsLedgerDay', { gameDayId: d.game_day_id, number: d.number })} style={styles.card}>
            <View style={styles.head}>
              <Text style={styles.title}>Game-Day #{d.number}</Text>
              <Text style={styles.date}>{formatDate(d.date)}</Text>
              <ChevronRightIcon color={colors.textTertiary} />
            </View>
            <View style={styles.grid}>
              <Stat label="Stake" value={N(d.stake_total)} />
              <Stat label="ROI" value={N(d.roi_total)} />
              <Stat label="Net" value={N(d.net)} color={net <= 0 ? colors.successText : colors.dangerText} />
            </View>
          </Pressable>
        );
      })}
    </Page>
  );
}

function Stat({ label, value, color }: { label: string; value: string; color?: string }) {
  return (
    <View style={{ flex: 1 }}>
      <Text style={styles.statLabel}>{label}</Text>
      <Text style={[styles.statValue, color ? { color } : null]}>{value}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  muted: { fontSize: 13, color: colors.textSecondary },
  card: { backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.border, borderRadius: radii.md, padding: spacing.lg, marginBottom: spacing.sm },
  head: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, marginBottom: spacing.md },
  title: { fontSize: 15, fontWeight: '700', color: colors.textPrimary },
  date: { marginLeft: 'auto', fontSize: 12, color: colors.textSecondary },
  grid: { flexDirection: 'row', gap: spacing.sm },
  statLabel: { fontSize: 10, fontWeight: '700', letterSpacing: 0.4, textTransform: 'uppercase', color: colors.textTertiary, marginBottom: 3 },
  statValue: { fontSize: 14, fontWeight: '700', color: colors.textPrimary, fontVariant: ['tabular-nums'] },
});
