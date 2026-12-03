import React, { useMemo, useState } from 'react';
import { Platform, Pressable, StyleSheet, Text, View } from 'react-native';
import DateTimePicker from '@react-native-community/datetimepicker';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import Badge from '../../components/Badge';
import Page from '../../components/Page';
import { LinkButton, SegmentedControl } from '../../components/ui';
import { useApi } from '../../hooks/useApi';
import type { LedgersStackParamList } from '../../navigation/types';
import { colors, radii, spacing } from '../../theme/tokens';
import { describeChipsVariance } from '../../utils/chipsVariance';
import { N, formatDate } from '../../utils/format';
import type { GameDay } from '../../types/api';

type Filter = 'ALL' | 'BALANCED' | 'UNBALANCED';

const toIsoDate = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

/**
 * Game-day history, newest first (GET /game-days/). Closed days carry their frozen summary; open ones show "—".
 * A calendar picks one date and shows only the game-day(s) that started that day; the filter narrows to nights whose chips
 * balanced (chips variance of zero) or didn't (a deficit or excess). A day still open has no summary yet, so
 * it only appears under All.
 */
export default function GameDaysScreen() {
  const nav = useNavigation<NativeStackNavigationProp<LedgersStackParamList>>();
  const days = useApi<GameDay[]>('/game-days/');
  const [date, setDate] = useState(''); // YYYY-MM-DD, '' = any date
  const [picking, setPicking] = useState(false);
  const [filter, setFilter] = useState<Filter>('ALL');

  const shown = useMemo(() => {
    return (days.data ?? []).filter((gd) => {
      if (filter !== 'ALL') {
        if (!gd.summary) return false;
        const balanced = Number(gd.summary.chips_variance) === 0;
        if (filter === 'BALANCED' ? !balanced : balanced) return false;
      }
      return !date || toIsoDate(new Date(gd.started_at)) === date;
    });
  }, [days.data, date, filter]);

  return (
    <Page underHeader loading={days.loading && !days.data} error={days.error} refreshing={days.refreshing} onRefresh={days.refresh}>
      {days.data?.length ? (
        <>
          <View style={styles.dateRow}>
            <Pressable onPress={() => setPicking(true)} accessibilityRole="button" accessibilityLabel="Pick a date" style={styles.dateBtn}>
              <Text style={date ? styles.dateText : styles.datePlaceholder}>{date ? formatDate(`${date}T12:00:00`) : 'Pick a date'}</Text>
            </Pressable>
            {date ? <LinkButton title="Clear" onPress={() => setDate('')} /> : null}
          </View>
          {picking ? (
            <View style={{ marginBottom: spacing.md }}>
              <DateTimePicker
                value={new Date(`${date || toIsoDate(new Date())}T12:00:00`)}
                mode="date"
                maximumDate={new Date()}
                display={Platform.OS === 'ios' ? 'inline' : 'calendar'}
                onValueChange={(_e, d) => {
                  setDate(toIsoDate(d));
                  if (Platform.OS === 'android') setPicking(false);
                }}
                onDismiss={() => setPicking(false)}
              />
              {Platform.OS === 'ios' ? <LinkButton title="Done" onPress={() => setPicking(false)} /> : null}
            </View>
          ) : null}
          <SegmentedControl
            options={[
              { label: 'Balanced', value: 'BALANCED' },
              { label: 'All', value: 'ALL' },
              { label: 'Unbalanced', value: 'UNBALANCED' },
            ]}
            value={filter}
            onChange={setFilter}
          />
        </>
      ) : null}
      {days.data && !days.data.length ? <Text style={styles.muted}>No game-days recorded yet.</Text> : null}
      {days.data?.length && !shown.length ? <Text style={styles.muted}>No game-days match.</Text> : null}
      {shown.map((gd) => {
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
  dateRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.md, marginBottom: spacing.md },
  dateBtn: {
    flex: 1,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    paddingHorizontal: 14,
    paddingVertical: 12,
  },
  dateText: { fontSize: 15, color: colors.textPrimary },
  datePlaceholder: { fontSize: 15, color: colors.textTertiary },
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
