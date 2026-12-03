import React, { useState } from 'react';
import { ActivityIndicator, Alert, KeyboardAvoidingView, Platform, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { ChevronLeftIcon, WarningIcon } from '../components/icons';
import { Banner, Card, Field, MoneyInput, Screen, TextField } from '../components/ui';
import { api } from '../api/client';
import { readApiError } from '../api/errors';
import { useApi } from '../hooks/useApi';
import type { DealFlowParamList } from '../navigation/types';
import { colors, fonts, radii, spacing } from '../theme/tokens';
import { formatAmountForDisplay, parseAmountInput } from '../utils/amount';
import { N } from '../utils/format';
import type { GameDay, Player } from '../types/api';

/**
 * Fixed write-off — port of DealFixedView.vue: POST /transactions/ {type:
 * WRITE_OFF}. Reduces a player's outstanding debt by a fixed amount; the server
 * caps it at the debt and requires a reason. It's attached to the open game-day
 * if there is one (otherwise it lands on Outstanding). Can't be reversed.
 *
 * Styled to design/Fixed.dc.html: the header is drawn here (the stack's native header is hidden
 * for this screen), the form scrolls, and the 52px "Apply write-off" button is pinned at the bottom.
 */
export default function DealFixedScreen({ route, navigation }: NativeStackScreenProps<DealFlowParamList, 'DealFixed'>) {
  const { playerId } = route.params;
  const insets = useSafeAreaInsets();
  const player = useApi<Player>(`/players/${playerId}/`);
  const openDays = useApi<GameDay[]>('/game-days/', { status: 'OPEN' });

  const [amount, setAmount] = useState('');
  const [reason, setReason] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const p = player.data;
  const outstanding = p ? Math.max(-Number(p.balance), 0) : 0;
  const amt = Number(amount || 0);
  const amountError = !amount ? null : amt <= 0 ? 'Enter an amount greater than zero.' : amt > outstanding ? "Can't enter more than the outstanding balance." : null;
  const canSubmit = !!p && outstanding > 0 && amt > 0 && !amountError && !!reason.trim();

  function confirm() {
    if (!p || !canSubmit || submitting) return;
    Alert.alert('Apply write-off?', `${N(amt)} will be cleared from ${p.display_name}'s outstanding balance. This can't be reversed.`, [
      { text: 'Cancel', style: 'cancel' },
      { text: 'Apply', style: 'destructive', onPress: submit },
    ]);
  }

  async function submit() {
    if (!p) return;
    setSubmitting(true);
    setError(null);
    try {
      const openDay = openDays.data?.[0];
      await api.post('/transactions/', {
        type: 'WRITE_OFF',
        player: p.id,
        amount: String(amt),
        notes: reason.trim(),
        ...(openDay ? { game_day: openDay.id } : {}),
      });
      Alert.alert('Done', `${N(amt)} cleared from ${p.display_name}'s outstanding balance.`);
      navigation.goBack();
    } catch (err) {
      setError(readApiError(err, 'Could not apply the write-off.').message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Screen>
      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <View style={{ height: insets.top }} />
        <View style={styles.header}>
          <Pressable onPress={() => navigation.goBack()} accessibilityRole="button" accessibilityLabel="Back to deal types" style={[styles.back, styles.shadow]}>
            <ChevronLeftIcon color={colors.textSecondary} />
          </Pressable>
          <View style={{ flex: 1 }}>
            <Text style={styles.title}>Fixed</Text>
            {p ? (
              <Text style={styles.subtitle} numberOfLines={1}>
                {p.display_name}
              </Text>
            ) : null}
          </View>
        </View>

        {player.loading && !p ? (
          <ActivityIndicator color={colors.accent} style={{ marginTop: 24 }} />
        ) : (
          <>
            <ScrollView contentContainerStyle={styles.body} keyboardShouldPersistTaps="handled" automaticallyAdjustKeyboardInsets>
              {player.error ? <Banner tone="danger">{player.error}</Banner> : null}
              {p ? (
                <>
                  <Card style={styles.balanceCard}>
                    <Text style={styles.balanceLabel}>Outstanding</Text>
                    <Text style={[styles.balance, outstanding > 0 && { color: colors.dangerText }]}>{N(outstanding)}</Text>
                  </Card>

                  <Field label="Clear balance by" required error={amountError ?? undefined}>
                    <MoneyInput
                      value={formatAmountForDisplay(amount)}
                      onChangeText={(v) => setAmount(parseAmountInput(v))}
                      placeholder="0"
                      keyboardType="number-pad"
                    />
                    <Pressable onPress={() => setAmount(String(outstanding))} style={{ paddingVertical: 6 }}>
                      <Text style={styles.link}>Clear all ({N(outstanding)})</Text>
                    </Pressable>
                  </Field>

                  <Field label="Reason" required>
                    <TextField value={reason} onChangeText={setReason} placeholder="Why is this being written off?" multiline />
                  </Field>

                  <View style={styles.warn}>
                    <View style={{ marginTop: 1 }}>
                      <WarningIcon color={colors.warningText} />
                    </View>
                    <Text style={styles.warnText}>This can't be reversed once submitted.</Text>
                  </View>
                  {error ? (
                    <View style={{ marginTop: spacing.md }}>
                      <Banner tone="danger">{error}</Banner>
                    </View>
                  ) : null}
                </>
              ) : null}
            </ScrollView>

            <View style={[styles.footer, { paddingBottom: Math.max(insets.bottom, 12) + 4 }]}>
              <Pressable
                onPress={confirm}
                disabled={!canSubmit || submitting}
                accessibilityRole="button"
                accessibilityState={{ disabled: !canSubmit || submitting }}
                style={[styles.button, canSubmit ? styles.buttonOn : styles.buttonOff]}
              >
                {submitting ? (
                  <ActivityIndicator color="#fff" />
                ) : (
                  <Text style={[styles.buttonText, { color: canSubmit ? '#fff' : colors.textSecondary }]}>Apply write-off</Text>
                )}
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
  body: { paddingHorizontal: 16, paddingBottom: 24 },
  balanceCard: {
    alignItems: 'center',
    paddingVertical: 20,
    paddingHorizontal: 16,
    marginBottom: 14,
    shadowColor: colors.textPrimary,
    shadowOpacity: 0.06,
    shadowRadius: 3,
    shadowOffset: { width: 0, height: 1 },
    elevation: 1,
  },
  balanceLabel: { fontSize: 12, fontWeight: '600', letterSpacing: 0.4, textTransform: 'uppercase', color: colors.textTertiary },
  balance: { fontFamily: fonts.mono, fontSize: 30, fontWeight: '600', marginTop: 4, color: colors.textPrimary, fontVariant: ['tabular-nums'] },
  link: { fontSize: 13, fontWeight: '600', color: colors.accentText },
  warn: { flexDirection: 'row', alignItems: 'flex-start', gap: 10, padding: 12, paddingHorizontal: 14, borderRadius: radii.sm, backgroundColor: colors.warningBg },
  warnText: { flex: 1, fontSize: 12.5, lineHeight: 19, color: colors.warningText },
  footer: { paddingTop: 12, paddingHorizontal: 16, backgroundColor: colors.bg },
  button: { height: 52, borderRadius: radii.md, alignItems: 'center', justifyContent: 'center' },
  buttonOn: { backgroundColor: colors.accent },
  buttonOff: { backgroundColor: colors.borderStrong },
  buttonText: { fontSize: 15, fontWeight: '600' },
});
