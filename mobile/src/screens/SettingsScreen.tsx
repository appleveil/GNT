import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Pressable, StyleSheet, Switch, Text, View } from 'react-native';
import Page from '../components/Page';
import Sheet from '../components/Sheet';
import { Banner, Card, Field, MoneyInput, OutlineDangerButton, PrimaryButton, RadioOption, SegmentedControl, TextField } from '../components/ui';
import { api } from '../api/client';
import { readApiError } from '../api/errors';
import { useApi } from '../hooks/useApi';
import { colors, fonts, radii, spacing } from '../theme/tokens';
import { formatAmountForDisplay, parseAmountInput } from '../utils/amount';
import { N, formatDate } from '../utils/format';
import type { ClubSettings, ConversionRate, Game, GameDay, GameTable } from '../types/api';

/**
 * Club settings — port of ClubSettingsView.vue (Owner view): Require approval, Dashboard, Deals
 * list, Cashier permissions, Payout auto-approval, Floor rules, Tables, FX rates. Every change is a
 * PATCH to /club-settings/ (or /tables/{id}/, /conversion-rates/set_rate/) that the server logs in
 * the Activity log; switches wait for the server's answer rather than flipping optimistically.
 */

const APPROVAL_TOGGLES: { field: keyof ClubSettings; label: string; note?: string }[] = [
  { field: 'require_approval_open_game_day', label: 'Open a game-day' },
  { field: 'require_approval_close_game_day', label: 'Close a game-day', note: 'A chip discrepancy always still requires sign-off, regardless of this.' },
  { field: 'require_approval_issue_chips', label: 'Issue chips' },
  { field: 'require_approval_return_chips', label: 'Return chips' },
  { field: 'require_approval_add_tip', label: 'Add a tip' },
  { field: 'require_approval_add_rake', label: 'Add rake' },
];

const CURRENCIES = [
  { label: 'USD', value: 'USD' },
  { label: 'GBP', value: 'GBP' },
  { label: 'EUR', value: 'EUR' },
  { label: 'Other', value: 'OTHER' },
];

const digits = (v: string) => v.replace(/\D/g, '');
const decimal = (v: string) => v.replace(/[^0-9.]/g, '').replace(/(\..*)\./g, '$1'); // digits and at most one dot

export default function SettingsScreen() {
  const settings = useApi<ClubSettings>('/club-settings/');
  const tables = useApi<GameTable[]>('/tables/');
  const games = useApi<Game[]>('/games/');
  const rates = useApi<ConversionRate[]>('/conversion-rates/');
  const gameDays = useApi<GameDay[]>('/game-days/');

  const s = settings.data;
  const [saving, setSaving] = useState<string | null>(null); // the field whose PATCH is in flight
  const [error, setError] = useState<string | null>(null);

  const [threshold, setThreshold] = useState('');
  const [minTime, setMinTime] = useState('');
  const [awayMax, setAwayMax] = useState('');
  const seeded = useRef(false);
  useEffect(() => {
    // Seed the number fields once, so a refetch on focus never overwrites what is being typed.
    if (s && !seeded.current) {
      seeded.current = true;
      setThreshold(String(Math.round(Number(s.payout_auto_approve_threshold))));
      setMinTime(String(s.min_player_time_minutes));
      setAwayMax(String(s.away_max_minutes));
    }
  }, [s]);

  async function patch(field: string, body: Partial<Record<keyof ClubSettings, unknown>>) {
    setSaving(field);
    setError(null);
    try {
      settings.setData(await api.patch<ClubSettings>('/club-settings/', body));
      return true;
    } catch (err) {
      setError(readApiError(err, 'Could not update that setting.').message);
      return false;
    } finally {
      setSaving(null);
    }
  }
  const toggle = (field: keyof ClubSettings) => s && patch(field, { [field]: !s[field] });

  // ── Tables ──
  const [editing, setEditing] = useState<GameTable | null>(null);
  const gameName = (id: number) => games.data?.find((g) => g.id === id)?.name ?? '—';

  // ── FX rates ──
  const [rating, setRating] = useState(false);
  const standing = useMemo(() => {
    const sorted = (rates.data ?? []).slice().sort((a, b) => +new Date(b.created_at) - +new Date(a.created_at));
    const found: Record<string, ConversionRate> = {};
    for (const r of sorted) if (r.game_day == null && !(r.currency in found)) found[r.currency] = r;
    return found;
  }, [rates.data]);
  const recent = useMemo(() => (rates.data ?? []).slice().sort((a, b) => +new Date(b.created_at) - +new Date(a.created_at)).slice(0, 10), [rates.data]);

  const loadingFirst = settings.loading && !s;

  return (
    <Page
      underHeader
      loading={loadingFirst}
      error={settings.error}
      refreshing={settings.refreshing}
      onRefresh={() => {
        settings.refresh();
        tables.reload();
        rates.reload();
      }}
    >
      {s ? (
        <>
          {error ? <Banner tone="danger">{error}</Banner> : null}

          <Section title="Require approval" note="Off skips the PIN step for that action — a plain confirm still shows first.">
            {APPROVAL_TOGGLES.map((t) => (
              <ToggleRow key={t.field} label={t.label} note={t.note} value={!!s[t.field]} disabled={saving === t.field} onChange={() => toggle(t.field)} />
            ))}
          </Section>

          <Section title="Dashboard" note="Off by default — most clubs open/close a game-day from the Cashier device, not from here.">
            <ToggleRow
              label="Open/operate a game-day from Dashboard"
              note="Opens immediately under your own login — no PIN needed, regardless of the approval toggles above."
              value={s.owner_dashboard_game_day_enabled}
              disabled={saving === 'owner_dashboard_game_day_enabled'}
              onChange={() => toggle('owner_dashboard_game_day_enabled')}
            />
          </Section>

          <Section title="Deals list" note="What the result figure on each player's row in the Deals tab covers.">
            <Text style={styles.label}>Deals list shows</Text>
            <SegmentedControl
              options={[
                { label: 'Present deal only', value: 'CURRENT' },
                { label: 'Lifetime of all deals', value: 'LIFETIME' },
              ]}
              value={s.deals_list_scope}
              onChange={(v) => {
                if (saving !== 'deals_list_scope' && v !== s.deals_list_scope) patch('deals_list_scope', { deals_list_scope: v });
              }}
            />
            <Text style={styles.note}>
              "Present deal only" counts the player's current deal. "Lifetime" adds up every deal they've had, ended ones included.
            </Text>
          </Section>

          <Section title="Cashier permissions">
            <ToggleRow
              label="Cashier can initiate a payout"
              note="Off hides/disables the Payout button on the Cashier's own screen — the Owner's own Players-page payout is unaffected."
              value={s.cashier_can_initiate_payout}
              disabled={saving === 'cashier_can_initiate_payout'}
              onChange={() => toggle('cashier_can_initiate_payout')}
            />
            <ToggleRow
              label="Automatically issue the default buy-in on seating"
              note="Off by default — the Cashier issues the first buy-in manually via Issue Chips, which pre-fills with tonight's buy-in amount."
              value={s.auto_issue_buy_in_on_seating}
              disabled={saving === 'auto_issue_buy_in_on_seating'}
              onChange={() => toggle('auto_issue_buy_in_on_seating')}
            />
          </Section>

          <Section
            title="Payout auto-approval"
            note={
              'A Cashier-requested payout at or below this amount moves automatically — nothing to approve.' +
              (s.cashier_can_initiate_payout
                ? ''
                : " Not applicable right now — the Cashier can't initiate a payout at all (see above). Your own payouts from the Players page always move immediately, whatever this is.")
            }
          >
            <View style={!s.cashier_can_initiate_payout && { opacity: 0.5 }} pointerEvents={s.cashier_can_initiate_payout ? 'auto' : 'none'}>
              <Field label="Auto-approve up to">
                <MoneyInput value={formatAmountForDisplay(threshold)} onChangeText={(v) => setThreshold(parseAmountInput(v))} placeholder="0" keyboardType="number-pad" />
              </Field>
              <PrimaryButton
                title="Save threshold"
                onPress={() => patch('payout_auto_approve_threshold', { payout_auto_approve_threshold: String(Number(threshold) || 0) })}
                disabled={threshold === '' || saving === 'payout_auto_approve_threshold'}
                loading={saving === 'payout_auto_approve_threshold'}
              />
            </View>
          </Section>

          <Section title="Floor rules" note="Chips can't be returned for a player until they've been seated a minimum time.">
            <ToggleRow
              label="Observe minimum player time"
              note="A player can leave the table any time, but chips can't be returned for them until this long has passed since they sat down — a Floor Manager PIN overrides it early."
              value={s.observe_min_player_time}
              disabled={saving === 'observe_min_player_time'}
              onChange={() => toggle('observe_min_player_time')}
            />
            {s.observe_min_player_time ? (
              <MinutesRow
                label="Minimum player time (minutes)"
                helper="At least 30, in steps of 30."
                value={minTime}
                onChange={(v) => setMinTime(digits(v))}
                saving={saving === 'min_player_time_minutes'}
                onSave={() => patch('min_player_time_minutes', { min_player_time_minutes: Number(minTime) })}
              />
            ) : null}
            <ToggleRow
              label="Track away from table"
              note="A player away longer than the max below has that extra time added to their own minimum player time — only while it hasn't already elapsed. Marking a player away/back on the Cashier screen isn't built yet; this just stores the setting ahead of that."
              value={s.track_away_from_table}
              disabled={saving === 'track_away_from_table'}
              onChange={() => toggle('track_away_from_table')}
            />
            {s.track_away_from_table ? (
              <MinutesRow
                label="Max time away (minutes)"
                value={awayMax}
                onChange={(v) => setAwayMax(digits(v))}
                saving={saving === 'away_max_minutes'}
                onSave={() => patch('away_max_minutes', { away_max_minutes: Number(awayMax) })}
              />
            ) : null}
          </Section>
        </>
      ) : null}

      <Section title="Tables" note="Max chips per buy-in, default buy-in, blinds, rake % and max players.">
        {tables.loading && !tables.data ? <Text style={styles.muted}>Loading…</Text> : null}
        {tables.error ? <Banner tone="danger">{tables.error}</Banner> : null}
        {tables.data && !tables.data.length ? <Text style={styles.muted}>No tables yet.</Text> : null}
        {(tables.data ?? []).map((t, i) => (
          <View key={t.id} style={[styles.tableRow, i > 0 && styles.divider]}>
            <View style={{ flex: 1 }}>
              <Text style={styles.rowName}>
                {t.name} <Text style={styles.rowSub}>— {gameName(t.game)}</Text>
              </Text>
              <Text style={styles.rowSub}>
                Buy-in {N(t.default_buy_in)}
                {t.max_chips_issuable != null ? ` · max ${N(t.max_chips_issuable)} per buy-in` : ''}
                {t.max_players ? ` · max ${t.max_players} players` : ''}
              </Text>
            </View>
            <Pressable onPress={() => setEditing(t)} hitSlop={8} accessibilityRole="button" accessibilityLabel={`Edit ${t.name}`}>
              <Text style={styles.link}>Edit</Text>
            </Pressable>
          </View>
        ))}
      </Section>

      <Section title="FX rates">
        {rates.loading && !rates.data ? <Text style={styles.muted}>Loading…</Text> : null}
        {rates.error ? <Banner tone="danger">{rates.error}</Banner> : null}
        <View style={styles.rateGrid}>
          {Object.entries(standing).map(([currency, r]) => (
            <View key={currency} style={styles.rateChip}>
              <Text style={styles.rateCurrency}>{currency}</Text>
              <Text style={styles.rateValue}>{Number(r.rate_to_naira).toLocaleString('en-US')} / ₦1</Text>
            </View>
          ))}
        </View>
        {rates.data && !Object.keys(standing).length ? <Text style={styles.muted}>No standing rate set yet.</Text> : null}
        <PrimaryButton title="Set a rate" onPress={() => setRating(true)} />
        {recent.length ? (
          <View style={styles.history}>
            <Text style={styles.historyTitle}>Recent changes</Text>
            {recent.map((r) => (
              <View key={r.id} style={styles.historyRow}>
                <Text style={styles.historyText}>
                  {r.currency} · {Number(r.rate_to_naira).toLocaleString('en-US')}
                  {r.game_day ? ' (game-day override)' : ' (standing)'}
                </Text>
                <Text style={styles.historyDate}>{formatDate(r.created_at)}</Text>
              </View>
            ))}
          </View>
        ) : null}
      </Section>

      <TableSheet
        table={editing}
        onClose={() => setEditing(null)}
        onSaved={(t) => {
          tables.setData((tables.data ?? []).map((x) => (x.id === t.id ? t : x)));
          setEditing(null);
        }}
      />
      <RateSheet
        visible={rating}
        gameDays={(gameDays.data ?? []).slice(0, 8)}
        onClose={() => setRating(false)}
        onSaved={() => {
          setRating(false);
          rates.reload();
        }}
      />
    </Page>
  );
}

function Section({ title, note, children }: { title: string; note?: string; children: React.ReactNode }) {
  return (
    <Card>
      <Text style={styles.sectionTitle}>{title}</Text>
      {note ? <Text style={styles.note}>{note}</Text> : <View style={{ height: spacing.sm }} />}
      {children}
    </Card>
  );
}

function ToggleRow({ label, note, value, disabled, onChange }: { label: string; note?: string; value: boolean; disabled?: boolean; onChange: () => void }) {
  return (
    <View style={styles.toggleRow}>
      <View style={{ flex: 1 }}>
        <Text style={styles.rowName}>{label}</Text>
        {note ? <Text style={styles.rowSub}>{note}</Text> : null}
      </View>
      <Switch value={value} onValueChange={onChange} disabled={disabled} trackColor={{ false: colors.borderStrong, true: colors.accent }} thumbColor="#fff" />
    </View>
  );
}

function MinutesRow({
  label,
  helper,
  value,
  onChange,
  saving,
  onSave,
}: {
  label: string;
  helper?: string;
  value: string;
  onChange: (v: string) => void;
  saving: boolean;
  onSave: () => void;
}) {
  return (
    <View style={styles.minutes}>
      <Field label={label} helper={helper}>
        <TextField value={value} onChangeText={onChange} placeholder="0" keyboardType="number-pad" />
      </Field>
      <PrimaryButton title="Save" onPress={onSave} disabled={!value || saving} loading={saving} />
    </View>
  );
}

/** Edit one table's limits: PATCH /tables/{id}/. A blank optional field is sent as null ("no override" / "no cap"). */
function TableSheet({ table, onClose, onSaved }: { table: GameTable | null; onClose: () => void; onSaved: (t: GameTable) => void }) {
  const [form, setForm] = useState({ buyIn: '', maxChips: '', maxPlayers: '', small: '', big: '', rake: '' });
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!table) return;
    const whole = (v: string | null) => (v == null ? '' : String(Math.round(Number(v))));
    setForm({
      buyIn: whole(table.default_buy_in),
      maxChips: whole(table.max_chips_issuable),
      maxPlayers: table.max_players == null ? '' : String(table.max_players),
      small: whole(table.small_blind),
      big: whole(table.big_blind),
      rake: table.rake_percentage == null ? '' : String(Number(table.rake_percentage)),
    });
    setError(null);
  }, [table?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const set = (k: keyof typeof form) => (v: string) => setForm((f) => ({ ...f, [k]: v }));
  const rakeBad = form.rake !== '' && Number(form.rake) > 100;
  const valid = form.buyIn !== '' && !rakeBad && (form.maxPlayers === '' || Number(form.maxPlayers) >= 1);

  async function save() {
    if (!table || !valid || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      const orNull = (v: string) => (v === '' ? null : v);
      const updated = await api.patch<GameTable>(`/tables/${table.id}/`, {
        default_buy_in: form.buyIn,
        max_chips_issuable: orNull(form.maxChips),
        max_players: orNull(form.maxPlayers),
        small_blind: orNull(form.small),
        big_blind: orNull(form.big),
        rake_percentage: orNull(form.rake),
      });
      onSaved(updated);
    } catch (err) {
      setError(readApiError(err, 'Could not update this table.').message);
    } finally {
      setSubmitting(false);
    }
  }

  const money = (k: 'buyIn' | 'maxChips' | 'small' | 'big', placeholder: string) => (
    <MoneyInput value={formatAmountForDisplay(form[k])} onChangeText={(v) => set(k)(parseAmountInput(v))} placeholder={placeholder} keyboardType="number-pad" />
  );

  return (
    <Sheet visible={!!table} title={table ? `Edit ${table.name}` : 'Edit table'} busy={submitting} onClose={onClose}>
      <View style={{ marginTop: spacing.md }}>
        <Field label="Default buy-in" required>
          {money('buyIn', '0')}
        </Field>
        <Field label="Max chips per buy-in" optional>
          {money('maxChips', 'No cap')}
        </Field>
        <Field label="Max players" optional>
          <TextField value={form.maxPlayers} onChangeText={(v) => set('maxPlayers')(digits(v))} placeholder="Use the game's default" keyboardType="number-pad" />
        </Field>
        <Field label="Small blind" optional>
          {money('small', '—')}
        </Field>
        <Field label="Big blind" optional>
          {money('big', '—')}
        </Field>
        <Field label="Rake %" optional error={rakeBad ? "Can't be more than 100%." : undefined}>
          <TextField value={form.rake} onChangeText={(v) => set('rake')(decimal(v))} placeholder="—" keyboardType="decimal-pad" />
        </Field>
        {error ? <Banner tone="danger">{error}</Banner> : null}
        <PrimaryButton title="Save table" onPress={save} disabled={!valid} loading={submitting} />
        <View style={{ height: spacing.sm }} />
        <OutlineDangerButton title="Cancel" onPress={onClose} disabled={submitting} />
      </View>
    </Sheet>
  );
}

/** Set a standing FX rate, or an override for one recent game-day: POST /conversion-rates/set_rate/ (the Owner needs no PIN). */
function RateSheet({ visible, gameDays, onClose, onSaved }: { visible: boolean; gameDays: GameDay[]; onClose: () => void; onSaved: () => void }) {
  const [currency, setCurrency] = useState('USD');
  const [rate, setRate] = useState('');
  const [gameDay, setGameDay] = useState<number | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (visible) {
      setRate('');
      setGameDay(null);
      setError(null);
    }
  }, [visible]);

  const valid = Number(rate) > 0;

  async function save() {
    if (!valid || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      await api.post('/conversion-rates/set_rate/', { currency, rate_to_naira: rate, ...(gameDay ? { game_day: gameDay } : {}) });
      onSaved();
    } catch (err) {
      setError(readApiError(err, 'Could not set the rate.').message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Sheet visible={visible} title="Set an FX rate" busy={submitting} onClose={onClose}>
      <View style={{ marginTop: spacing.md }}>
        <Text style={styles.label}>Currency</Text>
        <SegmentedControl options={CURRENCIES} value={currency} onChange={setCurrency} />
        <Field label="Rate to ₦1" required>
          <TextField value={rate} onChangeText={(v) => setRate(decimal(v))} placeholder="0" keyboardType="decimal-pad" />
        </Field>
        <Text style={styles.label}>Applies to</Text>
        <RadioOption title="Standing rate" subtitle="The default, until it's changed again." checked={gameDay === null} onPress={() => setGameDay(null)} />
        {gameDays.map((gd) => (
          <RadioOption
            key={gd.id}
            title={`Override for Game-Day #${gd.number}`}
            subtitle={formatDate(gd.started_at)}
            checked={gameDay === gd.id}
            onPress={() => setGameDay(gd.id)}
          />
        ))}
        {error ? <Banner tone="danger">{error}</Banner> : null}
        <PrimaryButton title="Set rate" onPress={save} disabled={!valid} loading={submitting} />
      </View>
    </Sheet>
  );
}

const styles = StyleSheet.create({
  muted: { fontSize: 13, color: colors.textSecondary },
  sectionTitle: { fontSize: 14.5, fontWeight: '700', color: colors.textPrimary },
  note: { fontSize: 12, color: colors.textTertiary, marginTop: 4, marginBottom: spacing.md, lineHeight: 17 },
  label: { fontSize: 12.5, fontWeight: '600', color: colors.textSecondary, marginBottom: spacing.sm },
  toggleRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.md, paddingVertical: spacing.sm },
  rowName: { fontSize: 13.5, fontWeight: '600', color: colors.textPrimary },
  rowSub: { fontSize: 11.5, color: colors.textTertiary, marginTop: 2, lineHeight: 16 },
  minutes: { paddingTop: spacing.sm },
  tableRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.md, paddingVertical: spacing.md },
  divider: { borderTopWidth: 1, borderTopColor: colors.border },
  link: { fontSize: 12.5, fontWeight: '700', color: colors.accentText },
  rateGrid: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm, marginBottom: spacing.md },
  rateChip: { borderWidth: 1, borderColor: colors.border, borderRadius: radii.sm, paddingVertical: 10, paddingHorizontal: 14, minWidth: 110 },
  rateCurrency: { fontSize: 11, fontWeight: '700', letterSpacing: 0.4, color: colors.textTertiary },
  rateValue: { fontFamily: fonts.mono, fontSize: 14, fontWeight: '700', color: colors.textPrimary, marginTop: 2 },
  history: { marginTop: spacing.lg, borderTopWidth: 1, borderTopColor: colors.border, paddingTop: spacing.md },
  historyTitle: { fontSize: 11, fontWeight: '700', letterSpacing: 0.4, textTransform: 'uppercase', color: colors.textTertiary, marginBottom: spacing.sm },
  historyRow: { flexDirection: 'row', justifyContent: 'space-between', paddingVertical: 5, gap: spacing.sm },
  historyText: { flex: 1, fontSize: 12.5, color: colors.textPrimary },
  historyDate: { fontSize: 11, color: colors.textTertiary },
});
