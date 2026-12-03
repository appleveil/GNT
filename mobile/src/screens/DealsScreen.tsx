import React, { useMemo, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import Badge from '../components/Badge';
import Page from '../components/Page';
import { Card, TextField } from '../components/ui';
import { useApi } from '../hooks/useApi';
import type { DealsStackParamList } from '../navigation/types';
import { colors, spacing } from '../theme/tokens';
import { N } from '../utils/format';
import type { Player } from '../types/api';

/**
 * Deals home: pick a player to open their deal page (Fixed / Transfer / Stake &
 * Profit Split, plus that player's deal history). Balance reads green with "+"
 * for credit, red with "−" for debt. "Profit split active" tags players with a
 * live arrangement. Mirrors the web, where deals are reached per player.
 */
export default function DealsScreen() {
  const nav = useNavigation<NativeStackNavigationProp<DealsStackParamList>>();
  const players = useApi<Player[]>('/players/');
  const deals = useApi<{ player: number }[]>('/deals/profit-split/active/');
  const [search, setSearch] = useState('');

  const dealIds = useMemo(() => new Set((deals.data ?? []).map((d) => d.player)), [deals.data]);
  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    const all = players.data ?? [];
    if (!q) return all;
    return all.filter((p) => p.display_name.toLowerCase().includes(q) || p.account_code.toLowerCase().includes(q));
  }, [players.data, search]);

  return (
    <Page
      title="Deals"
      subtitle="Choose a player to set up or review a deal."
      loading={players.loading && !players.data}
      error={players.error}
      refreshing={players.refreshing}
      onRefresh={() => {
        players.refresh();
        deals.reload();
      }}
    >
      <View style={{ marginBottom: spacing.lg }}>
        <TextField value={search} onChangeText={setSearch} placeholder="Search players…" autoCapitalize="none" />
      </View>

      <Card>
        {!filtered.length ? <Text style={styles.muted}>No players match.</Text> : null}
        {filtered.map((p, i) => {
          const bal = Number(p.balance);
          return (
            <Pressable key={p.id} onPress={() => nav.navigate('DealPicker', { playerId: p.id })} style={[styles.row, i > 0 && styles.rowBorder]}>
              <View style={{ flex: 1 }}>
                <Text style={styles.name}>{p.display_name}</Text>
                {dealIds.has(p.id) ? (
                  <View style={{ marginTop: 4 }}>
                    <Badge label="Profit split active" tone="success" />
                  </View>
                ) : null}
              </View>
              <Text style={[styles.money, bal > 0 && { color: colors.successText }, bal < 0 && { color: colors.dangerText }]}>
                {bal > 0 ? '+' : ''}
                {N(bal)}
              </Text>
            </Pressable>
          );
        })}
      </Card>
    </Page>
  );
}

const styles = StyleSheet.create({
  muted: { fontSize: 13, color: colors.textSecondary },
  row: { flexDirection: 'row', alignItems: 'center', gap: spacing.md, paddingVertical: spacing.md },
  rowBorder: { borderTopWidth: 1, borderTopColor: colors.border },
  name: { fontSize: 14.5, fontWeight: '600', color: colors.textPrimary },
  money: { fontSize: 14.5, fontWeight: '700', color: colors.textSecondary, fontVariant: ['tabular-nums'] },
});
