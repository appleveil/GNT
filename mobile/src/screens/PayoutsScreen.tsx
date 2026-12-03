import React, { useMemo, useState } from 'react';
import { Alert, Pressable, StyleSheet, Text, View } from 'react-native';
import Badge from '../components/Badge';
import Page from '../components/Page';
import Sheet from '../components/Sheet';
import { Card, Field, PrimaryButton, TextField } from '../components/ui';
import { api } from '../api/client';
import { readApiError } from '../api/errors';
import { useApi } from '../hooks/useApi';
import { usePayoutBadge } from '../state/PayoutBadge';
import { colors, radii, spacing } from '../theme/tokens';
import { N, formatDate, formatTime } from '../utils/format';
import type { Player, Transaction } from '../types/api';

/**
 * Owner payout approvals — port of frontend/src/views/owner/PayoutsView.vue.
 * Rejection reuses void's fields server-side, so a REJECTED row is also
 * is_voided: check status first or every decline reads as a bare "voided".
 * An APPROVED payout with no approved_by is an auto-approval (at or under the
 * threshold), labelled with who initiated it.
 */

const PENDING = ['PENDING_APPROVAL', 'TRANSFER_FAILED'];

// requested_amount is only set when the Cashier's request was netted against
// an older debt. t.amount is already the net figure that needs approving.
function nettedNote(t: Transaction): string | null {
  if (!t.requested_amount) return null;
  const cleared = Number(t.requested_amount) - Number(t.amount);
  return `Cashier requested ${N(t.requested_amount)} — ${N(cleared)} cleared a prior balance, net ${N(t.amount)}`;
}

export default function PayoutsScreen() {
  const players = useApi<Player[]>('/players/');
  const txns = useApi<Transaction[]>('/transactions/');
  const badge = usePayoutBadge();

  const [workingId, setWorkingId] = useState<number | null>(null);
  const [rejectTarget, setRejectTarget] = useState<Transaction | null>(null);
  const [reason, setReason] = useState('');
  const [rejecting, setRejecting] = useState(false);
  const [rejectError, setRejectError] = useState<string | null>(null);

  const playerName = (id: number | null) => players.data?.find((p) => p.id === id)?.display_name ?? 'Unknown player';

  const payouts = useMemo(() => (txns.data ?? []).filter((t) => t.type === 'PAYOUT'), [txns.data]);
  const pending = payouts.filter((t) => PENDING.includes(t.status));
  const history = useMemo(
    () =>
      payouts
        .filter((t) => !PENDING.includes(t.status))
        .sort((a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime())
        .slice(0, 15),
    [payouts],
  );

  function reloadAll() {
    players.reload();
    txns.reload();
    badge.refresh();
  }

  function confirmApprove(t: Transaction) {
    const retry = t.status === 'TRANSFER_FAILED';
    Alert.alert(
      retry ? 'Retry transfer?' : 'Approve payout?',
      `${N(t.amount)} will be sent to ${playerName(t.player)}.`,
      [
        { text: 'Cancel', style: 'cancel' },
        { text: retry ? 'Retry' : 'Approve', onPress: () => approve(t) },
      ],
    );
  }

  async function approve(t: Transaction) {
    setWorkingId(t.id);
    try {
      await api.post(`/transactions/${t.id}/approve/`);
      reloadAll();
    } catch (err) {
      Alert.alert('Could not approve', readApiError(err, 'Could not approve this payout.').message);
    } finally {
      setWorkingId(null);
    }
  }

  function openReject(t: Transaction) {
    setReason('');
    setRejectError(null);
    setRejectTarget(t);
  }

  async function submitReject() {
    if (!rejectTarget || !reason.trim() || rejecting) return;
    setRejecting(true);
    setRejectError(null);
    try {
      await api.post(`/transactions/${rejectTarget.id}/reject/`, { reason: reason.trim() });
      setRejectTarget(null);
      reloadAll();
    } catch (err) {
      setRejectError(readApiError(err, 'Could not decline this payout.').message);
    } finally {
      setRejecting(false);
    }
  }

  function historyBadge(t: Transaction) {
    if (t.status === 'REJECTED') return <Badge label="Declined" tone="danger" />;
    if (t.is_voided) return <Badge label="VOIDED" tone="neutral" />;
    if (t.status === 'APPROVED' && !t.approved_by) return <Badge label={`Auto-${t.recorded_by_name || 'Cashier'}`} tone="info" />;
    return <Badge label={t.status.replace('_', ' ')} tone="success" />;
  }

  const firstLoad = (txns.loading || players.loading) && !txns.data;

  return (
    <Page
      title="Payout requests"
      subtitle="Approve a pending payout, or retry one whose transfer failed."
      loading={firstLoad}
      error={txns.error || players.error}
      refreshing={txns.refreshing}
      onRefresh={() => {
        txns.refresh();
        players.reload();
        badge.refresh();
      }}
    >
      <Card>
        <Text style={styles.sectionTitle}>Pending</Text>
        {!pending.length ? <Text style={styles.muted}>Nothing waiting on approval.</Text> : null}
        {pending.map((t, i) => (
          <View key={t.id} style={[styles.row, i > 0 && styles.rowBorder]}>
            <View style={styles.rowTop}>
              <View style={{ flex: 1 }}>
                <Text style={styles.name}>{playerName(t.player)}</Text>
                <Text style={styles.sub}>
                  {formatDate(t.created_at)} · {formatTime(t.created_at)}
                </Text>
              </View>
              <Text style={styles.money}>{N(t.amount)}</Text>
            </View>
            <View style={{ marginTop: spacing.sm }}>
              <Badge
                label={t.status === 'TRANSFER_FAILED' ? 'TRANSFER FAILED' : 'PENDING APPROVAL'}
                tone={t.status === 'TRANSFER_FAILED' ? 'danger' : 'warn'}
              />
            </View>
            {nettedNote(t) ? <Text style={styles.netted}>{nettedNote(t)}</Text> : null}
            <View style={styles.actions}>
              <View style={{ flex: 1 }}>
                <PrimaryButton
                  title={t.status === 'TRANSFER_FAILED' ? 'Retry transfer' : 'Approve'}
                  onPress={() => confirmApprove(t)}
                  loading={workingId === t.id}
                  disabled={workingId !== null}
                />
              </View>
              <Pressable
                onPress={() => openReject(t)}
                disabled={workingId !== null}
                style={[styles.declineBtn, workingId !== null && { opacity: 0.5 }]}
              >
                <Text style={styles.declineText}>Decline</Text>
              </Pressable>
            </View>
          </View>
        ))}
      </Card>

      <Card>
        <Text style={styles.sectionTitle}>Recent history</Text>
        {!history.length ? <Text style={styles.muted}>No approved or declined payouts yet.</Text> : null}
        {history.map((t, i) => (
          <View key={t.id} style={[styles.row, i > 0 && styles.rowBorder]}>
            <View style={styles.rowTop}>
              <View style={{ flex: 1 }}>
                <Text style={styles.name}>{playerName(t.player)}</Text>
                <Text style={styles.sub}>
                  {formatDate(t.created_at)} · {formatTime(t.created_at)}
                  {t.status === 'REJECTED' && t.void_reason ? ` · "${t.void_reason}"` : ''}
                </Text>
              </View>
              <Text style={styles.money}>{N(t.amount)}</Text>
            </View>
            <View style={{ marginTop: spacing.sm }}>{historyBadge(t)}</View>
            {nettedNote(t) ? <Text style={styles.netted}>{nettedNote(t)}</Text> : null}
          </View>
        ))}
      </Card>

      <Sheet
        visible={rejectTarget !== null}
        title="Decline this payout?"
        subtitle="Nothing moves. It stays visible in the player's history, marked declined, with your reason."
        busy={rejecting}
        onClose={() => setRejectTarget(null)}
      >
        {rejectTarget ? (
          <Text style={styles.rejectSummary}>
            {playerName(rejectTarget.player)} · {N(rejectTarget.amount)}
          </Text>
        ) : null}
        <Field label="Reason" required error={rejectError ?? undefined}>
          <TextField value={reason} onChangeText={setReason} placeholder="Why is this being declined?" multiline />
        </Field>
        <PrimaryButton title="Decline payout" onPress={submitReject} disabled={!reason.trim()} loading={rejecting} />
      </Sheet>
    </Page>
  );
}

const styles = StyleSheet.create({
  sectionTitle: { fontSize: 14, fontWeight: '700', color: colors.textPrimary, marginBottom: spacing.md },
  muted: { fontSize: 13, color: colors.textSecondary },
  row: { paddingVertical: spacing.md },
  rowBorder: { borderTopWidth: 1, borderTopColor: colors.border },
  rowTop: { flexDirection: 'row', alignItems: 'flex-start', gap: spacing.md },
  name: { fontSize: 14.5, fontWeight: '600', color: colors.textPrimary },
  sub: { fontSize: 11.5, color: colors.textSecondary, marginTop: 2 },
  money: { fontSize: 15, fontWeight: '700', color: colors.textPrimary, fontVariant: ['tabular-nums'] },
  netted: {
    fontSize: 11.5,
    color: colors.warningText,
    backgroundColor: colors.warningBg,
    borderRadius: radii.sm,
    paddingHorizontal: spacing.sm,
    paddingVertical: 4,
    marginTop: spacing.sm,
    lineHeight: 16,
  },
  actions: { flexDirection: 'row', alignItems: 'center', gap: spacing.md, marginTop: spacing.md },
  declineBtn: {
    height: 52,
    paddingHorizontal: spacing.lg,
    borderRadius: radii.md,
    borderWidth: 1.5,
    borderColor: colors.danger,
    alignItems: 'center',
    justifyContent: 'center',
  },
  declineText: { color: colors.dangerText, fontSize: 14, fontWeight: '600' },
  rejectSummary: { fontSize: 13.5, fontWeight: '600', color: colors.textPrimary, marginBottom: spacing.md },
});
