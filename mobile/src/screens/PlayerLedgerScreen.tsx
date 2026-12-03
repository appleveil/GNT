import React, { useMemo, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';
import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import LedgerList from '../components/LedgerList';
import Page from '../components/Page';
import Sheet from '../components/Sheet';
import { Card } from '../components/ui';
import { useApi } from '../hooks/useApi';
import type { PlayersStackParamList } from '../navigation/types';
import { colors, radii, spacing } from '../theme/tokens';
import { formatDate } from '../utils/format';
import type { GameDay, LedgerRow, Player } from '../types/api';

/**
 * One player's ledger for a chosen game-day — port of PlayerLedgerView.vue.
 * The picker is scoped to game-days the player was actually seated in
 * (GET /game-days/?player=<id>). Newest entry first.
 */
export default function PlayerLedgerScreen({ route }: NativeStackScreenProps<PlayersStackParamList, 'PlayerLedger'>) {
  const { playerId } = route.params;
  const player = useApi<Player>(`/players/${playerId}/`);
  const days = useApi<GameDay[]>('/game-days/', { player: playerId });

  const [pickedId, setPickedId] = useState<number | null>(null);
  const [picking, setPicking] = useState(false);

  const selected = useMemo(
    () => days.data?.find((d) => d.id === pickedId) ?? days.data?.[0] ?? null,
    [days.data, pickedId],
  );
  const ledger = useApi<LedgerRow[]>(selected ? `/game-days/${selected.id}/players/${playerId}/ledger/` : null);
  const rows = useMemo(() => (ledger.data ?? []).slice().reverse(), [ledger.data]);

  const label = (gd: GameDay) => `Game-Day #${gd.number} · ${formatDate(gd.started_at)} · ${gd.status}`;
  const name = player.data?.display_name ?? 'This player';

  return (
    <Page
      underHeader
      subtitle={player.data ? `${player.data.display_name} · ${player.data.account_code}` : undefined}
      loading={days.loading && !days.data}
      error={days.error || player.error}
      refreshing={ledger.refreshing}
      onRefresh={() => {
        days.reload();
        ledger.refresh();
      }}
    >
      {days.data && !days.data.length ? (
        <Text style={styles.muted}>{name} hasn't played in any game-day yet.</Text>
      ) : null}

      {selected ? (
        <>
          <Pressable style={styles.picker} onPress={() => setPicking(true)}>
            <Text style={styles.pickerText}>{label(selected)}</Text>
            <Text style={styles.chevron}>▾</Text>
          </Pressable>

          <Card>
            {ledger.loading && !ledger.data ? (
              <ActivityIndicator color={colors.accent} />
            ) : ledger.error ? (
              <Text style={styles.muted}>Could not load that game-day.</Text>
            ) : !rows.length ? (
              <Text style={styles.muted}>Nothing recorded for {name} that game-day.</Text>
            ) : (
              <LedgerList rows={rows} />
            )}
          </Card>
        </>
      ) : null}

      <Sheet visible={picking} title="Choose a game-day" onClose={() => setPicking(false)}>
        <View style={{ marginTop: spacing.sm }}>
          {(days.data ?? []).map((gd) => (
            <Pressable
              key={gd.id}
              style={[styles.option, gd.id === selected?.id && styles.optionOn]}
              onPress={() => {
                setPickedId(gd.id);
                setPicking(false);
              }}
            >
              <Text style={[styles.optionText, gd.id === selected?.id && { color: colors.accentText, fontWeight: '700' }]}>{label(gd)}</Text>
            </Pressable>
          ))}
        </View>
      </Sheet>
    </Page>
  );
}

const styles = StyleSheet.create({
  muted: { fontSize: 13, color: colors.textSecondary },
  picker: {
    flexDirection: 'row',
    alignItems: 'center',
    height: 52,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    borderRadius: radii.md,
    backgroundColor: colors.surface,
    paddingHorizontal: spacing.md,
    marginBottom: spacing.lg,
  },
  pickerText: { flex: 1, fontSize: 13.5, color: colors.textPrimary },
  chevron: { color: colors.textSecondary, fontSize: 14 },
  option: { paddingVertical: spacing.md, paddingHorizontal: spacing.md, borderRadius: radii.sm },
  optionOn: { backgroundColor: colors.accentBg },
  optionText: { fontSize: 14, color: colors.textPrimary },
});
