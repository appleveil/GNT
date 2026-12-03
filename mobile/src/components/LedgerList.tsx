import React from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import Badge from './Badge';
import { TRANSACTION_TYPES, typeLabel } from '../constants/transactionTypes';
import { colors, radii, spacing } from '../theme/tokens';
import { N, formatTime } from '../utils/format';
import type { LedgerRow } from '../types/api';

/**
 * Card-per-row version of frontend/src/components/shared/LedgerTable.vue for a
 * player-scoped ledger: type + time, signed amount (red = debit, green =
 * credit), running balance, and a status badge for payout states.
 *
 * Payout BBF: when a payout was netted against an older debt, requested_amount
 * is set. The real row shows normally (its balance is 0 — or its own amount if
 * later voided/declined), followed by a muted "Payout BBF (-cleared)" line.
 * A declined payout is also is_voided, so check status before is_voided.
 */

function netted(row: LedgerRow) {
  return row.type === 'PAYOUT' && !!row.requested_amount;
}

function balanceFor(row: LedgerRow, showBbf: boolean): string {
  // nettedPayoutBalance in the web app: a netted payout settles the account to 0 unless later voided.
  if (showBbf && netted(row)) return N(row.is_voided ? row.amount : 0);
  return N(row.running_balance);
}

function StatusBadge({ row }: { row: LedgerRow }) {
  if (row.type !== 'PAYOUT' && row.status === 'POSTED') return null;
  if (row.status === 'REJECTED') return <Badge label="Declined" tone="danger" />;
  if (row.status === 'TRANSFER_FAILED') return <Badge label="TRANSFER FAILED" tone="danger" />;
  if (row.status === 'PENDING_APPROVAL') return <Badge label="PENDING APPROVAL" tone="warn" />;
  if (row.status === 'APPROVED') {
    return row.approved_by ? <Badge label="APPROVED" tone="success" /> : <Badge label={`Auto-${row.recorded_by_name || 'Cashier'}`} tone="info" />;
  }
  return null;
}

export default function LedgerList({
  rows,
  showDate,
  showDeal,
  activeDealId,
  playerName,
  onVoid,
  typeLabelOverride,
  showBbf = true,
}: {
  rows: LedgerRow[];
  /** Show "Mon D · time" instead of just the time (for ledgers that span days). */
  showDate?: boolean;
  /** Label rows that belong to a Stake and Profit Split deal with "Deal #id". */
  showDeal?: boolean;
  /** The player's active deal: rows from any other deal read "· ended". undefined while it is still loading. */
  activeDealId?: number | null;
  /** Show whose entry each row is (for ledgers that mix players). */
  playerName?: (row: LedgerRow) => string;
  /** Adds a "Void" action to rows that can still be voided (the Owner can void any entry that isn't already). */
  onVoid?: (row: LedgerRow) => void;
  /** Per-row replacement for the type label (e.g. "Deposit" on the Main Account ledger). */
  typeLabelOverride?: (row: LedgerRow) => string | undefined;
  /** Show the "Payout BBF" line under a netted payout (the Main Account ledger leaves it out). */
  showBbf?: boolean;
}) {
  if (!rows.length) return <Text style={styles.empty}>Nothing recorded yet.</Text>;

  return (
    <View>
      {rows.map((row, i) => {
        const tone = TRANSACTION_TYPES[row.type]?.tone;
        const signed = Number(row.signed_amount);
        const cleared = showBbf && netted(row) ? Number(row.requested_amount) - Number(row.amount) : 0;
        const voided = row.is_voided && row.status !== 'REJECTED';
        return (
          <View key={row.id}>
            <View style={[styles.row, i > 0 && styles.rowBorder, voided && styles.voided]}>
              <View style={styles.top}>
                <View style={{ flex: 1 }}>
                  <Text style={[styles.type, voided && styles.strike]}>{typeLabelOverride?.(row) ?? typeLabel(row.type)}</Text>
                  {playerName && playerName(row) ? <Text style={styles.player}>{playerName(row)}</Text> : null}
                  <Text style={styles.time}>
                    {showDate ? `${new Date(row.created_at).toLocaleDateString('en-US', { month: 'short', day: 'numeric' })} · ` : ''}
                    {formatTime(row.created_at)}
                  </Text>
                </View>
                <Text
                  style={[
                    styles.amount,
                    tone === 'debit' && { color: colors.dangerText },
                    tone === 'credit' && { color: colors.successText },
                    voided && styles.strike,
                  ]}
                >
                  {signed > 0 ? '+' : ''}
                  {N(signed)}
                </Text>
              </View>
              <View style={styles.bottom}>
                <StatusBadge row={row} />
                {voided ? <Badge label="VOIDED" tone="neutral" /> : null}
                {showDeal && row.profit_split_arrangement ? (
                  row.profit_split_arrangement === activeDealId ? (
                    // The player's current deal: a green badge, so it stands out from ended deals.
                    <Badge label={`Deal #${row.profit_split_arrangement} · ACTIVE`} tone="success" />
                  ) : (
                    <Text style={styles.deal}>
                      Deal #{row.profit_split_arrangement}
                      {activeDealId !== undefined ? ' · ended' : ''}
                    </Text>
                  )
                ) : null}
                <Text style={styles.balance}>Balance {voided ? '—' : balanceFor(row, showBbf)}</Text>
              </View>
              {onVoid && !row.is_voided ? (
                <Pressable onPress={() => onVoid(row)} hitSlop={8} accessibilityRole="button" accessibilityLabel="Void this entry" style={styles.voidBtn}>
                  <Text style={styles.voidText}>Void entry</Text>
                </Pressable>
              ) : null}
            </View>
            {cleared > 0 ? (
              <View style={styles.bbf}>
                <Text style={styles.bbfText}>Payout BBF (-{N(cleared)})</Text>
                <Text style={styles.bbfText}>
                  {N(row.requested_amount)} → {N(row.amount)}
                </Text>
              </View>
            ) : null}
          </View>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  empty: { fontSize: 13, color: colors.textSecondary },
  row: { paddingVertical: spacing.md },
  rowBorder: { borderTopWidth: 1, borderTopColor: colors.border },
  voided: { opacity: 0.55 },
  strike: { textDecorationLine: 'line-through' },
  top: { flexDirection: 'row', alignItems: 'flex-start', gap: spacing.md },
  type: { fontSize: 14, fontWeight: '600', color: colors.textPrimary },
  player: { fontSize: 12.5, fontWeight: '600', color: colors.accentText, marginTop: 2 },
  voidBtn: { alignSelf: 'flex-start', marginTop: spacing.sm },
  voidText: { fontSize: 12, fontWeight: '700', color: colors.dangerText },
  time: { fontSize: 11.5, color: colors.textSecondary, marginTop: 2 },
  amount: { fontSize: 14.5, fontWeight: '700', color: colors.textPrimary, fontVariant: ['tabular-nums'] },
  bottom: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, marginTop: spacing.sm },
  deal: { fontSize: 11.5, fontWeight: '600', color: colors.textSecondary },
  balance: { marginLeft: 'auto', fontSize: 12, color: colors.textSecondary, fontVariant: ['tabular-nums'] },
  bbf: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    backgroundColor: colors.bg,
    borderRadius: radii.sm,
    paddingHorizontal: spacing.sm,
    paddingVertical: 4,
    marginBottom: spacing.sm,
  },
  bbfText: { fontSize: 11.5, fontStyle: 'italic', color: colors.textSecondary },
});
