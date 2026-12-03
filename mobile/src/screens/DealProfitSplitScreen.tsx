import React, { useState } from 'react';
import { Alert, Platform, Pressable, StyleSheet, Switch, Text, View } from 'react-native';
import DateTimePicker from '@react-native-community/datetimepicker';
import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import Page from '../components/Page';
import ProfitSplitSummary from '../components/ProfitSplitSummary';
import { Banner, Card, Field, LinkButton, MoneyInput, PrimaryButton, RadioOption, SegmentedControl, TextField } from '../components/ui';
import { api } from '../api/client';
import { readApiError } from '../api/errors';
import { useApi } from '../hooks/useApi';
import type { DealFlowParamList } from '../navigation/types';
import { colors, radii, spacing } from '../theme/tokens';
import { formatAmountForDisplay, parseAmountInput } from '../utils/amount';
import { formatDate } from '../utils/format';
import type { Player, ProfitSplitStatus } from '../types/api';

/**
 * Stake and Profit Split — port of DealProfitSplitView.vue, wired to the real
 * ProfitSplitArrangement model:
 *  - Stake / Payout are opt-in. The backend has no "off" state for either, so
 *    "Stake off" sends house_stake_pct and cap_amount as 0, and "Payout off"
 *    sends CUSTOM_RATIO with 0% (a harmless no-op, never omitted fields).
 *  - A deal with no end condition runs until it is ended ("Indefinite").
 *  - Ending an arrangement is confirm-only: the backend takes no reason.
 *  - Only one deal can be active per player: while one is, the form is hidden and the Owner
 *    must end it first (the server refuses a second one too).
 * Resets: One-off (the cap is a lifetime total), Per game (the cap refills each game;
 * optional end conditions, checked in the order the server checks them — whichever is
 * reached first ends stake cover: max total value, last covered game-day, number of
 * games), or Indefinitely (the cap refills each game and a max total value is REQUIRED;
 * the house's exposure is net of its payout cuts, so returns free the limit up again).
 * The payout cut is taken for as long as the deal is open, whatever the stake is doing.
 */

type Cadence = 'ONE_OFF' | 'PER_GAME' | 'INDEFINITE';
type Basis = 'BEFORE_BUYIN' | 'AFTER_BUYIN';
type Method = 'STAKE_RATIO' | 'CUSTOM_RATIO' | 'FIXED';

const CADENCE_OPTIONS: { label: string; value: Cadence }[] = [
  { label: 'One-off', value: 'ONE_OFF' },
  { label: 'Per game', value: 'PER_GAME' },
  { label: 'Indefinitely', value: 'INDEFINITE' },
];
const BASIS_OPTIONS: { label: string; value: Basis }[] = [
  { label: 'Before buy-in', value: 'BEFORE_BUYIN' },
  { label: 'After buy-in', value: 'AFTER_BUYIN' },
];

const pct = (v: string) => v.replace(/[^0-9.]/g, '').replace(/(\..*)\./g, '$1'); // digits and at most one dot
const pctError = (v: string) => (v !== '' && (Number.isNaN(Number(v)) || Number(v) < 0 ? "Can't be negative." : Number(v) > 100 ? "Can't be more than 100%." : null));
const toIsoDate = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

export default function DealProfitSplitScreen({ route, navigation }: NativeStackScreenProps<DealFlowParamList, 'DealProfitSplit'>) {
  const { playerId } = route.params;
  const player = useApi<Player>(`/players/${playerId}/`);
  const status = useApi<ProfitSplitStatus | null>(`/deals/profit-split/${playerId}/`);

  const [showForm, setShowForm] = useState<boolean | null>(null); // null = decide once status loads
  const [ending, setEnding] = useState(false);

  // Stake
  const [stakeOn, setStakeOn] = useState(false);
  const [housePct, setHousePct] = useState('');
  const [cap, setCap] = useState('');
  const [cadence, setCadence] = useState<Cadence>('ONE_OFF');
  const [maxValue, setMaxValue] = useState('');
  const [endsOn, setEndsOn] = useState<string>(''); // YYYY-MM-DD
  const [showPicker, setShowPicker] = useState(false);
  const [maxGames, setMaxGames] = useState('');
  // Payout
  const [payoutOn, setPayoutOn] = useState(false);
  const [basis, setBasis] = useState<Basis>('AFTER_BUYIN');
  const [method, setMethod] = useState<Method>('STAKE_RATIO');
  const [customPct, setCustomPct] = useState('');
  const [fixedAmount, setFixedAmount] = useState('');
  const [fixedOffset, setFixedOffset] = useState('');

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const p = player.data;
  const current = status.data;
  // The form only shows when the player has no active deal (the server refuses a second one).
  const formVisible = !current && (showForm ?? !status.loading);

  const stakeRatioAllowed = stakeOn && Number(housePct) > 0;
  const housePctErr = stakeOn ? pctError(housePct) : null;
  const customPctErr = payoutOn && method === 'CUSTOM_RATIO' ? pctError(customPct) : null;
  const indefiniteNeedsMax = stakeOn && cadence === 'INDEFINITE' && !(Number(maxValue) > 0);
  const canSubmit = (stakeOn || payoutOn) && !housePctErr && !customPctErr && !indefiniteNeedsMax && !submitting;

  function toggleStake(on: boolean) {
    setStakeOn(on);
    // "Ratio: according to stake" is meaningless with no stake set.
    if (!on && method === 'STAKE_RATIO') setMethod('CUSTOM_RATIO');
  }

  async function submit() {
    if (!p || !canSubmit) return;
    setSubmitting(true);
    setError(null);
    try {
      const payload: Record<string, unknown> = {
        player: p.id,
        house_stake_pct: stakeOn ? String(Number(housePct) || 0) : '0',
        cap_amount: stakeOn ? String(Number(cap) || 0) : '0',
        reset_cadence: stakeOn ? cadence : 'ONE_OFF',
      };
      if (stakeOn && cadence === 'PER_GAME') {
        // Only the calendar date matters to the server: it is the last game-day that gets cover.
        if (endsOn) payload.ends_at = new Date(endsOn).toISOString();
        if (maxGames) payload.max_resets = Number(maxGames);
        if (maxValue) payload.max_cumulative_value = String(Number(maxValue) || 0);
      }
      if (stakeOn && cadence === 'INDEFINITE') payload.max_cumulative_value = String(Number(maxValue) || 0);
      if (payoutOn) {
        payload.payout_basis = basis;
        payload.payout_split_method = method;
        if (method === 'CUSTOM_RATIO') payload.custom_ratio_pct = String(Number(customPct) || 0);
        if (method === 'FIXED') {
          payload.fixed_amount = String(Number(fixedAmount) || 0);
          if (fixedOffset) payload.fixed_offset = String(Number(fixedOffset) || 0);
        }
      } else {
        payload.payout_split_method = 'CUSTOM_RATIO';
        payload.custom_ratio_pct = '0';
      }
      await api.post('/deals/profit-split/', payload);
      Alert.alert('Saved', `Arrangement set up for ${p.display_name}.`);
      navigation.goBack();
    } catch (err) {
      setError(readApiError(err, 'Could not save this arrangement.').message);
    } finally {
      setSubmitting(false);
    }
  }

  function confirmEnd() {
    Alert.alert('End this arrangement?', "The per-period cap stops applying to future buy-ins — this doesn't undo any stake already covered.", [
      { text: 'Cancel', style: 'cancel' },
      { text: 'End it', style: 'destructive', onPress: endArrangement },
    ]);
  }

  async function endArrangement() {
    if (!current) return;
    setEnding(true);
    try {
      await api.post(`/deals/profit-split/${current.arrangement.id}/deactivate/`);
      await status.reload();
      setShowForm(true);
    } catch (err) {
      Alert.alert('Could not end this arrangement', readApiError(err, 'Could not end this arrangement.').message);
    } finally {
      setEnding(false);
    }
  }

  return (
    <Page
      underHeader
      loading={(player.loading && !p) || status.loading}
      error={player.error || status.error}
    >
      {p ? (
        <>
          <Text style={styles.title}>Stake and Profit Split</Text>
          <Text style={styles.sub}>
            {p.display_name} · {p.account_code}
          </Text>

          {current ? <ProfitSplitSummary status={current} onEnd={ending ? undefined : confirmEnd} /> : null}

          {current ? (
            <Text style={styles.replace}>
              {p.display_name} already has an active deal. End it to set up a new one — only one can be active at a time.
            </Text>
          ) : null}

          {formVisible ? (
            <>
              <Card>
                <ToggleRow label="Stake — house covers part of buy-in" value={stakeOn} onChange={toggleStake} />
                {stakeOn ? (
                  <View style={{ marginTop: spacing.md }}>
                    <Field label="House stake %" error={housePctErr || undefined}>
                      <TextField value={housePct} onChangeText={(v) => setHousePct(pct(v))} placeholder="0" keyboardType="decimal-pad" />
                    </Field>
                    <Field label="Cap per game">
                      <MoneyInput
                        value={formatAmountForDisplay(cap)}
                        onChangeText={(v) => setCap(parseAmountInput(v))}
                        placeholder="0"
                        keyboardType="number-pad"
                      />
                    </Field>
                    <Field label="Resets">
                      <SegmentedControl options={CADENCE_OPTIONS} value={cadence} onChange={setCadence} />
                    </Field>
                    {cadence === 'INDEFINITE' ? (
                      <Field
                        label="Max total value covered"
                        required
                        helper="The most the house can have at risk at once, after what it takes back at payout. Stake stays available while it's under this."
                      >
                        <MoneyInput
                          value={formatAmountForDisplay(maxValue)}
                          onChangeText={(v) => setMaxValue(parseAmountInput(v))}
                          placeholder="0"
                          keyboardType="number-pad"
                        />
                      </Field>
                    ) : null}
                    {cadence === 'PER_GAME' ? (
                      <>
                        <Field label="Max total value covered" optional>
                          <MoneyInput
                            value={formatAmountForDisplay(maxValue)}
                            onChangeText={(v) => setMaxValue(parseAmountInput(v))}
                            placeholder="Unlimited"
                            keyboardType="number-pad"
                          />
                        </Field>
                        <Field
                          label="Last covered game-day"
                          optional
                          helper="Game-days that start on this date, or after midnight but before 6am the next morning, still get cover. Leave empty to run until ended."
                        >
                          <Pressable onPress={() => setShowPicker(true)} style={styles.dateInput}>
                            <Text style={endsOn ? styles.dateText : styles.datePlaceholder}>
                              {endsOn ? formatDate(new Date(`${endsOn}T12:00:00`).toISOString()) : 'No end date'}
                            </Text>
                          </Pressable>
                          {endsOn ? <LinkButton title="Clear date" onPress={() => setEndsOn('')} /> : null}
                          {showPicker ? (
                            <View style={{ marginTop: spacing.sm }}>
                              <DateTimePicker
                                value={endsOn ? new Date(`${endsOn}T12:00:00`) : new Date()}
                                mode="date"
                                minimumDate={new Date()}
                                display={Platform.OS === 'ios' ? 'inline' : 'calendar'}
                                onValueChange={(_event, date) => {
                                  setEndsOn(toIsoDate(date));
                                  if (Platform.OS === 'android') setShowPicker(false);
                                }}
                                onDismiss={() => setShowPicker(false)}
                              />
                              {Platform.OS === 'ios' ? <LinkButton title="Done" onPress={() => setShowPicker(false)} /> : null}
                            </View>
                          ) : null}
                        </Field>
                        <Field label="Number of games" optional>
                          <TextField
                            value={maxGames}
                            onChangeText={(v) => setMaxGames(v.replace(/\D/g, ''))}
                            placeholder="Unlimited"
                            keyboardType="number-pad"
                          />
                        </Field>
                      </>
                    ) : null}
                  </View>
                ) : null}
              </Card>

              <Card>
                <ToggleRow label="Payout — house takes a cut when chips return" value={payoutOn} onChange={setPayoutOn} />
                {payoutOn ? (
                  <View style={{ marginTop: spacing.md }}>
                    <Field label="Basis">
                      <SegmentedControl options={BASIS_OPTIONS} value={basis} onChange={setBasis} />
                    </Field>
                    <RadioOption
                      title="Ratio: according to stake"
                      subtitle="House's cut matches its stake percentage."
                      checked={method === 'STAKE_RATIO'}
                      disabled={!stakeRatioAllowed}
                      onPress={() => setMethod('STAKE_RATIO')}
                    />
                    <RadioOption
                      title="Ratio: house percentage"
                      subtitle="A percentage of the winnings."
                      checked={method === 'CUSTOM_RATIO'}
                      onPress={() => setMethod('CUSTOM_RATIO')}
                    />
                    <RadioOption title="Fixed amount" subtitle="A set amount per payout." checked={method === 'FIXED'} onPress={() => setMethod('FIXED')} />
                    {method === 'CUSTOM_RATIO' ? (
                      <View style={{ marginTop: spacing.md }}>
                        <Field label="House percentage" error={customPctErr || undefined}>
                          <TextField value={customPct} onChangeText={(v) => setCustomPct(pct(v))} placeholder="0" keyboardType="decimal-pad" />
                        </Field>
                      </View>
                    ) : null}
                    {method === 'FIXED' ? (
                      <View style={{ marginTop: spacing.md }}>
                        <Field label="Fixed amount">
                          <MoneyInput
                            value={formatAmountForDisplay(fixedAmount)}
                            onChangeText={(v) => setFixedAmount(parseAmountInput(v))}
                            placeholder="0"
                            keyboardType="number-pad"
                          />
                        </Field>
                        <Field label="Off-set" optional>
                          <MoneyInput
                            value={formatAmountForDisplay(fixedOffset)}
                            onChangeText={(v) => setFixedOffset(parseAmountInput(v))}
                            placeholder="0"
                            keyboardType="number-pad"
                          />
                        </Field>
                      </View>
                    ) : null}
                  </View>
                ) : null}
              </Card>

              {!stakeOn && !payoutOn ? <Banner tone="info">Turn on Stake, Payout, or both to save an arrangement.</Banner> : null}
              {error ? <Banner tone="danger">{error}</Banner> : null}
              <PrimaryButton title="Save arrangement" onPress={submit} disabled={!canSubmit} loading={submitting} />
            </>
          ) : null}
        </>
      ) : null}
    </Page>
  );
}

function ToggleRow({ label, value, onChange }: { label: string; value: boolean; onChange: (v: boolean) => void }) {
  return (
    <View style={styles.toggleRow}>
      <Text style={styles.toggleLabel}>{label}</Text>
      <Switch
        value={value}
        onValueChange={onChange}
        trackColor={{ false: colors.borderStrong, true: colors.accent }}
        thumbColor="#fff"
      />
    </View>
  );
}

const styles = StyleSheet.create({
  title: { fontSize: 22, fontWeight: '700', color: colors.textPrimary },
  sub: { fontSize: 12.5, color: colors.textSecondary, marginTop: 2, marginBottom: spacing.lg },
  replace: { fontSize: 12, color: colors.textSecondary, marginBottom: spacing.lg },
  toggleRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: spacing.md },
  toggleLabel: { flex: 1, fontSize: 13.5, fontWeight: '600', color: colors.textPrimary },
  dateInput: {
    height: 52,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    borderRadius: radii.md,
    backgroundColor: colors.surface,
    paddingHorizontal: spacing.md,
    justifyContent: 'center',
  },
  dateText: { fontSize: 15, color: colors.textPrimary },
  datePlaceholder: { fontSize: 15, color: colors.textTertiary },
});
