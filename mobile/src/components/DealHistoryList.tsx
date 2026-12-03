import React from 'react';
import { StyleSheet, Text, View } from 'react-native';
import Badge from './Badge';
import { FixedIcon, ProfitSplitIcon, TransferIcon } from './icons';
import { colors, fonts, radii, spacing } from '../theme/tokens';
import { N } from '../utils/format';
import type { LedgerRow } from '../types/api';

/**
 * A player's deal history, in the row style of design/History.dc.html: one white card per
 * entry with a 32px coloured icon tile (red = Fixed, blue = Transfer, green = Profit split),
 * title, reason, time, and a mono amount on the right. Voided rows sit at 60% opacity with the
 * amount struck through. Profit-split rows also name their deal: the active deal gets a green
 * ACTIVE badge, others read "ended".
 */

type Kind = 'fixed' | 'transfer' | 'profit' | 'other';

const KIND: Record<string, Kind> = {
  WRITE_OFF: 'fixed',
  DEAL_TRANSFER_OUT: 'transfer',
  DEAL_TRANSFER_IN: 'transfer',
  PROFIT_SPLIT_STAKE: 'profit',
  PROFIT_SPLIT_RETURN: 'profit',
};

const TITLE: Record<string, string> = {
  WRITE_OFF: 'Fixed',
  DEAL_TRANSFER_OUT: 'Transfer (out)',
  DEAL_TRANSFER_IN: 'Transfer (in)',
  PROFIT_SPLIT_STAKE: 'Profit split — stake',
  PROFIT_SPLIT_RETURN: 'Profit split — payout cut',
};

const TILE: Record<Kind, { bg: string; fg: string }> = {
  fixed: { bg: colors.dangerBg, fg: colors.dangerText },
  transfer: { bg: colors.accentBg, fg: colors.accentText },
  profit: { bg: colors.successBg, fg: colors.successText },
  other: { bg: colors.disabledBorder, fg: colors.textSecondary },
};

// "Sep 20, 9:14am"
function when(iso: string) {
  const d = new Date(iso);
  const day = d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
  const time = d.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' }).replace(/\s*(AM|PM)/i, (m) => m.trim().toLowerCase());
  return `${day}, ${time}`;
}

export default function DealHistoryList({
  rows,
  activeDealId,
}: {
  rows: LedgerRow[];
  /** The player's active deal; undefined while it is still loading (no ended/active wording yet). */
  activeDealId?: number | null;
}) {
  return (
    <View style={{ gap: 8 }}>
      {rows.map((row) => {
        const kind = KIND[row.type] ?? 'other';
        const tile = TILE[kind];
        const Icon = kind === 'fixed' ? FixedIcon : kind === 'profit' ? ProfitSplitIcon : TransferIcon;
        const voided = row.is_voided;
        const amount = Math.abs(Number(row.amount));
        const dealId = row.profit_split_arrangement ?? null;
        return (
          <View key={row.id} style={[styles.card, voided && { opacity: 0.6 }]}>
            <View style={[styles.tile, { backgroundColor: tile.bg }]}>
              <Icon color={tile.fg} size={15} />
            </View>
            <View style={{ flex: 1, minWidth: 0 }}>
              <Text style={styles.title}>
                {TITLE[row.type] ?? row.type}
                {voided ? <Text style={styles.voidedTag}>{'  VOIDED '}</Text> : null}
              </Text>
              {row.notes ? <Text style={styles.sub}>{row.notes}</Text> : null}
              <View style={styles.whenRow}>
                <Text style={styles.when}>{when(row.created_at)}</Text>
                {dealId ? (
                  dealId === activeDealId ? (
                    <Badge label={`Deal #${dealId} · ACTIVE`} tone="success" />
                  ) : (
                    <Text style={styles.when}>
                      Deal #{dealId}
                      {activeDealId !== undefined ? ' · ended' : ''}
                    </Text>
                  )
                ) : null}
              </View>
            </View>
            <Text style={[styles.amount, kind === 'fixed' && { color: colors.dangerText }, voided && styles.strike]}>
              {kind === 'fixed' ? '−' : ''}
              {N(amount)}
            </Text>
          </View>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: 12,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    paddingVertical: 12,
    paddingHorizontal: 14,
    // box-shadow: 0 1px 3px rgba(28,34,43,0.06), 0 1px 2px rgba(28,34,43,0.04)
    shadowColor: colors.textPrimary,
    shadowOpacity: 0.06,
    shadowRadius: 3,
    shadowOffset: { width: 0, height: 1 },
    elevation: 1,
  },
  tile: { width: 32, height: 32, borderRadius: 8, alignItems: 'center', justifyContent: 'center', marginTop: 1 },
  title: { fontSize: 13.5, fontWeight: '600', color: colors.textPrimary },
  voidedTag: {
    fontSize: 10,
    fontWeight: '700',
    letterSpacing: 0.3,
    color: colors.textTertiary,
    backgroundColor: colors.disabledBorder,
  },
  sub: { fontSize: 12, color: colors.textSecondary, marginTop: 2, lineHeight: 17 },
  whenRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, marginTop: 4, flexWrap: 'wrap' },
  when: { fontSize: 11, color: colors.textTertiary },
  amount: { fontFamily: fonts.mono, fontSize: 13.5, fontWeight: '600', color: colors.textPrimary, fontVariant: ['tabular-nums'] },
  strike: { textDecorationLine: 'line-through' },
});
