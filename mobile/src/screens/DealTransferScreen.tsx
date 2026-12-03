import React, { useMemo, useState } from 'react';
import { ActivityIndicator, Alert, KeyboardAvoidingView, Platform, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { ChevronLeftIcon, SearchIcon } from '../components/icons';
import { Banner, Field, MoneyInput, Screen, TextField, signedNaira } from '../components/ui';
import { api } from '../api/client';
import { readApiError } from '../api/errors';
import { useApi } from '../hooks/useApi';
import type { DealFlowParamList } from '../navigation/types';
import { colors, fonts, radii, spacing } from '../theme/tokens';
import { formatAmountForDisplay, parseAmountInput } from '../utils/amount';
import { N } from '../utils/format';
import type { Player } from '../types/api';

/**
 * Transfer — port of DealTransferView.vue: POST /deals/transfer/ moves part of
 * one player's positive balance to another player (a linked DEAL_TRANSFER_OUT/IN
 * pair, always on Outstanding — no game-day). The recipient is chosen from a
 * searchable sheet; amount can't exceed the available balance and a reason is
 * required.
 *
 * Styled to design/Transfer.dc.html: header drawn here (native header hidden), then three zones —
 * fixed top (available balance + search), a scrolling list of recipients, and a fixed bottom
 * (amount, reason, button).
 */
export default function DealTransferScreen({ route, navigation }: NativeStackScreenProps<DealFlowParamList, 'DealTransfer'>) {
  const { playerId } = route.params;
  const insets = useSafeAreaInsets();
  const player = useApi<Player>(`/players/${playerId}/`);
  const everyone = useApi<Player[]>('/players/');

  const [target, setTarget] = useState<Player | null>(null);
  const [search, setSearch] = useState('');
  const [amount, setAmount] = useState('');
  const [reason, setReason] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const p = player.data;
  const available = p ? Math.max(Number(p.balance), 0) : 0;
  const amt = Number(amount || 0);
  const amountError = !amount ? null : amt <= 0 ? 'Enter an amount greater than zero.' : amt > available ? "Can't exceed the available balance." : null;
  const canSubmit = !!target && amt > 0 && !amountError && !!reason.trim();

  const candidates = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (everyone.data ?? []).filter((x) => x.id !== playerId && (!q || x.display_name.toLowerCase().includes(q)));
  }, [everyone.data, playerId, search]);

  function confirm() {
    if (!p || !target || !canSubmit || submitting) return;
    Alert.alert('Transfer?', `${N(amt)} will move from ${p.display_name} to ${target.display_name}.`, [
      { text: 'Cancel', style: 'cancel' },
      { text: 'Transfer', onPress: submit },
    ]);
  }

  async function submit() {
    if (!p || !target) return;
    setSubmitting(true);
    setError(null);
    try {
      await api.post('/deals/transfer/', {
        source_player: p.id,
        destination_player: target.id,
        amount: String(amt),
        reason: reason.trim(),
      });
      Alert.alert('Done', `${N(amt)} moved from ${p.display_name} to ${target.display_name}.`);
      navigation.goBack();
    } catch (err) {
      setError(readApiError(err, 'Could not complete the transfer.').message);
    } finally {
      setSubmitting(false);
    }
  }

  const canSubmitNow = canSubmit && !submitting;

  return (
    <Screen>
      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <View style={{ height: insets.top }} />
        <View style={styles.header}>
          <Pressable onPress={() => navigation.goBack()} accessibilityRole="button" accessibilityLabel="Back to deal types" style={[styles.back, styles.shadow]}>
            <ChevronLeftIcon color={colors.textSecondary} />
          </Pressable>
          <View style={{ flex: 1 }}>
            <Text style={styles.title}>Transfer</Text>
            {p ? (
              <Text style={styles.subtitle} numberOfLines={1}>
                {p.display_name}
              </Text>
            ) : null}
          </View>
        </View>

        {(player.loading && !p) || (everyone.loading && !everyone.data) ? (
          <ActivityIndicator color={colors.accent} style={{ marginTop: 24 }} />
        ) : !p ? (
          <View style={{ paddingHorizontal: 16 }}>{player.error || everyone.error ? <Banner tone="danger">{player.error || everyone.error || ''}</Banner> : null}</View>
        ) : available <= 0 ? (
          <View style={{ paddingHorizontal: 16 }}>
            <Banner tone="danger">{p.display_name} has no available balance — a Transfer requires a positive balance to give away.</Banner>
          </View>
        ) : (
          <>
            <View style={styles.top}>
              {player.error || everyone.error ? <Banner tone="danger">{player.error || everyone.error || ''}</Banner> : null}
              <View style={[styles.availCard, styles.shadow]}>
                <Text style={styles.availLabel}>Available to transfer</Text>
                <Text style={styles.avail}>+{N(available)}</Text>
              </View>
              <View style={[styles.search, styles.shadow]}>
                <SearchIcon color={colors.textTertiary} />
                <TextInput
                  value={search}
                  onChangeText={setSearch}
                  placeholder="Search players to transfer to…"
                  placeholderTextColor={colors.textTertiary}
                  autoCapitalize="none"
                  autoCorrect={false}
                  accessibilityLabel="Search players to transfer to"
                  style={styles.searchInput}
                />
              </View>
            </View>

            <ScrollView style={{ flex: 1 }} contentContainerStyle={styles.list} keyboardShouldPersistTaps="handled">
              <Text style={styles.listLabel}>
                Transfer to <Text style={{ color: colors.dangerText }}>*</Text>
              </Text>
              {!candidates.length ? <Text style={styles.muted}>No players match.</Text> : null}
              {candidates.map((c) => {
                const bal = Number(c.balance);
                const on = target?.id === c.id;
                return (
                  <Pressable key={c.id} onPress={() => setTarget(c)} accessibilityState={{ selected: on }} style={[styles.option, on && styles.optionOn]}>
                    <Text style={styles.optionName}>{c.display_name}</Text>
                    <Text style={[styles.optionMoney, { color: bal > 0 ? colors.successText : bal < 0 ? colors.dangerText : colors.textTertiary }]}>{signedNaira(bal)}</Text>
                  </Pressable>
                );
              })}
            </ScrollView>

            <View style={[styles.bottom, { paddingBottom: Math.max(insets.bottom, 12) + 4 }]}>
              <Field label="Amount" required error={amountError ?? undefined}>
                <MoneyInput
                  value={formatAmountForDisplay(amount)}
                  onChangeText={(v) => setAmount(parseAmountInput(v))}
                  placeholder="0"
                  keyboardType="number-pad"
                />
              </Field>
              <Field label="Reason" required>
                <TextField value={reason} onChangeText={setReason} placeholder="Why is this being transferred?" multiline />
              </Field>
              {error ? <Banner tone="danger">{error}</Banner> : null}
              <Pressable
                onPress={confirm}
                disabled={!canSubmitNow}
                accessibilityRole="button"
                accessibilityState={{ disabled: !canSubmitNow }}
                style={[styles.button, canSubmit ? styles.buttonOn : styles.buttonOff]}
              >
                {submitting ? <ActivityIndicator color="#fff" /> : <Text style={[styles.buttonText, { color: canSubmit ? '#fff' : colors.textSecondary }]}>Transfer</Text>}
              </Pressable>
            </View>
          </>
        )}
      </KeyboardAvoidingView>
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
  header: { flexDirection: 'row', alignItems: 'center', gap: 10, paddingTop: 4, paddingHorizontal: 16, paddingBottom: 14 },
  back: { width: 32, height: 32, borderRadius: 16, backgroundColor: colors.surface, alignItems: 'center', justifyContent: 'center' },
  title: { fontSize: 18, fontWeight: '600', color: colors.textPrimary },
  subtitle: { fontSize: 12, fontWeight: '500', color: colors.textTertiary },
  top: { paddingHorizontal: 16, paddingBottom: 14 },
  availCard: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    paddingVertical: 12,
    paddingHorizontal: 14,
  },
  availLabel: { fontSize: 12, fontWeight: '600', color: colors.textTertiary },
  avail: { fontFamily: fonts.mono, fontSize: 19, fontWeight: '700', color: colors.successText, fontVariant: ['tabular-nums'] },
  search: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    marginTop: 10,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    paddingHorizontal: 14,
    paddingVertical: 10,
  },
  searchInput: { flex: 1, fontSize: 15, color: colors.textPrimary, padding: 0 },
  list: { paddingHorizontal: 16, paddingBottom: 12, gap: 8 },
  listLabel: { fontSize: 12, fontWeight: '700', textTransform: 'uppercase', letterSpacing: 0.5, color: colors.textTertiary, marginHorizontal: 2, marginBottom: 0 },
  muted: { fontSize: 13, color: colors.textSecondary },
  option: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingVertical: 12,
    paddingHorizontal: 14,
    borderRadius: radii.sm,
    borderWidth: 1.5,
    borderColor: colors.border,
    backgroundColor: colors.surface,
  },
  optionOn: { borderColor: colors.accent, backgroundColor: colors.accentBg },
  optionName: { fontSize: 13.5, fontWeight: '600', color: colors.textPrimary },
  optionMoney: { fontFamily: fonts.mono, fontSize: 13.5, fontWeight: '600', fontVariant: ['tabular-nums'] },
  bottom: { paddingTop: 12, paddingHorizontal: 16, backgroundColor: colors.bg, borderTopWidth: 1, borderTopColor: colors.border },
  button: { height: 52, borderRadius: radii.md, alignItems: 'center', justifyContent: 'center' },
  buttonOn: { backgroundColor: colors.accent },
  buttonOff: { backgroundColor: colors.borderStrong },
  buttonText: { fontSize: 15, fontWeight: '600' },
});
