import React from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import Badge from '../../components/Badge';
import { ChevronRightIcon } from '../../components/icons';
import Page from '../../components/Page';
import { Card } from '../../components/ui';
import { useApi } from '../../hooks/useApi';
import type { LedgersStackParamList } from '../../navigation/types';
import { colors, radii, spacing } from '../../theme/tokens';
import { describeChipsVariance } from '../../utils/chipsVariance';
import { N, formatDate, formatTime } from '../../utils/format';
import type { GameDay, SeatedPlayer } from '../../types/api';

/**
 * One game-day: its frozen totals (once closed) and the players seated that night.
 * Tapping a player opens that player's activity for the night (where entries can be voided).
 */
export default function GameDayDetailScreen({ route, navigation }: NativeStackScreenProps<LedgersStackParamList, 'GameDayDetail'>) {
  const { gameDayId } = route.params;
  const day = useApi<GameDay>(`/game-days/${gameDayId}/`);
  const players = useApi<SeatedPlayer[]>(`/game-days/${gameDayId}/players/`);
  const gd = day.data;
  const s = gd?.summary;
  const variance = s ? describeChipsVariance(s.chips_variance) : null;

  return (
    <Page
      underHeader
      loading={(day.loading && !gd) || (players.loading && !players.data)}
      error={day.error || players.error}
      refreshing={day.refreshing}
      onRefresh={() => {
        day.refresh();
        players.reload();
      }}
    >
      {gd ? (
        <>
          <View style={styles.headRow}>
            <Text style={styles.date}>
              {formatDate(gd.started_at)} · started {formatTime(gd.started_at)}
            </Text>
            <Badge label={gd.status} tone={gd.status === 'OPEN' ? 'success' : 'neutral'} />
          </View>

          {s ? (
            <Card>
              <View style={styles.grid}>
                <Stat label="Rake" value={N(s.rake_total)} />
                <Stat label="Balance" value={N(s.game_balance)} />
              </View>
              <View style={styles.grid}>
                <Stat label="Payments" value={N(s.total_payments)} />
                <Stat label="Chips out" value={N(s.chips_out_total)} />
              </View>
              <View style={styles.grid}>
                <Stat label="Chips returned" value={N(s.chips_in_total)} />
                <Stat label="Tips" value={N(s.tips_total)} />
              </View>
              {variance ? (
                <View style={{ marginTop: spacing.xs }}>
                  <Badge label={variance.amount ? `${variance.label} ${N(variance.amount)}` : variance.label} tone={variance.tone} />
                </View>
              ) : null}
            </Card>
          ) : (
            <Text style={styles.muted}>This game-day is still open — totals appear once it's closed.</Text>
          )}

          <Text style={styles.section}>Players</Text>
          {players.data && !players.data.length ? <Text style={styles.muted}>No players seated.</Text> : null}
          {(players.data ?? []).map((p) => (
            <Pressable
              key={p.id}
              onPress={() => navigation.navigate('GameDayPlayer', { gameDayId, playerId: p.id, name: p.display_name, code: p.account_code })}
              style={styles.player}
            >
              <View style={{ flex: 1 }}>
                <Text style={styles.pname}>{p.display_name}</Text>
                <Text style={styles.pcode}>{p.account_code}</Text>
              </View>
              <ChevronRightIcon color={colors.textTertiary} />
            </Pressable>
          ))}
        </>
      ) : null}
    </Page>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <View style={{ flex: 1, marginBottom: spacing.md }}>
      <Text style={styles.statLabel}>{label}</Text>
      <Text style={styles.statValue}>{value}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  muted: { fontSize: 13, color: colors.textSecondary, marginBottom: spacing.lg },
  headRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginBottom: spacing.lg },
  date: { fontSize: 12.5, color: colors.textSecondary },
  grid: { flexDirection: 'row', gap: spacing.sm },
  statLabel: { fontSize: 10, fontWeight: '700', letterSpacing: 0.4, textTransform: 'uppercase', color: colors.textTertiary, marginBottom: 3 },
  statValue: { fontSize: 15, fontWeight: '700', color: colors.textPrimary, fontVariant: ['tabular-nums'] },
  section: { fontSize: 15, fontWeight: '700', color: colors.textPrimary, marginBottom: spacing.sm },
  player: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    paddingVertical: 12,
    paddingHorizontal: 14,
    marginBottom: spacing.sm,
  },
  pname: { fontSize: 14, fontWeight: '600', color: colors.textPrimary },
  pcode: { fontSize: 11.5, color: colors.textTertiary, marginTop: 1 },
});
