import React, { useCallback, useEffect, useState } from 'react';
import { Platform, Pressable, StyleSheet, Text, View } from 'react-native';
import DateTimePicker from '@react-native-community/datetimepicker';
import Page from '../components/Page';
import Sheet from '../components/Sheet';
import { LinkButton, PrimaryButton } from '../components/ui';
import { api } from '../api/client';
import { readApiError } from '../api/errors';
import { useApi } from '../hooks/useApi';
import { colors, radii, spacing } from '../theme/tokens';
import { formatDate } from '../utils/format';
import type { ActivityLogEntry, StaffUser } from '../types/api';

/**
 * Activity log — port of ActivityLogList.vue: GET /activity-log/ (the Owner sees everything),
 * newest first, 50 per page with "Load more". Filters: action, staff member, and a from/to date
 * (inclusive). The action list mirrors gaming.models.ActivityLog.Action (kept here, as on the web,
 * rather than fetched).
 */
const ACTIONS: [string, string][] = [
  ['CHIPS_OUT', 'Issued chips'], ['CHIPS_IN', 'Returned chips'], ['PAYMENT', 'Recorded a payment'],
  ['RAKE', 'Recorded rake'], ['TIP', 'Recorded a tip'], ['WRITE_OFF', 'Wrote off a balance'],
  ['DEAL_TRANSFER', "Transferred a player's balance"], ['VOID', 'Voided an entry'],
  ['SEAT_PLAYER', 'Seated a player'], ['LEAVE_TABLE', 'Marked a player as left the table'],
  ['MOVE_SEAT', 'Moved a seat'], ['OPEN_GAME_DAY', 'Opened a game-day'], ['CLOSE_GAME_DAY', 'Closed a game-day'],
  ['DISCARD_GAME_DAY', 'Discarded an empty game-day'],
  ['PAYOUT_REQUESTED', 'Requested a payout'], ['PAYOUT_APPROVED', 'Approved a payout'],
  ['PAYOUT_REJECTED', 'Rejected a payout'], ['DEAL_CREATED', 'Set up a deal'], ['DEAL_ENDED', 'Ended a deal'],
  ['CREDIT_LIMIT_CHANGED', "Changed a player's credit limit"], ['SETTINGS_CHANGED', 'Changed club settings'],
  ['TABLE_CHANGED', 'Changed a table'], ['STAFF_CREATED', 'Created a staff account'],
  ['PASSWORD_RESET', 'Reset a password'], ['PIN_RESET', 'Reset a PIN'],
  ['ACCOUNT_CODES_ADDED', 'Added account codes'], ['PLAYER_CREATED', 'Registered a player'],
  ['LOGIN', 'Logged in'], ['GAME_STARTED', 'Started working a game'], ['GAME_LEFT', 'Stopped working a game'],
];

const LIMIT = 50;
const toIsoDate = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
const staffLabel = (s: StaffUser) => `${s.first_name} ${s.last_name}`.trim() || s.username;
const whenOf = (iso: string) => {
  const d = new Date(iso);
  return `${d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' })} · ${d.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' })}`;
};

type Paged = { count: number; results: ActivityLogEntry[] };

export default function ActivityLogScreen() {
  const staff = useApi<StaffUser[]>('/staff-users/'); // a failed load just leaves the staff filter empty

  const [action, setAction] = useState('');
  const [actor, setActor] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [sheet, setSheet] = useState<'action' | 'actor' | null>(null);
  const [picking, setPicking] = useState<'from' | 'to' | null>(null);

  const [rows, setRows] = useState<ActivityLogEntry[]>([]);
  const [count, setCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const fetchPage = useCallback(
    async (offset: number) => {
      const params: Record<string, unknown> = { limit: LIMIT, offset };
      if (action) params.action = action;
      if (actor) params.actor = actor;
      if (dateFrom) params.date_from = dateFrom;
      if (dateTo) params.date_to = dateTo;
      return api.get<Paged>('/activity-log/', params);
    },
    [action, actor, dateFrom, dateTo],
  );

  // Any filter change starts again from the newest entry.
  useEffect(() => {
    let live = true;
    setLoading(true);
    fetchPage(0)
      .then((r) => {
        if (!live) return;
        setRows(r.results);
        setCount(r.count);
        setError(null);
      })
      .catch((e) => live && setError(readApiError(e, 'Could not load the activity log.').message))
      .finally(() => live && setLoading(false));
    return () => {
      live = false;
    };
  }, [fetchPage]);

  async function refresh() {
    setRefreshing(true);
    try {
      const r = await fetchPage(0);
      setRows(r.results);
      setCount(r.count);
      setError(null);
    } catch (e) {
      setError(readApiError(e, 'Could not load the activity log.').message);
    } finally {
      setRefreshing(false);
    }
  }

  async function loadMore() {
    setLoadingMore(true);
    try {
      const r = await fetchPage(rows.length);
      setRows((prev) => [...prev, ...r.results]);
      setCount(r.count);
    } catch (e) {
      setError(readApiError(e, 'Could not load more.').message);
    } finally {
      setLoadingMore(false);
    }
  }

  const actionLabel = ACTIONS.find(([v]) => v === action)?.[1];
  const actorLabel = (staff.data ?? []).find((s) => String(s.id) === actor);
  const filtered = !!(action || actor || dateFrom || dateTo);

  return (
    <Page underHeader loading={loading && !rows.length} error={error} refreshing={refreshing} onRefresh={refresh}>
      <View style={styles.filters}>
        <Chip label={actionLabel ?? 'All actions'} active={!!action} onPress={() => setSheet('action')} />
        {staff.data?.length ? <Chip label={actorLabel ? staffLabel(actorLabel) : 'Everyone'} active={!!actor} onPress={() => setSheet('actor')} /> : null}
        <Chip label={dateFrom ? `From ${formatDate(`${dateFrom}T12:00:00`)}` : 'From date'} active={!!dateFrom} onPress={() => setPicking('from')} />
        <Chip label={dateTo ? `To ${formatDate(`${dateTo}T12:00:00`)}` : 'To date'} active={!!dateTo} onPress={() => setPicking('to')} />
      </View>
      {filtered ? (
        <View style={{ alignSelf: 'flex-start', marginBottom: spacing.md }}>
          <LinkButton
            title="Clear filters"
            onPress={() => {
              setAction('');
              setActor('');
              setDateFrom('');
              setDateTo('');
            }}
          />
        </View>
      ) : null}

      {picking ? (
        <View style={{ marginBottom: spacing.md }}>
          <DateTimePicker
            value={new Date(`${(picking === 'from' ? dateFrom : dateTo) || toIsoDate(new Date())}T12:00:00`)}
            mode="date"
            maximumDate={new Date()}
            display={Platform.OS === 'ios' ? 'inline' : 'calendar'}
            onValueChange={(_e, date) => {
              (picking === 'from' ? setDateFrom : setDateTo)(toIsoDate(date));
              if (Platform.OS === 'android') setPicking(null);
            }}
            onDismiss={() => setPicking(null)}
          />
          {Platform.OS === 'ios' ? <LinkButton title="Done" onPress={() => setPicking(null)} /> : null}
        </View>
      ) : null}

      {!loading && !rows.length && !error ? <Text style={styles.muted}>{filtered ? 'Nothing matches these filters.' : 'No activity yet.'}</Text> : null}

      {rows.map((r) => (
        <View key={r.id} style={styles.row}>
          <View style={styles.rowHead}>
            <Text style={styles.action}>{r.action_display}</Text>
            <Text style={styles.when}>{whenOf(r.created_at)}</Text>
          </View>
          <Text style={styles.actor}>{r.actor_name}</Text>
          {r.summary ? <Text style={styles.summary}>{r.summary}</Text> : null}
        </View>
      ))}

      {rows.length && rows.length < count ? (
        <PrimaryButton title={loadingMore ? 'Loading…' : `Load more (${count - rows.length} more)`} onPress={loadMore} loading={loadingMore} />
      ) : null}

      <Sheet visible={sheet === 'action'} title="Filter by action" onClose={() => setSheet(null)}>
        <Option label="All actions" on={!action} onPress={() => { setAction(''); setSheet(null); }} />
        {ACTIONS.map(([value, label]) => (
          <Option key={value} label={label} on={action === value} onPress={() => { setAction(value); setSheet(null); }} />
        ))}
      </Sheet>
      <Sheet visible={sheet === 'actor'} title="Filter by staff member" onClose={() => setSheet(null)}>
        <Option label="Everyone" on={!actor} onPress={() => { setActor(''); setSheet(null); }} />
        {(staff.data ?? []).map((s) => (
          <Option key={s.id} label={staffLabel(s)} on={actor === String(s.id)} onPress={() => { setActor(String(s.id)); setSheet(null); }} />
        ))}
      </Sheet>
    </Page>
  );
}

function Chip({ label, active, onPress }: { label: string; active: boolean; onPress: () => void }) {
  return (
    <Pressable onPress={onPress} accessibilityRole="button" style={[styles.chip, active && styles.chipOn]}>
      <Text style={[styles.chipText, active && styles.chipTextOn]} numberOfLines={1}>
        {label}
      </Text>
    </Pressable>
  );
}

function Option({ label, on, onPress }: { label: string; on: boolean; onPress: () => void }) {
  return (
    <Pressable onPress={onPress} style={[styles.option, on && styles.optionOn]}>
      <Text style={[styles.optionText, on && { color: colors.accentText, fontWeight: '700' }]}>{label}</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  muted: { fontSize: 13, color: colors.textSecondary },
  filters: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm, marginBottom: spacing.md },
  chip: {
    maxWidth: '100%',
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surface,
    borderRadius: radii.sm,
    paddingVertical: 8,
    paddingHorizontal: 12,
  },
  chipOn: { borderColor: colors.accent, backgroundColor: colors.accentBg },
  chipText: { fontSize: 12.5, fontWeight: '600', color: colors.textPrimary },
  chipTextOn: { color: colors.accentText },
  row: {
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    padding: spacing.md,
    marginBottom: spacing.sm,
  },
  rowHead: { flexDirection: 'row', alignItems: 'flex-start', justifyContent: 'space-between', gap: spacing.sm },
  action: { flex: 1, fontSize: 13.5, fontWeight: '700', color: colors.textPrimary },
  when: { fontSize: 11.5, color: colors.textSecondary, fontVariant: ['tabular-nums'] },
  actor: { fontSize: 12.5, fontWeight: '600', color: colors.accentText, marginTop: 2 },
  summary: { fontSize: 12.5, color: colors.textSecondary, marginTop: 4, lineHeight: 18 },
  option: { paddingVertical: spacing.md, paddingHorizontal: spacing.md, borderRadius: radii.sm },
  optionOn: { backgroundColor: colors.accentBg },
  optionText: { fontSize: 14, color: colors.textPrimary },
});
