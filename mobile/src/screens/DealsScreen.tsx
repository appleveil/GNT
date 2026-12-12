import React, { useMemo, useState } from 'react';
import { ActivityIndicator, FlatList, Pressable, RefreshControl, StyleSheet, Text, TextInput, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { PlusIcon, SearchIcon } from '../components/icons';
import Sheet from '../components/Sheet';
import { Banner, Screen, TextField } from '../components/ui';
import { useApi } from '../hooks/useApi';
import type { DealsStackParamList } from '../navigation/types';
import { colors, fonts, radii, spacing } from '../theme/tokens';
import { N } from '../utils/format';
import type { ActiveDeal, Player } from '../types/api';

/**
 * Deals home, styled to design/Main.dc.html: a fixed header and search box over a
 * scrolling list where every player is its own white card (38px initials avatar,
 * name, "Profit split active" line, mono balance, chevron). Tapping a card opens
 * that player's deal picker. Balance: credit green with "+", debt red with "−",
 * zero grey "₦0".
 */

const initialsOf = (name: string) =>
  name
    .split(/\s+/)
    .filter(Boolean)
    .map((w) => w[0])
    .join('')
    .slice(0, 2)
    .toUpperCase();

const pctText = (pct: number) => `${Math.abs(pct).toFixed(1).replace(/\.0$/, '')}%`;

/**
 * The deal's result over its whole life — stake covered vs payout cuts taken. The absolute
 * amount in the normal text colour, then the percentage (of the stake covered) in
 * parentheses, coloured green for profit, red for a loss, grey at 0%. A payout-only deal has
 * no stake, so no percentage: its amount is shown signed instead so the direction isn't lost.
 */
function DealResult({ deal }: { deal: ActiveDeal }) {
  const net = Number(deal.net);
  const tone = net > 0 ? colors.successText : net < 0 ? colors.dangerText : colors.textTertiary;
  return (
    <Text style={styles.result}>
      {deal.net_pct !== null ? N(Math.abs(net)) : net > 0 ? `+${N(net)}` : N(net)}
      {deal.net_pct !== null ? <Text style={{ color: tone }}> ({pctText(Number(deal.net_pct))})</Text> : null}
    </Text>
  );
}

export default function DealsScreen() {
  const nav = useNavigation<NativeStackNavigationProp<DealsStackParamList>>();
  const insets = useSafeAreaInsets();
  const players = useApi<Player[]>('/players/');
  const deals = useApi<ActiveDeal[]>('/deals/profit-split/active/');
  const [search, setSearch] = useState('');

  const [adding, setAdding] = useState(false);
  const [pickSearch, setPickSearch] = useState('');

  const dealByPlayer = useMemo(() => new Map((deals.data ?? []).map((d) => [d.player, d])), [deals.data]);
  // The page lists only players with an active deal; "+" reaches everyone else.
  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    const active = (players.data ?? []).filter((p) => dealByPlayer.has(p.id));
    if (!q) return active;
    return active.filter((p) => p.display_name.toLowerCase().includes(q) || (p.account_codes ?? [p.account_code]).some((c) => c.toLowerCase().includes(q)));
  }, [players.data, dealByPlayer, search]);

  const candidates = useMemo(() => {
    const q = pickSearch.trim().toLowerCase();
    return (players.data ?? []).filter((p) => !q || p.display_name.toLowerCase().includes(q) || (p.account_codes ?? [p.account_code]).some((c) => c.toLowerCase().includes(q)));
  }, [players.data, pickSearch]);

  function choosePlayer(id: number) {
    setAdding(false);
    setPickSearch('');
    nav.navigate('DealPicker', { playerId: id });
  }

  return (
    <Screen>
      <View style={{ height: insets.top }} />
      <View style={styles.header}>
        <Text style={styles.title}>Deals</Text>
        <Text style={styles.subtitle}>Active deals</Text>
      </View>

      <View style={styles.searchWrap}>
        <View style={[styles.search, styles.shadow]}>
          <SearchIcon color={colors.textTertiary} />
          <TextInput
            style={styles.searchInput}
            value={search}
            onChangeText={setSearch}
            placeholder="Search players…"
            placeholderTextColor={colors.textTertiary}
            accessibilityLabel="Search players"
            autoCapitalize="none"
            autoCorrect={false}
          />
        </View>
        <Pressable
          onPress={() => setAdding(true)}
          accessibilityRole="button"
          accessibilityLabel="Add a deal"
          style={({ pressed }) => [styles.add, styles.shadow, pressed && { opacity: 0.8 }]}
        >
          <PlusIcon color={colors.surface} />
        </Pressable>
      </View>

      {(players.loading && !players.data) || (deals.loading && !deals.data) ? (
        <ActivityIndicator color={colors.accent} style={{ marginTop: spacing.xl }} />
      ) : (
        <FlatList
          data={filtered}
          keyExtractor={(p) => String(p.id)}
          keyboardShouldPersistTaps="handled"
          contentContainerStyle={styles.list}
          ItemSeparatorComponent={() => <View style={{ height: 8 }} />}
          refreshControl={
            <RefreshControl
              refreshing={players.refreshing}
              onRefresh={() => {
                players.refresh();
                deals.reload();
              }}
              tintColor={colors.accent}
            />
          }
          ListHeaderComponent={players.error || deals.error ? <Banner tone="danger">{players.error || deals.error}</Banner> : null}
          ListEmptyComponent={
            players.error || deals.error ? null : (
              <Text style={styles.empty}>{search.trim() ? 'No active deals match.' : 'No active deals yet. Tap + to add one.'}</Text>
            )
          }
          renderItem={({ item: p }) => {
            const deal = dealByPlayer.get(p.id);
            return (
              <Pressable
                onPress={() => nav.navigate('DealPicker', { playerId: p.id })}
                style={({ pressed }) => [styles.card, styles.shadow, pressed && { opacity: 0.7 }]}
              >
                <View style={styles.avatar}>
                  <Text style={styles.avatarText}>{initialsOf(p.display_name)}</Text>
                </View>
                <View style={{ flex: 1, minWidth: 0 }}>
                  <Text style={styles.name} numberOfLines={1}>
                    {p.display_name}
                  </Text>
                  <Text style={styles.ps}>Profit split active</Text>
                </View>
                {deal ? <DealResult deal={deal} /> : null}
              </Pressable>
            );
          }}
        />
      )}

      <Sheet visible={adding} title="Add a deal" subtitle="Select a player" onClose={() => setAdding(false)}>
        <View style={{ marginBottom: spacing.md }}>
          <TextField value={pickSearch} onChangeText={setPickSearch} placeholder="Search players…" autoCapitalize="none" />
        </View>
        {!candidates.length ? <Text style={styles.empty}>No players match.</Text> : null}
        {candidates.map((p) => (
          <Pressable key={p.id} onPress={() => choosePlayer(p.id)} style={styles.pickRow}>
            <View style={styles.avatar}>
              <Text style={styles.avatarText}>{initialsOf(p.display_name)}</Text>
            </View>
            <Text style={[styles.name, { flex: 1 }]} numberOfLines={1}>
              {p.display_name}
            </Text>
          </Pressable>
        ))}
      </Sheet>
    </Screen>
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
  header: { paddingTop: 4, paddingHorizontal: 16, paddingBottom: 14 },
  title: { fontSize: 18, fontWeight: '600', color: colors.textPrimary },
  subtitle: { fontSize: 12, fontWeight: '500', color: colors.textTertiary },
  searchWrap: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingHorizontal: 16, paddingBottom: 14 },
  add: {
    width: 42,
    height: 42,
    borderRadius: radii.md,
    backgroundColor: colors.accent,
    alignItems: 'center',
    justifyContent: 'center',
  },
  pickRow: { flexDirection: 'row', alignItems: 'center', gap: 12, paddingVertical: 10 },
  search: {
    flex: 1,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    paddingVertical: 10,
    paddingHorizontal: 14,
  },
  searchInput: { flex: 1, fontSize: 15, color: colors.textPrimary, padding: 0 },
  list: { paddingHorizontal: 16, paddingBottom: 24 },
  empty: { fontSize: 13, color: colors.textSecondary },
  card: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    paddingVertical: 12,
    paddingHorizontal: 14,
  },
  avatar: {
    width: 38,
    height: 38,
    borderRadius: 19,
    backgroundColor: colors.accentBg,
    alignItems: 'center',
    justifyContent: 'center',
  },
  avatarText: { fontSize: 14, fontWeight: '600', color: colors.accentText },
  name: { fontSize: 14.5, fontWeight: '600', color: colors.textPrimary },
  ps: { fontSize: 11, fontWeight: '600', color: colors.accentText },
  result: { fontFamily: fonts.mono, fontSize: 13.5, fontWeight: '600', color: colors.textPrimary, fontVariant: ['tabular-nums'] },
});
