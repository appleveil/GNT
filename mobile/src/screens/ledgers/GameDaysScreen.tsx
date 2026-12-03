import React from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import Badge from '../../components/Badge';
import Page from '../../components/Page';
import { useApi } from '../../hooks/useApi';
import type { LedgersStackParamList } from '../../navigation/types';
import { colors, radii, spacing } from '../../theme/tokens';
import { describeChipsVariance } from '../../utils/chipsVariance';
import { N, formatDate } from '../../utils/format';
import type { GameDay } from '../../types/api';

/** Game-day history, newest first (GET /game-days/). Closed days carry their frozen summary; open ones show "—". */
export default function GameDaysScreen() {
  const nav = useNavigation<NativeStackNavigationProp<LedgersStackParamList>>();
  const days = useApi<GameDay[]>('/game-days/');

  return (
    <Page underHeader loading={days.loading && !days.data} error={days.error} refreshing={days.refreshing} onRefresh={days.refresh}>
      {days.data && !days.data.length ? <Text style={styles.muted}>No game-days recorded yet.</Text> : null}
      {(days.data ?? []).map((gd) => {
        const s = gd.summary;
        const variance = s ? describeChipsVariance(s.chips_variance) : null;
        return (
          <Pressable key={gd.id} onPress={() => nav.navigate('GameDayDetail', { gameDayId: gd.id, number: gd.number })} style={styles.card}>
            <View style={styles.head}>
              <Text style={styles.title}>Game-Day #{gd.number}</Text>
              <Badge label={gd.status} tone={gd.status === 'OPEN' ? 'success' : 'neutral'} />
              <Text style={styles.date}>{formatDate(gd.started_at)}</Text>
            </View>
            <View style={styles.grid}>
              <Stat label="Rake" value={s ? N(s.rake_total) : '—'} />
              <Stat label="Balance" value={s ? N(s.game_balance) : '—'} />
              <Stat label="Payments" value={s ? N(s.total_payments) : '—'} />
            </View>
            <View style={styles.foot}>
              <Text style={styles.footText}>{s ? `${s.num_players} players` : 'In progress'}</Text>
              {variance ? <Badge label={variance.amount ? `${variance.label} ${N(variance.amount)}` : variance.label} tone={variance.tone} /> : null}
            </View>
          </Pressable>
        );
      })}
    </Page>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <View style={{ flex: 1 }}>
      <Text style={styles.statLabel}>{label}</Text>
      <Text style={styles.statValue}>{value}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  muted: { fontSize: 13, color: colors.textSecondary },
  card: {
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    padding: spacing.lg,
    marginBottom: spacing.sm,
  },
  head: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, marginBottom: spacing.md },
  title: { fontSize: 15, fontWeight: '700', color: colors.textPrimary },
  date: { marginLeft: 'auto', fontSize: 12, color: colors.textSecondary },
  grid: { flexDirection: 'row', gap: spacing.sm },
  statLabel: { fontSize: 10, fontWeight: '700', letterSpacing: 0.4, textTransform: 'uppercase', color: colors.textTertiary, marginBottom: 3 },
  statValue: { fontSize: 14, fontWeight: '700', color: colors.textPrimary, fontVariant: ['tabular-nums'] },
  foot: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginTop: spacing.md },
  footText: { fontSize: 12, color: colors.textSecondary },
});
