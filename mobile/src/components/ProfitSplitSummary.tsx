import React from 'react';
import { StyleSheet, Text, View } from 'react-native';
import Badge from './Badge';
import { OutlineDangerButton } from './ui';
import { colors, radii, spacing } from '../theme/tokens';
import { N, formatDate } from '../utils/format';
import type { ProfitSplitStatus } from '../types/api';

/** Port of frontend/src/components/shared/ProfitSplitSummary.vue. */
const BASIS = { BEFORE_BUYIN: 'Before buy-in', AFTER_BUYIN: 'After buy-in' } as const;
const METHOD = {
  STAKE_RATIO: 'Ratio: according to stake',
  CUSTOM_RATIO: 'Ratio: house percentage',
  FIXED: 'Fixed amount',
} as const;

export default function ProfitSplitSummary({ status, onEnd }: { status: ProfitSplitStatus; onEnd?: () => void }) {
  const a = status.arrangement;
  return (
    <View style={styles.card}>
      <View style={styles.head}>
        <Badge label={a.is_active ? 'ACTIVE' : 'ENDED'} tone={a.is_active ? 'success' : 'neutral'} />
        <Text style={styles.since}>since {formatDate(a.created_at)}</Text>
      </View>

      <View style={styles.grid}>
        <Box label="Covered this period" value={N(status.covered_this_period)} />
        <Box label="Cumulative covered" value={N(status.cumulative_covered)} />
        <Box label="Available this period" value={N(status.available_stake_this_period)} />
      </View>

      {status.is_exhausted ? <Text style={styles.exhausted}>Exhausted — {status.exhausted_reason}</Text> : null}

      <View style={styles.config}>
        <View style={styles.line}>
          <Text style={styles.key}>Stake</Text>
          <Text style={styles.val}>
            {a.house_stake_pct}% of buy-in, capped at {N(a.cap_amount)} {a.reset_cadence === 'ONE_OFF' ? 'total' : 'per game'}
          </Text>
        </View>
        <View style={styles.line}>
          <Text style={styles.key}>Payout</Text>
          <Text style={styles.val}>
            {BASIS[a.payout_basis]}, {METHOD[a.payout_split_method]}
            {a.payout_split_method === 'CUSTOM_RATIO' ? ` (${a.custom_ratio_pct}%)` : ''}
            {a.payout_split_method === 'FIXED' ? ` (${N(a.fixed_amount)})` : ''}
          </Text>
        </View>
      </View>

      {onEnd ? <OutlineDangerButton title="End arrangement" onPress={onEnd} /> : null}
    </View>
  );
}

function Box({ label, value }: { label: string; value: string }) {
  return (
    <View style={styles.box}>
      <Text style={styles.boxLabel}>{label}</Text>
      <Text style={styles.boxValue}>{value}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    padding: spacing.lg,
    marginBottom: spacing.lg,
  },
  head: { flexDirection: 'row', alignItems: 'center', gap: spacing.md, marginBottom: spacing.md },
  since: { fontSize: 11.5, color: colors.textSecondary },
  grid: { flexDirection: 'row', gap: spacing.sm, marginBottom: spacing.md },
  box: { flex: 1, borderWidth: 1, borderColor: colors.border, borderRadius: radii.sm, padding: spacing.sm },
  boxLabel: { fontSize: 9.5, fontWeight: '700', letterSpacing: 0.4, textTransform: 'uppercase', color: colors.textSecondary, marginBottom: 4 },
  boxValue: { fontSize: 14, fontWeight: '700', color: colors.textPrimary, fontVariant: ['tabular-nums'] },
  exhausted: {
    fontSize: 12,
    color: colors.warningText,
    backgroundColor: colors.warningBg,
    borderRadius: radii.sm,
    padding: spacing.sm,
    marginBottom: spacing.md,
  },
  config: { borderTopWidth: 1, borderTopColor: colors.border, paddingTop: spacing.md, marginBottom: spacing.md },
  line: { flexDirection: 'row', gap: spacing.sm, paddingVertical: 3 },
  key: { width: 52, fontSize: 12.5, fontWeight: '700', color: colors.textSecondary },
  val: { flex: 1, fontSize: 12.5, color: colors.textSecondary, lineHeight: 18 },
});
